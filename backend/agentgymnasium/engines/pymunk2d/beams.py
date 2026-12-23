"""Deck beams that hold still until the load on one of their spans is more than it can bear.

Each span is two rigid halves that are fixed in place. When the bending moment (see
``core.structures``) passes the beam's strength, the halves become ordinary falling bodies.
"""

from __future__ import annotations

import math
from collections import deque

import pymunk

from agentgymnasium.core import structures
from agentgymnasium.core.schemas.design import BodySpec, DesignSpec

#: A load counts as its average over this long, so a single hard physics step breaks nothing.
_AVERAGE_S = 0.1
_THICKNESS = 0.05  # radius of the segment, as for any other beam
# Broken pieces pass by the other beams and columns, and still hit cliffs, floor and crate.
_BEAM_FILTER = pymunk.ShapeFilter(group=1)


class _Span:
    def __init__(self, span: structures.Span, beam: BodySpec, first_piece: int, window: int):
        self.span = span
        self.pieces: dict[str, pymunk.Body] = {}
        self.lengths: dict[str, float] = {}
        self.pushes: list[tuple[float, float]] = []
        self.recent: deque[list[tuple[float, float]]] = deque(maxlen=window)
        self.window = window
        self.load = 0.0  # highest share of the strength since the last recorded frame
        self.broken = False
        (ax, ay), (bx, by) = structures.endpoints(beam)
        slope = (by - ay) / (bx - ax) if bx > ax else 0.0
        x0, x1 = span.part
        middle = min(max((span.left + span.right) / 2, x0), x1)
        for offset, (lo, hi) in enumerate(((x0, middle), (middle, x1))):
            piece = f"{beam.id}~{first_piece + offset}"
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            # The given height is the walking surface, flush with the cliff it starts from.
            body.position = (lo + hi) / 2, ay + slope * ((lo + hi) / 2 - ax) - _THICKNESS
            body.angle = math.atan(slope)
            self.pieces[piece] = body
            self.lengths[piece] = math.hypot(hi - lo, slope * (hi - lo))

    def shapes(self, beam: BodySpec) -> list[pymunk.Segment]:
        made = []
        for piece, body in self.pieces.items():
            half = max(self.lengths[piece], 0.01) / 2
            shape = pymunk.Segment(body, (-half, 0.0), (half, 0.0), _THICKNESS)
            shape.friction, shape.elasticity = beam.friction, beam.elasticity
            shape.filter = _BEAM_FILTER
            # The deck goes on at both ends; without this a wheel trips over every seam.
            shape.set_neighbors((-half - 1.0, 0.0), (half + 1.0, 0.0))
            made.append(shape)
        return made

    def step(self) -> dict | None:
        """Take in this step's pushes; the event if the span gave way."""
        if self.broken:
            return None
        reason, moment, where = None, 0.0, None
        if not self.span.held:
            reason = "unsupported"
        elif self.pushes or any(self.recent):
            self.recent.append(self.pushes)
            self.pushes = []
            loads = [(force / self.window, x) for step in self.recent for force, x in step]
            moment = self.span.moment(loads)
            self.load = max(self.load, moment / self.span.type.strength_nm)
            where = loads[-1][1] if loads else None
            if moment > self.span.type.strength_nm:
                reason = "bent"
            elif where is not None and self.span.tips(where):
                reason = "tipped"
        if reason is None:
            return None
        self.broken = True
        self.load = 1.0
        for piece, body in self.pieces.items():
            length = max(self.lengths[piece], 0.01)
            mass = self.span.type.kg_per_m * length
            body.body_type = pymunk.Body.DYNAMIC
            body.mass = mass
            body.moment = pymunk.moment_for_segment(
                mass, (-length / 2, 0.0), (length / 2, 0.0), _THICKNESS
            )
            # Its ends are free now, so they have to touch things again.
            for shape in body.shapes:
                shape.set_neighbors(shape.a, shape.b)
        return {
            "type": "beam_broken",
            "body_id": next(iter(self.pieces)),
            "beam_id": self.span.beam_id,
            "reason": reason,
            "span_m": round(self.span.right - self.span.left, 2),
            "moment_nm": round(moment),
            "strength_nm": round(self.span.type.strength_nm),
            "x": None if where is None else round(where, 2),
        }


class BearingBeams:
    """The deck beams of one simulation. Empty for a challenge whose beams never break."""

    def __init__(self, design: DesignSpec, dt: float):
        self.specs: dict[str, BodySpec] = {}
        self._spans: list[_Span] = []
        self._by_piece: dict[str, _Span] = {}
        self._columns: list[str] = []
        if not structures.bears_load(design):
            return
        window = max(1, round(_AVERAGE_S / dt)) if dt > 0 else 1
        for beam in structures.built_beams(design):
            if structures.is_column(beam):
                self._columns.append(beam.id)
                continue
            self.specs[beam.id] = beam
            for i, span in enumerate(structures.spans(beam, design)):
                made = _Span(span, beam, 2 * i + 1, window)
                self._spans.append(made)
                self._by_piece.update(dict.fromkeys(made.pieces, made))

    @property
    def pieces(self) -> dict[str, tuple[pymunk.Body, float, BodySpec]]:
        """Every piece: its body, its length and the beam it belongs to."""
        return {
            piece: (body, made.lengths[piece], self.specs[made.span.beam_id])
            for made in self._spans
            for piece, body in made.pieces.items()
        }

    def add_to(self, space: pymunk.Space, columns: dict[str, pymunk.Body]) -> None:
        if self._spans:
            space.collision_slop = 0.01  # the default lets the crate sink 10 cm into the deck
        for made in self._spans:
            space.add(*made.pieces.values(), *made.shapes(self.specs[made.span.beam_id]))
        for column in self._columns:
            # Its rounded top ends under the deck instead of poking through it.
            columns[column].position -= (0.0, 2 * _THICKNESS)
            for shape in columns[column].shapes:
                shape.filter = _BEAM_FILTER
            space.reindex_shapes_for_body(columns[column])

    def push(self, piece: str, force: float, x: float) -> None:
        if not self._by_piece[piece].broken:
            self._by_piece[piece].pushes.append((force, x))

    def step(self) -> list[dict]:
        return [event for made in self._spans if (event := made.step()) is not None]

    def take_loads(self) -> dict[str, float]:
        """Highest share of its strength each piece bore since the last call."""
        loads = {}
        for made in self._spans:
            if made.load > 0:
                loads.update(dict.fromkeys(made.pieces, round(min(1.0, made.load), 3)))
            made.load = 0.0
        return loads
