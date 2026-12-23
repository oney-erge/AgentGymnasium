"""Beams that bear load: what they weigh, cost and hold, and what they rest on.

Used only by challenges whose goal sets ``bearing_beams``. The model is the textbook simply
supported beam: each span between two supports bends under its own weight and the load on it,
and breaks when the bending moment exceeds the strength of its type. Columns only carry load
down; they do not buckle. Lengths along a span are horizontal.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from agentgymnasium.core.schemas.design import WORLD_AUTHOR, BodyShape, BodySpec, DesignSpec


@dataclass(frozen=True)
class BeamType:
    label: str
    kg_per_m: float
    strength_nm: float  # bending moment at which it breaks
    cost_per_m: float


BEAM_TYPES = {
    "wood": BeamType("15 x 15 cm timber", kg_per_m=10.0, strength_nm=8_000.0, cost_per_m=100.0),
    "steel": BeamType("HEA 100 steel", kg_per_m=17.0, strength_nm=17_000.0, cost_per_m=300.0),
}
DEFAULT_BEAM = "wood"

#: How far a beam may miss a support and still rest on it, and how far past one a load may stand.
REACH_M = 0.25
#: A single support holds a beam only when the beam lies on it, not when it balances on a point.
_MIN_SEAT_M = 0.5
_COLUMN_TILT = math.radians(15)


def bears_load(design: DesignSpec) -> bool:
    return bool(design.metadata.get("challenge", {}).get("bearing_beams"))


def beam_type(body: BodySpec) -> BeamType:
    return BEAM_TYPES.get(body.material, BEAM_TYPES[DEFAULT_BEAM])


def built_beams(design: DesignSpec) -> list[BodySpec]:
    return [
        b for b in design.bodies
        if b.shape == BodyShape.segment and b.static and b.created_by not in (None, WORLD_AUTHOR)
    ]


def cost(design: DesignSpec) -> float:
    return sum(beam_type(b).cost_per_m * b.size[0] for b in built_beams(design))


def endpoints(body: BodySpec) -> tuple[tuple[float, float], tuple[float, float]]:
    """Both ends of a segment, the left (for a column: the lower) one first."""
    dx = math.cos(body.angle) * body.size[0] / 2
    dy = math.sin(body.angle) * body.size[0] / 2
    x, y = body.position
    ends = ((x - dx, y - dy), (x + dx, y + dy))
    return tuple(sorted(ends, key=lambda p: p[1] if is_column(body) else p[0]))


def is_column(body: BodySpec) -> bool:
    return abs(math.cos(body.angle)) < math.sin(_COLUMN_TILT)


@dataclass(frozen=True)
class Seat:
    """The stretch of a beam that lies on one support (a point for a column)."""

    x0: float
    x1: float


def _ledges(design: DesignSpec) -> list[tuple[float, float, float]]:
    """Tops of the fixed blocks the world placed, as (x0, x1, y)."""
    return [
        (b.position[0] - b.size[0] / 2, b.position[0] + b.size[0] / 2, b.position[1] + b.size[1] / 2)
        for b in design.bodies
        if b.created_by == WORLD_AUTHOR and b.static and not b.sensor and b.shape == BodyShape.box
    ]


def _stands(foot: tuple[float, float], design: DesignSpec) -> bool:
    x, y = foot
    river = design.metadata.get("challenge", {}).get("river")
    in_river = river and river[0] + 0.01 < x < river[1] - 0.01
    on_ground = y <= REACH_M and not in_river
    return on_ground or any(
        x0 <= x <= x1 and abs(y - top) <= REACH_M for x0, x1, top in _ledges(design)
    )


def seats(beam: BodySpec, design: DesignSpec) -> list[Seat]:
    """Everything ``beam`` rests on, from left to right."""
    (ax, ay), (bx, by) = endpoints(beam)

    def y_at(x: float) -> float:
        return ay if bx == ax else ay + (by - ay) * (min(max(x, ax), bx) - ax) / (bx - ax)

    found = []
    for x0, x1, top in _ledges(design):
        lo, hi = max(ax, x0), min(bx, x1)
        if hi < lo - REACH_M:
            continue
        lo, hi = min(max(lo, ax), bx), min(max(hi, ax), bx)
        touching = [x for x in (min(lo, hi), max(lo, hi)) if abs(y_at(x) - top) <= REACH_M]
        if touching:
            found.append(Seat(touching[0], touching[-1]))
    for column in built_beams(design):
        if not is_column(column):
            continue
        foot, (x, y) = endpoints(column)
        if ax - REACH_M <= x <= bx + REACH_M and abs(y_at(x) - y) <= REACH_M and _stands(foot, design):
            x = min(max(x, ax), bx)
            found.append(Seat(x, x))
    return sorted(found, key=lambda s: s.x0)


@dataclass(frozen=True)
class Span:
    """One stretch of a beam that bends on its own, and the part of the beam that goes with it."""

    beam_id: str
    type: BeamType
    left: float  # the two supports
    right: float
    part: tuple[float, float]  # x range of the beam that falls when it breaks
    held: bool = True

    def moment(self, loads: Iterable[tuple[float, float]] = ()) -> float:
        """Largest bending moment (N m) under its own weight plus (force, x) point loads."""
        length = self.right - self.left
        if length <= 0:
            return 0.0
        weight = self.type.kg_per_m * 9.81
        loads = [(f, min(max(x - self.left, 0.0), length)) for f, x in loads]

        def at(x: float) -> float:
            own = weight * x * (length - x) / 2
            return own + sum(f * min(x, a) * (length - max(x, a)) / length for f, a in loads)

        return max(at(x) for x in [length / 2, *(a for _, a in loads)])

    def holds(self, force: float) -> bool:
        """Whether it carries ``force`` in its middle, the worst place."""
        return self.moment([(force, (self.left + self.right) / 2)]) <= self.type.strength_nm

    def tips(self, x: float) -> bool:
        """Whether a load at ``x`` stands on an end that sticks out past the support."""
        return x < self.left - REACH_M or x > self.right + REACH_M


def spans(beam: BodySpec, design: DesignSpec) -> list[Span]:
    """The spans of a deck beam. One that nothing holds comes back as a single unheld span."""
    (ax, _), (bx, _) = endpoints(beam)
    rests = seats(beam, design)
    kind = beam_type(beam)
    if len(rests) < 2:
        middle = (ax + bx) / 2
        lies = bool(rests) and rests[0].x1 - rests[0].x0 >= _MIN_SEAT_M and (
            rests[0].x0 <= middle <= rests[0].x1
        )
        left, right = (rests[0].x0, rests[0].x1) if lies else (ax, bx)
        return [Span(beam.id, kind, left, right, (ax, bx), held=lies)]
    cuts = [ax, *((s.x0 + s.x1) / 2 for s in rests[1:-1]), bx]
    return [
        Span(beam.id, kind, a.x1, b.x0, (cuts[i], cuts[i + 1]))
        for i, (a, b) in enumerate(zip(rests, rests[1:], strict=False))
    ]
