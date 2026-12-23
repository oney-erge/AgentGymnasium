"""An outside agent gets the same world, rules and score as a launched run."""

from __future__ import annotations

import pathlib

import pytest

from agentgymnasium.agents.mock_provider import scripted_bridge_beam
from agentgymnasium.services import evaluate, run_service

BEAM = {"tool": "add_beam", "args": scripted_bridge_beam()}


def test_a_challenge_is_described_with_only_the_tools_it_offers():
    described = evaluate.describe("bridge_builder")
    names = {tool["tool"] for tool in described["tools"]}
    assert "add_beam" in names
    assert not names & {"add_motor", "set_gravity", "run_simulation"}
    assert "NO floor" in described["world"]
    assert described["limits"]["simulated_seconds"] == 60


def test_every_listed_challenge_says_how_it_is_scored():
    for challenge in evaluate.list_challenges():
        described = evaluate.describe(challenge["id"])
        assert described["tools"] and described["scoring"], challenge["id"]


def test_unknown_challenge_names_the_known_ones():
    with pytest.raises(ValueError, match="bridge_builder"):
        evaluate.describe("nope")


def test_a_solution_scores_and_is_saved_to_history():
    result = evaluate.evaluate("bridge_builder", [BEAM], provider="mcp", model="test-model")
    assert result["success"] is True
    assert result["score"] == 80.0
    assert result["rejected_calls"] == []
    assert result["movement"]["crate"]["end"][0] > 8.0
    row = next(r for r in run_service.list_runs(500) if r["run_id"] == result["run_id"])
    assert (row["provider"], row["model"], row["score_total"]) == ("mcp", "test-model", 80.0)


def test_a_withheld_tool_is_rejected_with_the_reason():
    calls = [{"tool": "set_gravity", "args": {"gravity": 0}}, {"tool": "add_beam", "args": "x"}]
    result = evaluate.evaluate("bridge_builder", calls, provider="mcp")
    assert [r["index"] for r in result["rejected_calls"]] == [0, 1]
    assert "not enabled" in result["rejected_calls"][0]["reason"]
    assert result["success"] is False


@pytest.mark.asyncio
async def test_the_mcp_server_serves_a_whole_attempt():
    mcp = pytest.importorskip("mcp")
    from agentgymnasium.mcp_server import server

    async with mcp.Client(server) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert names == {"list_challenges", "get_challenge", "try_design", "save_replay"}
        tried = await client.call_tool(
            "try_design", {"challenge_id": "bridge_builder", "tool_calls": [BEAM]}
        )
        assert not tried.is_error
        result = tried.structured_content
        assert result["success"] is True
        saved = await client.call_tool("save_replay", {"run_id": result["run_id"]})
        page = pathlib.Path(saved.structured_content["result"])
        assert page.read_text(encoding="utf-8").startswith("<!doctype html>")
        missing = await client.call_tool("save_replay", {"run_id": "../../etc"})
        assert missing.is_error
