"""Score one design against a challenge for a caller that is not one of the built-in providers.

It goes through the same world seeding, tool checks, simulation and scoring rules as a launched
run, and is saved to run history, so an outside agent's result compares with the app's own.
"""

from __future__ import annotations

from functools import lru_cache

from agentgymnasium.agents import runner
from agentgymnasium.agents.mock_provider import scripted_calls
from agentgymnasium.core.schemas.challenge import ScenarioPreset
from agentgymnasium.core.schemas.design import DesignSpec
from agentgymnasium.core.schemas.score import ScoreCard
from agentgymnasium.core.schemas.setup import LaunchConfig, ScenarioConfig, WorldConfig
from agentgymnasium.core.schemas.tool import ToolStatus
from agentgymnasium.core.schemas.toolcall import ToolCallStatus
from agentgymnasium.core.schemas.trace import EpisodeTrace
from agentgymnasium.engines import get_engine
from agentgymnasium.services import load_bridge, run_service
from agentgymnasium.services.preset_service import (
    get_scenario_preset,
    get_world_template,
    load_scenario_presets,
)
from agentgymnasium.services.scoring_service import REWARD_RULES, score_attempt
from agentgymnasium.services.workspace_config_service import default_workspace_config
from agentgymnasium.tools.apply import apply_tool_call
from agentgymnasium.tools.registry import get_tool

_AGENT = "agent_a"
#: The first idea most people have, where it is a real design that falls short.
_SIMPLE_IDEAS = {
    "load_bridge": ("One long steel beam", load_bridge.one_beam),
    "sorter": ("One ramp", lambda _version: scripted_calls("sorter")[:1]),
}
_MAX_REPORTED_BODIES = 20


def list_challenges() -> list[dict]:
    return [
        {"id": p.id, "name": p.name, "tagline": p.tagline, "objective": p.objective}
        for p in load_scenario_presets()
    ]


def _challenge(
    challenge_id: str, version: int, gravity: float | None = None
) -> tuple[ScenarioPreset, LaunchConfig, DesignSpec]:
    """The preset, its launch config, and the world an agent starts from."""
    preset = get_scenario_preset(challenge_id, version)
    if preset is None:
        known = ", ".join(p.id for p in load_scenario_presets())
        raise ValueError(f"unknown challenge '{challenge_id}'; one of: {known}")
    template = get_world_template(preset.default_world)
    config = default_workspace_config()
    config.project_name = preset.name
    config.scenario = ScenarioConfig(
        preset=preset.id,
        version=version,
        objective=preset.objective,
        reward=preset.reward,
    )
    config.world = WorldConfig(
        template=template.id,
        terrain=template.terrain,
        engine=template.engine,
        map_size=template.map_size,
        active_physics_zones=template.active_physics_zones,
        visual_seed=0,
    )
    if gravity is not None:
        config.world.gravity = gravity
    config.tools.enabled = list(
        dict.fromkeys(
            [*config.tools.enabled, *preset.required_tools, *preset.recommended_tools]
        )
    )
    config.tools.enabled = runner._offered_tools(config, preset)
    design = DesignSpec(name=preset.name)
    runner._seed_world(design, config)
    runner._seed_scaffold(design, preset)
    return preset, config, design


def describe(challenge_id: str, version: int = 0) -> dict:
    """What an agent needs to build a design: the task, the world and the tools it may call."""
    preset, config, design = _challenge(challenge_id, version)
    tools = [d for name in config.tools.enabled if (d := get_tool(name)) is not None]
    return {
        "id": preset.id,
        "objective": preset.objective,
        "scoring": REWARD_RULES[preset.reward],
        "scores_without_a_model": baselines(challenge_id, version),
        "world": runner._world_context(config, preset, design),
        "tools": [
            {"tool": d.name, "description": d.description, "args_schema": d.input_schema}
            for d in tools
            if d.status == ToolStatus.implemented
        ],
        "limits": {
            "max_parts": config.constraints.max_parts,
            "max_joints": config.constraints.max_joints,
            "max_motors": config.constraints.max_motors,
            "simulated_seconds": runner._MAX_SIM_DURATION_SECONDS,
        },
    }


