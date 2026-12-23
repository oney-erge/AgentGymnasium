# Embodiment and physical agents

AgentGymnasium's embodiment layer is a narrow, high-level contract shared by its
deterministic mock rover and an optional robot-side ROS 2 gateway:

```text
model → typed drive_to/stop → host safety supervisor → adapter
      ← normalized observation ← robot or simulation
```

It deliberately does not expose raw motors, PWM, arbitrary ROS topics, shell
commands, or filesystem/network tools to a model.

## Safety state machine

A newly configured device starts `disarmed`. A hardware device with a saved host interlock starts `emergency_stopped`.

```text
disarmed -- explicit confirmation --> armed
armed -- disarm --> disarmed
armed -- operator/watchdog --> emergency_stopped
emergency_stopped -- explicit reset --> disarmed
```

Arming returns an in-memory control token. Actions, heartbeats, and normal
disarming require that token. The watchdog latches the emergency stop when
heartbeats expire. Emergency Stop is available while an action or model turn is
pending. The host revokes the token and cancels pending work before waiting for
the adapter to acknowledge the stop. An unacknowledged stop remains latched and
can be retried. Acknowledgment and verified physical standstill are separate
measurements. Hardware observations must identify the configured device and report a timestamp from a synchronized clock, finite measured X and Y, a sequence number, and the device latch state. The host checks freshness on arming, before a drive, on its receipt and before scoring. The sequence must advance across a drive. Action validation rejects targets outside the geofence,
speeds above the device limit, excessive durations, non-finite values, and
actions while disarmed. Emergency stop remains callable without a token.

For `real` and `hardware_in_the_loop` devices, arming and emergency-stop reset
additionally require the `AGENTGYMNASIUM_OPERATOR_KEY`. If the variable is missing,
hardware-backed arming is disabled. Tokens and operator keys are never included
in device/event reads or episode artifacts.

After a host restart, retry Emergency Stop to obtain a device acknowledgment. Clear the physical latch locally, enter the operator key in Physical Lab, and select **Reset latched emergency stop**. Reset requires a fresh disarmed device reading and a terminal status for any unresolved command. A separate arm confirmation starts the next session. The host retains hardware interlocks under `runs/device-interlocks/`.

These controls reduce software risk; they do not make a general-purpose
computer a safety PLC. A real robot must independently enforce a local
communications watchdog, velocity/force/actuator limits, collision avoidance,
work-cell interlocks, and a physical emergency stop.

## LLM embodied episodes

An armed device can run a bounded model episode from Physical Lab or:

```http
POST /api/embodiments/{device_id}/episodes
X-AgentGymnasium-Control-Token: ...
```

The episode:

1. optionally resets a non-real adapter to a comparable start state;
2. records a normalized observation;
3. asks the selected model for at most one `drive_to` or `stop` tool call;
4. executes it through the safety supervisor;
5. observes again and repeats up to the turn limit;
6. scores progress to the declared target and persists all model interactions,
   action receipts, and observations.

Hardware-backed devices never software-reset. Establishing identical physical
start states between model trials remains an operator/test-fixture responsibility.

Episode artifacts are written to `runs/embodiment-episodes/`. They include the
target, tolerance, proposed actions, observations and interrupted state. The first checkpoint precedes the first sensor read. Each proposed action has a host-generated ID saved before dispatch. If the reply is lost, the host latches the stop and queries the gateway for that ID. An interrupted episode keeps its last valid position and timestamp, with null score and final distance. The host never resends an uncertain command.
**Replay with motion disabled** feeds a saved observation stream to the
scripted mock provider, then compares proposals with the recorded actions.
The shadow replay makes no calls to the device. The regression suite runs the
same 0.5 m marker task ten times and checks the geofence, endpoint error and
command-free replay. The HTTP gateway fixture also exercises an action stalled
during stop, a failed stop acknowledgment and stale observations.

For a physical pilot, use the same measured start pose and marked target across
mock and supervised trials. Capture an independent final position, time to
standstill after a stop, and any interventions. The app's default target
tolerance is 15 cm. Use a robot-side watchdog and an independent physical stop
to exercise fault cases before running a supervised floor trial.

## ROS 2 gateway registration

Set:

```bash
AGENTGYMNASIUM_ROS2_GATEWAY_URL=http://robot-gateway:8080
AGENTGYMNASIUM_ROS2_GATEWAY_TOKEN=robot-side-secret
AGENTGYMNASIUM_ROS2_DEVICE_ID=ros2-rover
AGENTGYMNASIUM_ROS2_DEVICE_LABEL="Lab Rover"
AGENTGYMNASIUM_ROS2_MODE=real
AGENTGYMNASIUM_OPERATOR_KEY=human-arming-secret
```

Only URL and gateway token are required for registration. The mode defaults to
`real`. `hardware_in_the_loop` also enables the gateway. Shadow replay uses saved observations.

The gateway contract is:

| Method | Path | Meaning |
| --- | --- | --- |
| `GET` | `/v1/observation` | Return an `EmbodimentObservation`. |
| `POST` | `/v1/actions` | Accept one typed `EmbodimentAction` keyed by `action_id` and return the resulting observation. |
| `GET` | `/v1/actions/{action_id}` | Return the matching `action_id` and `status`. Terminal states are `completed`, `cancelled` and `rejected`. A missing or unresolved ID keeps recovery locked. |
| `POST` | `/v1/emergency-stop` | Immediately stop and latch robot-side motion. |

Requests carry `Authorization: Bearer <AGENTGYMNASIUM_ROS2_GATEWAY_TOKEN>`. The
gateway should map the normalized messages to stable ROS 2 topics,
services/actions, and `ros2_control` controllers. It must reject unsupported
actions and apply its own limits before touching actuators.

## API surface

- `GET /api/embodiments`
- `GET /api/embodiments/events`
- `GET /api/embodiments/{id}/observation`
- `POST /api/embodiments/{id}/arm`
- `POST /api/embodiments/{id}/heartbeat`
- `POST /api/embodiments/{id}/actions`
- `POST /api/embodiments/{id}/episodes`
- `POST /api/embodiments/{id}/disarm`
- `POST /api/embodiments/{id}/emergency-stop`
- `POST /api/embodiments/{id}/reset-emergency-stop`
