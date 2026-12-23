import argparse
import asyncio
import importlib.util
import json
import os
import pathlib
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn
import yaml

from agentgymnasium import __version__
from agentgymnasium.core.env import env

DEFAULT_PORT = 8765


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentgymnasium",
        description="With no command, start the app and open it in your browser.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Start the AgentGymnasium server")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument(
        "--port",
        type=int,
        help=f"Port to listen on (default: {DEFAULT_PORT}, or the next free one)",
    )
    # Reload is OFF by default: the file-watcher can tear down live runs when
    # artifacts are written under runs/. Developers opt in with --reload.
    serve.add_argument("--reload", action="store_true", default=False)
    serve.add_argument("--no-reload", dest="reload", action="store_false")
    serve.add_argument(
        "--open",
        dest="open_browser",
        action="store_true",
        help="Open the app in your browser once the server is ready",
    )

    sub.add_parser("mcp", help="Serve the challenges to an agent over MCP (stdio)")

    run = sub.add_parser("run", help="Run one LaunchConfig headlessly")
    run.add_argument("--config", required=True, help="LaunchConfig JSON or YAML path")
    run.add_argument("--seed", type=int, help="Override world/model sampling seed")

    sweep = sub.add_parser("sweep", help="Run an ExperimentSpec matrix headlessly")
    sweep.add_argument("--matrix", required=True, help="ExperimentSpec JSON or YAML path")
    return parser


def _read_data(path_value: str) -> dict:
    path = pathlib.Path(path_value)
    raw = path.read_text(encoding="utf-8")
    value = json.loads(raw) if path.suffix.lower() == ".json" else yaml.safe_load(raw)
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain one object")
    return value


async def _headless_run(config_path: str, seed: int | None) -> dict:
    from agentgymnasium.core.schemas.setup import LaunchConfig, LaunchState
    from agentgymnasium.services.orchestrator import run_manager
    from agentgymnasium.setup.validators import validate_launch_config

    config = LaunchConfig.model_validate(_read_data(config_path))
    if seed is not None:
        config.world.seed = seed
        for agent in config.agents.participants:
            agent.provider_seed = seed
    validation = await validate_launch_config(config)
    if validation.state != LaunchState.ready:
        raise ValueError(
            f"{validation.state.value}: {', '.join(validation.missing)}"
        )
    run_id = await run_manager.create_run(config, provenance={"source": "cli"})
    finished: dict = {}
    async for event in run_manager.subscribe(run_id):
        if event.get("type") == "error":
            raise RuntimeError(str(event.get("detail") or "run failed"))
        if event.get("type") == "run_finished":
            finished = event
    return {"run_id": run_id, **finished}


async def _headless_sweep(matrix_path: str) -> dict:
    from agentgymnasium.core.schemas.experiment import ExperimentSpec
    from agentgymnasium.services.experiment_service import experiment_manager

    spec = ExperimentSpec.model_validate(_read_data(matrix_path))
    created = await experiment_manager.create(spec)
    finished = await experiment_manager.wait(created.id)
    if finished is None:
        raise RuntimeError("experiment disappeared")
    return {
        "experiment": finished.model_dump(mode="json"),
        "aggregates": [
            item.model_dump(mode="json")
            for item in (experiment_manager.aggregates(created.id) or [])
        ],
        "pairwise": [
            item.model_dump(mode="json")
            for item in (experiment_manager.pairwise(created.id) or [])
        ],
    }


