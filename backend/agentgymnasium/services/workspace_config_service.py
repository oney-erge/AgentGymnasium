from __future__ import annotations

import pathlib

from agentgymnasium.core.paths import data_dir
from agentgymnasium.core.schemas.setup import (
    MAX_ATTEMPTS,
    MAX_SIM_SECONDS,
    AgentConfig,
    AgentsConfig,
    ConstraintsConfig,
    LaunchConfig,
    LLMConnectionConfig,
    ScenarioConfig,
    ToolsConfig,
    WorldConfig,
)
from agentgymnasium.services import api_keys
from agentgymnasium.tools.registry import get_all_tools

_WORKSPACE_CONFIG_PATH = data_dir() / "workspace_config.json"


def default_workspace_config() -> LaunchConfig:
    """Return the setup screen's persisted workspace baseline."""
    return LaunchConfig(
        project_name="Bridge Builder Lab",
        scenario=ScenarioConfig(
            preset="bridge_builder",
            objective="",
            reward="",
        ),
        world=WorldConfig(template="island_cliff_small"),
        agents=AgentsConfig(
            mode="single",
            participants=[
                # The offline mock agent, so a first launch works without a model server or an
                # API key. Switching to LocalDeploy or another endpoint is one dropdown away.
                AgentConfig(
                    id="agent_a",
                    name="Agent A",
                    provider="mock",
                    model="mock",
                    temperature=0.2,
                )
            ],
        ),
        llm_connection=LLMConnectionConfig(endpoint_url="http://127.0.0.1:8000/v1"),
        # The registry's own defaults, which cover every tool the bundled challenges require.
        # An empty list left the first launch blocked on "requires tool: create_body".
        tools=ToolsConfig(enabled=[tool.name for tool in get_all_tools() if tool.enabled_by_default]),
        constraints=ConstraintsConfig(
            max_parts=300,
            max_joints=120,
            energy_budget=1200,
            material_budget=2000,
        ),
    )


def workspace_config_path() -> pathlib.Path:
    return _WORKSPACE_CONFIG_PATH


def workspace_config_status() -> dict:
    path = workspace_config_path()
    exists = path.is_file()
    return {
        "path": str(path),
        "exists": exists,
        "mtime_ns": path.stat().st_mtime_ns if exists else None,
    }


def save_workspace_config(config: LaunchConfig) -> tuple[LaunchConfig, dict]:
    """Write the config without any key; return it as the browser may see it."""
    safe = api_keys.keep(config)
    path = workspace_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp")
    tmp.write_text(safe.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)
    return safe, workspace_config_status()


def load_workspace_config() -> tuple[LaunchConfig, dict]:
    path = workspace_config_path()
    if not path.is_file():
        return save_workspace_config(default_workspace_config())

    config = LaunchConfig.model_validate_json(path.read_text(encoding="utf-8"))
    safe = api_keys.keep(config)
    limits = safe.constraints
    limits.max_attempts = min(limits.max_attempts, MAX_ATTEMPTS)
    limits.simulation_duration_seconds = min(limits.simulation_duration_seconds, MAX_SIM_SECONDS)
    # Rewrite a file that holds a key, or limits no run gets (older version, or hand edited).
    if safe != config:
        return save_workspace_config(safe)
    return safe, workspace_config_status()
