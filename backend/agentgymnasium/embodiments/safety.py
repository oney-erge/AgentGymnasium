from __future__ import annotations

import asyncio
import json
import logging
import math
import secrets
import time
import uuid
from collections.abc import Callable, Coroutine
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TypeVar

from agentgymnasium.core.schemas.embodiment import (
    ActionKind,
    ActionReceipt,
    EmbodimentAction,
    EmbodimentObservation,
    EnvironmentMode,
    SafetyLimits,
    SafetyState,
)
from agentgymnasium.embodiments.base import EmbodimentAdapter

logger = logging.getLogger(__name__)
T = TypeVar('T')


class SafetyViolation(ValueError):
    pass


class StopUnconfirmed(SafetyViolation):
    pass


class UnknownAction(SafetyViolation):
    def __init__(self, action_id: str, disposition: str, stop_status: str) -> None:
        self.action_id = action_id
        self.disposition = disposition
        super().__init__(f"Unverified action {action_id}. Gateway status: {disposition}. {stop_status}")


class SafetySupervisor:
    """Stateful interlock around one adapter.

    The token is short-lived in memory, the emergency stop is latched, and the
    watchdog stops motion when heartbeats cease. A real robot gateway must also
    enforce the same limits locally because a host process cannot be a hardware
    safety system.
    """

    def __init__(
        self,
        adapter: EmbodimentAdapter,
        limits: SafetyLimits | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        latch_file: Path | None = None,
    ) -> None:
        self.adapter = adapter
        self.limits = limits or SafetyLimits()
        self.state = SafetyState.disarmed
        self._clock = clock
        self._last_heartbeat: float | None = None
        self._control_token: str | None = None
        self.stop_confirmed: bool | None = None
        self.stop_reason: str | None = None
        self._latch_file = latch_file
        self.pending_action_id: str | None = None
        if latch_file is not None and latch_file.exists():
            self.state = SafetyState.emergency_stopped
            self.stop_reason = "host_restart"
            saved = json.loads(latch_file.read_text(encoding="utf-8"))
            self.pending_action_id = saved.get("pending_action_id")
        self.device_state: SafetyState | None = None
        self._last_sequence: int | None = None
        self._generation = 0
        self._stop_task: asyncio.Task[None] | None = None
        self._session_ended = asyncio.Event()
        self._motion_lock = asyncio.Lock()
        self._reset_lock = asyncio.Lock()
        self._episode_lock = asyncio.Lock()
        self._watchdog_task: asyncio.Task[None] | None = None

    def _persist_interlock(self) -> None:
        if self._latch_file is None:
            return
        if self.state != SafetyState.emergency_stopped and self.pending_action_id is None:
            self._latch_file.unlink(missing_ok=True)
            return
        self._latch_file.parent.mkdir(parents=True, exist_ok=True)
        temp = self._latch_file.with_suffix(".tmp")
        temp.write_text(json.dumps({"pending_action_id": self.pending_action_id}), encoding="utf-8")
        temp.replace(self._latch_file)

    @property
    def heartbeat_age_s(self) -> float | None:
        if self._last_heartbeat is None:
            return None
        return max(0.0, self._clock() - self._last_heartbeat)

    def _valid_token(self, token: str | None) -> bool:
        return bool(
            token
            and self._control_token
            and secrets.compare_digest(token, self._control_token)
        )

    async def arm(self) -> str:
        if self.state == SafetyState.emergency_stopped:
            raise SafetyViolation("Emergency stop is latched; reset it before arming.")
        if self.state == SafetyState.armed:
            raise SafetyViolation("Device is already armed.")
        generation = self._generation
        if self.adapter.mode == EnvironmentMode.shadow:
            raise SafetyViolation("Shadow devices are read-only.")
        if self.adapter.mode in {EnvironmentMode.real, EnvironmentMode.hardware_in_the_loop}:
            await self.observe()
            if self.device_state != SafetyState.disarmed:
                raise SafetyViolation("Confirm the device is disarmed and its stop latch is clear.")
        if self._motion_lock.locked() or self._episode_lock.locked():
            raise SafetyViolation("Previous device operation is still ending.")
        if self.state != SafetyState.disarmed or generation != self._generation:
            raise SafetyViolation("Device state changed or stop is latched. Check the device.")
        self._generation += 1
        self._session_ended = asyncio.Event()
        self.stop_confirmed = None
        self.stop_reason = None
        self._control_token = secrets.token_urlsafe(24)
        self._last_heartbeat = self._clock()
        self.state = SafetyState.armed
        self._start_watchdog()
        return self._control_token

    async def disarm(self, token: str | None) -> None:
        if self.state == SafetyState.emergency_stopped:
            return
        if self.state == SafetyState.armed and not self._valid_token(token):
            raise SafetyViolation("A valid control token is required to disarm.")
        await self.emergency_stop("disarm")
        if self.stop_reason == "disarm":
            await self.reset_emergency_stop()

    async def heartbeat(self, token: str | None) -> None:
        self._require_armed(token)
        self._last_heartbeat = self._clock()

    async def emergency_stop(self, reason: str = "operator") -> None:
        self._generation += 1
        if self.state != SafetyState.emergency_stopped:
            self.stop_confirmed = None
        if self.state != SafetyState.emergency_stopped or reason == "operator":
            self.stop_reason = reason
        self.state = SafetyState.emergency_stopped
        self._session_ended.set()
        self._control_token = None
        self._last_heartbeat = None
        self._cancel_watchdog()
        if self.stop_confirmed:
            return
        if self._stop_task is None or self._stop_task.done():
            self._stop_task = asyncio.create_task(self._send_stop())
        try:
            self._persist_interlock()
        finally:
            await asyncio.shield(self._stop_task)

    async def _send_stop(self) -> None:
        self.device_state = None
        try:
            await self.adapter.emergency_stop()
        except Exception as exc:
            self.stop_confirmed = False
            raise StopUnconfirmed("Stop latched locally. Device stop was not acknowledged. Retry stop and check the device.") from exc
        self.stop_confirmed = True

    async def reset_emergency_stop(self) -> None:
        if self.state != SafetyState.emergency_stopped:
            raise SafetyViolation("Emergency stop is not latched.")
        if not self.stop_confirmed:
            raise SafetyViolation("A device stop must be acknowledged before resetting.")
        if self._motion_lock.locked():
            raise SafetyViolation("Wait for the pending action to finish stopping before resetting.")
        if self._reset_lock.locked():
            raise SafetyViolation("A stop reset is already in progress.")
        async with self._reset_lock:
            await self._recover_device(self._generation)

    async def _recover_device(self, generation: int) -> None:
        if self.pending_action_id is not None:
            try:
                status = await self.adapter.action_status(self.pending_action_id)
            except Exception:
                status = "unknown"
            if status not in {"completed", "cancelled", "rejected"}:
                raise SafetyViolation(f"Gateway has not resolved action {self.pending_action_id} ({status}).")
        try:
            if self._generation != generation:
                raise SafetyViolation("Another stop interrupted recovery.")
            await self.adapter.clear_stop()
            reading = await self.adapter.observe()
            self._validate_reading(reading, allow_sequence_restart=True)
            self._accept_reading(reading)
        except SafetyViolation:
            raise
        except Exception as exc:
            raise SafetyViolation("Recovery requires a fresh observation from the device.") from exc
        finally:
            if self._generation != generation:
                # A delayed clear may have reached the device after a newer stop.
                self.stop_confirmed = None
                await self.emergency_stop("reset_interrupted")
        if self.device_state != SafetyState.disarmed or self._generation != generation:
            raise SafetyViolation("Clear the device latch locally and confirm its disarmed state before resetting.")
        self.state = SafetyState.disarmed
        self.stop_confirmed = None
        self.stop_reason = None
        self.pending_action_id = None
        self._persist_interlock()

    async def during_session(self, token: str | None, operation: Callable[[], Coroutine[None, None, T]]) -> T:
        self._require_armed(token)
        ended = asyncio.create_task(self._session_ended.wait())
        work = asyncio.create_task(operation())
        try:
            await asyncio.wait((work, ended), return_when=asyncio.FIRST_COMPLETED)
            self._require_armed(token)
            return work.result()
        finally:
            for task in (work, ended):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work, ended, return_exceptions=True)

    @asynccontextmanager
    async def episode(self, token: str | None):
        self._require_armed(token)
        if self._episode_lock.locked() or self._motion_lock.locked():
            raise SafetyViolation("Another device action or episode is in progress.")
        async with self._episode_lock:
            yield

    async def execute(
        self,
        action: EmbodimentAction,
        token: str | None,
        *,
        from_episode: bool = False,
    ) -> ActionReceipt:
        self._require_armed(token)
        self._validate_action(action)
        if self._motion_lock.locked() or (self._episode_lock.locked() and not from_episode):
            raise SafetyViolation("Another device action or episode is in progress.")
        async with self._motion_lock:
            before = self._last_sequence
            if self.adapter.mode in {EnvironmentMode.hardware_in_the_loop, EnvironmentMode.real}:
                before = (await self.observe(token)).sequence
            action_id = (action.action_id if from_episode else None) or str(uuid.uuid4())
            self.pending_action_id = action_id
            self._persist_interlock()
            command = action.model_copy(update={"action_id": action_id})
            try:
                observation = await self.during_session(token, lambda: self.adapter.execute(command))
                self._validate_reading(observation)
                if before is not None and observation.sequence <= before:
                    raise SafetyViolation("Action receipt did not advance the observation sequence.")
                if observation.safety_state == SafetyState.emergency_stopped:
                    raise SafetyViolation("Device reported a latched stop during the action.")
            except (Exception, asyncio.CancelledError) as exc:
                if self.state != SafetyState.emergency_stopped:
                    try:
                        await self.emergency_stop("unverified_action")
                    except StopUnconfirmed:
                        pass
                stop_status = "Stop acknowledged." if self.stop_confirmed else "Stop unconfirmed."
                try:
                    disposition = await self.adapter.action_status(action_id)
                except Exception:
                    disposition = "unknown"
                if isinstance(exc, asyncio.CancelledError):
                    raise
                raise UnknownAction(action_id, disposition, stop_status) from exc
            self.pending_action_id = None
            self._persist_interlock()
        return ActionReceipt(action_id=action_id, accepted=True, observation=self._accept_reading(observation))

    def _validate_reading(self, reading: EmbodimentObservation, *, allow_sequence_restart: bool = False) -> None:
        age = time.time() - reading.timestamp
        if (reading.device_id != self.adapter.id or not math.isfinite(age)
                or abs(age) > self.limits.heartbeat_timeout_s):
            raise SafetyViolation("Device observation is stale or mismatched.")
        if not {"x", "y"} <= reading.pose.model_fields_set or not all(
            math.isfinite(value) for value in (reading.pose.x, reading.pose.y, reading.pose.heading_rad)
        ):
            raise SafetyViolation("Device observation has no measured finite pose.")
        if reading.sequence < 0 or (
            not allow_sequence_restart and self._last_sequence is not None and reading.sequence < self._last_sequence
        ):
            raise SafetyViolation("Device observation sequence moved backwards.")
        if self.adapter.mode in {EnvironmentMode.hardware_in_the_loop, EnvironmentMode.real} and (
            not {"safety_state", "sequence"} <= reading.model_fields_set
        ):
            raise SafetyViolation("Device observation lacks a reported latch state or sequence.")

    def _accept_reading(self, reading: EmbodimentObservation) -> EmbodimentObservation:
        self.device_state = reading.safety_state
        self._last_sequence = reading.sequence
        return reading.model_copy(update={"device_safety_state": self.device_state, "safety_state": self.state})

    async def observe(self, token: str | None = None) -> EmbodimentObservation:
        await self._enforce_watchdog()
        try:
            reading = (await self.during_session(token, self.adapter.observe)
                       if token is not None else await self.adapter.observe())
            self._validate_reading(reading)
        except Exception as exc:
            self.device_state = None
            if self.state == SafetyState.armed:
                await self.emergency_stop("invalid_observation")
            if isinstance(exc, SafetyViolation):
                raise
            raise SafetyViolation("A valid device observation is unavailable.") from exc
        if reading.safety_state == SafetyState.emergency_stopped and self.state != SafetyState.emergency_stopped:
            await self.emergency_stop("device_latch")
        if token is not None:
            self._require_armed(token)
        return self._accept_reading(reading)

    def _require_armed(self, token: str | None) -> None:
        if self.state != SafetyState.armed:
            raise SafetyViolation(f"Device is {self.state.value}; arm it before acting.")
        if not self._valid_token(token):
            raise SafetyViolation("A valid control token is required.")
        age = self.heartbeat_age_s
        if age is None or age > self.limits.heartbeat_timeout_s:
            raise SafetyViolation("Control heartbeat expired.")

    def _validate_action(self, action: EmbodimentAction) -> None:
        if not math.isfinite(action.max_speed_mps) or action.max_speed_mps <= 0:
            raise SafetyViolation("Action speed must be finite and positive.")
        if action.max_speed_mps > self.limits.max_linear_speed_mps:
            raise SafetyViolation("Action exceeds the configured speed limit.")
        if not math.isfinite(action.duration_s) or action.duration_s <= 0:
            raise SafetyViolation("Action duration must be finite and positive.")
        if action.duration_s > self.limits.max_action_duration_s:
            raise SafetyViolation("Action exceeds the configured duration limit.")
        if action.kind == ActionKind.drive_to:
            if action.target_x is None or action.target_y is None:
                raise SafetyViolation("drive_to requires target_x and target_y.")
            if not all(math.isfinite(v) for v in (action.target_x, action.target_y)):
                raise SafetyViolation("Action target must be finite.")
            if not self.limits.min_x <= action.target_x <= self.limits.max_x:
                raise SafetyViolation("Action target is outside the X geofence.")
            if not self.limits.min_y <= action.target_y <= self.limits.max_y:
                raise SafetyViolation("Action target is outside the Y geofence.")

    def _start_watchdog(self) -> None:
        self._cancel_watchdog()
        self._watchdog_task = asyncio.create_task(self._watchdog())

    def _cancel_watchdog(self) -> None:
        task = self._watchdog_task
        self._watchdog_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    async def _watchdog(self) -> None:
        interval = max(0.01, min(0.25, self.limits.heartbeat_timeout_s / 4))
        try:
            while self.state == SafetyState.armed:
                await asyncio.sleep(interval)
                await self._enforce_watchdog()
        except asyncio.CancelledError:
            return

    async def _enforce_watchdog(self) -> None:
        age = self.heartbeat_age_s
        if (
            self.state == SafetyState.armed
            and age is not None
            and age > self.limits.heartbeat_timeout_s
        ):
            try:
                await self.emergency_stop("heartbeat_timeout")
            except StopUnconfirmed:
                logger.warning("Watchdog stop was not acknowledged for %s", self.adapter.id)

