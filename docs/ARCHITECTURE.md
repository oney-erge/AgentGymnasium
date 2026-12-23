# Architecture

AgentGymnasium is an experiment loop: you choose or configure a run, an agent builds a
design by emitting **validated tool calls**, a physics engine simulates it into
an engine-neutral **trace**, the trace is scored by a named **reward**, and the
Studio replays the trace while streaming live events. This document maps the
pieces and the invariants that keep them swappable.

## The loop

```
Setup → LaunchConfig → validate → launch → agent tool calls → DesignSpec
      → engine.simulate → EpisodeTrace → reward → ScoreCard → replay + score
      → (memory) → next attempt
```

```mermaid
flowchart TD
    subgraph Frontend [Frontend · React + Phaser]
        S[Setup screen] -->|LaunchConfig| V[/POST /api/setup/validate/]
        S -->|LaunchConfig| L[/POST /api/setup/launch/]
        ST[Studio screen] <-->|WS /ws/runs/id| WS
        ST -->|GET /api/exports/...| EX
    end

    subgraph Backend [Backend · FastAPI + Pymunk2D]
        L --> RM[RunManager<br/>background task]
        RM --> RUN[runner: build attempt]
        RUN -->|provider.generate + typed tools| P[LLM provider<br/>mock / local / OpenAI-compat]
        P -->|tool_calls JSON| RUN
        RUN -->|apply_tool_call<br/>chokepoint| D[DesignSpec]
        D --> ENG[Pymunk2D engine]
        ENG -->|EpisodeTrace| SC[scoring: named reward]
        SC -->|ScoreCard| RM
        RM -->|typed events| WS[(event stream)]
        ENG --> STORE[(RUNS / SCORES / DESIGNS<br/>+ runs/id/ artifacts)]
        EX[exports] --> STORE
    end
```

## Components

| Layer | Path | Responsibility |
| --- | --- | --- |
| Schemas | `backend/agentgymnasium/core/schemas` | Pydantic v2 models for launches, models, experiments, designs, traces, scores, tools, and embodiment. |
| Tools | `backend/agentgymnasium/tools` | Registry of 19 tools + the single `apply_tool_call` mutation chokepoint. |
| MCP | `backend/agentgymnasium/mcp_server.py`, `services/evaluate.py` | The challenges as MCP tools for an outside agent, with the same rules and scoring as a launched run. |
| Inspect | `backend/agentgymnasium/inspect_tasks.py`, `services/evaluate.py` | The challenges as one Inspect task. Inspect runs the model, and the designs go through the same path as over MCP. |
| Engines | `backend/agentgymnasium/engines` | `EngineAdapter` base + Pymunk2D engine producing engine-neutral traces. `pymunk2d/beams.py` breaks a beam when the load on a span passes its strength. |
| Beam model | `backend/agentgymnasium/core/structures.py` | Weight, cost, strength, supports and bending moments. The engine, the scoring and the version generator (`services/load_bridge.py`) all use it. |
| Agents | `backend/agentgymnasium/agents` | Providers (mock / localdeploy / OpenAI-compatible / manual), prompts, and the attempt runner. |
| Services | `backend/agentgymnasium/services` | Run/experiment orchestration, scoring, presets, durable storage, exports, embodiment supervision and episodes. |
| API | `backend/agentgymnasium/api` | Routers for setup, tools, presets, runs, experiments, embodiments, exports, and WebSocket. `security.py` refuses other host names and changes sent from other sites; typed API keys stay in memory (`services/api_keys.py`). |
| Renderer | `frontend/src/phaser` | Side-view + isometric Phaser visual system that consumes **only** `EpisodeTrace`; deterministic themes, semantic props, joints, effects, beauty/engineering overlays. |
| Screens | `frontend/src/screens` | Setup, Studio, History, Experiments, Compare, Physical Lab, and the deterministic Visual Catalog. |

## Invariants (do not violate)

1. **Agents only emit validated tool calls.** Every design mutation goes through
   `tools/apply.py::apply_tool_call`. Agents never touch the engine, renderer, or
   filesystem directly; out-of-range/non-finite args are rejected before they can
   reach (and crash) the physics engine. High-risk tools default off.
2. **The renderer consumes only `EpisodeTrace`.** No engine internals leak to the
   frontend, so the engine stays swappable (Pymunk2D now, PyBullet3D later).
3. **`LaunchConfig` is the single source of truth** from the Setup screen; the
   backend Pydantic models and the frontend `api/types.ts` stay in sync.
4. **Scoring derives metrics from the trace**, via named pluggable rewards — never
   from the engine.
5. **Multi-agent attribution** is carried end to end: per-call `agent_id`,
   per-part `created_by`, and per-agent events.
