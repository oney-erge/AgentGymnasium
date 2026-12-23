"""A challenge scores the thing it asks for.

Each cheat below once counted as a success: the scorer followed whichever body moved
furthest, and the sorter let the agent place its bins under the balls.
"""

import asyncio

import pytest

from agentgymnasium.agents import runner
from agentgymnasium.agents.mock_provider import scripted_bridge_beam
from agentgymnasium.core.schemas.design import DesignSpec
from agentgymnasium.engines import get_engine
from agentgymnasium.services import run_service
from agentgymnasium.services.challenge_pack import case_config
from agentgymnasium.services.preset_service import get_scenario_preset
from agentgymnasium.services.scoring_service import score_attempt
from agentgymnasium.services.workspace_config_service import default_workspace_config
from agentgymnasium.tools.apply import apply_tool_call


def _config(preset_id: str):
    preset = get_scenario_preset(preset_id)
    config = default_workspace_config()
    config.scenario.preset = preset.id
    config.scenario.reward = preset.reward
    config.world.template = preset.default_world
    config.constraints.simulation_duration_seconds = 60
    return config, preset


def _play(preset_id: str, calls: list[tuple[str, dict]]):
    """Build a design from tool calls on the challenge's world, simulate it and score it."""
    config, preset = _config(preset_id)
    design = DesignSpec()
    runner._inject_challenge_goal(config, design)
    runner._seed_world(design, config)
    runner._seed_scaffold(design, preset)
    records = [apply_tool_call(design, "agent_a", tool, args, [tool]).record for tool, args in calls]
    trace = get_engine(config.world.engine.value).simulate(design, config.world, 60.0)
    return score_attempt(trace, design, preset.reward), records, design


def _ball(bid: str, x: float, y: float) -> tuple[str, dict]:
    return "add_ball", {"id": bid, "position": [x, y], "radius": 0.3}


CHEATS = {
    "bridge: wall in the crate and roll another ball to the flag": (
        "bridge_builder",
        [
            ("add_beam", {"id": "wall", "start": [-11.2, 6.0], "end": [-11.2, 10.0]}),
            ("add_ramp", {"id": "slide", "start": [2.2, 3.4], "end": [6.0, 1.6]}),
            _ball("decoy", 2.7, 4.2),
        ],
    ),
    "crawl: no creature, a ball rolled past the line": (
        "crawl_challenge",
        [("add_ramp", {"id": "slide", "start": [-6.0, 7.0], "end": [5.0, 2.0]}), _ball("decoy", -5.5, 7.6)],
    ),
    "sorter: bins placed under the balls": (
        "sorter",
        [
            ("add_bin", {"id": "a", "position": [-1.8, 2.2], "width": 1.6, "height": 2.0, "accepts": "red"}),
            ("add_bin", {"id": "b", "position": [-0.2, 2.2], "width": 1.6, "height": 2.0, "accepts": "blue"}),
        ],
    ),
}


@pytest.mark.parametrize("name", CHEATS)
def test_cheat_does_not_count(name):
    preset_id, calls = CHEATS[name]
    score, _, _ = _play(preset_id, calls)
    assert not score.success, score.summary
    assert score.score_total <= 30, score.summary


@pytest.mark.parametrize("preset_id", ["bridge_builder", "crawl_challenge", "sorter"])
def test_doing_nothing_fails(preset_id):
    score, _, _ = _play(preset_id, [])
    assert not score.success
    assert score.score_total < 30


@pytest.mark.parametrize("preset_id", ["bridge_builder", "crawl_challenge", "sorter"])
def test_scripted_solution_still_passes(preset_id):
    config, _ = _config(preset_id)
    score = asyncio.run(runner.run_single_attempt(config)).score
    assert score.success, score.summary
    assert 0 < score.score_total <= 100


def test_one_ramp_sorts_half():
    ramp = ("add_ramp", {"id": "r", "start": [-1.2, 4.9], "end": [-3.3, 3.8]})
    score, _, _ = _play("sorter", [ramp])
    assert score.score_total == 50 and not score.success


@pytest.mark.parametrize(
    "call",
    [
        ("set_friction", {"body_id": "crate", "friction": 0.0}),
        ("set_material", {"body_id": "left_slope", "material": "glass"}),
        ("set_density", {"body_id": "crate", "density": 0.01}),
    ],
)
def test_the_challenge_parts_cannot_be_changed(call):
    _, records, _ = _play("bridge_builder", [call])
    assert "cannot be changed" in records[0].error


def test_the_creature_torso_can_be_changed():
    _, records, _ = _play("crawl_challenge", [("set_friction", {"body_id": "torso", "friction": 0.9})])
    assert records[0].error is None


def test_a_joint_between_distant_parts_is_refused():
    calls = [
        ("create_body", {"id": "leg", "shape": "segment", "position": [6.0, 1.1], "length": 1.0}),
        ("add_joint", {"id": "j", "body_a": "torso", "body_b": "leg", "type": "pivot"}),
    ]
    _, records, design = _play("crawl_challenge", calls)
    assert "apart" in records[1].error and not design.joints


def test_a_loose_part_disqualifies_a_working_bridge():
    calls = [("add_beam", scripted_bridge_beam()), _ball("extra", 6.0, 3.0)]
    score, _, _ = _play("bridge_builder", calls)
    assert score.score_total == 0 and score.summary.startswith("Not counted")


def test_challenge_tools_are_not_offered():
    config, preset = _config("crawl_challenge")
    config.tools.enabled = ["create_body", "add_ball", "add_ramp", "add_motor"]
    assert runner._offered_tools(config, preset) == ["create_body", "add_motor"]


def test_a_launched_run_has_no_score_until_its_challenge_scores_it():
    config = case_config("bridge_builder-standard")
    run_id = run_service.create_run_from_design(
        run_service.hardcoded_demo_design(), config.world, 1, config
    )
    assert run_service.get_score(run_id) is None
    row = next(r for r in run_service.list_runs(500) if r["run_id"] == run_id)
    assert row["score_total"] is None and row["success"] is None

