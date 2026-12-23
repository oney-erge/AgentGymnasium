from __future__ import annotations

from collections.abc import Container

import pymunk

from agentgymnasium.core.schemas.design import BodyShape, DesignSpec
from agentgymnasium.core.schemas.setup import WorldConfig
from agentgymnasium.core.schemas.trace import (
    BodyMeta,
    EpisodeTrace,
    Frame,
    FrameBody,
    JointMeta,
    StaticProp,
    VisualSpec,
    stable_visual_seed,
)
from agentgymnasium.engines.base import EngineAdapter
from agentgymnasium.engines.pymunk2d.beams import BearingBeams
from agentgymnasium.engines.pymunk2d.builder import GROUND_ID, build_space, valid_ground_spans

# Hard cap on physics steps to keep simulations (and tests) fast.
_MAX_STEPS = 6000
# Target output frame rate; we sub-sample physics steps down to ~this rate.
_TARGET_FPS = 30.0


#: Contact force (newtons) shown as full load in a replay: a frame's load is force / LOAD_FULL_N.
LOAD_FULL_N = 400.0
#: Loads under this share of LOAD_FULL_N are not recorded (resting contact, grazes).
_LOAD_SHOWN = 0.03


class Pymunk2DEngine(EngineAdapter):
    name = "pymunk2d"

    def simulate(
        self,
        design: DesignSpec,
        world: WorldConfig,
        duration_seconds: float,
        dt: float = 1 / 60,
    ) -> EpisodeTrace:
        beams = BearingBeams(design, dt)
        space, bodies = build_space(design, world, skip=beams.specs)
        beams.add_to(space, bodies)
        pieces = beams.pieces
        bodies.update({piece: body for piece, (body, _, _) in pieces.items()})

        # Only dynamic (non-static) bodies are recorded per frame.
        dynamic_ids = [*(spec.id for spec in design.bodies if not spec.static), *pieces]

        total_steps = int(duration_seconds / dt)
        total_steps = max(0, min(total_steps, _MAX_STEPS))

        # Record roughly every Nth step to hit ~_TARGET_FPS regardless of dt.
        sim_fps = 1.0 / dt if dt > 0 else _TARGET_FPS
        record_every = max(1, round(sim_fps / _TARGET_FPS))

        trace = EpisodeTrace(
            run_id="",  # filled in by caller / run service
            engine=self.name,
            engine_version=pymunk.version,
            terrain=getattr(world.terrain, "value", str(world.terrain)),
            visual_style=getattr(world.visual_style, "value", str(world.visual_style)),
            visual_seed=world.resolved_visual_seed or 0,
            dt=dt,
            gravity_mps2=float(space.gravity.y),
            kill_y=design.metadata.get("kill_y"),
            world_static=self._build_static(design, world, beams.specs),
            body_meta={
                spec.id: BodyMeta(
                    shape=spec.shape.value
                    if isinstance(spec.shape, BodyShape)
                    else str(spec.shape),
                    size=list(spec.size),
                    color=spec.color,
                    kind=spec.kind,
                    created_by=spec.created_by,
                    visual=VisualSpec(
                        material=spec.material,
                        seed=stable_visual_seed(world.resolved_visual_seed, spec.id),
                        variant=f"v{stable_visual_seed(world.resolved_visual_seed, spec.id) % 4}",
                        label=spec.kind,
                    ),
                )
                for spec in (
                    *(spec for spec in design.bodies if not spec.static),
                    *(
                        beam.model_copy(update={"id": piece, "size": [length]})
                        for piece, (_, length, beam) in pieces.items()
                    ),
                )
            },
            joints=[
                JointMeta(
                    id=joint.id,
                    body_a=joint.body_a,
                    body_b=joint.body_b,
                    type=getattr(joint.type, "value", str(joint.type)),
                    anchor_a=list(joint.anchor_a),
                    anchor_b=list(joint.anchor_b),
                    motor_rate=joint.motor_rate,
                    motor_max_force=joint.motor_max_force,
                    created_by=joint.created_by,
                )
                for joint in design.joints
            ],
        )

        pending_events: list[dict] = []
        goal_x = design.metadata.get("challenge", {}).get("goal_x")
        payload_ids = {b.id for b in design.bodies if not b.static and b.kind == "crate" and goal_x is not None}
        support_contacts: dict[str, str] = {}
        seen_contacts: set[tuple[str, str]] = set()
        stressed_pairs: set[tuple[str, str]] = set()
        body_id_by_object = {id(body): body_id for body_id, body in bodies.items()}
        body_id_by_object[id(space.static_body)] = GROUND_ID

        def touching(arbiter) -> tuple[str, str]:
            """Names of the two bodies, in the arbiter's own order (its normal points a -> b)."""
            # ``arbiter.shapes`` allocates on every read, so read it once per call.
            shape_a, shape_b = arbiter.shapes
            return (
                body_id_by_object.get(id(shape_a.body), GROUND_ID),
                body_id_by_object.get(id(shape_b.body), GROUND_ID),
            )

        def on_contact_started(arbiter, _space, _data) -> bool:
            a, b = touching(arbiter)
            pair = (a, b) if a <= b else (b, a)
            if pair not in seen_contacts and total_steps > 0:
                seen_contacts.add(pair)
                pending_events.append(
                    {
                        "type": "contact_started",
                        "body_a": pair[0],
                        "body_b": pair[1],
                    }
                )
            return True

        # Strongest contact force on each part since the last recorded frame (newtons).
        peak_force: dict[str, float] = {}

        def on_contact_solved(arbiter, _space, _data) -> None:
            # Runs for every contact on every physics step: keep it cheap.
            a, b = touching(arbiter)
            impulse = arbiter.total_impulse.length
            force = impulse / dt if dt > 0 else 0.0
            if pieces and dt > 0:
                for piece, other in ((a, b), (b, a)):
                    if piece in pieces and other in bodies:
                        down = abs(arbiter.total_impulse.y) / dt
                        beams.push(piece, down, bodies[other].position.x)
            first, second = (a, b) if a <= b else (b, a)
            if first != GROUND_ID and force > peak_force.get(first, 0.0):
                peak_force[first] = force
            if second != GROUND_ID and force > peak_force.get(second, 0.0):
                peak_force[second] = force
            # Positive upward impulse on the crate indicates contact that can support it.
            if payload_ids and impulse > 0 and (a in payload_ids or b in payload_ids):
                up = arbiter.normal.y
                if a in payload_ids and -up > 0.25:
                    support_contacts[a] = b
                if b in payload_ids and up > 0.25:
                    support_contacts[b] = a
            if impulse < 40 or total_steps <= 0:
                return
            pair = (first, second)
            if pair in stressed_pairs:
                return
            stressed_pairs.add(pair)
            body_id = next((name for name in pair if name != GROUND_ID), pair[0])
            pending_events.append(
                {
                    "type": "structure_stressed",
                    "body_id": body_id,
                    "level": min(1.0, impulse / 180.0),
                    "impulse": impulse,
                }
            )

        if hasattr(space, "on_collision"):
            space.on_collision(
                None,
                None,
                begin=on_contact_started,
                post_solve=on_contact_solved,
            )
        else:  # pragma: no cover - compatibility with the pymunk 6.9 minimum
            handler = space.add_default_collision_handler()
            handler.begin = on_contact_started
            handler.post_solve = on_contact_solved

        goal_specs = [spec for spec in design.bodies if spec.static and spec.kind == "goal"]
        bins = {
            str(item.get("id")): item
            for item in design.metadata.get("bins", [])
            if isinstance(item, dict) and item.get("id")
        }
        seen_goals: set[tuple[str, str]] = set()
        seen_sorted: set[tuple[str, str]] = set()
        seen_fallen: set[str] = set()

        def state_events() -> list[dict]:
            events: list[dict] = []
            for spec in design.bodies:
                if spec.static:
                    continue
                body = bodies[spec.id]
                x, y = body.position
                for goal in goal_specs:
                    key = (spec.id, goal.id)
                    if key in seen_goals:
                        continue
                    width = goal.size[0] if goal.size else 1.0
                    height = goal.size[1] if len(goal.size) > 1 else width
                    if (
                        abs(x - goal.position[0]) <= width / 2
                        and abs(y - goal.position[1]) <= height / 2
                    ):
                        seen_goals.add(key)
                        events.append(
                            {
                                "type": "goal_reached",
                                "body_id": spec.id,
                                "goal_id": goal.id,
                            }
                        )
                if spec.kind == "ball":
                    for bin_id, bin_meta in bins.items():
                        key = (spec.id, bin_id)
                        if key in seen_sorted:
                            continue
                        bx = float(bin_meta.get("x", 0.0))
                        by = float(bin_meta.get("y", 0.0))
                        width = float(bin_meta.get("width", 1.0))
                        height = float(bin_meta.get("height", 1.0))
                        if abs(x - bx) <= width / 2 and abs(y - by) <= height / 2:
                            seen_sorted.add(key)
                            accepts = str(bin_meta.get("accepts", ""))
                            events.append(
                                {
                                    "type": "object_sorted",
                                    "body_id": spec.id,
                                    "bin_id": bin_id,
                                    "accepted": not accepts
                                    or accepts.lower() in (spec.color or "").lower(),
                                }
                            )
                kill_y = trace.kill_y
                if kill_y is not None and y < float(kill_y) and spec.id not in seen_fallen:
                    seen_fallen.add(spec.id)
                    events.append(
                        {
                            "type": "body_destroyed",
                            "body_id": spec.id,
                            "reason": "fell_below_world",
                        }
                    )
            return events

        initial_events: list[dict] = []
        if total_steps > 0:
            initial_events.extend(
                {
                    "type": "body_created",
                    "body_id": spec.id,
                    "kind": spec.kind or spec.shape.value,
                    "created_by": spec.created_by,
                }
                for spec in design.bodies
                if not spec.static
            )
            for joint in design.joints:
                initial_events.append(
                    {
                        "type": "joint_attached",
                        "joint_id": joint.id,
                        "body_a": joint.body_a,
                        "body_b": joint.body_b,
                    }
                )
                if joint.motor_rate is not None:
                    initial_events.append(
                        {
                            "type": "motor_activated",
                            "joint_id": joint.id,
                            "rate": joint.motor_rate,
                        }
                    )

        def record(step: int, events: list[dict] | None = None) -> None:
            frame_bodies: dict[str, FrameBody] = {}
            for bid in dynamic_ids:
                body = bodies[bid]
                x, y = body.position
                frame_bodies[bid] = FrameBody(x=x, y=y, angle=body.angle)
            loads = {
                bid: round(min(1.0, force / LOAD_FULL_N), 3)
                for bid, force in peak_force.items()
                if force >= _LOAD_SHOWN * LOAD_FULL_N
            }
            # For a beam that can break, the load is the share of its strength in use.
            for piece in pieces:
                loads.pop(piece, None)
            loads.update(beams.take_loads())
            peak_force.clear()
            events = [*(events or []), *(
                {"type": "payload_supported", "body_id": body_id, "support_id": support_id}
                for body_id, support_id in support_contacts.items()
            )]
            support_contacts.clear()
            trace.frames.append(
                Frame(t=step * dt, bodies=frame_bodies, events=events or [], loads=loads)
            )

        # Initial frame at t=0.
        record(0, initial_events)
        last_recorded = 0
        for step in range(1, total_steps + 1):
            space.step(dt)
            pending_events[:0] = beams.step()
            if step % record_every == 0:
                events = pending_events[:16] + state_events()
                pending_events.clear()
                record(step, events)
                last_recorded = step
        # Always record the final state so distance/duration/falls aren't read
        # from a frame up to (record_every - 1) steps stale.
        if total_steps > 0 and last_recorded != total_steps:
            events = pending_events[:16] + state_events()
            pending_events.clear()
            record(total_steps, events)

        return trace

    @staticmethod
    def _build_static(
        design: DesignSpec, world: WorldConfig, moving: Container[str] = ()
    ) -> list[StaticProp]:
        props: list[StaticProp] = []
        map_width = float(world.map_size[0]) if world.map_size else 32.0
        spans = valid_ground_spans(design, map_width)
        for i, (x0, x1) in enumerate(spans):
            props.append(
                StaticProp(
                    id=f"{GROUND_ID}_{i}" if len(spans) > 1 else GROUND_ID,
                    kind="ground",
                    position=[(x0 + x1) / 2.0, 0.0],
                    size=[x1 - x0, 0.2],
                )
            )
        for spec in design.bodies:
            if spec.static and spec.id not in moving:
                shape_name = (
                    spec.shape.value if isinstance(spec.shape, BodyShape) else str(spec.shape)
                )
                props.append(
                    StaticProp(
                        id=spec.id,
                        # Prefer the semantic label so static structures render as
                        # themselves (wall/bin/house) rather than a raw shape.
                        kind=spec.kind or shape_name,
                        position=list(spec.position),
                        size=list(spec.size),
                        angle=spec.angle,
                        color=spec.color,
                        shape=shape_name,
                        created_by=spec.created_by,
                        visual=VisualSpec(
                            material=spec.material,
                            seed=stable_visual_seed(world.resolved_visual_seed, spec.id),
                            variant=f"v{stable_visual_seed(world.resolved_visual_seed, spec.id) % 4}",
                            label=spec.kind,
                        ),
                    )
                )
        return props