6. **Physical actions cross a separate safety boundary.** Models receive only
   normalized observations and high-level actions. Arming, control tokens,
   geofences, action limits, watchdogs, and a latched emergency stop remain
   outside the model/provider.

## Replay and visual contract

`EpisodeTrace` version 3 remains backwards compatible with version-2 replay
payloads. In addition to body transforms and semantic `kind`, it carries:

- the selected `visual_style` and deterministic `visual_seed`;
- per-prop/body `VisualSpec` metadata (variant, material, condition, emission,
  label, and animation state);
- renderer-facing joint metadata (body ids, local anchors, type, motor rate);
- frame events for creation, contacts, stress, goal entry, sorting, and falls.

These fields are cosmetic/observational. They never mutate physics and do not
enter reward calculation. `visualTheme.ts`, `props.ts`, `isoProps.ts`, and
`visualOverlays.ts` are the shared render layers. `/visuals` supplies seeded
City/Bridge/Crawl/Sorter reference scenes across every supported style.

## Model interaction protocol

`AgentProvider.generate(ModelRequest)` returns a normalized `ModelResult`.
OpenAI-compatible providers pass native function definitions and a seed when
the endpoint supports them, then normalize usage, retries, request id, finish
reason, latency, and tool calls. Prompt-JSON parsing remains the compatibility
fallback.

Real providers can perform a bounded observe → revise loop inside an attempt.
Inspection calls produce score/state/failure output that is included in the next
model turn. Each `ModelInteraction` is persisted to
`model_interactions.json`; API, Studio, Compare, run metadata, and experiments
consume the same record.

## Tools

19 tools across five categories, gated per run by `LaunchConfig.tools.enabled`.
Each tool is either **implemented** (changes the design) or **inspection**
(read-only). A challenge can withhold tools (`forbidden_tools` in its preset); they
are never offered to the agent and the Setup screen strikes them through.

| Category | Tools |
| --- | --- |
| building | `create_body`, `add_joint`, `add_motor`, `add_beam`, `add_ramp`, `add_ball`, `add_bin` |
| sensors_control | `get_state` (inspection) |
| physics_materials | `set_material`, `set_friction`, `set_density`, `set_gravity` |
| simulation_inspection | all inspection: `run_simulation`, `inspect_score`, `inspect_failure_events`, `compare_attempts` |
| evolution_utilities | `name_design`; `save_best_design`, `export_design` (inspection) |

