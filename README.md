<div align="center">

# AgentGymnasium

**A local workbench where physics checks what an AI agent built.**

[![CI](https://github.com/oney-erge/AgentGymnasium/actions/workflows/ci.yml/badge.svg)](https://github.com/oney-erge/AgentGymnasium/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/oney-erge/AgentGymnasium/blob/main/LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://github.com/oney-erge/AgentGymnasium/blob/main/pyproject.toml)

[![Four bridges over the same valley carry the same crate. Two hold, and two break under it: one long steel beam, and a timber deck that lies 10 cm lower than the cliff](https://raw.githubusercontent.com/oney-erge/AgentGymnasium/main/docs/assets/load-bridge.webp)](https://oneyerge.com/AgentGymnasium/)

<sub>Three of these bridges were designed by Claude models. <a href="https://oneyerge.com/AgentGymnasium/">Pick the ones that hold</a> in your browser.</sub>

</div>

AgentGymnasium gives an AI agent something to build, runs the design in a physics
engine and scores what happened. For example, the agent chooses the spans, the
columns and the material of a bridge. Then a crate rolls over it. If a beam
breaks, the agent is told which one and at which load, and it can try again.

A written answer can sound right and still be wrong. Here the score comes from the
simulation. In the clip, bridges A and B have the same spans, and they were
designed by two different models. B breaks because its deck is 10 cm lower, so the
crate drops onto it and presses harder than its weight.

It is meant for people who build or compare agents that use tools. The recorded
runs can also be used in a class to show how a structure fails.

## Quick Start

With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, this
command starts the app and opens it in your browser:

```bash
uvx --from git+https://github.com/oney-erge/AgentGymnasium agentgymnasium
```

Choose Load Bridge and then **Run offline example**. The example is scripted, so it
needs no model and no API key. To use a real model, connect
[LocalDeploy](https://github.com/oney-erge/LocalDeploy) or another
OpenAI-compatible server in the
[model settings](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/GETTING_STARTED.md#model-connections).

To give the challenges to Claude Code as tools:

```bash
claude mcp add agentgymnasium -- uvx --from "agentgymnasium[mcp] @ git+https://github.com/oney-erge/AgentGymnasium" agentgymnasium mcp
```

Codex and other MCP clients work too, see
[the MCP setup](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/GETTING_STARTED.md#let-your-own-agent-solve-the-challenges-mcp).
The challenges are also available as
[an Inspect task](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/GETTING_STARTED.md#run-the-challenges-in-inspect).
The [setup guide](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/GETTING_STARTED.md)
also covers Docker and installing from a clone.

## Challenges

| Challenge | Goal |
|---|---|
| Load Bridge | Choose spans, columns, timber and steel so that a heavy crate crosses for the lowest cost. Every version number is a different valley. |
| Bridge Builder | Carry a crate to the goal with few parts. |
| Sorter | Put each ball into the bin that accepts its class. |
| Crawl Challenge | Build a creature that moves forward with its own motors. |
| Tiny City | Build a well-spaced, livable small city. |

## The Studio

![The Studio replays a bridge run: a crate rolls down a ramp and across a bridge to the flag while the tool calls, the score and the design summary are shown beside it](https://raw.githubusercontent.com/oney-erge/AgentGymnasium/main/docs/assets/demo.gif)

- Replay every attempt with its tool calls, its score and the reason for it.
- See what a design made without a model scores on the same task.
- Compare up to four runs side by side.
- Run several models, seeds and task versions with one file, and get the paired
  differences with confidence intervals.
- Save a replay as one HTML file that opens without the app.

## What to Expect

The newest Claude models solve the Load Bridge with one or two designs, so it does
not rank them. An older one crosses the same valleys but often pays too much. All
results, also the bridges that broke, are in
[Experiments](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/EXPERIMENTS.md#models-on-the-load-bridge).

The simulation is in 2D and runs on the CPU. Beams bend as simply supported beams,
and columns do not buckle, so it is not a tool to design a real bridge. The model
gets text and tool results, not pictures.

## Documentation

| Guide | Use it for |
|---|---|
| [Setup and automation](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/GETTING_STARTED.md) | Installing, model connections, MCP and development |
| [Experiments](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/EXPERIMENTS.md) | Results, model comparisons and saved files |
| [Architecture](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/ARCHITECTURE.md) | Components, tool rules and invariants |
| [Embodiment](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/EMBODIMENT.md) | The mock rover and the ROS 2 gateway contract |
| [Roadmap](https://github.com/oney-erge/AgentGymnasium/blob/main/ROADMAP.md) | Direction, next work and known limits |
| [Changelog](https://github.com/oney-erge/AgentGymnasium/blob/main/CHANGELOG.md) | What changed in each version |
| [Releasing](https://github.com/oney-erge/AgentGymnasium/blob/main/docs/RELEASING.md) | How a version is released |

Apache-2.0. Built by [Oney Erge](https://oneyerge.com).
