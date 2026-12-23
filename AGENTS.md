# AgentGymnasium Repository Instructions

AgentGymnasium is a local workbench where physics checks what an AI agent built.
An agent builds with explicit tools, the backend simulates the design, and the
app replays and compares scored attempts. `ROADMAP.md` says what comes next and
what is deliberately not planned.

## Commands

- Install: `uv sync --all-groups`
- Backend lint: `uv run ruff check .`
- Backend tests: `uv run pytest` (parallel; each worker gets its own data folder)
- Frontend build and lint: `cd frontend && npm run build && npm run lint`
- Frontend dev server: `cd frontend && npm run dev` (proxies to port 8765)
- Server: `uv run agentgymnasium serve --open`; MCP: `uv run --extra mcp agentgymnasium mcp`
- Native application: `./run.sh` or `.\run.ps1`; Docker: add `docker`

A change is done when lint and tests pass, the frontend builds if it changed, and
changed behavior has a test. Tests use the `mock` provider and need no network.
Keep backend, frontend and documentation aligned, and add user-visible changes to
`CHANGELOG.md`.

## Invariants

1. Agents only change a design through `tools/apply.py::apply_tool_call`. They
   never touch the engine, renderer or filesystem.
2. The renderer reads only `EpisodeTrace`, never engine internals.
3. `LaunchConfig` is the source of truth for a run; the Pydantic models and
   `frontend/src/api/types.ts` stay in step.
4. Scoring derives from the trace through named rewards. A way to score without
   solving the task is a bug: add it to `backend/tests/test_challenge_rules.py`.
5. Every tool call carries `agent_id`, every part `created_by`.
6. The server is local: keep the host and origin checks, and never write a typed
   API key to disk or return it.
7. Physics results depend on the pymunk version. Do not change its pin without
   rechecking the scripted solutions and the cheats.

## Layout

- `backend/agentgymnasium/`: `core` (schemas, paths), `api`, `tools` (registry and
  the single apply function), `engines`, `agents` (providers, runner), `services`,
  `challenges`, `worlds`, `mcp_server.py`, `inspect_tasks.py`.
- `frontend/src/`: `screens`, `components`, `phaser` (renderer), `api`.
- `backend/agentgymnasium/static/` is the built UI and is committed on purpose.
  After a frontend change, rebuild and commit the bundle in the same change.
- `runs/` is generated data and is never committed.
- `docs/STATE_MACHINES.md` covers experiment, replay and recovery boundaries.

## Conventions

- Python 3.11+, Pydantic v2, ruff with 100-character lines. Prefer the standard
  library to a new dependency.
- React and TypeScript styled with the CSS variables in `index.css`. No Tailwind
  classes in components, no new CSS files, no charting library.
- Seeded worlds and a fixed time step: a trace must replay on its own.

## Install and run contract

- Keep `run.bat`, `run.ps1`, `run.command` and `run.sh` as the stable entry points
  with the same `run`, `doctor`, `repair`, `docker`, `logs` and `stop` actions.
- `scripts/install-utils.*` come from `launcher-kit`; change them there and pull
  with `uvx copier update --defaults`.
- Verify launcher changes with PowerShell parsing, `bash -n`,
  `scripts/test-launcher-helpers.ps1` and `docker compose config`.
- `docs/RELEASING.md` describes how a release is made and tagged.
