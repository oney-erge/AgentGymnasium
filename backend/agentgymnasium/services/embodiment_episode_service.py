from __future__ import annotations

import asyncio
import json
import math
import time
import uuid

from agentgymnasium.agents import get_provider
from agentgymnasium.core.paths import data_dir
from agentgymnasium.core.schemas.embodiment import (
    ActionKind,
    EmbodimentAction,
    EmbodimentEpisodeRequest,
    EmbodimentEpisodeResult,
)
from agentgymnasium.core.schemas.model import ModelInteraction, ModelRequest
from agentgymnasium.embodiments.safety import SafetySupervisor, UnknownAction
from agentgymnasium.services.embodiment_service import embodiment_manager

_EPISODE_DIR = data_dir() / "embodiment-episodes"
_SYSTEM = "You control an embodied rover through high-level Embodiment control tools."
_TOOLS = [
    {
        "name": "drive_to",
        "description": "Drive toward one geofenced planar target using bounded speed and time.",
        "parameters": {
            "type": "object",
            "required": ["target_x", "target_y", "max_speed_mps", "duration_s"],
            "properties": {
                "target_x": {"type": "number"},
                "target_y": {"type": "number"},
                "max_speed_mps": {"type": "number", "minimum": 0.01},
                "duration_s": {"type": "number", "minimum": 0.01},
            },
        },
    },
    {
        "name": "stop",
        "description": "Stop the device's commanded motion.",
        "parameters": {"type": "object", "properties": {}},
    },
]


def _distance(observation, request: EmbodimentEpisodeRequest) -> float:
    return math.hypot(
        observation.pose.x - request.goal.x,
        observation.pose.y - request.goal.y,
    )


async def run_embodiment_episode(
    device_id: str,
    request: EmbodimentEpisodeRequest,
    control_token: str | None,
) -> EmbodimentEpisodeResult:
    session = embodiment_manager.control_session(device_id)
    async with session.episode(control_token):
        return await _run_episode(device_id, request, control_token, session)


async def _run_episode(
    device_id: str,
    request: EmbodimentEpisodeRequest,
    control_token: str | None,
    session: SafetySupervisor,
) -> EmbodimentEpisodeResult:
    provider = get_provider(request.agent.provider.value)
    if provider is None:
        raise ValueError(f"Unknown provider: {request.agent.provider.value}")
    result = EmbodimentEpisodeResult(
        id=f"embodied-{uuid.uuid4().hex[:12]}", device_id=device_id, objective=request.objective,
        provider=request.agent.provider.value, model=request.agent.model, status="running",
        success=False, score=None, final_distance_m=None, tolerance_m=request.tolerance_m, goal=request.goal,
    )
    _save_episode(result)
    try:
        if request.reset_before_run:
            await session.during_session(control_token, lambda: embodiment_manager.reset(device_id))
        result.observations.append(await session.observe(control_token))
        _save_episode(result)
        await _run_turns(result, request, control_token, session, provider)
        final = await session.observe(control_token)
        result.observations.append(final)
        final_distance = _distance(final, request)
        initial_distance = _distance(result.observations[0], request)
        result.final_distance_m = final_distance
        result.success = final_distance <= request.tolerance_m and result.error is None
        result.score = 100.0 if result.success else max(
            0.0, 100.0 * (initial_distance - final_distance) / max(0.001, initial_distance)
        )
        result.status = "finished"
    except (Exception, asyncio.CancelledError) as exc:
        result.interrupted = True
        result.status = "interrupted"
        result.interrupted_at = time.time()
        result.error = str(exc) or "Episode was interrupted."
        if not result.observations:
            result.error = f"Interrupted before the first valid observation. {result.error}"
        if session.stop_reason:
            result.error += f" Stop reason: {session.stop_reason}."
        if isinstance(exc, UnknownAction):
            result.uncertain_action_id = exc.action_id
            result.reconciled_action_status = exc.disposition
        if isinstance(exc, asyncio.CancelledError):
            raise
    finally:
        _save_episode(result)
    return result


