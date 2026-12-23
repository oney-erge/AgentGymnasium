"""Deterministic bridge examples and provider-free saved-design trials."""

import hashlib
import math

from agentgymnasium.agents.mock_provider import scripted_bridge_beam
from agentgymnasium.agents.runner import (
    _apply_score_constraints,
    _benchmark_hash,
    _inject_challenge_goal,
    _seed_scaffold,
    _seed_world,
)
from agentgymnasium.core.schemas.design import BodyShape, DesignSpec
from agentgymnasium.engines.pymunk2d.builder import effective_gravity
from agentgymnasium.engines.pymunk2d.engine import Pymunk2DEngine
from agentgymnasium.services import run_service
from agentgymnasium.services.challenge_pack import case_config
from agentgymnasium.services.preset_service import get_scenario_preset
from agentgymnasium.services.scoring_service import score_attempt
from agentgymnasium.tools.apply import apply_tool_call
from agentgymnasium.tools.registry import get_tool


def bridge_example(deck_percent: int, gravity: str = "standard") -> dict:
    config = case_config(f"bridge_builder-{gravity}")
    assert config is not None
    design = DesignSpec(name=f"Bridge comparison v1 / {deck_percent}% deck")
    _seed_world(design, config)
    _seed_scaffold(design, get_scenario_preset(config.scenario.preset, config.scenario.version))
    _inject_challenge_goal(config, design)
    args = scripted_bridge_beam()
    args["end"] = [
        start + (end - start) * deck_percent / 100
        for start, end in zip(args["start"], args["end"], strict=True)
    ]
    result = apply_tool_call(design, "scripted", "add_beam", args, ["add_beam"])
    if result.record.error:
        raise ValueError(result.record.error)
    trace = Pymunk2DEngine().simulate(design, config.world, config.constraints.simulation_duration_seconds)
    trace.run_id = f"bridge-comparison-v1-{deck_percent}" + ("" if gravity == "standard" else f"-{gravity}")
    trace.replay_marker = tuple(args['end'])
    return {
        "trace": trace,
        "score": score_attempt(trace, design, "bridge_transport"),
        "length_m": math.dist(args["start"], args["end"]),
        "endpoint_m": args["end"],
    }


def adjustable_beam_ids(design: DesignSpec) -> list[str]:
    joint_bodies = {body for joint in design.joints for body in (joint.body_a, joint.body_b)}
    return [
        body.id for body in design.bodies
        if body.kind == "beam" and body.static and body.shape == BodyShape.segment
        and body.created_by not in {None, "world"} and body.id not in joint_bodies
    ]


def _digest(design: DesignSpec) -> str:
    return hashlib.sha256(design.model_dump_json().encode()).hexdigest()


def run_saved_design_trial(
    source_id: str, gravity: float | None, beam_id: str | None, length_percent: float
) -> str:
    source = run_service.get_design(source_id)
    config = run_service.get_launch_config(source_id)
    if source is None or config is None:
        raise LookupError("This attempt has no saved design and simulation configuration.")
    design = source.model_copy(deep=True)
    config = config.model_copy(deep=True)
    if config.world.engine.value != "pymunk2d":
        raise ValueError("Saved-design tests currently support Pymunk 2D runs.")
    original_gravity = effective_gravity(design, config.world)
    config.world.gravity = original_gravity if gravity is None else gravity
    if gravity is not None and gravity != original_gravity:
        design.metadata.pop("gravity_override", None)
    if beam_id is not None:
        if beam_id not in adjustable_beam_ids(design):
            raise ValueError("Select a fixed beam placed by the agent with no attached joints.")
        beam = next(body for body in design.bodies if body.id == beam_id)
        delta = beam.size[0] * (length_percent / 100 - 1) / 2
        beam.position[0] += delta * math.cos(beam.angle)
        beam.position[1] += delta * math.sin(beam.angle)
        beam.size[0] *= length_percent / 100

    source_trace = run_service.get_trace(source_id)
    if source_trace is None or not source_trace.frames:
        raise LookupError("This attempt has no recorded simulation.")
    duration = source_trace.frames[-1].t
    preset = get_scenario_preset(config.scenario.preset, config.scenario.version)
    tools = [definition for name in config.tools.enabled if (definition := get_tool(name))]
    fingerprint = _benchmark_hash(config, preset, tools)
    provenance = {
        "source": "design_test",
        "source_run_id": source_id,
        "source_design_sha256": _digest(source),
        "design_sha256": _digest(design),
        "benchmark_hash": fingerprint,
        "changes": {
            "gravity_before": original_gravity,
            "gravity_after": config.world.gravity,
            "beam_id": beam_id,
            "beam_length_percent": length_percent if beam_id else None,
        },
    }
    config.project_name = f"{config.project_name or 'Saved design'} / design test"
    run_id = run_service.create_run_from_design(design, config.world, duration, config, provenance)
    trace = run_service.get_trace(run_id)
    score = _apply_score_constraints(score_attempt(trace, design, config.scenario.reward), design, config, duration_s=duration)
    run_service.store_score(run_id, score)
    run_service.record_run_meta(run_id, project_name=config.project_name, challenge=config.scenario.preset,
                                mode="design_test", benchmark_hash=fingerprint)
    return run_id