def _movement(trace: EpisodeTrace, design: DesignSpec) -> dict:
    """Where the movable bodies started and ended."""
    moved: dict[str, dict] = {}
    if not trace.frames:
        return moved
    first, last = trace.frames[0].bodies, trace.frames[-1].bodies
    for body in design.bodies:
        if body.static or body.id not in first or body.id not in last:
            continue
        moved[body.id] = {
            "start": [round(first[body.id].x, 2), round(first[body.id].y, 2)],
            "end": [round(last[body.id].x, 2), round(last[body.id].y, 2)],
        }
        if len(moved) == _MAX_REPORTED_BODIES:
            break
    return moved


def _build(
    challenge_id: str, tool_calls: list[dict], version: int, gravity: float | None = None
) -> tuple[ScenarioPreset, LaunchConfig, DesignSpec, list[dict]]:
    """The design that ``tool_calls`` make in a fresh world, and the calls that were refused."""
    preset, config, design = _challenge(challenge_id, version, gravity)
    rejected = []
    for index, call in enumerate(tool_calls):
        args = call.get("args")
        outcome = apply_tool_call(
            design,
            agent_id=_AGENT,
            tool=str(call.get("tool", "")),
            args=args if isinstance(args, dict) else {},
            enabled_tools=config.tools.enabled,
            **runner._tool_constraint_kwargs(config),
        )
        if outcome.record.status == ToolCallStatus.rejected:
            rejected.append(
                {"index": index, "tool": outcome.record.tool, "reason": outcome.record.error}
            )
    runner._inject_challenge_goal(config, design)
    return preset, config, design, rejected


def simulate(
    challenge_id: str, tool_calls: list[dict], version: int = 0, gravity: float | None = None
) -> tuple[DesignSpec, EpisodeTrace, ScoreCard]:
    """Build, simulate and score ``tool_calls`` without saving a run."""
    preset, config, design, _ = _build(challenge_id, tool_calls, version, gravity)
    trace = get_engine(config.world.engine.value).simulate(
        design, config.world, float(runner._MAX_SIM_DURATION_SECONDS)
    )
    return design, trace, score_attempt(trace, design, preset.reward)


@lru_cache(maxsize=64)
def baselines(
    challenge_id: str, version: int = 0, gravity: float | None = None
) -> tuple[dict, ...]:
    """What designs that need no model score here, so that a model's score has a scale."""
    designs = [("Do nothing", [])]
    if challenge_id in _SIMPLE_IDEAS:
        label, make = _SIMPLE_IDEAS[challenge_id]
        designs.append((label, make(version)))
    designs.append(("Scripted example", scripted_calls(challenge_id, version)))
    results = []
    for label, calls in designs:
        _, _, score = simulate(challenge_id, calls, version, gravity)
        results.append(
            {"name": label, "score": round(score.score_total, 1), "success": score.success}
        )
    return tuple(results)


def evaluate(
    challenge_id: str,
    tool_calls: list[dict],
    *,
    provider: str,
    model: str | None = None,
    version: int = 0,
) -> dict:
    """Apply ``tool_calls`` (``{"tool": name, "args": {...}}``), simulate, score and save."""
    preset, config, design, rejected = _build(challenge_id, tool_calls, version)
    duration = float(runner._MAX_SIM_DURATION_SECONDS)
    run_id = None
    trace = None
    if design.bodies:
        run_id = run_service.create_run_from_design(
            design, config.world, duration, config, {"kind": "external", "source": provider}
        )
        trace = run_service.get_trace(run_id)
    score = runner._apply_score_constraints(
        score_attempt(trace, design, config.scenario.reward), design, config, duration_s=duration
    )
    if run_id is not None:
        run_service.store_score(run_id, score)
        definitions = [d for name in config.tools.enabled if (d := get_tool(name)) is not None]
        run_service.record_run_meta(
            run_id,
            project_name=config.project_name,
            challenge=preset.id,
            mode="single",
            provider=provider,
            model=model,
            benchmark_hash=runner._benchmark_hash(config, preset, definitions),
        )
    return {
        "run_id": run_id,
        "score": round(score.score_total, 1),
        "success": score.success,
        "summary": score.summary,
        # The hint after a success is about the app's retest screen, which a caller here lacks.
        "hint": None if score.success else score.improvement_hint,
        "rejected_calls": rejected,
        "movement": _movement(trace, design) if trace is not None else {},
    }
