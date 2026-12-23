"""Hardware-mode contract checks using a deterministic, non-networked rover."""
import asyncio

import pytest

from agentgymnasium.core.schemas.embodiment import (
    EmbodimentAction,
    EmbodimentEpisodeRequest,
    EnvironmentMode,
    SafetyState,
)
from agentgymnasium.embodiments.mock import MockRoverAdapter
from agentgymnasium.embodiments.safety import SafetySupervisor, SafetyViolation, UnknownAction
from agentgymnasium.services import embodiment_episode_service as episodes
from agentgymnasium.services.embodiment_service import EmbodimentManager


class FaultRover(MockRoverAdapter):
    def __init__(self):
        super().__init__("bench", "Mock hardware bench")
        self.mode = EnvironmentMode.hardware_in_the_loop
        self.fault = ""
        self.waiting = asyncio.Event()

    async def observe(self):
        reading = await super().observe()
        if self.fault == "old":
            reading.pose.x = .5
            reading.timestamp -= 60
        if self.fault == "failed_final" and self._last_action_id:
            reading.timestamp -= 60
        if self.fault == "no_pose":
            reading.pose = type(reading.pose)()
        if self.fault == "waiting":
            self.waiting.set()
            await asyncio.Event().wait()
        return reading

    async def execute(self, action):
        if self.fault == "wrong_device":
            reading = await super().observe()
            reading.device_id = "other"
            reading.pose.x = .5
            return reading
        reading = await super().execute(action)
        if self.fault == "lost_reply":
            raise TimeoutError("Reply lost")
        return reading


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["old", "wrong_device", "no_pose", "lost_reply", "waiting", "failed_final"])
async def test_interrupted_episode_retains_only_valid_evidence(monkeypatch, tmp_path, fault):
    rover = FaultRover()
    manager = EmbodimentManager()
    manager.register(rover)
    monkeypatch.setattr(episodes, "embodiment_manager", manager)
    monkeypatch.setattr(episodes, "_EPISODE_DIR", tmp_path)
    token = await manager.arm(rover.id)
    rover.fault = fault
    req = EmbodimentEpisodeRequest.model_validate({
        "goal": {"x": .5}, "reset_before_run": False,
        "agent": {"id": "pilot", "name": "Pilot", "provider": "mock", "model": "mock"},
    })
    task = asyncio.create_task(episodes.run_embodiment_episode(rover.id, req, token))
    if fault == "waiting":
        await asyncio.wait_for(rover.waiting.wait(), 1)
        assert episodes.get_episode(next(tmp_path.glob("*.json")).stem).status == "running"
        await manager.emergency_stop(rover.id)
    result = await asyncio.wait_for(task, 2)
    assert result.status == "interrupted" and result.interrupted and not result.success
    assert result.final_distance_m is None and result.score is None
    assert manager.control_session(rover.id).state == SafetyState.emergency_stopped
    assert episodes.get_episode(result.id) == result
    if fault == "lost_reply":
        assert any(event.event == "action_unverified" and event.detail["action_id"] == result.uncertain_action_id
                   for event in manager.events(rover.id))
        assert await rover.action_status(result.uncertain_action_id) == result.reconciled_action_status == "completed"
        assert result.observations[-1].pose.x == 0 and rover._pose.x == .5
        with pytest.raises(SafetyViolation):
            await manager.execute(rover.id, result.proposed_actions[0], token)


@pytest.mark.asyncio
async def test_fresh_supervisor_recovers_device_latch_before_arming():
    rover = FaultRover()
    await rover.emergency_stop()
    supervisor = SafetySupervisor(rover)
    with pytest.raises(SafetyViolation):
        await supervisor.arm()
    reading = await supervisor.observe()
    assert reading.device_safety_state == reading.safety_state == SafetyState.emergency_stopped
    await supervisor.reset_emergency_stop()
    assert supervisor.device_state == supervisor.state == SafetyState.disarmed
    await supervisor.disarm(await supervisor.arm())


@pytest.mark.asyncio
async def test_restart_keeps_uncertain_command_until_gateway_resolves(tmp_path, monkeypatch):
    rover = FaultRover()
    manager = EmbodimentManager(tmp_path)
    manager.register(rover)
    token = await manager.arm(rover.id)
    rover.fault = "lost_reply"
    with pytest.raises(UnknownAction) as lost:
        await manager.execute(rover.id, EmbodimentAction(kind="drive_to", target_x=.25, target_y=0), token)

    restarted = EmbodimentManager(tmp_path)
    restarted.register(rover)
    supervisor = restarted.control_session(rover.id)
    assert supervisor.pending_action_id == lost.value.action_id
    with pytest.raises(SafetyViolation):
        await supervisor.arm()
    await supervisor.emergency_stop()
    async def executing(_):
        return "executing"
    with monkeypatch.context() as patch:
        patch.setattr(rover, "action_status", executing)
        with pytest.raises(SafetyViolation, match="not resolved"):
            await supervisor.reset_emergency_stop()
    await supervisor.reset_emergency_stop()
    assert supervisor.state == SafetyState.disarmed and not list(tmp_path.glob("*.json"))


@pytest.mark.asyncio
async def test_new_stop_preempts_slow_device_clear(monkeypatch):
    rover = FaultRover()
    supervisor = SafetySupervisor(rover)
    await supervisor.emergency_stop()
    started, resume = asyncio.Event(), asyncio.Event()
    clear = rover.clear_stop

    async def delayed_clear():
        started.set()
        await resume.wait()
        await clear()

    monkeypatch.setattr(rover, "clear_stop", delayed_clear)
    reset = asyncio.create_task(supervisor.reset_emergency_stop())
    await asyncio.wait_for(started.wait(), 1)
    await supervisor.emergency_stop()
    resume.set()
    with pytest.raises(SafetyViolation):
        await reset
    assert supervisor.state == (await rover.observe()).safety_state == SafetyState.emergency_stopped
    assert supervisor.stop_confirmed
