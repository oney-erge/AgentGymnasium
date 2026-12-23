"""Load Bridge: beams bend and break by the textbook, and no version has a free way through."""

import pytest

from agentgymnasium.agents.mock_provider import _calls_for_prompt
from agentgymnasium.agents.runner import _inject_challenge_goal
from agentgymnasium.core.structures import BEAM_TYPES, Span, is_column, spans
from agentgymnasium.engines.pymunk2d.engine import Pymunk2DEngine
from agentgymnasium.services import evaluate, load_bridge
from agentgymnasium.services.challenge_pack import case_config
from agentgymnasium.services.scoring_service import score_attempt
from agentgymnasium.tools.apply import apply_tool_call

WOOD, STEEL = BEAM_TYPES["wood"], BEAM_TYPES["steel"]


def beam(bid, start, end, material="steel"):
    return {"tool": "add_beam", "args": {"id": bid, "start": start, "end": end, "material": material}}


def build(calls, version=0):
    _, config, design = evaluate._challenge("load_bridge", version)
    for call in calls:
        outcome = apply_tool_call(design, "agent_a", call["tool"], call["args"], ["add_beam"])
        assert outcome.record.error is None
    _inject_challenge_goal(config, design)
    return config, design


def run(calls, version=0, seconds=9.0):
    config, design = build(calls, version)
    trace = Pymunk2DEngine().simulate(design, config.world, seconds)
    return score_attempt(trace, design, "load_bridge"), trace


def test_bending_moments_match_the_textbook():
    span = Span("b", WOOD, 0.0, 4.0, (0.0, 4.0))
    own = 10 * 9.81 * 4**2 / 8
    assert span.moment() == pytest.approx(own)
    assert span.moment([(1000.0, 2.0)]) == pytest.approx(own + 1000 * 4 / 4)
    # Off-centre load F at a: F a (L - a) / L, with the beam's own share at that point.
    assert span.moment([(10_000.0, 1.0)]) == pytest.approx(10_000 * 1 * 3 / 4 + 98.1 * 1 * 3 / 2)


@pytest.mark.parametrize("version", range(200))
def test_every_version_needs_steel_over_the_river_and_columns_beside_it(version):
    case = load_bridge.layout(version)
    left, right = case["river"]
    weight = case["crate_kg"] * 9.81
    assert load_bridge.LEFT_EDGE < left < right < case["right_edge"] <= 8.0
    assert not Span("", WOOD, left, right, (0, 0)).holds(weight)
    assert Span("", STEEL, left, right, (0, 0)).holds(weight)
    assert not Span("", STEEL, load_bridge.LEFT_EDGE, case["right_edge"], (0, 0)).holds(weight)
    best, deck = load_bridge.cheapest(version)
    assert len(deck) >= 2 and best < float("inf")


@pytest.mark.parametrize("version", [0, 1, 2, 5, 8, 13])
def test_the_cheapest_design_holds_and_scores_full_marks(version):
    score, trace = run(load_bridge.reference_calls(version), version)
    assert score.success, score.improvement_hint
    assert score.score_total == pytest.approx(100, abs=0.1)
    # The crate rolls over seams and columns without hopping, so the load stays near its weight.
    assert 0.5 < score.metrics["peak_load"] < 0.95
    assert {"beam_broken"}.isdisjoint(e["type"] for f in trace.frames for e in f.events)


def test_one_long_beam_breaks_and_the_result_says_why():
    score, trace = run(load_bridge.one_beam(0))
    broken = [e for f in trace.frames for e in f.events if e["type"] == "beam_broken"]
    assert not score.success and score.score_total < 40
    assert [e["reason"] for e in broken] == ["bent"] and broken[0]["moment_nm"] > 17_000
    assert "a span of 14 m" in score.improvement_hint
    # Its halves fall in the replay.
    first, last = trace.frames[0].bodies["beam~1"], trace.frames[-1].bodies["beam~1"]
    assert last.y < first.y - 1
    # The crate lands on them, and still they stay on the valley floor.
    assert min(b.y for f in trace.frames for b in f.bodies.values()) > 0


def test_doing_nothing_scores_zero():
    score, _ = run([])
    assert score.score_total == 0 and not score.success


def test_a_beam_without_supports_falls_at_once():
    score, trace = run([beam("loose", [-3.0, 3.0], [5.0, 3.0])])
    assert "no support at both ends" in score.improvement_hint
    assert trace.frames[-1].bodies["loose~1"].y < 1


def test_a_column_cannot_stand_in_the_river():
    height = load_bridge.layout(0)["height"]
    deck = beam("deck", [-6.0, height], [8.0, height])
    for x, held in ((-2.0, 2), (0.0, 1)):
        _, design = build([deck, beam("column", [x, 0.0], [x, height], "wood")])
        spec = next(b for b in design.bodies if b.id == "deck")
        assert is_column(next(b for b in design.bodies if b.id == "column"))
        assert len(spans(spec, design)) == held


def test_a_dearer_bridge_that_holds_scores_less():
    calls = [
        {**c, "args": {**c["args"], "material": "steel"}} for c in load_bridge.reference_calls(1)
    ]
    score, _ = run(calls, 1)
    assert score.success and 60 <= score.score_total < 90


def test_only_beams_can_be_built():
    tools = [t["tool"] for t in evaluate.describe("load_bridge")["tools"]]
    assert "add_beam" in tools
    assert {"create_body", "add_ramp", "add_joint", "set_material"}.isdisjoint(tools)


def test_the_scripted_example_and_the_cases_follow_the_version():
    config = case_config("load_bridge-41")
    assert config.scenario.version == 41 and "task version 41" in config.scenario.objective
    calls = _calls_for_prompt("", f"Achieve: {config.scenario.objective}")
    assert calls[:-1] == load_bridge.reference_calls(41)
    assert case_config("load_bridge-x") is None


def test_baselines_give_a_score_its_scale():
    nothing, simple, scripted = evaluate.baselines("load_bridge")
    assert nothing["score"] == 0
    assert 0 < simple["score"] < 40 and not simple["success"]
    assert scripted["score"] == 100 and scripted["success"]
