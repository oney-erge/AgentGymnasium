"""Versions of the Load Bridge challenge, and the cheapest design for each.

A version is a number: it fixes the gap, the height, the river and the crate's mass, so a new
number is a task nobody has tuned a design for. Version 0 is the one the app opens with.
"""

from __future__ import annotations

import random
from functools import lru_cache

from agentgymnasium.core.structures import BEAM_TYPES, BeamType, Span

LEFT_EDGE = -6.0
#: Spare strength in the reference design, for a crate that lands or bumps.
MARGIN = 1.1
_GRID = 0.1
_G = 9.81


def _reach(kind: BeamType, crate_kg: float, margin: float = MARGIN) -> int:
    """Longest span of this type that carries ``margin`` times the crate, in grid steps."""
    force = crate_kg * _G * margin
    return max(n for n in range(1, 200) if Span("", kind, 0.0, n * _GRID, (0, 0)).holds(force))


@lru_cache(maxsize=256)
def layout(version: int) -> dict:
    """The river is always too wide for timber and the valley too wide for one steel beam."""
    rng = random.Random(f"load-bridge-{version}")
    crate_kg = rng.randrange(14, 23) * 50  # 700 to 1100 kg
    # A rolling crate is measured at 92% of its weight or more, so timber fails for certain here.
    timber = _reach(BEAM_TYPES["wood"], crate_kg, margin=0.9) * _GRID
    steel = _reach(BEAM_TYPES["steel"], crate_kg) * _GRID
    river = rng.randint(int(timber * 2) + 1, int(steel * 2)) / 2  # half metres
    gap = max(rng.randint(20, 28) / 2, river + 3)  # 10 to 14 m
    start = LEFT_EDGE + 1 + rng.randint(0, int((gap - river - 2) * 2)) / 2
    return {
        "height": rng.randint(6, 10) / 2,  # 3 to 5 m
        "right_edge": LEFT_EDGE + gap,
        "river": [start, start + river],
        "crate_kg": crate_kg,
    }


@lru_cache(maxsize=256)
def cheapest(version: int) -> tuple[float, tuple[tuple[float, float, str], ...]]:
    """Lowest cost and its deck pieces (x0, x1, beam type), by trying every column position.

    Columns stand on a 10 cm grid, so a finer search could be cheaper by a few units.
    """
    case = layout(version)
    steps = round((case["right_edge"] - LEFT_EDGE) / _GRID)
    xs = [round(LEFT_EDGE + i * _GRID, 2) for i in range(steps + 1)]
    lo, hi = case["river"]
    reach = {name: _reach(kind, case["crate_kg"]) for name, kind in BEAM_TYPES.items()}
    column = case["height"] * BEAM_TYPES["wood"].cost_per_m
    best: list[tuple[float, tuple]] = [(0.0, ())]
    for i in range(1, steps + 1):
        options = []
        if i == steps or not lo < xs[i] < hi:
            for name, kind in BEAM_TYPES.items():
                for j in range(max(0, i - reach[name]), i):
                    before, deck = best[j]
                    options.append((
                        before + (i - j) * _GRID * kind.cost_per_m + (column if i < steps else 0.0),
                        (*deck, (xs[j], xs[i], name)),
                    ))
        best.append(min(options, default=(float("inf"), ())))
    return best[steps]


def reference_calls(version: int) -> list[dict]:
    """Tool calls that build the cheapest design."""
    height = layout(version)["height"]
    _, deck = cheapest(version)
    calls = [
        {"tool": "add_beam", "args": {
            "id": f"deck_{i}", "start": [x0, height], "end": [x1, height], "material": kind,
        }}
        for i, (x0, x1, kind) in enumerate(deck, 1)
    ]
    calls += [
        {"tool": "add_beam", "args": {
            "id": f"column_{i}", "start": [x1, 0.0], "end": [x1, height], "material": "wood",
        }}
        for i, (_, x1, _) in enumerate(deck[:-1], 1)
    ]
    return calls


def one_beam(version: int) -> list[dict]:
    """One steel beam from cliff to cliff, which is always too long to hold."""
    case = layout(version)
    height = case["height"]
    return [{"tool": "add_beam", "args": {
        "id": "beam", "start": [LEFT_EDGE, height], "end": [case["right_edge"], height],
        "material": "steel",
    }}]


def fill(fields: dict, version: int) -> dict:
    """The preset's YAML fields, completed for one version."""
    case = layout(version)
    height, right, (river_0, river_1) = case["height"], case["right_edge"], case["river"]
    flag = right + 3.0
    best = round(cheapest(version)[0])

    def block(bid: str, x0: float, x1: float, y0: float, y1: float, **extra) -> dict:
        return {
            "id": bid, "shape": "box", "position": [(x0 + x1) / 2, (y0 + y1) / 2],
            "size": [x1 - x0, y1 - y0], "static": True, "kind": "wall",
            "material": "concrete", "color": "#6b7280", **extra,
        }

    return {
        **fields,
        "objective": fields["objective"].format(
            version=version, mass=case["crate_kg"], height=height, left=LEFT_EDGE, right=right,
            river_0=river_0, river_1=river_1, flag=flag, best=best,
            **{f"{n}_{k}": round(v, 1) for n, t in BEAM_TYPES.items() for k, v in (
                ("kg", t.kg_per_m), ("knm", t.strength_nm / 1000), ("cost", t.cost_per_m))},
        ),
        "goal": {
            "goal_x": flag, "subject": "crate", "bearing_beams": True,
            "valley": [LEFT_EDGE, right], "river": [river_0, river_1], "best_cost": best, "version": version,
        },
        "scaffold": [
            block("left_cliff", -16.0, LEFT_EDGE, 0.0, height),
            block("right_cliff", right, 16.0, 0.0, height),
            {"id": "slope", "shape": "segment", "kind": "ramp", "position": [-11.0, height + 0.7],
             "size": [5.2], "angle": -0.27, "static": True, "material": "concrete", "color": "#6b7280"},
            block("end_stop", flag + 2.0, flag + 2.4, height, height + 1.2),
            block("river", river_0, river_1, 0.0, 0.3, kind="water", sensor=True, color="#2563eb"),
            block("flag", flag - 0.3, flag + 0.3, height, height + 1.6, kind="goal", sensor=True,
                  color="#22c55e"),
            {"id": "crate", "kind": "crate", "shape": "circle", "position": [-12.6, height + 2.0],
             "size": [0.6], "mass": case["crate_kg"], "material": "wood", "color": "#d2691e"},
        ],
    }
