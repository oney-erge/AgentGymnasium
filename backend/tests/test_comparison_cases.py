"""Acceptance controls for the scored cases and saved-design history."""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from agentgymnasium.agents.mock_provider import _calls_for_prompt, scripted_bridge_beam
from agentgymnasium.agents.runner import _inject_challenge_goal, _seed_scaffold, _seed_world
from agentgymnasium.app import app
from agentgymnasium.core.schemas.design import DesignSpec
from agentgymnasium.engines.pymunk2d.engine import Pymunk2DEngine
from agentgymnasium.services import run_service as runs
from agentgymnasium.services.challenge_pack import case_config
from agentgymnasium.services.design_trials import bridge_example
from agentgymnasium.services.preset_service import get_scenario_preset
from agentgymnasium.services.scoring_service import score_attempt
from agentgymnasium.tools.apply import apply_tool_call


def seeded(case):
    config = case_config(case)
    design = DesignSpec()
    _seed_world(design, config)
    _seed_scaffold(design, get_scenario_preset(config.scenario.preset))
    _inject_challenge_goal(config, design)
    return config, design


@pytest.mark.parametrize(("deck", "outcome"), [(73, "cross"), (74, "fall"), (75, "short"), (76, "short"), (77, "late")])
def test_bridge_has_three_outcomes_and_late_marker(deck, outcome):
    trial = bridge_example(deck)
    score = trial["score"]
    if outcome in {"cross", "late"}:
        assert score.success and (score.metrics["goal_time_s"] > 8) == (outcome == "late")
    elif outcome == "fall":
        assert not score.success and score.metrics["first_fall_s"] > 0
    else:
        assert not score.success and score.metrics["falls"] == 0
        assert trial["trace"].frames[-1].t == 60


@pytest.mark.parametrize(("case", "design_type", "matches", "passed"), [
    ("sorter-standard", "single", 1, True),
    ("sorter-standard", "untyped", 0, True),
    ("sorter-color-v2", "empty", 0, False),
    ("sorter-color-v2", "single", 1, False),
    ("sorter-color-v2", "untyped", 0, False),
    ("sorter-color-v2", "bins", 1, False),
    ("sorter-color-v2", "routed", 2, True),
])
def test_sorter_case_controls(case, design_type, matches, passed):
    config, design = seeded(case)
    calls = _calls_for_prompt("", config.scenario.objective)
    counts = {"empty": 0, "single": 1, "bins": 2, "untyped": 2, "routed": len(calls)-1}
    for call in calls[:counts[design_type]]:
        args = dict(call["args"])
        if design_type == "untyped":
            args.pop("accepts")
        assert not apply_tool_call(design, "fixture", call["tool"], args, [call["tool"]]).record.error
    trace = Pymunk2DEngine().simulate(design, config.world, 60)
    card = score_attempt(trace, design, config.scenario.reward)
    assert card.success is passed and card.metrics["bins_correct"] == matches
    if design_type == "untyped":
        assert "expected bin" not in card.improvement_hint
    if case == "sorter-standard":
        assert "50%" in card.summary


def test_override_retest_runs_effective_condition_and_preserves_history():
    config, design = seeded("bridge_builder-standard")
    for name, args in [("add_beam", scripted_bridge_beam()), ("set_gravity", {"gravity": -4})]:
        assert not apply_tool_call(design, "fixture", name, args, [name]).record.error
    source = runs.create_run_from_design(design, config.world, 2, config)
    recorded = runs.RUNS[source]
    runs.RUNS[source] = recorded.model_copy(update={"gravity_mps2": None})
    assert runs.get_trace(source).gravity_mps2 == -4
    endpoint = f"/api/runs/{source}/test-design"
    with TestClient(app) as client:
        assert client.get(endpoint).json()["gravity"] == -4
        original = client.post(endpoint, json={}).json()["run_id"]
        changed = client.post(endpoint, json={"gravity": -14}).json()["run_id"]
        assert runs.get_trace(source).frames == runs.get_trace(original).frames
        assert runs.get_trace(changed).frames != runs.get_trace(original).frames
        assert runs.get_trace(changed).gravity_mps2 == -14
        assert runs.get_trace(original).gravity_mps2 == -4
        assert runs.get_launch_provenance(original)["benchmark_hash"] != runs.get_launch_provenance(changed)["benchmark_hash"]
        assert {original, changed} <= set(client.get(endpoint).json()["retests"])
        assert {original, changed}.isdisjoint(x["run_id"] for x in runs.leaderboard("bridge_builder", 100))
        assert {original, changed} <= {x["run_id"] for x in runs.list_runs()}
        assert "Effective gravity: -14" in client.get(f"/api/exports/{changed}/report").text


@pytest.mark.asyncio
async def test_emergency_stop_can_finish_while_retest_is_pending(monkeypatch):
    from agentgymnasium.api import routes_embodiments
    from agentgymnasium.embodiments.mock import MockRoverAdapter
    from agentgymnasium.services.embodiment_service import EmbodimentManager

    manager = EmbodimentManager()
    manager.register(MockRoverAdapter())
    monkeypatch.setattr(routes_embodiments, "embodiment_manager", manager)
    config, design = seeded("bridge_builder-standard")
    source = runs.create_run_from_design(design, config.world, 60, config)
    await manager.arm("mock-rover")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        retest = asyncio.create_task(client.post(f"/api/runs/{source}/test-design", json={}))
        await asyncio.sleep(0)
        stopped = await client.post("/api/embodiments/mock-rover/emergency-stop")
        assert stopped.status_code == 204 and not retest.done()
        assert (await retest).status_code == 200


def test_leaderboard_ranks_only_agent_launches_within_each_case():
    config, design = seeded("sorter-standard")
    ids = []
    for case, mode in [("standard", "single"), ("strong", "single"), ("standard", "single"), ("standard", "design_test")]:
        run_id = runs.create_run_from_design(design, config.world, .2, config)
        runs.record_run_meta(run_id, challenge="sorter-rank-test", mode=mode, benchmark_hash=case)
        ids.append(run_id)
    board = runs.leaderboard("sorter-rank-test", 2)
    assert {row["run_id"] for row in board} == set(ids[:3])
    assert [(row["benchmark_hash"], row["case_rank"]) for row in board] == [
        ("standard", 1), ("standard", 2), ("strong", 1),
    ]
