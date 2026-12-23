# Security Policy

## Scope

AgentGymnasium is a local evaluation and simulation environment for one person on their own
machine. The server listens on `127.0.0.1` by default (`agentgymnasium serve --host` changes that)
and the provided Docker Compose file publishes the port on `127.0.0.1` only. It has no user
accounts, TLS, or rate limiting. Do not expose it to a network or the internet.

It is **not a certified robot safety controller**. The Physical Lab boundary and any ROS 2 gateway
you connect must independently enforce local watchdogs, actuator limits, collision avoidance, and an
emergency stop. Physical Lab control actions require a per-session control token
(`X-AgentGymnasium-Control-Token`), which protects the session, not the hardware.

## What it does with your data

- **Model prompts.** Each agent turn sends the challenge, tool results, and design state to the
  model endpoint you configure: LocalDeploy or another local server stays on your machine, an
  OpenAI-compatible cloud endpoint does not. The default `mock` agent sends nothing.
- **API keys.** A key typed into the app is held in the server's memory and nowhere else. It is not
  written to `workspace_config.json`, presets, run records or **Export JSON**, and the API returns
  only a `saved:` reference to it. Restarting the server forgets it; set `OPENAI_API_KEY` (or add it
  to `.env`) to keep it. That environment key is sent only to `api.openai.com` or to the host in
  `OPENAI_BASE_URL`, never to another OpenAI-compatible server.
- **Other websites.** The server answers only requests addressed to `localhost`, `127.0.0.1`, `::1`
  or the `--host` you pass, and refuses changes sent from another site's page. To reach it by another
  name, list it in `AGENTGYMNASIUM_ALLOWED_HOSTS` (comma separated; `*` turns the check off).
- **Run history.** Attempts, traces, scorecards, and model interactions (prompts, latency, token
  counts) are stored under `runs/` (a local SQLite database and artifacts). Delete the folder to
  remove them. Versions before this one wrote typed keys into `runs/workspace_config.json` and
  presets; the app rewrites that file without the key the next time it loads, but check old
  presets and exports yourself.

## Known limits

| Limit | Why it matters |
|---|---|
| No authentication on the API | Any program or person that can reach the port can start runs, use a key held in memory, and read history. |
| Plain HTTP | Nothing on the connection is protected if it crosses a network. |
| Agent-chosen designs | Agents act only through validated tools inside the simulation, but their output is model-generated and should not be passed to other systems unreviewed. |

## Reporting a vulnerability

Use the **Report a vulnerability** button on the repository's Security tab if it is shown, instead
of opening a public issue.

If that button is not available, open a minimal issue asking for a private contact method. Do not
put exploit details, API keys, private prompts, or local paths in the public issue.

## Disclaimer

AgentGymnasium is provided without warranty under the [Apache License 2.0](LICENSE). Review the
code and configuration for your environment before connecting it to real hardware.
