"""Build the page "Pick the bridge that holds" from the designs in designs.json.

    uv run python demo/build.py [OUT_DIR]        # _site by default; open it with any web server

Every design is simulated here with the same engine and scoring as the app. The page only plays
the recorded motion back, so what it shows is what AgentGymnasium scored.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from agentgymnasium.core import structures
from agentgymnasium.services import evaluate, load_bridge

HERE = Path(__file__).resolve().parent
SECONDS = 10.0
#: Frames kept per second (of 30 recorded); the page draws the motion between them.
RATE = 15


def _motion(frames: list, body: str) -> list[list[float]]:
    """x, y and angle of a body in every kept frame, or only once if it never moves."""
    path = [
        [round(f.bodies[body].x, 3), round(f.bodies[body].y, 3), round(f.bodies[body].angle, 3)]
        for f in frames
    ]
    return path[:1] if all(p == path[0] for p in path) else path


def _play(design: dict, version: int) -> dict:
    """What the page draws for one design: its parts, their motion and load, and the result."""
    spec, trace, score = evaluate.simulate("load_bridge", design["calls"], version)
    if score.success is not design["held"]:
        raise SystemExit(f"{design['by']}, version {version}: held is now {score.success}")
    recorded = [f for f in trace.frames if f.t <= SECONDS]
    every = round(1 / (RATE * recorded[1].t))
    kept = recorded[::every]
    pieces, spans, columns = {}, [], []
    for beam in structures.built_beams(spec):
        if structures.is_column(beam):
            (x, foot), (_, top) = structures.endpoints(beam)
            columns.append([round(x, 2), round(foot, 2), round(top, 2), beam.material])
            continue
        for i, span in enumerate(structures.spans(beam, spec)):
            pair = [f"{beam.id}~{2 * i + 1}", f"{beam.id}~{2 * i + 2}"]
            for piece in pair:
                pieces[piece] = {
                    "length": round(trace.body_meta[piece].size[0], 3),
                    "material": beam.material,
                    "path": _motion(kept, piece),
                }
            spans.append({
                "pieces": pair,
                "left": round(span.left, 2),
                "right": round(span.right, 2),
                # The highest load since the kept frame before, so a short peak is not lost.
                "load": [
                    round(max(f.loads.get(pair[0], 0.0) for f in recorded[max(0, n - every + 1):n + 1]), 2)
                    for n in range(0, len(recorded), every)
                ],
            })
    return {
        "by": design["by"],
        "note": design["note"],
        "held": score.success,
        "score": round(score.score_total, 1),
        "cost": round(score.metrics["cost"]),
        "crate": _motion(kept, "crate"),
        "pieces": pieces,
        "spans": spans,
        "columns": columns,
        "breaks": [
            {"t": round(f.t, 2), **{k: e[k] for k in ("reason", "span_m", "moment_nm", "strength_nm")},
             "piece": e["body_id"]}
            for f in recorded for e in f.events if e.get("type") == "beam_broken"
        ],
    }


def build(rounds: list[dict]) -> dict:
    return {
        "rate": RATE,
        "beams": {
            name: {"cost": kind.cost_per_m, "strength_knm": kind.strength_nm / 1000}
            for name, kind in structures.BEAM_TYPES.items()
        },
        "rounds": [
            {
                "version": r["version"],
                "lesson": r["lesson"],
                "left_edge": load_bridge.LEFT_EDGE,
                **load_bridge.layout(r["version"]),
                "cheapest": round(load_bridge.cheapest(r["version"])[0]),
                "designs": [_play(d, r["version"]) for d in r["designs"]],
            }
            for r in rounds
        ],
    }


def write(out: Path) -> Path:
    """The whole page in ``out``; returns the file with the recorded motion."""
    data = build(json.loads((HERE / "designs.json").read_text(encoding="utf-8")))
    shutil.copytree(HERE / "page", out, dirs_exist_ok=True)
    motion = out / "rounds.json"
    motion.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    return motion


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "_site")
    print(f"{folder}: {write(folder).stat().st_size / 1000:.0f} kB of motion")
