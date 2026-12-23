"""The challenges as MCP tools, so any agent that speaks MCP can attempt them.

Run it with ``agentgymnasium mcp`` (stdio). Needs the ``mcp`` extra.
"""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer

from agentgymnasium import __version__
from agentgymnasium.core.paths import data_dir
from agentgymnasium.services import evaluate, export_service

server = MCPServer(
    "agentgymnasium",
    version=__version__,
    instructions=(
        "Physics challenges you solve by building something. Call list_challenges, then "
        "get_challenge for the world and the tools, then try_design with your tool calls. "
        "A physics simulation decides the score; read the movement and rejected calls, "
        "change the design and try again."
    ),
)


@server.tool()
def list_challenges() -> list[dict[str, Any]]:
    """The challenges available, with what each one asks for."""
    return evaluate.list_challenges()


@server.tool()
def get_challenge(challenge_id: str, version: int = 0) -> dict[str, Any]:
    """The world you start from, its goal, and the building tools with their argument schemas.

    load_bridge comes in versions: each number is a different valley, river and crate.
    """
    return evaluate.describe(challenge_id, version)


@server.tool()
def try_design(
    challenge_id: str, tool_calls: list[dict[str, Any]], model: str = "", version: int = 0
) -> dict[str, Any]:
    """Build a design and simulate it once, from a fresh world.

    tool_calls is a list of {"tool": name, "args": {...}} applied in order, using the tools
    from get_challenge. Returns the score, why calls were rejected, where movable things ended
    up, and a run_id. Pass your model name so the result is labelled in run history.
    """
    return evaluate.evaluate(
        challenge_id, tool_calls, provider="mcp", model=model or None, version=version
    )


@server.tool()
def save_replay(run_id: str) -> str:
    """Write an animated replay of a run to a standalone HTML file and return its path."""
    page = export_service.export_replay(run_id)
    if page is None:
        raise ValueError(f"no run '{run_id}'")
    folder = data_dir() / "replays"
    folder.mkdir(parents=True, exist_ok=True)
    # The run exists, so run_id is one of ours and safe to use in a file name.
    path = folder / f"{run_id}.html"
    path.write_text(page, encoding="utf-8")
    return str(path.resolve())


def run() -> None:
    server.run("stdio")
