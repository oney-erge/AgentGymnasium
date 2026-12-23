import asyncio
import time

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from agentgymnasium.api.routes_embodiments import _authorize_real_device
from agentgymnasium.app import app
from agentgymnasium.core.schemas.embodiment import (
    ActionKind,
    EmbodimentAction,
    EmbodimentDevice,
    EmbodimentEpisodeRequest,
    EmbodimentObservation,
    EnvironmentMode,
    SafetyLimits,
    SafetyState,
)
from agentgymnasium.embodiments.mock import MockRoverAdapter
from agentgymnasium.embodiments.ros2_gateway import ROS2GatewayAdapter
from agentgymnasium.embodiments.safety import SafetySupervisor, SafetyViolation, StopUnconfirmed
from agentgymnasium.services import embodiment_episode_service
from agentgymnasium.services.embodiment_service import EmbodimentManager

client = TestClient(app)


@pytest.mark.asyncio
async def test_mock_rover_requires_arming_and_enforces_geofence():
    supervisor = SafetySupervisor(
        MockRoverAdapter("test-rover"),
        SafetyLimits(
            min_x=-1,
            max_x=1,
            min_y=-1,
            max_y=1,
            max_linear_speed_mps=0.4,
            max_action_duration_s=2,
            heartbeat_timeout_s=1,
        ),
    )
    action = EmbodimentAction(
        kind=ActionKind.drive_to,
        target_x=0.5,
        target_y=0,
        max_speed_mps=0.25,
        duration_s=1,
    )

    with pytest.raises(SafetyViolation, match="arm"):
        await supervisor.execute(action, None)

    token = await supervisor.arm()
    receipt = await supervisor.execute(action, token)
    assert receipt.accepted is True
    assert receipt.observation is not None
    assert receipt.observation.pose.x == pytest.approx(0.25)
    assert receipt.observation.safety_state == SafetyState.armed

    outside = action.model_copy(update={"target_x": 1.5})
    with pytest.raises(SafetyViolation, match="geofence"):
        await supervisor.execute(outside, token)

    too_fast = action.model_copy(update={"max_speed_mps": 0.8})
    with pytest.raises(SafetyViolation, match="speed limit"):
        await supervisor.execute(too_fast, token)

    await supervisor.disarm(token)
    assert supervisor.state == SafetyState.disarmed


@pytest.mark.asyncio
async def test_watchdog_latches_emergency_stop():
    supervisor = SafetySupervisor(
        MockRoverAdapter("watchdog-rover"),
        SafetyLimits(heartbeat_timeout_s=0.03),
    )
    await supervisor.arm()
    for _ in range(500):  # a busy machine can run the watchdog late, never not at all
        if supervisor.state == SafetyState.emergency_stopped:
            break
        await asyncio.sleep(0.01)
    assert supervisor.state == SafetyState.emergency_stopped

    with pytest.raises(SafetyViolation, match="latched"):
        await supervisor.arm()
    await supervisor.reset_emergency_stop()
    assert supervisor.state == SafetyState.disarmed


def test_embodiment_api_control_flow():
    device_id = "mock-rover"
    # Normalize state so this test is independent of a previous interrupted run.
    client.post(f"/api/embodiments/{device_id}/emergency-stop")
    client.post(
        f"/api/embodiments/{device_id}/reset-emergency-stop",
        json={"confirmation": f"RESET ESTOP {device_id}"},
    )

    devices = client.get("/api/embodiments")
    assert devices.status_code == 200
    assert any(device["id"] == device_id for device in devices.json())

    refused = client.post(
        f"/api/embodiments/{device_id}/arm",
        json={"confirmation": "yes"},
    )
    assert refused.status_code == 400

    armed = client.post(
        f"/api/embodiments/{device_id}/arm",
        json={"confirmation": f"ARM {device_id}"},
    )
    assert armed.status_code == 200
    token = armed.json()["control_token"]
    headers = {"X-AgentGymnasium-Control-Token": token}

    moved = client.post(
        f"/api/embodiments/{device_id}/actions",
        headers=headers,
        json={
            "kind": "drive_to",
            "target_x": 0.5,
            "target_y": 0.25,
            "max_speed_mps": 0.25,
            "duration_s": 1,
        },
    )
    assert moved.status_code == 200
    assert moved.json()["accepted"] is True

    estop = client.post(f"/api/embodiments/{device_id}/emergency-stop")
    assert estop.status_code == 204
    blocked = client.post(
        f"/api/embodiments/{device_id}/actions",
        headers=headers,
        json={"kind": "stop"},
    )
    assert blocked.status_code == 409

    reset = client.post(
        f"/api/embodiments/{device_id}/reset-emergency-stop",
        json={"confirmation": f"RESET ESTOP {device_id}"},
    )
    assert reset.status_code == 204