def _save_episode(result: EmbodimentEpisodeResult) -> None:
    _EPISODE_DIR.mkdir(parents=True, exist_ok=True)
    path = _EPISODE_DIR / f"{result.id}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    temp.replace(path)


async def _run_turns(result, request, control_token, session, provider) -> None:
    limits = session.limits
    system = (
        f"{_SYSTEM} "
        "Never invent raw motor, PWM, ROS topic, or shell commands. Choose at most "
        "one provided tool per turn. Remain inside the declared geofence and limits. "
        f"Goal: x={request.goal.x}, y={request.goal.y}; tolerance={request.tolerance_m}m. "
        f"Limits: x=[{limits.min_x},{limits.max_x}], y=[{limits.min_y},{limits.max_y}], "
        f"max_speed={limits.max_linear_speed_mps}m/s, "
        f"max_duration={limits.max_action_duration_s}s."
    )
    for turn_index in range(request.max_turns):
        current = result.observations[-1]
        if _distance(current, request) <= request.tolerance_m:
            break
        user = (
            f"Objective: {request.objective}\n"
            f"Current normalized observation: "
            f"{json.dumps(current.model_dump(mode='json'), sort_keys=True)}\n"
            "Select the next safe action."
        )
        model_request = ModelRequest(
            provider=request.agent.provider.value,
            model=request.agent.model,
            system=system,
            user=user,
            endpoint_url=request.agent.endpoint_url,
            api_key=request.agent.api_key,
            temperature=request.agent.temperature,
            seed=request.seed,
            tools=_TOOLS,
        )
        model_result = await session.during_session(control_token, lambda request=model_request: provider.generate(request))
        result.interactions.append(
            ModelInteraction(
                turn_index=turn_index,
                agent_id=request.agent.id,
                system=system,
                user=user,
                seed=request.seed,
                result=model_result,
            )
        )
        call = next(
            (
                candidate
                for candidate in model_result.tool_calls
                if candidate.get("tool") in {"drive_to", "stop"}
            ),
            None,
        )
        if call is None:
            result.error = "Model returned no supported embodiment action."
            break
        action = EmbodimentAction.model_validate({**(call.get("args") or {}), "kind": ActionKind(call["tool"])})
        action.action_id = str(uuid.uuid4())
        result.proposed_actions.append(action)
        _save_episode(result)
        receipt = await embodiment_manager.execute(result.device_id, action, control_token, from_episode=True)
        result.actions.append(receipt)
        result.observations.append(receipt.observation or await session.observe(control_token))
        _save_episode(result)


def get_episode(episode_id: str) -> EmbodimentEpisodeResult:
    return EmbodimentEpisodeResult.model_validate_json(
        (_EPISODE_DIR / f"{episode_id}.json").read_text(encoding="utf-8")
    )


async def shadow_mock_episode(recording: EmbodimentEpisodeResult) -> dict:
    """Compare offline mock proposals against a saved observation stream."""
    if recording.goal is None:
        raise ValueError("The recording does not include a target.")
    provider = get_provider("mock")
    assert provider is not None
    steps = []
    goal = recording.goal
    for index, observed in enumerate(recording.observations[:len(recording.proposed_actions)]):
        if math.hypot(observed.pose.x - goal.x, observed.pose.y - goal.y) <= recording.tolerance_m:
            break
        result = await provider.generate(ModelRequest(
            provider="mock", model="mock", seed=7,
            system=f"{_SYSTEM} Goal: x={goal.x}, y={goal.y}; tolerance={recording.tolerance_m}m.",
            user=f"Current normalized observation: {observed.model_dump_json()}",
            tools=_TOOLS,
        ))
        proposed = next((call for call in result.tool_calls if call.get("tool") in {"drive_to", "stop"}), None)
        action = (EmbodimentAction.model_validate({**proposed["args"], "kind": proposed["tool"]})
                  if proposed else None)
        original = recording.proposed_actions[index] if index < len(recording.proposed_actions) else None
        steps.append({
            "sequence": observed.sequence,
            "proposed": action,
            "recorded": original,
            "matches": action == original.model_copy(update={"action_id": None}) if original is not None else None,
        })
    return {"episode_id": recording.id, "steps": steps, "commands_sent": 0}
