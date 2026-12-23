"""Where AgentGymnasium keeps run data.

A checkout (and the Docker image) keeps using ``./runs``. An installed package started from
anywhere else uses one per-user folder, so run history does not depend on the current folder.
"""

from __future__ import annotations

import os
import pathlib
import sys

from agentgymnasium.core.env import env

_MARKERS = ("agentgymnasium.db", "agentarium.db", "workspace_config.json")


def _is_checkout(folder: pathlib.Path) -> bool:
    return (folder / "backend" / "agentgymnasium").is_dir()


def user_data_dir() -> pathlib.Path:
    home = pathlib.Path.home()
    if sys.platform == "win32":
        base = pathlib.Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return base / "AgentGymnasium" / "runs"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "AgentGymnasium" / "runs"
    base = pathlib.Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "agentgymnasium" / "runs"


def data_dir() -> pathlib.Path:
    """``AGENTGYMNASIUM_DATA_DIR``, else ``./runs`` where it already belongs, else the user folder."""
    configured = env("DATA_DIR")
    if configured:
        return pathlib.Path(configured).expanduser()
    local = pathlib.Path("runs")
    if _is_checkout(pathlib.Path.cwd()) or any((local / name).exists() for name in _MARKERS):
        return local
    return user_data_dir()
