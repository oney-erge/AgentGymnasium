# Model experiments

AgentGymnasium evaluates models as controlled run matrices rather than as isolated
demos. Every cell is a normal persisted AgentGymnasium launch, so it keeps the
design, trace, score, tool calls, model interactions, launch config, and
provenance needed to audit or replay the result.

## Matrix

An experiment combines:

- one immutable base `LaunchConfig`;
- one or more provider/model variants;
- paired provider sampling seeds;
- one or more repeats.

The scheduler applies only the selected model variant and seed to each copied
base config. This keeps the task, world, tools, attempt budget, constraints, and
reward identical across models. The cosmetic seed defaults to 0 for experiment
cells unless explicitly set. The legacy world seed remains recorded for older
consumers; it does not generate a different physical task. The fingerprint covers
the scenario, preset, world, constraints, and tool schemas, excluding sampling and
cosmetic seeds. Fingerprints from older releases used a different definition.
The **Re-run with changes** dialog edits the first agent's model-sampling seed. It preserves
other agents' sampling and the recorded cosmetic seed, including for older saved runs that
used the world seed as a fallback. A provider may ignore a requested sampling seed.

Experiments are intentionally bounded to 120 cells and run sequentially. That
keeps local endpoints and laptops usable and avoids changing results through
uncontrolled concurrency. Cancellation takes effect after the current cell.

After a server restart, an interrupted experiment remains stopped until you
choose **Resume queued cells**. Completed cells stay intact. An in-flight cell
is marked failed and is never retried automatically because a provider request
may already have run or incurred a charge. Supply keys again for queued model
variants if required; credentials are not saved. Older records without the
in-flight checkpoint cannot be safely resumed and remain available to inspect.
The API also accepts `POST /api/experiments/{id}/resume` with an `api_keys`
object keyed by queued model variant ID; sending this request explicitly starts
the remaining cells.

## Statistics

The Experiments screen reports:

- sample count and success rate;
- mean score and sample standard deviation;
- Student-t 95% confidence interval when at least two scores are available;
- mean model latency and total tokens;
- pairwise comparisons on matching `(seed, repeat)` cells;
- paired win/tie/loss counts, mean score delta, and its 95% interval.

The interval assumes independent observations and an approximately normal mean;
repeated runs using the same seed may not be independent. For more than 30
degrees of freedom the 30-df critical value is used conservatively. No interval
is reported for fewer than two observations or pairs. Samples smaller than five
are preliminary and should be read as smoke evidence, not a definitive leaderboard.
Use several representative tasks, enough paired seeds, and repeats when model
sampling is non-deterministic. A confidence interval that includes zero does not
establish a score difference.

## Headless sweep

Try the versioned [offline bridge comparison](examples/bridge-comparison-v1.yaml)
first:

```bash
uv run agentgymnasium sweep --matrix docs/examples/bridge-comparison-v1.yaml
```

It prints each trial, per-variant aggregates, and paired comparisons as JSON.
Both variants use scripted mock tool calls: they demonstrate the pipeline and
are not evidence of real model performance. For a real comparison, copy the
file, configure the model providers and endpoints, and record the model versions
and any provider costs alongside the resulting experiment.

An offline Windows run of this exact pack completed six cells. Both scripted
variants scored 80 on seeds 7, 11, and 42, so all three paired comparisons
were ties. This is an example of the output, not a model leaderboard.

### Models on the Load Bridge

Each model got versions 0 to 3 of the Load Bridge and at most three designs per version. The table
shows the score of the first design and, after the arrow, the best of the three:

| Design by | Version 0 | Version 1 | Version 2 | Version 3 |
|---|---|---|---|---|
| Claude Sonnet 5.6 | 100 | 100 | broke, 9.5 → 100 | 100 |
| Claude Haiku 5.5 | 93.8 | 91.6 → 99.4 | 99.5 | 95.9 → 99.4 |
| Claude Haiku 4.5 | 97.2 → 100 | broke, 22.4 → 60 | 60 → 77.5 | 60 → 97 |
| No model: one long steel beam | broke, 18.7 | broke, 16.4 | broke, 24.4 | broke, 24.9 |

The two newest models solve all four, so this task does not rank them. The older one also gets the
crate across, but it uses steel where timber would hold, and cost is 40% of the score. Each result is a
single session, so a difference of a few points between two models means nothing.