Each tool has a JSON-schema `input_schema`; `apply_tool_call` enforces required
fields, types, enums, numeric bounds, finiteness, and array lengths before
mutating the design. It also keeps joints where the parts meet (1 m for a pivot,
2 m for a spring or slide) and refuses to change objects the challenge placed
(a creature's torso excepted).

### Constraint honesty

The tool chokepoint enforces part, joint, motor and material limits, enforced
world bounds, and the strict spawn-collision preflight. Scoring applies the
material, estimated energy, and world-bounds constraints. The energy figure is
an estimate, not measured joules; spawn overlap checks do not predict future
collisions. A legacy `world.seed` supplies provider sampling and cosmetic seeds
unless their explicit overrides are set. It does not randomize physical task
parameters, and a remote provider may ignore its sampling seed.

## Scoring

`compute_metrics(trace, design)` derives a flat, deterministic metrics dict
(distance, stability, falls, energy, spread, bin containment, …). A **named
reward** maps that to `(score_total, success, summary)`:

| Reward | Used by | Idea |
| --- | --- | --- |
| `bridge_transport` | Bridge Builder | Goal progress + reaching the goal zone + stability − falls − excess-part penalty. |
| `load_bridge` | Load Bridge | 60 for a crossing where every beam holds, up to 40 for a low cost; otherwise how far the bridge carried the crate. |
| `crawl_locomotion` | Crawl | Progress to the threshold line and crossing it, minus falls; 100 at most. |
| `sorting_accuracy` | Sorter | Share of balls in their matching bin; passes only when all are. |
| `city_score` | Tiny City | Structure count + spread + nearest-neighbour spacing (livability) + stability. |
| `distance_plus_stability` | (legacy) | Horizontal travel + stability − falls. |
| `default` | baseline | Distance-only fallback. |

Rewards are pure functions registered in a `REWARDS` dict, so adding one is a
single function plus a name — no engine or renderer changes. `REWARD_RULES` says
in words how each one counts, for agents that connect over MCP. A challenge preset's
`goal` params (e.g. `goal_x`, `threshold_x`, `subject`, `rules`) are injected into the
design metadata at scoring time, so rewards can be goal-aware without the engine or
renderer knowing about challenges.

The `rules` decide what counts at all. `subject` names the object that is scored, so
a second object cannot stand in for it. `no_loose_parts` requires everything that
moves to be joined to something fixed. `creature_only` requires a motor-driven
creature that is not joined to the scenery. A design that breaks a rule scores 0.

### Challenges that come in versions

A challenge YAML can name a `generator`. `get_scenario_preset(id, version)` then fills in the
objective, the goal and the starting objects for that number (`scenario.version` in a launch
configuration). Load Bridge uses this: every number is another valley, river and crate, and the
generator also searches for the cheapest design, which sets full marks. Its beams set
`bearing_beams` in the goal, and each deck span is then a simply supported beam: the bending moment
from its own weight and the measured contact force of the crate (averaged over 0.1 s) is compared
with its strength. Columns do not buckle, beams do not sag, and joints between beams carry no
moment.

`evaluate.baselines` simulates what designs made without a model score on a task: nothing at all,
a first idea that falls short, and the scripted example. The studio and `get_challenge` show them.
Each known way of cheating is a test in `backend/tests/test_challenge_rules.py`.

## Multi-agent modes

Set via `LaunchConfig.agents.mode`. Each tool call carries its author's
`agent_id`; each created part carries `created_by`.

| Mode | Status | Behavior |
| --- | --- | --- |
| `single` | ✅ live | One agent iterates over capped attempts. |
| `competitive` | ✅ live | Each participant runs its own attempts; highest score wins (A = violet, B = sky). |
| `cooperative` | ✅ live | All participants build **one shared design**, scored once; parts attributed per agent. |
| `relay` | ✅ live | Participants alternate through one attempt lineage; the previous scored lesson is forced into the next agent's context. |
| `sandbox` | ✅ live | Every participant receives one independent trial and no artificial winner is declared. |

## Experiments

`ExperimentManager` expands model × paired seed × repeat matrices into ordinary
run launches. Local JSON experiment records survive restart, API keys are
redacted, and every trace remains replayable. Aggregates include descriptive
statistics and pairwise deltas on matching seed/repeat cells. See
[`EXPERIMENTS.md`](EXPERIMENTS.md).

## Embodiment

`EmbodimentAdapter` has four operations: reset, observe, execute one typed
high-level action, and emergency stop. `MockRoverAdapter` is deterministic;
`ROS2GatewayAdapter` speaks an authenticated HTTP contract to a robot-side ROS 2
process. `SafetySupervisor` owns the host-side state machine and watchdog.
Bounded model episodes use the same normalized provider telemetry as simulation
runs. See [`EMBODIMENT.md`](EMBODIMENT.md).

## Persistence

Run artifacts are written to `runs/{run_id}/` (`design.yaml`, `trace.json`,
`toolcalls.jsonl`, `score.json`, `build_snapshots.json`,
`model_interactions.json`) and kept in bounded in-memory stores
(`RUNS` / `SCORES` / `DESIGNS`, oldest evicted past a cap; the orchestrator evicts
oldest *finished* runs).

`build_snapshots.json` stores labelled `BuildStepRecord` rows: accepted,
rejected, no-op, and synthetic repair-pass steps each carry mutation metadata and
an un-simulated one-frame trace. `GET /api/runs/{run_id}/snapshots` returns those
steps for historical Studio replay; older runs without the file return `[]`.

`runs/` is the data folder: `AGENTGYMNASIUM_DATA_DIR` if set, the checkout's `runs/`
when started from one, and a per-user folder otherwise (`core/paths.py`).

**SQLite** (`runs/agentgymnasium.db`) write-throughs the trace, score, and design for
every run plus a queryable `run_meta` row (challenge, mode, reward, score, success,
artifact dir, timestamp). `get_trace/score/design` fall back to the DB when a run is
evicted from memory, and the last ~200 runs reload on startup — so replay, run
**history** (`GET /api/runs/history`) and **leaderboards**
(`GET /api/runs/leaderboard?challenge=…`) survive a restart. Access is guarded by a
process lock.

## Determinism

Worlds are seeded and `dt` is fixed, so a trace is replayable on its own. Tests
use the `mock` provider (no network) and short simulations, so the full suite is
fast and deterministic.

## See also

- [`../ROADMAP.md`](../ROADMAP.md) — what comes next and what is not planned.
- [`../CHANGELOG.md`](../CHANGELOG.md) — what changed in each version.
- [`EXPERIMENTS.md`](EXPERIMENTS.md) — reproducible model matrices and statistics.
- [`EMBODIMENT.md`](EMBODIMENT.md) — physical safety and ROS 2 gateway contract.
- [`examples/`](examples/) — a real generated run report + scorecard.
