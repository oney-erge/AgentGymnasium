"""CLI argument parsing for `agentgymnasium serve` (Step 25.5 — easy launch).

We test the parser, not uvicorn: the launcher passes `--no-reload --open`, so
those must parse correctly, and the defaults must stay backwards-compatible.
"""

import socket

import pytest

from agentgymnasium.cli import _build_parser, _port_in_use


def test_serve_launcher_flags():
    args = _build_parser().parse_args(["serve", "--no-reload", "--open"])
    assert args.command == "serve"
    assert args.reload is False
    assert args.open_browser is True
    assert args.host == "127.0.0.1"
    assert args.port is None  # the default port, or the next free one


def test_serve_defaults():
    args = _build_parser().parse_args(["serve"])
    # Reload is OFF by default (the watcher can tear down live runs).
    assert args.reload is False
    assert args.open_browser is False


def test_serve_reload_opt_in():
    args = _build_parser().parse_args(["serve", "--reload"])
    assert args.reload is True


def test_serve_custom_host_port():
    args = _build_parser().parse_args(["serve", "--host", "0.0.0.0", "--port", "9000"])
    assert args.host == "0.0.0.0"
    assert args.port == 9000


def test_open_waits_for_health_on_the_selected_bind_address(monkeypatch):
    from agentgymnasium import cli

    opened = []
    monkeypatch.setenv("AGENTGYMNASIUM_ALLOWED_HOSTS", "testserver")  # restored afterwards
    monkeypatch.setattr(cli, "_port_in_use", lambda *_: False)
    monkeypatch.setattr(cli, "_open_when_ready", lambda url, health: opened.append((url, health)))
    monkeypatch.setattr(cli.uvicorn, "run", lambda *args, **kwargs: None)
    cli.main(["serve", "--host", "192.0.2.8", "--port", "9000", "--open"])
    assert opened == [("http://192.0.2.8:9000", "http://192.0.2.8:9000/api/health")]


def test_port_in_use_detection():
    # A free, unbound port is not in use.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
    assert _port_in_use("127.0.0.1", free_port) is False

    # A bound, listening port is detected as in use.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        bound_port = listener.getsockname()[1]
        assert _port_in_use("127.0.0.1", bound_port) is True


def test_headless_run_and_sweep_flags():
    run = _build_parser().parse_args(["run", "--config", "cfg.yaml", "--seed", "42"])
    assert run.command == "run"
    assert run.config == "cfg.yaml"
    assert run.seed == 42

    sweep = _build_parser().parse_args(["sweep", "--matrix", "matrix.json"])
    assert sweep.command == "sweep"
    assert sweep.matrix == "matrix.json"


def test_busy_port_message_names_the_other_program_when_it_is_not_agentgymnasium(monkeypatch):
    from agentgymnasium import cli

    monkeypatch.setattr(cli, "_is_agentgymnasium", lambda host, port: False)
    message = cli._port_busy_message("127.0.0.1", 8765)

    assert "already in use by another program" in message
    assert "agentgymnasium serve --port 8766" in message


def test_busy_port_message_says_so_when_agentgymnasium_is_already_running(monkeypatch):
    from agentgymnasium import cli

    monkeypatch.setattr(cli, "_is_agentgymnasium", lambda host, port: True)

    assert "AgentGymnasium is already running on port 8765" in cli._port_busy_message("127.0.0.1", 8765)


def test_is_agentgymnasium_reads_the_service_field(monkeypatch):
    import io

    from agentgymnasium import cli

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        cli.urllib.request, "urlopen", lambda *a, **k: _Resp(b'{"status": "ok", "service": "agentgymnasium"}')
    )
    assert cli._is_agentgymnasium("127.0.0.1", 8765) is True
    monkeypatch.setattr(
        cli.urllib.request, "urlopen", lambda *a, **k: _Resp(b'{"status": "ok", "instance": "ybm-control"}')
    )
    assert cli._is_agentgymnasium("127.0.0.1", 8765) is False


def _served(monkeypatch, argv, busy, ours=False):
    """Run ``main`` without a server; return (ports served, browser urls opened)."""
    from agentgymnasium import cli

    served, opened = [], []
    monkeypatch.setattr(cli, "_port_in_use", lambda _, port: port in busy)
    monkeypatch.setattr(cli, "_is_agentgymnasium", lambda *_: ours)
    monkeypatch.setattr(cli, "_open_when_ready", lambda url, _: opened.append(url))
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    monkeypatch.setattr(cli.uvicorn, "run", lambda *_, **kw: served.append(kw["port"]))
    cli.main(argv)
    return served, opened


def test_no_command_serves_and_opens_the_browser(monkeypatch):
    assert _served(monkeypatch, [], busy=set()) == ([8765], ["http://localhost:8765"])


def test_no_command_shows_the_copy_that_is_already_running(monkeypatch):
    assert _served(monkeypatch, [], busy={8765}, ours=True) == ([], ["http://localhost:8765"])


def test_default_port_moves_on_when_another_program_has_it(monkeypatch):
    served, _ = _served(monkeypatch, ["serve"], busy={8765, 8766})
    assert served == [8767]


def test_an_explicit_busy_port_is_not_swapped(monkeypatch):
    with pytest.raises(SystemExit):
        _served(monkeypatch, ["serve", "--port", "9000"], busy={9000})