The models ran in Claude Code 2.1.240 on December 23, 2026, with only the MCP tools `get_challenge` and
`try_design`. In one session Haiku 4.5 sent a fourth design (72.9), which is not counted. A session cost
$0.01 to $0.18. Some of these designs, also the ones that broke, are played side by side in the
[online demo](https://oneyerge.com/AgentGymnasium/).

[`load-bridge-local.yaml`](examples/load-bridge-local.yaml) runs the same four versions with a local
model. `versions` in an experiment file repeats the comparison on several tasks; leave the objective
empty then, because every version has its own text.

### Local models on the bridge

[`bridge-local-qwen35.yaml`](examples/bridge-local-qwen35.yaml) gives two local
models three attempts each on the standard bridge (world seed 7, four turns per
attempt). Each model ran in its own llama.cpp `llama-server` (build 11977) on a
laptop CPU, 6 threads, Q4_K_M weights, thinking off. One run per model, so this is
an example of what the evidence looks like, not a leaderboard:

| Attempt | Qwen3.5 4B | Qwen3.5 9B |
| --- | --- | --- |
| 1 | 23.7 | 16.7 |
| 2 | **80.0**: reached the goal, 1 part | 16.7 |
| 3 | 28.1 | **80.0**: reached the goal, 3 parts |

The scripted example also scores 80. Both models delivered the crate within three
attempts. The 9B's third attempt: two fixed decks across the gap, and the crate
rolls down the ramp, over them and past the flag (the decks glow with its weight):

![Qwen3.5 9B's third bridge attempt, run on a laptop CPU: the crate rolls down the ramp and across the two decks the model built over the ravine, which glow amber under its weight, and reaches the flag](assets/replay.gif)

Before the agent was told the real ground and sizes, neither model got the crate
across (best scores 24.6 for the 4B and 49.7 for the 9B). Three things in what the
agent was told were wrong for this case, and are fixed:

- The world summary said the floor was solid everywhere at y=0. It now says where
  the floor is solid and where it is open air, from the world's ground spans.
- Objects were listed by their centres only. Each now comes with its size, extent
  and top (a segment with its two ends), so a deck can be placed on the anchors.
- Every agent was told to add a movable body "or nothing will move". With a crate
  already rolling, the models added crates, a "crate mover" and loose decks, and
  pinned the crate to posts. When the world has a payload (a crate, ball or cargo
  it placed), the agent is now told to leave it free and build fixed parts, and a
  joint to the payload is refused with the reason. The crawl challenge's torso is
  the agent's own creature to extend, not a payload.

The earlier runs also showed the repair pass doubling the payload: a model that
re-declared the world's crate got a second crate named `crate_r`. A duplicate of a
part the world placed is now left rejected. On the CPU the 4B took about 70
seconds per attempt and the 9B about 3 minutes.

Create a YAML or JSON matrix:

```yaml
name: bridge-model-comparison
base_config:
  project_name: Bridge benchmark
  scenario:
    preset: bridge_builder
    objective: Carry the crate over the real gap.
    reward: bridge_transport
  world:
    template: island_cliff_small
    seed: 7
  agents:
    mode: single
    participants:
      - id: builder
        name: Builder
        provider: mock
        model: mock
  tools:
    enabled: [create_body, add_beam, add_joint, run_simulation, inspect_score]
  constraints:
    max_attempts: 3
    agent_turns_per_attempt: 3
models:
  - id: local-a
    label: Local model A
    provider: localdeploy
    model: model-a
    endpoint_url: http://127.0.0.1:8000/v1
  - id: hosted-b
    label: Hosted model B
    provider: openai_compatible
    model: model-b
    endpoint_url: https://example.invalid/v1
seeds: [7, 11, 42]
repeats: 2
```

Run it with:

```bash
uv run agentgymnasium sweep --matrix experiment.yaml
```

The CLI prints the completed record, aggregates, and paired comparisons as JSON. API keys can be
supplied at runtime, but are excluded from Pydantic serialization and redacted
from launch/experiment artifacts.

## Inspecting evidence

Use History to select two to four attempt trace ids and open Compare. Compare
aligns recorded simulation time by default, with an optional normalized-duration
mode. It warns when challenge, world, tools, or constraints differ and shows score
metrics, provider/model/seed, tokens, latency, and tool-call protocol side by
side. Studio's Model Inspector exposes each persisted prompt/result turn.
In Studio, **Pin baseline** remembers the displayed attempt in the current browser
tab. Open another attempt and choose **Compare with baseline**; Compare can play,
pause, or scrub the recordings together. The pin is tab-scoped, and the comparison
URL refers to local saved run IDs rather than sharing the run data itself.

Studio can download a standalone recorded replay or a run package. The package
omits the model interaction log by default; choose the explicit option to include
it. Other artifacts, including custom task text, configuration, and tool calls,
can also contain sensitive information, so inspect them before sharing.

### Bridge comparison and saved designs

**Try the bridge comparison** opens the 73% trial against a 70% reference deck
at standard gravity. Predict whether the crate crosses, falls, or finishes short.
After the reveal, **Next round** switches the trial to 74%. Both runs share the
terrain, crate, gravity, and deck start. The ring marks the far end of each deck.
The result buttons jump to the recorded crossing, first fall, or final frame.
Use the controls to try other lengths and gravities. The downloadable HTML
includes both synchronized recordings and opens offline.

From a saved Pymunk attempt in Studio, **Test this design** reruns its design
at the original conditions or with a different gravity. When a fixed
agent-built beam has no attached joints, its length can also be shortened
while keeping its near end fixed. The new attempt opens alongside the original
in Compare. The provenance records both design hashes, the source attempt and
the changed settings. A design gravity override supplies the original gravity. A changed gravity applies to the copied design, and the trace records the value used by the physics engine. Retests run in a separate worker process without calling a model. Studio lists prior retests of the source design. History retains each test, while the leaderboard ranks agent attempts within each case fingerprint.

Bridge feedback records the first fall, the last supported crate position and,
when there was contact with an agent-built beam, its endpoint toward the goal.
The contact load overlay estimates contact force from simulation impulses.
The legacy energy metric sums travel along the two axes in meters.

## Starter physics cases

The experimental `starter-physics-v2` pack contains bridge and sorter cases at
three fixed gravity values, and versions of the Load Bridge. The home screen can run each case with the scripted
mock provider or open its configuration for a model. These are documented
physical instances, not validated reference solutions or a general leaderboard.
Each case uses one attempt, a 60-second simulation budget, and the default tools
except `set_gravity`, so the agent cannot change the case gravity through that
tool. The sorter's bins are placed by the challenge, and it passes only when both
balls end in their matching bin. Launch configuration and the fingerprint are saved
with each run. Scores from the `v1` pack are not comparable: the rules changed.

`GET /api/challenge-pack` lists the cases and `GET /api/challenge-pack/{case_id}`
returns the resolved starting configuration. You can save the returned JSON and
use `agentgymnasium run --config <path>`. Change only the provider/model and
provider seed for a matched comparison; modifying task, tools, or constraints
creates a different experiment even if its project name still mentions the pack.
The provider seed is a request to the endpoint, not a guarantee of repeatability.

### Load Bridge versions

`load_bridge-<number>` is a case for any number, and the home screen lists the first five. A number
fixes the valley, the river and the crate, so a high number that nobody has worked on tests whether an
approach carries over to a new task. The beams follow the simply supported beam formulas, and on a
flat deck the simulation measured 92 to 98% of the moment that they give for the crate's weight.

Full marks need the cost of the cheapest design found by searching every column position on a 10 cm
grid with 10% spare strength. The test suite simulates that design for several versions. A design
that uses up the spare strength can be slightly cheaper, and it also gets 100.

### Scores without a model

The studio shows what designs made without a model score on the same task, below the score chart:

| Task | Do nothing | First idea | Scripted example |
|---|---|---|---|
| Load Bridge, version 0 | 0 | 19 (one long steel beam) | 100 |
| Bridge Builder | 24 | | 80 |
| Sorter | 0 | 50 (one ramp) | 100 |
| Crawl Challenge | 0 | | 100 |

They are simulated on the run's own world, and `GET /api/runs/<run_id>/baselines` returns them.

In the data folder, experiment records are in `experiments/`, and ordinary runs are indexed in
`agentgymnasium.db` and stored under `<trace_run_id>/`.
