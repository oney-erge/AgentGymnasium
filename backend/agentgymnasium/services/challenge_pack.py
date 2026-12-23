"""Small, explicitly parameterized physics cases for repeatable experiments.

These are starter cases, not a validated general-purpose benchmark. A case
selects a fixed physical instance; sampling and cosmetic seeds are separate.
"""

from __future__ import annotations

import re

from agentgymnasium.core.schemas.setup import LaunchConfig, ScenarioConfig, WorldConfig
from agentgymnasium.services import load_bridge
from agentgymnasium.services.preset_service import get_scenario_preset, get_world_template
from agentgymnasium.services.workspace_config_service import default_workspace_config

PACK_ID = "starter-physics-v2"
_LISTED_VERSIONS = 5
_GRAVITY = (("light", -7.0), ("standard", -9.81), ("strong", -12.0))


def list_cases() -> dict:
    return {
        "pack_id": PACK_ID,
        "status": "experimental; cases are not yet validated reference solutions",
        "cases": [
            {
                "id": f"{preset}-{label}",
                "preset": preset,
                "gravity": gravity,
                "label": f"{label.title()} gravity ({gravity:g} m/s²)",
            }
            for preset in ("bridge_builder", "sorter")
            for label, gravity in _GRAVITY
        ]
        + [_load_bridge_case(version) for version in range(_LISTED_VERSIONS)],
    }


def _load_bridge_case(version: int) -> dict:
    task = load_bridge.layout(version)
    width = task["right_edge"] - load_bridge.LEFT_EDGE
    return {
        "id": f"load_bridge-{version}",
        "preset": "load_bridge",
        "gravity": -9.81,
        "version": version,
        "label": f"Version {version} ({task['crate_kg']} kg crate, {width:g} m valley)",
    }


def _find_case(case_id: str) -> dict | None:
    # Any version of the Load Bridge can be run, not only the ones listed.
    if match := re.fullmatch(r"load_bridge-(\d{1,9})", case_id):
        return _load_bridge_case(int(match.group(1)))
    return next((item for item in list_cases()["cases"] if item["id"] == case_id), None)


def case_config(case_id: str) -> LaunchConfig | None:
    case = _find_case(case_id)
    if case is None:
        return None
    version = case.get("version", 0)
    preset = get_scenario_preset(case["preset"], version)
    template = get_world_template(preset.default_world) if preset else None
    if preset is None or template is None:
        raise ValueError(f"challenge pack references a missing preset or world: {case_id}")

    config = default_workspace_config()
    config.project_name = f"{PACK_ID} / {case_id}"
    config.scenario = ScenarioConfig(
        preset=preset.id, version=version, objective=preset.objective, reward=preset.reward
    )
    config.world = WorldConfig(
        template=template.id,
        terrain=template.terrain,
        engine=template.engine,
        gravity=case["gravity"],
        map_size=template.map_size,
        active_physics_zones=template.active_physics_zones,
        visual_seed=0,
    )
    # Keep gravity part of the task, rather than a tool-controlled escape hatch.
    config.tools.enabled = [name for name in config.tools.enabled if name != "set_gravity"]
    config.constraints.max_attempts = 1
    config.constraints.simulation_duration_seconds = 60
    return config
