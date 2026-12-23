"""The challenges as an Inspect task, solved by a scripted model."""

from inspect_ai import eval as inspect_eval
from inspect_ai.model import ModelOutput, get_model

from agentgymnasium.inspect_tasks import challenge
from agentgymnasium.services import load_bridge, run_service


def _model(*designs):
    """Calls try_design with each design in turn, then stops."""
    return get_model("mockllm/model", custom_outputs=[
        *(ModelOutput.for_tool_call("mockllm", "try_design", {"tool_calls": d}) for d in designs),
        ModelOutput.from_content("mockllm", "Done."),
    ])


def test_a_model_that_improves_its_bridge_gets_its_best_score(tmp_path):
    [log] = inspect_eval(
        challenge(versions=2), display="none", log_dir=str(tmp_path),
        model=_model(load_bridge.one_beam(2), load_bridge.reference_calls(2)),
    )

    assert log.status == "success", log.error
    [sample] = log.samples
    score = sample.scores["physics"]
    assert score.value["first"] < 30
    assert (score.value["best"], score.value["solved"]) == (100.0, 1.0)
    # The design is in the app's run history, under the model that made it.
    best = max(score.metadata["results"], key=lambda r: r["score"])
    assert run_service.get_trace(best["run_id"]) is not None


def test_no_design_after_the_last_one_counts(tmp_path):
    [log] = inspect_eval(
        challenge(versions=[2], attempts=1), display="none", log_dir=str(tmp_path),
        model=_model(load_bridge.one_beam(2), load_bridge.reference_calls(2)),
    )

    score = log.samples[0].scores["physics"]
    assert len(score.metadata["results"]) == 1
    assert score.value["solved"] == 0.0


def test_challenges_without_versions_are_one_sample():
    assert len(challenge("sorter").dataset) == 1
    assert [s.id for s in challenge().dataset] == [f"load_bridge-{n}" for n in range(4)]
