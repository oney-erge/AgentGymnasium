from __future__ import annotations

import math
import time

from agentgymnasium.core.schemas.embodiment import (
    ActionKind,
    EmbodimentAction,
    EmbodimentObservation,
    EnvironmentMode,
    Pose2D,
    SafetyState,
    Velocity2D,
)
from agentgymnasium.embodiments.base import EmbodimentAdapter


class MockRoverAdapter(EmbodimentAdapter):
    """Deterministic rover used for contract tests and hardware-free demos."""

    adapter_name = "mock_rover"

    def __init__(self, device_id: str = "mock-rover", label: str = "Mock Lab Rover") -> None:
        self.id = device_id
        self.label = label
        self.mode = EnvironmentMode.simulation
        self._pose = Pose2D()
        self._velocity = Velocity2D()
        self._sequence = 0
        self._latched = False
        self._last_action_id: str | None = None

    def _observation(self) -> EmbodimentObservation:
        return EmbodimentObservation(
            device_id=self.id,
            timestamp=time.time(),
            sequence=self._sequence,
            pose=Pose2D(x=self._pose.x, y=self._pose.y, heading_rad=self._pose.heading_rad),
            velocity=self._velocity.model_copy(deep=True),
            battery_fraction=1.0,
            sensors={"front_range_m": 10.0, "adapter": self.adapter_name},
            safety_state=SafetyState.emergency_stopped if self._latched else SafetyState.disarmed,
        )

    async def reset(self) -> EmbodimentObservation:
        self._pose = Pose2D()
        self._velocity = Velocity2D()
        self._sequence += 1
        return self._observation()

    async def observe(self) -> EmbodimentObservation:
        return self._observation()

    async def execute(self, action: EmbodimentAction) -> EmbodimentObservation:
        if self._latched:
            raise ValueError("Mock device stop is latched.")
        self._last_action_id = action.action_id
        self._sequence += 1
        if action.kind == ActionKind.stop:
            self._velocity = Velocity2D()
            return self._observation()

        target_x = action.target_x if action.target_x is not None else self._pose.x
        target_y = action.target_y if action.target_y is not None else self._pose.y
        dx = target_x - self._pose.x
        dy = target_y - self._pose.y
        distance = math.hypot(dx, dy)
        if distance <= 1e-9:
            self._velocity = Velocity2D()
            return self._observation()

        travel = min(distance, action.max_speed_mps * action.duration_s)
        ux, uy = dx / distance, dy / distance
        self._pose = Pose2D(
            x=self._pose.x + ux * travel,
            y=self._pose.y + uy * travel,
            heading_rad=math.atan2(dy, dx),
        )
        self._velocity = Velocity2D(
            linear_mps=travel / action.duration_s,
            angular_rps=0.0,
        )
        return self._observation()

    async def action_status(self, action_id: str) -> str:
        return "completed" if action_id == self._last_action_id else "unknown"

    async def clear_stop(self) -> None:
        self._latched = False
        self._sequence += 1

    async def emergency_stop(self) -> None:
        self._latched = True
        self._velocity = Velocity2D()
        self._sequence += 1

