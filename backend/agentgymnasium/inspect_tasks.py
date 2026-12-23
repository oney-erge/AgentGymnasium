"""The challenges as a task for Inspect (https://inspect.aisi.org.uk), needs the ``inspect`` extra.

    inspect eval agentgymnasium/challenge --model ollama/qwen3.5:9b -T versions=0,1,2,3

Inspect brings the model connections, the logs and the statistics. The world, the tool checks, the
physics and the scoring are the same as in the app, and every design is saved to its run history.
"""

from __future__ import annotations

import json
from typing import Any

import anyio.to_thread
from inspect_ai import Task, task
from inspect_ai.agent import as_solver, react
from inspect_ai.dataset import Sample
from inspect_ai.model import get_model
from inspect_ai.scorer import Score, Target, mean, scorer, stderr
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.tool import Tool, ToolError, tool
from inspect_ai.util import StoreModel, store_as
from pydantic import Field

from agentgymnasium.services import evaluate
from agentgymnasium.services.preset_service import get_scenario_preset


class Designs(StoreModel):
    """Results of the designs tried so far in one sample."""

    results: list[dict[str, Any]] = Field(default_factory=list)


@tool(parallel=False)  # one design at a time, since each result is meant to improve the next
def try_design(challenge_id: str, version: int, attempts: int) -> Tool:
    async def execute(tool_calls: list[dict[str, Any]]) -> str:
        """Build a design in a fresh world, simulate it once, and get its score.

        Args:
            tool_calls: The building steps in order, each as {"tool": name, "args": {...}},
                with the tools and arguments that the task lists.

        Returns:
            The score, why steps were refused, and where the movable things ended up.
        """
        tried = store_as(Designs)
        if len(tried.results) >= attempts:
            raise ToolError("No designs are left. Finish with a short summary.")
        result = await anyio.to_thread.run_sync(
            lambda: evaluate.evaluate(
                challenge_id, tool_calls, provider="inspect", model=str(get_model()), version=version
            )
        )
        tried.results = [*tried.results, result]
        return json.dumps({**result, "designs_left": attempts - len(tried.results)})

    return execute


@solver
def builder(challenge_id: str, attempts: int) -> Solver:
    """An agent that tries designs until it stops or has none left."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        agent = react(
            prompt=(
                f"You solve a physics challenge by building something. Call try_design at most "
                f"{attempts} times, and use what each result tells you to improve the next design. "
                "Your best score counts. When you are done, finish with one short sentence."
            ),
            tools=[try_design(challenge_id, state.metadata["version"], attempts)],
            submit=False,
        )
        return await as_solver(agent)(state, generate)

    return solve


@scorer(metrics={"best": [mean(), stderr()], "first": [mean()], "solved": [mean()]})
def physics():
    """The simulation's own scores: the best design, the first one, and whether any passed."""

    async def score(state: TaskState, target: Target) -> Score:
        results = state.store_as(Designs).results
        best = max(results, key=lambda r: r["score"], default=None)
        return Score(
            value={
                "best": best["score"] if best else 0.0,
                "first": results[0]["score"] if results else 0.0,
                "solved": float(any(r["success"] for r in results)),
            },
            explanation=best["summary"] if best else "No design was tried.",
            metadata={"results": results},
        )

    return score


@task
def challenge(
    name: str = "load_bridge", versions: int | list[int] | None = None, attempts: int = 3
) -> Task:
    """Solve a challenge by building something in it, with a score after every design.

    Args:
        name: A challenge id, for example load_bridge, sorter or crawl_challenge.
        versions: Task versions, one sample each. Default: 0 to 3 for a challenge that has versions.
        attempts: Designs the model may try per sample.
    """
    preset = get_scenario_preset(name)
    if preset is not None and not preset.generator:
        versions = [0]  # it has only one task, so use --epochs to repeat it
    elif versions is None:
        versions = [0, 1, 2, 3]
    numbers = [versions] if isinstance(versions, int) else versions
    return Task(
        dataset=[
            Sample(
                id=f"{name}-{number}",
                input=json.dumps(evaluate.describe(name, number), indent=1),
                metadata={"version": number},
            )
            for number in numbers
        ],
        solver=builder(name, attempts),
        scorer=physics(),
        # Room for each design, its result and a remark, and an end for a model that never stops.
        message_limit=4 * attempts + 8,
    )
