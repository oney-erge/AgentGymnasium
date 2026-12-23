# Changelog

## 0.2.0 (not released yet)

Scores from earlier versions are not comparable, since the challenges have new
rules.

### Added

- Load Bridge, a challenge where beams have weight, cost and a strength at which
  they break. Any version number gives a new valley, river and crate, and full
  marks need the cheapest design.
- An online page, [Pick the bridge that holds](https://oneyerge.com/AgentGymnasium/),
  which plays designs by several models side by side.
- `versions` in an experiment file, to compare models over several task versions.
- Scores of designs made without a model (nothing, a first idea, the scripted
  example) next to a run's own score.
- `agentgymnasium` without a command starts the app and opens the browser. If the
  default port is taken by another program, the next free one is used.
- An MCP server (`agentgymnasium mcp`), so that Claude Code, Codex or another
  agent can attempt the challenges with its own model.
- A task for [Inspect](https://inspect.aisi.org.uk), `agentgymnasium/challenge`, for
  any model that Inspect can reach.
- Challenge rules: the scored object is named, moving parts have to be joined to
  something fixed, and the crawler has to be driven by motors.
- A release workflow that builds, checks and publishes a tagged version.

### Changed

- The sorter places its own bins, and it passes only when both balls end in the
  matching bin. The starter pack is now `starter-physics-v2`.
- A typed API key is kept in the server's memory only. `OPENAI_API_KEY` is sent
  to OpenAI (or `OPENAI_BASE_URL`) and to no other server.
- The server answers only to `localhost` and the host it listens on. Other names
  go in `AGENTGYMNASIUM_ALLOWED_HOSTS`.
- The setup screen shows the limits that a run really gets (8 attempts, 60 s) and
  strikes through the tools that a challenge withholds.
- Data is kept in one folder wherever the command is started from.

### Fixed

- Three designs that did not solve their task scored full marks on the bridge,
  crawl and sorter challenges.
- A newer pymunk (7.4) changed the physics. The version is now pinned and recorded
  with every run.
- Crossing streets were refused in the city challenges, and the scripted City
  Builder example did not reach its own goal.
- Some hints did not fit the result, e.g. a finished small city was told to add
  propulsion.
- An experiment file without an objective gave the agent the challenge's id instead
  of its text.
- Run history could show a placeholder score for a moment, e.g. 247 for an 80.
- Unknown API paths returned the web page instead of an error.
- Recovered runs showed a score that was not saved, and a failed setup could keep
  its install lock.

### Removed

- Five tools that were never implemented, the disabled PyBullet option, the
  `sorter-color-v2` case and the Physical Lab menu link.

## 0.1.2

Preview builds only:
[preview-0.1.2](https://github.com/oney-erge/AgentGymnasium/releases/tag/preview-0.1.2)

## 0.1.1

[Release notes](https://github.com/oney-erge/AgentGymnasium/releases/tag/v0.1.1)

## 0.1.0

First release.
[Release notes](https://github.com/oney-erge/AgentGymnasium/releases/tag/v0.1.0)