def test_control_token_is_not_exposed_in_device_or_event_reads():
    payload = client.get("/api/embodiments").text + client.get("/api/embodiments/events").text
    assert "control_token" not in payload


def test_mock_llm_runs_a_scored_embodied_episode():
    device_id = "mock-rover"
    client.post(f"/api/embodiments/{device_id}/emergency-stop")
    client.post(
        f"/api/embodiments/{device_id}/reset-emergency-stop",
        json={"confirmation": f"RESET ESTOP {device_id}"},
    )
    armed = client.post(
        f"/api/embodiments/{device_id}/arm",
        json={"confirmation": f"ARM {device_id}"},
    )
    token = armed.json()["control_token"]
    headers = {"X-AgentGymnasium-Control-Token": token}

    response = client.post(
        f"/api/embodiments/{device_id}/episodes",
        headers=headers,
        json={
            "objective": "Reach the paired benchmark target.",
            "goal": {"x": 1.0, "y": 1.0},
            "max_turns": 3,
            "reset_before_run": True,
            "seed": 7,
            "agent": {
                "id": "pilot",
                "name": "Pilot",
                "provider": "mock",
                "model": "mock",
            },
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["final_distance_m"] <= 0.15
    assert body["interactions"][0]["result"]["tool_calls"][0]["tool"] == "drive_to"
    assert body["actions"][0]["accepted"] is True
    recording = client.get(f"/api/embodiments/recordings/{body['id']}")
    assert recording.json()["id"] == body["id"]
    before = client.get(f"/api/embodiments/{device_id}/observation").json()["sequence"]
    replay = client.post(f"/api/embodiments/recordings/{body['id']}/shadow")
    assert replay.status_code == 200
    assert replay.json()["commands_sent"] == 0
    assert replay.json()["steps"][0]["matches"] is True
    assert client.get(f"/api/embodiments/{device_id}/observation").json()["sequence"] == before

    client.post(
        f"/api/embodiments/{device_id}/disarm",
        headers=headers,
        json={},
    )


def test_real_device_arming_requires_operator_key(monkeypatch):
    device = EmbodimentDevice(
        id="real-rover",
        label="Real Rover",
        adapter="ros2_gateway",
        mode=EnvironmentMode.real,
        safety_state=SafetyState.disarmed,
        limits=SafetyLimits(),
    )
    monkeypatch.setenv("AGENTGYMNASIUM_OPERATOR_KEY", "operator-secret")
    with pytest.raises(HTTPException) as denied:
        _authorize_real_device(device, "wrong")
    assert denied.value.status_code == 403
    _authorize_real_device(device, "operator-secret")

@pytest.mark.asyncio
async def test_stop_interrupts_pending_gateway_action_and_remains_latched_on_failure():
    action_received = asyncio.Event()
    action_cancelled = asyncio.Event()
    requests = []

    async def gateway(request):
        requests.append(request.url.path)
        assert request.headers["Authorization"] == "Bearer fixture-secret"
        if request.url.path == "/v1/observation":
            return httpx.Response(200, json={"device_id": "fixture", "timestamp": time.time(),
                                             "pose": {"x": 0, "y": 0}, "sequence": 1, "safety_state": "disarmed"})
        if request.url.path.startswith("/v1/actions/"):
            return httpx.Response(200, json={"action_id": request.url.path.split("/")[-1], "status": "cancelled"})
        if request.url.path == "/v1/actions":
            action_received.set()
            try:
                await asyncio.Event().wait()
            finally:
                action_cancelled.set()
        status = 503 if requests.count("/v1/emergency-stop") == 1 else 204
        return httpx.Response(status)

    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as http:
        supervisor = SafetySupervisor(ROS2GatewayAdapter(
            device_id="fixture", label="Fixture", base_url="http://fixture",
            control_token="fixture-secret", client=http,
        ))
        token = await supervisor.arm()
        task = asyncio.create_task(supervisor.execute(
            EmbodimentAction(kind=ActionKind.drive_to, target_x=0.5, target_y=0), token
        ))
        await asyncio.wait_for(action_received.wait(), 1)
        with pytest.raises(StopUnconfirmed):
            await supervisor.emergency_stop()
        assert supervisor.state == SafetyState.emergency_stopped
        assert supervisor.stop_confirmed is False
        with pytest.raises(SafetyViolation, match="acknowledged"):
            await supervisor.reset_emergency_stop()
        with pytest.raises(SafetyViolation):
            await asyncio.wait_for(task, 1)
        assert action_cancelled.is_set()
        await supervisor.emergency_stop()
        assert supervisor.stop_confirmed is True
        await supervisor.reset_emergency_stop()
        new_token = await supervisor.arm()
        assert new_token != token
        with pytest.raises(SafetyViolation, match="token"):
            await supervisor.execute(EmbodimentAction(kind=ActionKind.stop), token)
        assert requests.count("/v1/actions") == 1
        await supervisor.disarm(new_token)


@pytest.mark.asyncio
async def test_stop_interrupts_model_turn_and_persists_episode(monkeypatch, tmp_path):
    started = asyncio.Event()

    class WaitingProvider:
        async def generate(self, request):
            started.set()
            await asyncio.Event().wait()

    manager = EmbodimentManager()
    manager.register(MockRoverAdapter())
    monkeypatch.setattr(embodiment_episode_service, "embodiment_manager", manager)
    monkeypatch.setattr(embodiment_episode_service, "get_provider", lambda _: WaitingProvider())
    monkeypatch.setattr(embodiment_episode_service, "_EPISODE_DIR", tmp_path)
    token = await manager.arm("mock-rover")
    request = EmbodimentEpisodeRequest.model_validate({
        "goal": {"x": 0.5},
        "agent": {"id": "pilot", "name": "Pilot", "provider": "mock", "model": "mock"},
    })
    task = asyncio.create_task(embodiment_episode_service.run_embodiment_episode(
        "mock-rover", request, token,
    ))
    await asyncio.wait_for(started.wait(), 1)
    with pytest.raises(SafetyViolation, match="in progress"):
        await embodiment_episode_service.run_embodiment_episode("mock-rover", request, token)
    with pytest.raises(SafetyViolation, match="in progress"):
        await manager.execute("mock-rover", EmbodimentAction(kind=ActionKind.stop), token)
    await manager.emergency_stop("mock-rover")
    result = await asyncio.wait_for(task, 1)
    assert result.interrupted and not result.success
    assert not result.actions
    assert (tmp_path / f"{result.id}.json").is_file()
    observation: EmbodimentObservation = await manager.observe("mock-rover")
    assert observation.pose.x == 0 and observation.velocity.linear_mps == 0

@pytest.mark.asyncio
async def test_hardware_gateway_stale_read_latches_before_motion():
    paths = []

    async def gateway(request):
        paths.append(request.url.path)
        if request.url.path == "/v1/observation":
            age = 0 if len(paths) == 1 else 20
            return httpx.Response(200, json={"device_id": "stale-gateway", "timestamp": time.time() - age,
                                             "pose": {"x": 0, "y": 0}, "sequence": 1, "safety_state": "disarmed"})
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as http:
        supervisor = SafetySupervisor(ROS2GatewayAdapter(
            device_id="stale-gateway", label="Fixture", base_url="http://fixture",
            control_token="fixture-secret", client=http,
        ))
        token = await supervisor.arm()
        with pytest.raises(SafetyViolation, match="observation is stale"):
            await supervisor.execute(
                EmbodimentAction(kind=ActionKind.drive_to, target_x=0.5, target_y=0), token,
            )
        assert supervisor.stop_confirmed is True
        assert paths == ["/v1/observation", "/v1/observation", "/v1/emergency-stop"]


@pytest.mark.asyncio
async def test_mock_pilot_repeats_target_and_replays_without_actuation(monkeypatch, tmp_path):
    manager = EmbodimentManager()
    manager.register(MockRoverAdapter())
    monkeypatch.setattr(embodiment_episode_service, "embodiment_manager", manager)
    monkeypatch.setattr(embodiment_episode_service, "_EPISODE_DIR", tmp_path)
    request = EmbodimentEpisodeRequest.model_validate({
        "goal": {"x": 0.5, "y": 0},
        "seed": 7,
        "agent": {"id": "pilot", "name": "Pilot", "provider": "mock", "model": "mock"},
    })
    token = await manager.arm("mock-rover")
    errors_cm = []
    for _ in range(10):
        await manager.heartbeat("mock-rover", token)
        result = await embodiment_episode_service.run_embodiment_episode("mock-rover", request, token)
        prior = await manager.observe("mock-rover")
        replay = await embodiment_episode_service.shadow_mock_episode(result)
        after = await manager.observe("mock-rover")
        assert replay["commands_sent"] == 0
        assert all(step["matches"] for step in replay["steps"])
        assert prior.sequence == after.sequence
        assert all(-2 <= reading.pose.x <= 2 and -2 <= reading.pose.y <= 2 for reading in result.observations)
        errors_cm.append(result.final_distance_m * 100)
    assert errors_cm == pytest.approx([0] * 10)
    await manager.disarm("mock-rover", token)