def _port_in_use(host: str, port: int) -> bool:
    """True if ``host:port`` is already accepting connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        try:
            return sock.connect_ex((host if host != "0.0.0.0" else "127.0.0.1", port)) == 0
        except OSError:
            return False


def _is_agentgymnasium(host: str, port: int) -> bool:
    """True when the program listening on host:port is an AgentGymnasium server."""
    try:
        probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
        with urllib.request.urlopen(f"http://{probe_host}:{port}/api/health", timeout=1.0) as resp:
            return json.loads(resp.read().decode("utf-8")).get("service") == "agentgymnasium"
    except Exception:  # noqa: BLE001 - anything else on that port is simply "not us"
        return False


def _port_busy_message(host: str, port: int) -> str:
    if _is_agentgymnasium(host, port):
        return (
            f"\n  AgentGymnasium is already running on port {port}.\n"
            f"  Open http://localhost:{port} in your browser, or stop it and try again.\n"
        )
    return (
        f"\n  Port {port} is already in use by another program (YBM also defaults to 8765).\n"
        f"  Stop that program, or start AgentGymnasium on a different port:\n"
        f"    agentgymnasium serve --port {port + 1}\n"
    )


def _choose_port(host: str, requested: int | None) -> int:
    """The requested port, or the first free one from the default. Exit if there is none."""
    port = requested or DEFAULT_PORT
    if not _port_in_use(host, port):
        return port
    # An explicit port is an instruction, and a second copy of ourselves is a mistake: say so.
    if requested is None and not _is_agentgymnasium(host, port):
        for candidate in range(port + 1, port + 20):
            if not _port_in_use(host, candidate):
                print(f"Port {port} is taken by another program; using {candidate}.", file=sys.stderr)
                return candidate
    print(_port_busy_message(host, port), file=sys.stderr)
    raise SystemExit(1)


def _open_when_ready(url: str, health_url: str) -> None:
    """Open ``url`` only once the server answers /api/health (max ~20s)."""

    def _wait_and_open() -> None:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                    if (
                        resp.status == 200
                        and json.loads(resp.read()).get("service") == "agentgymnasium"
                    ):
                        webbrowser.open(url)
                        return
            except Exception:  # noqa: BLE001 - server not up yet; keep polling
                pass
            time.sleep(0.4)
        print(
            f"AgentGymnasium did not become ready within 20 seconds. "
            f"Check the server output, then open {url} when it is ready.",
            file=sys.stderr,
        )

    threading.Thread(target=_wait_and_open, daemon=True).start()


def _allow_host(host: str) -> None:
    """Answer requests addressed to the host the user asked us to listen on."""
    current = env("ALLOWED_HOSTS")
    os.environ["AGENTGYMNASIUM_ALLOWED_HOSTS"] = f"{current},{host}" if current else host


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        # `uvx agentgymnasium`: start and show the app, or show the copy already running.
        if _is_agentgymnasium("127.0.0.1", DEFAULT_PORT):
            print(f"AgentGymnasium is already running: http://localhost:{DEFAULT_PORT}")
            webbrowser.open(f"http://localhost:{DEFAULT_PORT}")
            return
        args = parser.parse_args(["serve", "--open"])

    if args.command == "serve":
        host, reload = args.host, args.reload
        port = _choose_port(host, args.port)

        if host in ("0.0.0.0", "::", ""):
            print(
                "Listening on every interface. Only requests addressed to localhost are answered; "
                "name other hosts in AGENTGYMNASIUM_ALLOWED_HOSTS.",
                file=sys.stderr,
            )
        else:
            _allow_host(host)
        if args.open_browser:
            shown = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
            probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
            _open_when_ready(
                f"http://{shown}:{port}", f"http://{probe_host}:{port}/api/health"
            )
        uvicorn.run("agentgymnasium.app:app", host=host, port=port, reload=reload)
    elif args.command == "mcp":
        if importlib.util.find_spec("mcp") is None:
            print(
                'MCP support is an extra. Install it with "agentgymnasium[mcp]".', file=sys.stderr
            )
            raise SystemExit(1)
        from agentgymnasium.mcp_server import run as serve_mcp

        serve_mcp()
    elif args.command == "run":
        try:
            result = asyncio.run(_headless_run(args.config, args.seed))
        except Exception as exc:  # noqa: BLE001 - CLI boundary
            print(f"AgentGymnasium run failed: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
        print(json.dumps(result, indent=2))
    elif args.command == "sweep":
        try:
            result = asyncio.run(_headless_sweep(args.matrix))
        except Exception as exc:  # noqa: BLE001 - CLI boundary
            print(f"AgentGymnasium sweep failed: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
        print(json.dumps(result, indent=2))
    else:
        parser.print_help()
