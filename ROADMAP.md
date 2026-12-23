# Roadmap

AgentGymnasium is a local workbench where physics checks what an AI agent built.
It is meant for people who build or evaluate agents that use tools. Also,
teachers can use a recorded run to show what an agent did and why it failed.

## Next

The main weakness now is that the challenges are easy for a good model. For
example, the beams in Bridge Builder are fixed in place and never break, so a
single long beam solves it. Therefore, the next work is about making a score say
more about the model:

1. A bridge challenge where beams have weight, cost and a breaking strength, so
   that the supports and the material have to be chosen.
2. Held-out variations of each challenge, e.g. another crate mass or a wider
   ravine, to check that an approach carries over.
3. Reference scores next to every model score: doing nothing, a trivial design
   and the scripted solution.
4. A small table of local models on these challenges, including the ones that
   failed.
5. A bridge comparison that opens in the browser without installing anything.

## Later

- OpenEnv and Inspect adapters, so that the challenges can run inside existing
  evaluation tools.
- A release on PyPI, so that `uvx agentgymnasium` starts the app.
- Feedback from people outside the project, by watching three to five of them
  install it and run a comparison.
- A small structural mechanics study of a pin-jointed truss with a static load,
  checked against a closed-form solution and then against a tabletop measurement
  that was not used for calibration.

## Targets

| Measure | Target |
|---|---|
| Known shortcuts that pass a challenge | none |
| Time from install to the first result | under 2 minutes |
| People outside the project who complete a comparison | 5 |
| Model results from another person's computer | 1 |

## Related Tools

| Tool | What it does | What AgentGymnasium does differently |
|---|---|---|
| [BuildArena](https://build-arena.github.io/) | Agents build and test bridges and machines in the game Besiege | Runs on a CPU without a game, and starts from recorded attempts |
| [PolyBridgeBench](https://arxiv.org/abs/2609.21493) | Multimodal models propose bridge structures and repair them | Shows one controlled change next to the original design |
| [Inspect AI](https://inspect.aisi.org.uk/) | General evaluation framework with detailed model logs | Adds the physics task, the replay and the design rules |
| [AgentGym](https://aclanthology.org/2025.acl-long.1355/) | Evaluates and trains agents on many task environments | Focuses on physical design that can be watched |

## Not Planned

- A 3D engine and new Physical Lab features. Physical Lab stays as it is, and the
  3D robots are in [Creature Lab](https://github.com/oney-erge/Creature-Lab).
- Sensor and controller tools. They were never implemented and are removed.

## Known Limits

- The server has no accounts and is meant for one person on their own computer.
- Experiments run one after the other, and their summaries do not report effect
  sizes.
- The ROS 2 side is an HTTP contract with an adapter, not a ROS 2 package, and it
  is not a certified safety system.
- Model prompts and answers are stored in the data folder until it is deleted.
