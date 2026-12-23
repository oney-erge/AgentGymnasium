"""Scoring service: derive metrics from a trace and apply a named reward.

The pipeline is:

1. ``compute_metrics`` turns an :class:`EpisodeTrace` (plus the
   :class:`DesignSpec`) into a flat ``dict[str, float]`` of deterministic
   metrics.
2. A named reward function in :data:`REWARDS` maps that metrics dict to a
   ``(score_total, success, summary)`` tuple.
3. ``score_attempt`` ties the two together and produces a
   :class:`ScoreCard`.

All math is defensive: empty frames, missing bodies and designs with no
dynamic bodies must never raise.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from agentgymnasium.core import structures
from agentgymnasium.core.schemas.design import WORLD_AUTHOR, DesignSpec, payload_ids
from agentgymnasium.core.schemas.score import ScoreCard
from agentgymnasium.core.schemas.trace import EpisodeTrace

# y position (in world units) below which the primary body is considered to
# have fallen off / collapsed below the ground line.
_FALL_Y_THRESHOLD = -0.5


def _dynamic_bodies(design: DesignSpec) -> list[str]:
    """Ids of bodies that can actually move (non-static)."""
    return [b.id for b in design.bodies if not b.static]


def _agent_bodies(design: DesignSpec) -> list:
    """Bodies the agent built — excludes seeded world/terrain/task parts.

    Effort metrics (part count, city layout spread/spacing) must credit only what
    the agent placed, not the crate/cliffs/goal markers seeded by the challenge.
    """
    return [b for b in design.bodies if b.created_by != WORLD_AUTHOR]


def _primary_body_id(trace: EpisodeTrace, design: DesignSpec) -> str | None:
    """Pick the body whose horizontal travel we treat as "the result".

    A challenge names it (``goal.subject``: the crate, the creature's torso), so that nothing
    else an agent adds can stand in for it. Without one, the dynamic body that travelled
    furthest in x counts, then the first body present in the trace.
    """
    if not trace.frames:
        return None

    first = trace.frames[0].bodies
    last = trace.frames[-1].bodies
    subject = design.metadata.get("challenge", {}).get("subject")
    if subject is not None:
        return subject if subject in first and subject in last else None
    dynamic = [bid for bid in _dynamic_bodies(design) if bid in first and bid in last]

    if dynamic:
        return max(dynamic, key=lambda bid: abs(last[bid].x - first[bid].x))

    # No dynamic bodies known from the design; use anything in the trace.
    candidates = [bid for bid in first if bid in last]
    if candidates:
        return max(candidates, key=lambda bid: abs(last[bid].x - first[bid].x))
    return None


def _joined_to(design: DesignSpec, start: set[str]) -> set[str]:
    """``start`` plus every body connected to it through joints."""
    found = set(start)
    while True:
        more = {
            other
            for joint in design.joints
            for one, other in ((joint.body_a, joint.body_b), (joint.body_b, joint.body_a))
            if one in found and other not in found
        }
        if not more:
            return found
        found |= more


def rule_violation(design: DesignSpec) -> str | None:
    """Why this design does not count for its challenge (``goal.rules``), or None."""
    challenge = design.metadata.get("challenge", {})
    rules = challenge.get("rules", [])
    if not rules:
        return None
    built = [b for b in design.bodies if b.created_by != WORLD_AUTHOR and not b.sensor]
    moving = {b.id for b in built if not b.static}

    if "no_loose_parts" in rules:
        anchored = _joined_to(design, {b.id for b in design.bodies if b.static})
        loose = sorted(moving - anchored)
        if loose:
            return f"'{loose[0]}' is loose: every moving part has to be joined to a fixed one"

    if "creature_only" in rules:
        creature = _joined_to(design, {challenge.get("subject")})
        fixed = sorted(b.id for b in built if b.static)
        if fixed:
            return f"'{fixed[0]}' is a fixed part: only the creature's own movement counts"
        if any(b.static and b.id in creature for b in design.bodies):
            return "the creature is joined to the scenery"
        loose = sorted(moving - creature)
        if loose:
            return f"'{loose[0]}' is not part of the creature"
        if not any(
            joint.motor_rate and joint.body_a in creature and joint.body_b in creature
            for joint in design.joints
        ):
            return "the creature has no motor"
    return None


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def compute_metrics(trace: EpisodeTrace, design: DesignSpec) -> dict[str, float]:
    """Derive a flat metrics dict from ``trace`` and ``design``.

    Always returns floats and never raises on empty / short traces.

    Energy proxy: total path length travelled by all dynamic bodies summed
    across consecutive frames (Manhattan distance per step). This is a
    deterministic, monotonic stand-in for "effort expended".
    """
    # Part count credits only agent-built bodies (excludes seeded world/terrain).
    agent_bodies = _agent_bodies(design)
    parts_used = float(len(agent_bodies))
    joints = float(len(design.joints))

    all_bins = design.metadata.get("bins", [])
    # A challenge that provides bins is scored on those, and on the balls it dropped.
    bins = [b for b in all_bins if b.get("author") == WORLD_AUTHOR] or all_bins
    challenge = design.metadata.get("challenge", {})
    sortable = payload_ids(design) or _dynamic_bodies(design)
    metrics: dict[str, float] = {
        "parts_used": parts_used,
        "joints": joints,
        "distance_m": 0.0,
        "max_distance_m": 0.0,
        "falls": 0.0,
        "stability": 1.0,
        "energy": 0.0,
        "duration_s": 0.0,
        "spread_area": 0.0,
        "bins_count": float(len(bins)),
        "bins_in_target": 0.0,
        "bins_correct": 0.0,
        # Items to sort: the balls the challenge placed, else every dynamic body.
        "sortable_items": float(len(sortable)),
        # 1.0 when at least one bin declares an accepted class (matching intended).
        "bins_matchable": 1.0 if any(b.get("accepts") for b in bins) else 0.0,
        "reached_goal": 0.0,
        "goal_progress": 0.0,
        "crossed_threshold": 0.0,
        "min_spacing": 0.0,
        "avg_spacing": 0.0,
        "road_count": 0.0,
        "park_count": 0.0,
        "tree_count": 0.0,
        "building_count": 0.0,
        "height_variety": 0.0,
        "overlap_total": 0.0,
    }

    frames = trace.frames
    if not frames:
        # No simulation data: stability is meaningless, report 0.
        metrics["stability"] = 0.0
        return metrics

    metrics["duration_s"] = float(frames[-1].t)

    end_bodies = frames[-1].bodies

    # --- spread_area + livability spacing of the AGENT's placed layout ----------
    # Computed from where the agent placed structures (design positions), so a
    # city scores its intended layout whether the structures are static or fall,
    # and seeded world/terrain parts don't distort it.
    layout = [
        (b.position[0], b.position[1])
        for b in agent_bodies
        if len(b.position) >= 2
    ]
    if len(layout) >= 2:
        xs = [p[0] for p in layout]
        ys = [p[1] for p in layout]
        metrics["spread_area"] = max(0.0, (max(xs) - min(xs)) * (max(ys) - min(ys)))
        # Nearest-neighbour spacing: a livability proxy (well-spaced > clumped).
        nearest = []
        for i, (xi, yi) in enumerate(layout):
            dists = [
                math.hypot(xi - xj, yi - yj) for j, (xj, yj) in enumerate(layout) if j != i
            ]
            if dists:
                nearest.append(min(dists))
        if nearest:
            metrics["min_spacing"] = min(nearest)
            metrics["avg_spacing"] = sum(nearest) / len(nearest)

    # --- city kind variety: did the agent build infra, not just buildings? ------
    # Counted from the agent's OWN bodies only (seeded world backdrop, e.g. the
    # world template's road/trees, is excluded — this credits agent effort).
    kind_counts: dict[str, int] = {}
    for b in agent_bodies:
        if b.kind:
            kind_counts[b.kind] = kind_counts.get(b.kind, 0) + 1
    metrics["road_count"] = float(kind_counts.get("road", 0))
    metrics["park_count"] = float(kind_counts.get("park", 0) + kind_counts.get("plaza", 0))
    metrics["tree_count"] = float(kind_counts.get("tree", 0))
    buildings = [
        b
        for b in agent_bodies
        if b.static and len(b.size) >= 2 and b.kind in (None, "house", "tower", "shop")
    ]
    metrics["building_count"] = float(len(buildings))
    building_heights = [b.size[1] for b in buildings]
    if len(building_heights) >= 2:
        metrics["height_variety"] = max(building_heights) - min(building_heights)

    # --- overlap: BUILDING footprints that overlap each other --------------------
    # A side-view scene reads badly when two "buildings" occupy the same x-range
    # (they visually stack/intersect instead of forming a readable street). Only
    # buildings are checked — a road/park/tree is *supposed* to run along the
    # whole block underneath/beside building frontages, so counting those would
    # penalize a normal, correct city layout instead of a bad one.
    footprints = [
        (
            b.position[0] - (b.size[0] / 2.0 if b.size else 0.25),
            b.position[0] + (b.size[0] / 2.0 if b.size else 0.25),
        )
        for b in agent_bodies
        if len(b.position) >= 1 and b.kind in (None, "house", "tower", "shop")
    ]
    overlap_total = 0.0
    for i in range(len(footprints)):
        a_lo, a_hi = footprints[i]
        for j in range(i + 1, len(footprints)):
            b_lo, b_hi = footprints[j]
            overlap = min(a_hi, b_hi) - max(a_lo, b_lo)
            if overlap > 0:
                overlap_total += overlap
    metrics["overlap_total"] = overlap_total

    # --- bins: containment (bins_in_target) + correct class match (bins_correct) -
    if bins:
        colors = {b.id: b.color for b in design.bodies}
        for bid in set(sortable) or set(end_bodies.keys()):
            body = end_bodies.get(bid)
            if body is None:
                continue
            for bin_ in bins:
                half_w = bin_["width"] / 2.0
                half_h = bin_["height"] / 2.0
                if abs(body.x - bin_["x"]) <= half_w and abs(body.y - bin_["y"]) <= half_h:
                    metrics["bins_in_target"] += 1.0
                    accepts = bin_.get("accepts")
                    if accepts is not None and colors.get(bid) == accepts:
                        metrics["bins_correct"] += 1.0
                    break  # count each dynamic body at most once

    primary = _primary_body_id(trace, design)
    if primary is None:
        metrics["stability"] = 0.0
        return metrics

    # --- distance / max_distance -------------------------------------------------
    start = frames[0].bodies.get(primary)
    final_x = None
    if start is not None:
        start_x = start.x
        xs: list[float] = []
        for f in frames:
            body = f.bodies.get(primary)
            if body is None:
                continue
            xs.append(body.x)
            # A world with a real ground gap (kill_y set) has no floor to land
            # on below it — once the body passes kill_y it is in unbounded free
            # fall and can drift arbitrarily far in x. Stop crediting position
            # there, or a fall would read as "reached the goal"/"crossed the
            # threshold" purely from horizontal drift while plummeting.
            if trace.kill_y is not None and body.y < trace.kill_y:
                break
        if xs:
            final_x = xs[-1]
            metrics["distance_m"] = abs(xs[-1] - start_x)
            metrics["max_distance_m"] = max(abs(x - start_x) for x in xs)

    # --- goal zone / threshold (Bridge, Crawl) -----------------------------------
    if final_x is not None and start is not None:
        goal_x = challenge.get("goal_x")
        if isinstance(goal_x, (int, float)) and goal_x != start_x:
            # Direction-aware: works whether the goal is ahead of or behind start.
            progress = (final_x - start_x) / (goal_x - start_x)
            metrics["goal_progress"] = _clamp01(progress)
            reached = final_x >= goal_x if goal_x > start_x else final_x <= goal_x
            metrics["reached_goal"] = 1.0 if reached else 0.0
        threshold_x = challenge.get("threshold_x")
        if isinstance(threshold_x, (int, float)):
            metrics["crossed_threshold"] = 1.0 if final_x >= threshold_x else 0.0
            if threshold_x > start_x:
                metrics["threshold_progress"] = _clamp01((final_x - start_x) / (threshold_x - start_x))

    # --- falls (count fall events, i.e. transitions below threshold) -------------
    # A world with a real ground gap (Bridge's ravine) carries kill_y — the y
    # below which a body in the gap has fallen in, which is the physically
    # meaningful threshold there. Worlds without a gap fall back to the generic
    # "below ground" threshold.
    fall_threshold = trace.kill_y if trace.kill_y is not None else _FALL_Y_THRESHOLD
    falls = 0
    was_fallen = False
    for f in frames:
        body = f.bodies.get(primary)
        if body is None:
            continue
        fallen = body.y < fall_threshold
        if fallen and not was_fallen:
            falls += 1
        was_fallen = fallen
    metrics["falls"] = float(falls)

    # --- stability (1 - normalized angle oscillation) ----------------------------
    angles = [f.bodies[primary].angle for f in frames if primary in f.bodies]
    if len(angles) >= 2:
        mean = sum(angles) / len(angles)
        variance = sum((a - mean) ** 2 for a in angles) / len(angles)
        # Normalize: a variance of ~1 rad^2 already means very wobbly.
        metrics["stability"] = _clamp01(1.0 - variance)
    else:
        # Fewer than 2 recorded frames means nothing meaningful simulated, so a
        # "perfect 1.0" would falsely credit a degenerate design. Report 0.0,
        # consistent with the no-frames branch above.
        metrics["stability"] = 0.0

    # --- energy proxy: summed per-frame path length of all dynamic bodies --------
    dynamic_ids = _dynamic_bodies(design)
    if not dynamic_ids:
        dynamic_ids = list(frames[0].bodies.keys())
    energy = 0.0
    for prev, cur in zip(frames, frames[1:], strict=False):
        for bid in dynamic_ids:
            pb = prev.bodies.get(bid)
            cb = cur.bodies.get(bid)
            if pb is None or cb is None:
                continue
            energy += abs(cb.x - pb.x) + abs(cb.y - pb.y)
    metrics["energy"] = energy

    return metrics


def _final_city_tick(trace: EpisodeTrace) -> dict:
    """The last `city_tick` event on the trace (CityEngine's economy summary)."""
    for frame in reversed(trace.frames):
        for event in reversed(frame.events):
            if event.get("type") == "city_tick":
                return event
    return {}


def compute_city_metrics(trace: EpisodeTrace, design: DesignSpec) -> dict[str, float]:
    """Derive metrics for a `citysim` trace: zoning, connectivity, and the
    final tick's economy summary (population/budget/pollution/happiness).

    Unlike `compute_metrics` (rigid-body distance/stability/falls), a city has
    no physics outcome to read off frames — CityEngine already computed the
    economy tick-by-tick, so this only reads its final summary and derives
    zoning/connectivity/overlap from the design, per invariant #4 (scoring
    derives from the trace, never re-simulates the engine).
    """
    # Local import: only city-scored runs need the citysim layout helpers.
    from agentgymnasium.engines.citysim import layout

    agent_bodies = _agent_bodies(design)
    roads = [b for b in agent_bodies if layout.zone_of(b.kind) == "road"]
    residential = [b for b in agent_bodies if layout.zone_of(b.kind) == "residential"]
    commercial = [b for b in agent_bodies if layout.zone_of(b.kind) == "commercial"]
    industrial = [b for b in agent_bodies if layout.zone_of(b.kind) == "industrial"]
    civic = [b for b in agent_bodies if layout.zone_of(b.kind) == "civic"]
    green = [b for b in agent_bodies if layout.zone_of(b.kind) == "green"]
    zoned = residential + commercial + industrial

    connected = sum(1 for b in zoned if layout.is_connected(b, roads))
    connectivity_fraction = connected / len(zoned) if zoned else 0.0

    overlap_total = 0.0
    for i in range(len(zoned)):
        for j in range(i + 1, len(zoned)):
            overlap_total += layout.footprint_overlap_2d(zoned[i], zoned[j])

    tick = _final_city_tick(trace)
    return {
        "population": float(tick.get("population", 0.0)),
        "budget": float(tick.get("budget", 0.0)),
        "happiness": float(tick.get("happiness", 0.0)),
        "pollution": float(tick.get("pollution", 0.0)),
        "residential_count": float(len(residential)),
        "commercial_count": float(len(commercial)),
        "industrial_count": float(len(industrial)),
        "civic_count": float(len(civic)),
        "green_count": float(len(green)),
        "road_count": float(len(roads)),
        "zoned_count": float(len(zoned)),
        "connectivity_fraction": connectivity_fraction,
        "overlap_total": overlap_total,
        "parts_used": float(len(agent_bodies)),
    }


# --- reward functions ----------------------------------------------------------
# Each maps a metrics dict to (score_total, success, summary).
def _reward_distance_plus_stability(m: dict[str, float]) -> tuple[float, bool, str]:
    distance = m.get("distance_m", 0.0)
    stability = m.get("stability", 0.0)
    falls = m.get("falls", 0.0)
    score = distance * 10.0 + stability * 20.0 - falls * 5.0
    success = distance >= 3.0 and falls == 0
    summary = (
        f"Travelled {distance:.2f}m with stability {stability:.2f} "
        f"and {int(falls)} fall(s)."
    )
    return score, success, summary


def _reward_bridge_transport(m: dict[str, float]) -> tuple[float, bool, str]:
    """Bridge: carry the crate to the goal zone, stay standing, stay lean.

    Rewards goal progress and reaching the goal, plus stability; penalizes
    falling into the ravine (a real gap in the ground — see the world's
    ground_spans/kill_y) and excessive parts (a bridge should be efficient).
    """
    progress = m.get("goal_progress", 0.0)
    reached = m.get("reached_goal", 0.0)
    stability = m.get("stability", 0.0)
    falls = m.get("falls", 0.0)
    parts = m.get("parts_used", 0.0)
    part_penalty = max(0.0, parts - 12.0) * 2.0
    score = progress * 50.0 + reached * 30.0 + stability * 10.0 - falls * 10.0 - part_penalty
    success = reached >= 1.0 and falls == 0
    goal_time = m.get("goal_time_s")
    fall_time = m.get("first_fall_s")
    outcome = f"Crate reached the goal at {goal_time:.1f} s" if success and goal_time is not None else (
        "Crate reached the goal" if success else f"Crate made {progress:.0%} progress"
    )
    if falls:
        outcome += f". Fell at {fall_time:.2f} s" if fall_time is not None else ". Crate fell"
    else:
        outcome += ". No falls"
    summary = f"{outcome}. {int(parts)} built {'part' if parts == 1 else 'parts'}."
    return score, success, summary


def _reward_load_bridge(m: dict[str, float]) -> tuple[float, bool, str]:
    """Load Bridge: 60 for a crossing that holds, and up to 40 for how little it costs."""
    cost, best = m.get("cost", 0.0), m.get("best_cost", 0.0)
    broken = int(m.get("beams_broken", 0.0))
    success = m.get("reached_goal", 0.0) >= 1.0 and not m.get("falls", 0.0) and not broken
    if success:
        extra = cost / best - 1.0 if best > 0 else 0.0
        score = 60.0 + 40.0 * _clamp01(1.0 - 2.0 * extra)
        outcome = f"Crate crossed. The most loaded beam used {m.get('peak_load', 0.0):.0%} of its strength"
    else:
        score = m.get("carried", 0.0) * 50.0
        outcome = f"The bridge carried the crate {m.get('carried', 0.0):.0%} of the way across"
        if broken:
            outcome += f" and {broken} beam {'span' if broken == 1 else 'spans'} gave way"
    return score, success, f"{outcome}. Cost {cost:,.0f}; the cheapest known is {best:,.0f}."


def _reward_crawl_locomotion(m: dict[str, float]) -> tuple[float, bool, str]:
    """Crawl: get the creature past the line. 100 is the most: going further earns nothing."""
    distance = m.get("distance_m", 0.0)
    progress = m.get("threshold_progress", _clamp01(distance / 10.0))
    crossed = m.get("crossed_threshold", 0.0)
    falls = m.get("falls", 0.0)
    score = max(0.0, progress * 75.0 + crossed * 25.0 - falls * 8.0)
    success = crossed >= 1.0 and falls == 0
    summary = (
        f"Crawled {distance:.2f}m"
        f"{' — crossed the line' if crossed else f' ({progress:.0%} of the way)'}; {int(falls)} fall(s)."
    )
    return score, success, summary


def _reward_sorting_accuracy(m: dict[str, float]) -> tuple[float, bool, str]:
    """Sorter: the share of balls in a bin (in their matching bin, when bins declare one)."""
    bins_count = m.get("bins_count", 0.0)
    total = m.get("sortable_items", 0.0)
    if bins_count <= 0 or total <= 0:
        return 0.0, False, "No bins were placed." if bins_count <= 0 else "No items were available to sort."

    matched = m.get("bins_matchable", 0.0) > 0
    done = m.get("bins_correct" if matched else "bins_in_target", 0.0)
    where = "their matching bin" if matched else "a bin"
    return (
        100.0 * done / total,
        done >= total,
        f"{int(done)}/{int(total)} items finished in {where}.",
    )


def _reward_city_score(m: dict[str, float]) -> tuple[float, bool, str]:
    """Tiny City: more structures, well spread/spaced (livable), stable, and a
    real mix of city infrastructure — not just a row of identical buildings."""
    parts = m.get("parts_used", 0.0)
    building_count = m.get("building_count", 0.0)
    spread_area = m.get("spread_area", 0.0)
    avg_spacing = m.get("avg_spacing", 0.0)
    min_spacing = m.get("min_spacing", 0.0)
    stability = m.get("stability", 0.0)
    road_count = m.get("road_count", 0.0)
    park_count = m.get("park_count", 0.0)
    tree_count = m.get("tree_count", 0.0)
    height_variety = m.get("height_variety", 0.0)
    overlap_total = m.get("overlap_total", 0.0)
    infra_bonus = (
        min(road_count, 2.0) * 6.0
        + min(park_count, 2.0) * 6.0
        + min(tree_count, 4.0) * 2.0
        + min(height_variety, 6.0) * 2.0
    )
    overlap_penalty = overlap_total * 5.0
    # Cap the raw part-count term — a pile of identical boxes shouldn't be able
    # to out-score a smaller, well-composed mix of road/park/trees/buildings.
    score = (
        min(parts, 12.0) * 4.0
        + math.sqrt(max(0.0, spread_area)) * 2.0
        + avg_spacing * 4.0  # livability: well-spaced beats clumped
        + stability * 8.0
        + infra_bonus
        - overlap_penalty
    )
    # Success requires the actual mix the objective asks for (road + park +
    # trees + several buildings), not just "4+ things placed with some gap" —
    # a pile of boxes with no infrastructure used to pass this bar easily.
    success = (
        building_count >= 6
        and road_count >= 1
        and park_count >= 1
        and tree_count >= 2
        and min_spacing >= 1.0
    )
    summary = (
        f"City: {int(building_count)} buildings, {int(road_count)} road, "
        f"{int(park_count)} park, {int(tree_count)} tree "
        f"({int(parts)} parts total), {spread_area:.1f}u² spread, avg spacing "
        f"{avg_spacing:.2f} (min {min_spacing:.2f})"
        + (f", {overlap_total:.1f}u overlap" if overlap_total > 0 else "")
        + "."
    )
    return score, success, summary


def _zone_balance(m: dict[str, float]) -> float:
    """1.0 = perfectly even residential/commercial/industrial split, 0.0 = all one zone."""
    zoned = m.get("residential_count", 0.0) + m.get("commercial_count", 0.0) + m.get(
        "industrial_count", 0.0
    )
    if zoned <= 0.0:
        return 0.0
    shares = [
        m.get("residential_count", 0.0) / zoned,
        m.get("commercial_count", 0.0) / zoned,
        m.get("industrial_count", 0.0) / zoned,
    ]
    return max(0.0, 1.0 - (max(shares) - 1.0 / 3.0))


def _reward_city_planning(m: dict[str, float]) -> tuple[float, bool, str]:
    """Grid City: population + road connectivity + green space − overlap.

    The flagship isometric-city reward — rewards a REAL zoned layout (grown
    population, connected to roads) over a pile of disconnected buildings.
    """
    population = m.get("population", 0.0)
    connectivity = m.get("connectivity_fraction", 0.0)
    green = m.get("green_count", 0.0)
    zoned = m.get("zoned_count", 0.0)
    overlap = m.get("overlap_total", 0.0)
    score = population * 2.0 + connectivity * 40.0 + min(green, 6.0) * 5.0 - overlap * 8.0
    success = population >= 20.0 and connectivity >= 0.6 and zoned >= 4
    summary = (
        f"Population {population:.0f}, {connectivity:.0%} connected to roads, "
        f"{int(green)} green space(s)."
    )
    return score, success, summary


def _reward_boomtown(m: dict[str, float]) -> tuple[float, bool, str]:
    """Boomtown: maximize population growth — connectivity is what feeds it."""
    population = m.get("population", 0.0)
    connectivity = m.get("connectivity_fraction", 0.0)
    score = population * 5.0 + connectivity * 20.0
    success = population >= 40.0
    summary = f"Boomtown: population {population:.0f} ({connectivity:.0%} connected)."
    return score, success, summary


def _reward_budget_city(m: dict[str, float]) -> tuple[float, bool, str]:
    """Budget City: grow the treasury while still building a real zoned city."""
    budget = m.get("budget", 0.0)
    zoned = m.get("zoned_count", 0.0)
    score = budget * 0.1 + zoned * 3.0
    success = budget >= 1500.0 and zoned >= 4
    summary = f"Budget {budget:.0f} with {int(zoned)} zoned structures."
    return score, success, summary


def _reward_balanced_city(m: dict[str, float]) -> tuple[float, bool, str]:
    """Balanced City: even residential/commercial/industrial mix + happiness."""
    balance = _zone_balance(m)
    happiness = m.get("happiness", 0.0)
    green = m.get("green_count", 0.0)
    zoned = m.get("zoned_count", 0.0)
    score = balance * 50.0 + happiness * 30.0 + min(green, 4.0) * 5.0
    success = balance >= 0.7 and happiness >= 0.6 and zoned >= 6
    summary = f"Zone balance {balance:.0%}, happiness {happiness:.0%}."
    return score, success, summary


def _reward_green_capital(m: dict[str, float]) -> tuple[float, bool, str]:
    """Green Capital: grow population while keeping pollution low."""
    pollution = m.get("pollution", 0.0)
    population = m.get("population", 0.0)
    green = m.get("green_count", 0.0)
    score = population * 2.0 + green * 8.0 - pollution * 3.0
    success = pollution <= 5.0 and population >= 15.0
    summary = (
        f"Population {population:.0f}, pollution {pollution:.1f}, "
        f"{int(green)} green space(s)."
    )
    return score, success, summary


def _reward_default(m: dict[str, float]) -> tuple[float, bool, str]:
    distance = m.get("distance_m", 0.0)
    score = distance * 10.0
    success = distance >= 2.0
    summary = f"Default reward: travelled {distance:.2f}m."
    return score, success, summary


# How each reward counts, for an agent that has to work toward it. Keep in step with the
# functions above; ``default`` is only used for runs that have no challenge.
REWARD_RULES = {
    "bridge_transport": (
        "Up to 50 for the crate's progress to the flag, 30 for reaching it and up to 10 for "
        "keeping it level; minus 10 for a fall and 2 per built part over 12. "
        "Success: it arrives without falling."
    ),
    "load_bridge": (
        "60 for a crossing where no beam breaks, plus 40 at the cheapest known cost, falling "
        "steadily to 0 at 1.5 times that cost. Otherwise up to 50 for how far across the valley "
        "the bridge carried the crate. "
        "Success: the crate reaches the flag without falling and every beam holds."
    ),
    "crawl_locomotion": (
        "Up to 75 for progress to the line and 25 for crossing it, minus 8 per fall. "
        "Success: the creature crosses without falling."
    ),
    "sorting_accuracy": (
        "100 times the share of balls that end in their matching bin. Success: all of them."
    ),
    "distance_plus_stability": (
        "10 per metre travelled and up to 20 for stability, minus 5 per fall. "
        "Success: 3 m with no fall."
    ),
    "city_score": (
        "Points for parts, spread, spacing, stability, roads, parks, trees and varied heights, "
        "minus overlap. Success: 6 buildings, a road, a park, 2 trees, all 1 m apart."
    ),
    "city_planning": (
        "2 per resident, up to 40 for buildings connected to roads and 5 per green space "
        "(6 at most), minus 8 per overlap. Success: 20 residents, 60% connected, 4 zoned buildings."
    ),
}

REWARDS: dict[str, Callable[[dict[str, float]], tuple[float, bool, str]]] = {
    "distance_plus_stability": _reward_distance_plus_stability,
    "bridge_transport": _reward_bridge_transport,
    "load_bridge": _reward_load_bridge,
    "crawl_locomotion": _reward_crawl_locomotion,
    "sorting_accuracy": _reward_sorting_accuracy,
    "city_score": _reward_city_score,
    "city_planning": _reward_city_planning,
    "boomtown": _reward_boomtown,
    "budget_city": _reward_budget_city,
    "balanced_city": _reward_balanced_city,
    "green_capital": _reward_green_capital,
    "default": _reward_default,
}

# Rewards scored from a `citysim` (layout/economy) trace rather than a
# physics trace — compute_city_metrics reads zoning/connectivity + the
# final economy tick instead of distance/stability/falls.
_CITY_REWARDS = frozenset(
    {"city_planning", "boomtown", "budget_city", "balanced_city", "green_capital"}
)


# Reference distance below which a stable design is considered "short" for the
# improvement hint. Matches the distance success threshold used by the rewards.
_SHORT_DISTANCE_TARGET = 3.0


def _city_improvement_hint(metrics: dict[str, float], success: bool) -> str:
    """Improvement hint for a citysim (`population` present) metrics dict."""
    if metrics.get("parts_used", 0.0) == 0:
        return "Design was empty — place buildings before simulating."
    if metrics.get("zoned_count", 0.0) == 0:
        return "No zoned structures (house/shop/factory/…) — nothing to grow."
    if metrics.get("connectivity_fraction", 0.0) < 0.5:
        return "Most structures aren't near a road — add roads or move buildings closer."
    if metrics.get("overlap_total", 0.0) > 0:
        return "Buildings overlap — space structures further apart."
    if not success:
        return "Homes near a road bring people. Add some, and check the summary for what is still short."
    return "Solid city — iterate on zoning mix and green space."


def _bridge_evidence(trace: EpisodeTrace, design: DesignSpec) -> dict[str, float]:
    payload = _primary_body_id(trace, design)
    if not payload:
        return {}
    goal = design.metadata.get("challenge", {}).get("goal_x")
    if not isinstance(goal, (float, int)):
        return {}
    evidence: dict[str, float] = {}
    agent_segments = [body for body in _agent_bodies(design) if body.kind == "beam" and body.size]
    by_id = {body.id: body for body in agent_segments}
    deck = None
    for frame in trace.frames:
        position = frame.bodies.get(payload)
        if position is None:
            continue
        if position.y < (trace.kill_y if trace.kill_y is not None else _FALL_Y_THRESHOLD):
            evidence["first_fall_s"] = frame.t
            break
        for event in frame.events:
            if event.get("body_id") != payload:
                continue
            if event["type"] == "goal_reached":
                evidence.setdefault("goal_time_s", frame.t)
            if event["type"] == "payload_supported":
                evidence.update(last_supported_x_m=position.x, last_supported_y_m=position.y)
                deck = by_id.get(event.get("support_id")) or deck
    if deck is not None:
        direction = 1 if goal >= deck.position[0] else -1
        dx = math.cos(deck.angle) * deck.size[0] / 2
        dy = math.sin(deck.angle) * deck.size[0] / 2
        sign = direction if dx >= 0 else -direction
        evidence.update(deck_end_x_m=deck.position[0] + sign * dx, deck_end_y_m=deck.position[1] + sign * dy)
    return evidence


def _broken_beams(trace: EpisodeTrace) -> list[dict]:
    return [e for frame in trace.frames for e in frame.events if e.get("type") == "beam_broken"]


def _load_bridge_evidence(trace: EpisodeTrace, design: DesignSpec) -> dict[str, float]:
    challenge = design.metadata.get("challenge", {})
    left, right = challenge.get("valley", (0.0, 0.0))
    crate = challenge.get("subject")
    carried = [
        f.bodies[crate].x for f in trace.frames
        if crate in f.bodies and f.bodies[crate].y >= (trace.kill_y or 0.0)
        and any(e.get("type") == "payload_supported" for e in f.events)
    ]
    beams = {bid for bid, meta in trace.body_meta.items() if meta.created_by != WORLD_AUTHOR}
    return {
        "cost": structures.cost(design),
        "best_cost": float(challenge.get("best_cost", 0.0)),
        "carried": _clamp01((max(carried, default=left) - left) / (right - left)) if right > left else 0.0,
        "beams_broken": float(len(_broken_beams(trace))),
        "peak_load": max(
            (load for f in trace.frames for bid, load in f.loads.items() if bid in beams), default=0.0
        ),
    }


def _load_bridge_hint(trace: EpisodeTrace, success: bool, cheapest: bool) -> str:
    broken = _broken_beams(trace)
    if success and cheapest:
        return "It holds at the cheapest known cost. Try another task version."
    if success:
        return "It holds. Look for a cheaper mix of spans, columns and steel."
    if not broken:
        return "No beam broke. Follow the crate in the replay and check where it leaves the deck."
    first = broken[0]
    if first["reason"] == "unsupported":
        return f"'{first['beam_id']}' has no support at both ends, so it fell before the crate came."
    if first["reason"] == "tipped":
        return (
            f"'{first['beam_id']}' tipped at x={first['x']:g}: the crate stood past its last support."
        )
    strongest = max(kind.strength_nm for kind in structures.BEAM_TYPES.values())
    stronger = first["strength_nm"] < strongest
    fix = "Shorten that span or use steel." if stronger else "Shorten that span with a column."
    return (
        f"'{first['beam_id']}' broke with the crate at x={first['x']:g}: a span of "
        f"{first['span_m']:g} m took {first['moment_nm'] / 1000:.1f} kN m and holds "
        f"{first['strength_nm'] / 1000:g}. {fix}"
    )


def _improvement_hint(metrics: dict[str, float], reward: str = "", success: bool = False) -> str:
    """Short, deterministic "why it failed / how to improve" derived from metrics."""
    if reward == "sorting_accuracy":
        total = int(metrics.get("sortable_items", 0))
        key = "bins_correct" if metrics.get("bins_matchable") else "bins_in_target"
        correct = int(metrics.get(key, 0))
        if total and correct == total:
            if not metrics.get("bins_matchable"):
                return "All items were contained. Assign accepted colors to measure matching."
            return "Every item ended in the expected bin. Retest the same design under a different condition."
        if not metrics.get("bins_count"):
            return "Place bins for the item classes, then guide each item into its bin."
        return "Follow the ball that missed in the replay and move or tilt the ramp under it."
    if reward == "bridge_transport":
        if success:
            return "Retest the same deck under a different condition to see whether the crossing holds."
        if "first_fall_s" in metrics:
            hint = f"The crate fell at {metrics['first_fall_s']:.2f} s."
            if "last_supported_x_m" in metrics:
                hint += f" Last supported crate position: ({metrics['last_supported_x_m']:.2f}, {metrics['last_supported_y_m']:.2f}) m."
            if "deck_end_x_m" in metrics:
                hint += f" Deck endpoint toward the goal: ({metrics['deck_end_x_m']:.2f}, {metrics['deck_end_y_m']:.2f}) m."
            return hint + " Inspect the transition to the next support."
        return "Follow the crate in the replay and check where its path stops short of the goal."
    if "population" in metrics:
        return _city_improvement_hint(metrics, success)
    parts = metrics.get("parts_used", 0.0)
    falls = metrics.get("falls", 0.0)
    distance = metrics.get("distance_m", 0.0)
    if parts == 0:
        return "Design was empty — add bodies before simulating."
    if falls > 0:
        return (
            f"Structure fell {int(falls)}x — add support or lower the "
            "center of mass."
        )
    if reward == "city_score":
        if success:
            return "A complete small city. More space between the buildings and more parks raise the score."
        return "It needs six buildings at least 1 m apart, a road, a park and two trees."
    if distance < _SHORT_DISTANCE_TARGET:
        return "Stable but short — add propulsion or extend reach."
    return "Solid attempt — iterate on the best design."


TASK_DESCRIPTION_REWARDS = {"bridge_transport", "sorting_accuracy"}


def refresh_task_description(card: ScoreCard) -> ScoreCard:
    """Keep legacy scores and constraint failures while refreshing their descriptions."""
    if card.reward not in TASK_DESCRIPTION_REWARDS or "duration_s" not in card.metrics:
        return card
    _, _, summary = REWARDS[card.reward](card.metrics)
    _, separator, constraint = card.summary.partition(" Constraint failure: ")
    return card.model_copy(update={
        "summary": summary + separator + constraint,
        "improvement_hint": card.improvement_hint if separator else _improvement_hint(card.metrics, card.reward, card.success),
    })


def score_attempt(
    trace: EpisodeTrace | None, design: DesignSpec, reward: str
) -> ScoreCard:
    """Compute metrics and apply the named reward to produce a ScoreCard.

    Unknown reward names fall back to ``default`` (but the ScoreCard records
    ``reward="default"`` so callers can tell). A ``None`` trace yields a zero
    ScoreCard.
    """
    if trace is None:
        no_trace_metrics = {
            "parts_used": float(len(_agent_bodies(design))),
            "bins_count": float(len(design.metadata.get("bins", []))),
            "bins_in_target": 0.0,
            "spread_area": 0.0,
        }
        return ScoreCard(
            score_total=0.0,
            success=False,
            metrics=no_trace_metrics,
            failure_events=(
                [{"type": "empty_design"}] if not design.bodies else []
            ),
            summary="No simulation was run (empty design).",
            reward=reward if reward in REWARDS else "default",
            improvement_hint=_improvement_hint(no_trace_metrics),
        )

    reward_name = reward if reward in REWARDS else "default"
    metrics = (
        compute_city_metrics(trace, design)
        if reward_name in _CITY_REWARDS
        else compute_metrics(trace, design)
    )

    if reward_name == 'bridge_transport':
        metrics.update(_bridge_evidence(trace, design))
    if reward_name == "load_bridge":
        metrics.update(_load_bridge_evidence(trace, design))
    reward_fn = REWARDS[reward_name]
    score_total, success, summary = reward_fn(metrics)

    failure_events: list[dict] = []
    if metrics.get("falls", 0.0) > 0:
        failure_events.append({"type": "fall", "count": int(metrics["falls"])})
    if metrics.get("parts_used", 0.0) == 0:
        failure_events.append({"type": "empty_design"})
    failure_events.extend(_broken_beams(trace))

    hint = (
        _load_bridge_hint(trace, success, metrics.get("cost", 0.0) <= metrics.get("best_cost", 0.0))
        if reward_name == "load_bridge"
        else _improvement_hint(metrics, reward_name, success)
    )
    violation = rule_violation(design)
    if violation:
        score_total, success = 0.0, False
        summary = f"Not counted: {violation}."
        hint = f"Change the design so that it follows the challenge: {violation}."
        failure_events.append({"type": "rule_violation", "detail": violation})

    return ScoreCard(
        score_total=score_total,
        success=success,
        metrics=metrics,
        failure_events=failure_events,
        summary=summary,
        reward=reward_name,
        improvement_hint=hint,
    )
