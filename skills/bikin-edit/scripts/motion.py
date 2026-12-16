#!/usr/bin/env python3
"""Acting and ambient motion for rig and coded shots: named moves with the animation principles built in.

A shot's `acting` is a list of beats, `{who, do, at, ...}`; a beat names a move from MOVES. Each move is
planned as eased segments on a character's channels (x, y, rotation, scaleX, scaleY, skewX on the layer's
`-mv` wrapper, rotation on its parts), so the principles are in the plan rather than left to whoever writes
the tweens:

  anticipation      a counter-move before every deliberate action (crouch before a hop, lean back before a
                    walk or an exit)
  squash & stretch  area-preserving scaleX/scaleY on take-offs, landings and takes; a style whose
                    `squash` is 0 (bricks, cut paper) gets a dip and a settle instead
  slow in/slow out  every segment carries an ease; none is linear but constant travel and ambient drift
  arcs              a move that travels in x and y rises and falls on separate eases, a parabola
  follow-through    after each start, stop and landing the secondary parts (tail, ears, hair) swing late
                    and settle; a one-piece sticker drags with skewX instead
  overshoot/settle  a move passes its target by the style's `overshoot` and settles over `settle`
  timing            stepped styles (twos, threes) land every key on the step grid and are exported as
                    held poses; smooth styles as eased tweens
  exaggeration      every amplitude is scaled by the style's `exaggeration` and the beat's `amount`
  staging           one beat at a time per character: a beat that starts inside another waits for it
  secondary action  blinks, idle and mouths come from animate.py's schedule and keep running under moves

The style lock's `visual.animation.motion` holds the numbers: squash (0-0.35), anticipation, settle and hold
(seconds), overshoot (0-0.3), drag (0-1, follow-through strength), exaggeration (0.4-2), ambient (0-1).

`ambient` is the same idea for the place: `{do, what?, at?, amount?}` from AMBIENT gives a plate a slow
drift, a light its flicker, the air its motes, a curtain its sway.

This module is imported by animate.py; it has no CLI.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re

MOVES = {
    "enter": "walks, hops or slides in from `dir` (left, right, top, bottom) to its place; `how`: walk|hop|slide",
    "exit": "leaves towards `dir` after an anticipation; `how`: walk|hop|slide",
    "walk": "walks to `to: {x}` (frame fraction) or by `dx` (frame fraction): steps with a body bob",
    "hop": "jumps in place, or to `to: {x}` / by `dx`: crouch, stretch, arc, landing squash, settle",
    "bounce": "three shrinking hops in place: joy, excitement",
    "take": "a reaction: sinks, pops up stretched and leaning back, holds, settles; amount over 1.5 is a "
            "double take",
    "nod": "nods twice (the head part when the character has one, else a small body tilt)",
    "shake": "shakes its head, or the body sideways, three shrinking swings: no, disbelief",
    "lean": "leans towards `dir` and holds for `hold` seconds: interest, pointing, listening; `stay` keeps it",
    "gesture": "raises an arm part (`part`, default the arm on `dir`) and holds; without arm parts, a lean",
    "turn": "turns to face the other way with a quick squash through the flip",
    "slump": "deflates slowly and stays: sad, tired, defeated",
    "shiver": "trembles in place for `dur` seconds: cold, fear, held-in anger",
    "laugh": "bobs fast, leaning back",
    "pose": "swaps to another cutout pose (`pose`) through a one-step squash pop; `h`, `x`, `y` place the new "
            "pose as a layer is placed (frame fractions) when it is not the same size or spot",
    "rest": "returns every channel to neutral",
}
AMBIENT = {
    "drift": "the plate pushes in a few percent over the shot, so the place breathes behind the cast",
    "flicker": "a warm light flickers at `at: {x, y}` (candle, screen, fire, bad lamp)",
    "motes": "dust or pollen drifts through the air",
    "rays": "soft light shafts fade in and out",
    "steam": "steam or smoke rises from `at: {x, y}`",
    "sway": "`what` (a layer's asset, or `#group` of an SVG plate or cutout) swings gently: curtain, lamp, "
            "branch, sign",
    "float": "`what` bobs up and down: balloon, boat, cloud, floating thing",
    "scroll": "`what` slides slowly sideways: clouds, far traffic, water",
    "pulse": "a glow breathes at `at: {x, y}`: screen light, magic, neon",
}
DIRS = ("left", "right", "top", "bottom", "up", "down")
MOTION_RANGES = {"squash": (0.0, 0.35), "anticipation": (0.0, 0.5), "overshoot": (0.0, 0.3),
                 "settle": (0.05, 0.8), "drag": (0.0, 1.0), "exaggeration": (0.4, 2.0), "hold": (0.05, 1.0),
                 "ambient": (0.0, 1.0)}
MOTION_DEFAULTS = {
    "smooth": {"squash": 0.1, "anticipation": 0.16, "overshoot": 0.1, "settle": 0.28, "drag": 0.6,
               "exaggeration": 1.0, "hold": 0.2, "ambient": 0.6},
    "stepped": {"squash": 0.08, "anticipation": 0.14, "overshoot": 0.08, "settle": 0.18, "drag": 0.5,
                "exaggeration": 1.0, "hold": 0.3, "ambient": 0.5},
}
SECONDARY_ROLES = ("head", "arm", "leg", "secondary")
NEUTRAL = {"x": 0.0, "y": 0.0, "rotation": 0.0, "scaleX": 1.0, "scaleY": 1.0, "skewX": 0.0}
AT_REST = {**NEUTRAL, "scale": 1.0, "opacity": 0.0}  # where a channel sits before anything moves it
ACT_EVERY = 4.0     # a character on screen this long with nothing but idle reads as a cardboard stand
ACT_MIN_SHOT = 1.5  # shots shorter than this need no beat
AMBIENT_MIN_SHOT = 3.0


def motion_numbers(animation: dict | None) -> dict:
    """The lock's visual.animation.motion over the defaults for its timing, each clamped to its range."""
    animation = animation or {}
    base = dict(MOTION_DEFAULTS["smooth" if animation.get("timing", "smooth") == "smooth" else "stepped"])
    given = animation.get("motion") if isinstance(animation.get("motion"), dict) else {}
    for k, (lo, hi) in MOTION_RANGES.items():
        v = given.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            base[k] = min(hi, max(lo, float(v)))
    return base


# ---------------------------------------------------------------- eases (GSAP names)

def _power(n: int, kind: str):
    if kind == "in":
        return lambda t: t ** n
    if kind == "out":
        return lambda t: 1 - (1 - t) ** n
    return lambda t: (2 * t) ** n / 2 if t < 0.5 else 1 - (2 * (1 - t)) ** n / 2


def ease_fn(name: str):
    name = (name or "none").strip()
    if name in ("none", "linear"):
        return lambda t: t
    m = re.fullmatch(r"power([1-4])\.(in|out|inOut)", name)
    if m:
        return _power(int(m.group(1)) + 1, m.group(2))
    m = re.fullmatch(r"sine\.(in|out|inOut)", name)
    if m:
        return {"in": lambda t: 1 - math.cos(t * math.pi / 2), "out": lambda t: math.sin(t * math.pi / 2),
                "inOut": lambda t: -(math.cos(math.pi * t) - 1) / 2}[m.group(1)]
    m = re.fullmatch(r"back\.(in|out)\(([\d.]+)\)", name)
    if m:
        s = float(m.group(2))
        if m.group(1) == "out":
            return lambda t: 1 + (t - 1) ** 2 * ((s + 1) * (t - 1) + s)
        return lambda t: t * t * ((s + 1) * t - s)
    raise ValueError(f"unknown ease {name!r}")


# ---------------------------------------------------------------- planning

class Plan:
    """Segments on (target, prop) channels. A new segment on a channel cuts whatever was still running there."""

    def __init__(self, step: float | None):
        self.step = step  # seconds per held drawing for stepped styles, None for smooth
        self.segs: list[dict] = []
        self.rest: dict[tuple[str, str], float] = {}

    def snap(self, t: float) -> float:
        return round(round(t / self.step) * self.step, 4) if self.step else round(t, 4)

    def span(self, d: float) -> float:
        return round(max(1, round(d / self.step)) * self.step, 4) if self.step else round(d, 4)

    def value(self, target: str, prop: str, t: float) -> float:
        cur = self.rest.get((target, prop), AT_REST.get(prop, 0.0))
        for s in self.segs:
            if s["target"] != target or s["prop"] != prop or s["t0"] > t + 1e-9:
                continue
            if t >= s["t1"] - 1e-9:
                cur = s["v1"]
            else:
                k = ease_fn(s["ease"])((t - s["t0"]) / (s["t1"] - s["t0"]))
                return s["v0"] + (s["v1"] - s["v0"]) * k
        return cur

    def to(self, target: str, prop: str, value: float, t0: float, dur: float, ease: str = "power2.out") -> float:
        t0, dur = self.snap(t0), self.span(dur)
        v0 = self.value(target, prop, t0)
        kept = []
        for s in self.segs:
            if s["target"] == target and s["prop"] == prop and s["t1"] > t0 + 1e-9:
                if s["t0"] >= t0 - 1e-9:
                    continue
                s = {**s, "t1": t0, "v1": round(v0, 4)}
            kept.append(s)
        self.segs = kept
        if abs(value - v0) > 1e-6:
            self.segs.append({"target": target, "prop": prop, "t0": t0, "t1": round(t0 + dur, 4),
                              "v0": round(v0, 4), "v1": round(value, 4), "ease": ease})
        return round(t0 + dur, 4)

    def end(self, target: str | None = None) -> float:
        return max((s["t1"] for s in self.segs if target is None or s["target"] == target or
                    s["target"].startswith(target + "/")), default=0.0)


class Actor:
    """One character layer during a shot: its plan channels, its numbers and what it is made of."""

    def __init__(self, plan: Plan, lid: str, height: float, frame: tuple[float, float], x: float, m: dict,
                 parts: dict | None = None, face: int = 1):
        self.p, self.id, self.H, self.frame, self.x0, self.m = plan, lid, height, frame, x, m
        self.parts = parts or {}  # name -> role (head, arm, leg, secondary)
        self.face = face          # 1 as drawn, -1 after a turn
        self.pose_events: list[dict] = []
        self.notes: list[str] = []

    def of(self, role: str) -> list[str]:
        return [n for n, r in self.parts.items() if r == role]

    def body(self, prop: str, value: float, t: float, dur: float, ease: str = "power2.out") -> float:
        return self.p.to(self.id, prop, value, t, dur, ease)

    def part(self, name: str, value: float, t: float, dur: float, ease: str = "power2.out") -> float:
        return self.p.to(f"{self.id}/{name}", "rotation", value, t, dur, ease)

    def now(self, prop: str, t: float) -> float:
        return self.p.value(self.id, prop, t)

    def squash(self, sy: float, t: float, dur: float, ease: str = "power2.out") -> float:
        """Area-preserving: what the height loses the width gains."""
        sy = max(0.6, min(1.5, sy))
        self.body("scaleX", self.face / sy, t, dur, ease)
        return self.body("scaleY", sy, t, dur, ease)

    def impulse(self, t: float, direction: float, strength: float = 1.0) -> None:
        """Follow-through after a start, stop or landing: secondary parts swing late and settle; a one-piece
        sticker drags with skew on a sideways impulse."""
        drag = self.m["drag"] * strength
        if drag <= 0.01:
            return
        lag, half = 0.07, 0.15
        secondary = self.of("secondary")
        sign = -1.0 if direction > 0 else 1.0
        if secondary:
            a = 20.0 * drag * self.m["exaggeration"]
            for i, name in enumerate(secondary):
                t0 = t + lag + 0.03 * i
                t1 = self.part(name, a * sign, t0, half * 0.8, "power2.out")
                t1 = self.part(name, -0.5 * a * sign, t1, half, "sine.inOut")
                t1 = self.part(name, 0.2 * a * sign, t1, half, "sine.inOut")
                self.part(name, 0.0, t1, half, "sine.inOut")
        elif direction:
            a = 6.0 * drag * self.m["exaggeration"]
            t1 = self.body("skewX", a * sign, t, half * 0.8, "power2.out")
            t1 = self.body("skewX", -0.45 * a * sign, t1, half, "sine.inOut")
            self.body("skewX", 0.0, t1, half, "sine.inOut")


def _dir_sign(beat: dict, default: float = 1.0) -> float:
    d = str(beat.get("dir") or "").lower()
    return -1.0 if d == "left" else 1.0 if d == "right" else default


def _amount(a: Actor, beat: dict) -> float:
    v = beat.get("amount")
    return a.m["exaggeration"] * (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 1.0)


def _dx(a: Actor, beat: dict, t: float) -> float:
    """Sideways travel in px: `to.x` is where the feet end, `dx` how far they go, both in frame widths."""
    to = beat.get("to") if isinstance(beat.get("to"), dict) else {}
    if isinstance(to.get("x"), (int, float)):
        return (float(to["x"]) - a.x0) * a.frame[0] - a.now("x", t)
    if isinstance(beat.get("dx"), (int, float)):
        return float(beat["dx"]) * a.frame[0]
    return 0.0


def _hop(a: Actor, t: float, height: float, dx: float, landing: float = 1.0) -> float:
    m, S = a.m, a.m["squash"]
    ant = max(m["anticipation"], 0.06)
    air = min(0.3, max(0.12, 0.2 * math.sqrt(max(height, 1) / (0.22 * a.H))))
    # anticipation: crouch
    if S > 0:
        t1 = a.squash(1 - 0.8 * S, t, ant, "power2.out")
    else:
        t1 = a.body("y", 0.012 * a.H, t, ant, "power2.out")
        a.body("rotation", -1.5 * (1 if dx >= 0 else -1), t, ant, "power2.out")
    # take-off stretch, rise and fall on separate eases: an arc
    if S > 0:
        a.squash(1 + 0.6 * S, t1, air * 0.5, "power2.out")
    top = a.body("y", -height, t1, air, "power2.out")
    land = a.body("y", 0.0, top, air, "power2.in")
    if dx:
        a.body("x", a.now("x", t1) + dx, t1, 2 * air, "power1.inOut")
        a.impulse(t1, dx, 0.6)
    else:
        a.impulse(t1, 0, 0.6)
    if S > 0:
        a.squash(1.0, top, air * 0.5, "sine.inOut")
        hit = a.squash(1 - S * landing, land, 0.07, "power2.out")
        end = a.squash(1.0, hit, m["settle"], "back.out(2)")
    else:
        a.body("rotation", 0.0, t1, 2 * air, "sine.inOut")
        hit = a.body("y", -0.02 * a.H * landing, land, 0.07, "power2.out")
        end = a.body("y", 0.0, hit, m["settle"], "power2.in")
    a.impulse(land, dx, landing)
    return end


def _travel(a: Actor, t: float, dx: float, how: str, leave: bool = False, brisk: bool = False) -> float:
    """Walk, hop or slide dx px. A walk bobs once per step and leans into the travel. `brisk` (entrances and
    exits, where most of the distance is off screen) caps the steps and lengthens the stride."""
    m, sign = a.m, 1.0 if dx >= 0 else -1.0
    ant = max(m["anticipation"], 0.06)
    if how == "hop":
        n = max(1, round(abs(dx) / (0.6 * a.H)))
        n = min(n, 3) if brisk else n
        end = t
        for _ in range(n):
            end = _hop(a, end, 0.16 * a.H * m["exaggeration"], dx / n, 0.7)
        return end
    # anticipation: lean back against the travel, then go
    t1 = a.body("rotation", -2.5 * sign * m["exaggeration"], t, ant, "power2.out")
    if m["squash"] > 0:
        a.squash(1 - 0.4 * m["squash"], t, ant, "power2.out")
        a.squash(1.0, t1, 0.12, "power2.out")
    if how == "slide":
        dur = max(0.25, min(1.2, abs(dx) / (2.2 * a.H)))
        end = a.body("x", a.now("x", t1) + dx, t1, dur, "power2.in" if leave else "power3.out")
        a.body("rotation", 3.5 * sign, t1, dur * 0.4, "power2.out")
    else:
        steps = max(2, round(abs(dx) / (0.28 * a.H)))
        steps = min(steps, 4) if brisk else steps
        per = a.p.span(0.3)
        dur = steps * per
        end = a.body("x", a.now("x", t1) + dx, t1, dur, "power1.in" if leave else "power1.inOut")
        a.body("rotation", 3.0 * sign, t1, per, "power2.out")
        bob, legs, arms = 0.035 * a.H * m["exaggeration"], a.of("leg"), a.of("arm")
        for i in range(steps):
            ts = t1 + i * per
            up = a.body("y", -bob, ts, per / 2, "power1.out")
            a.body("y", 0.0, up, per / 2, "power1.in")
            swing = 18.0 if i % 2 == 0 else -18.0
            for j, name in enumerate(legs):
                a.part(name, swing if j % 2 == 0 else -swing, ts, per, "sine.inOut")
            for j, name in enumerate(arms):
                a.part(name, (-swing if j % 2 == 0 else swing) * 0.7, ts, per, "sine.inOut")
        for name in legs + arms:
            a.part(name, 0.0, end, 0.14, "power2.out")
    a.impulse(t1, dx, 0.5)
    if leave:
        return end
    # stop: pass upright, come back, and let the loose parts catch up
    back = a.body("rotation", -1.5 * sign * (1 + m["overshoot"] * 4), end, 0.1, "power2.out")
    a.body("rotation", 0.0, back, m["settle"], "sine.inOut")
    a.impulse(end, dx, 1.0)
    return back + m["settle"]


def _offscreen(a: Actor, direction: str) -> tuple[float, float]:
    """(x, y) offset in px that puts the character just outside the frame on that side."""
    w = a.H * 0.9
    if direction == "left":
        return -(a.x0 * a.frame[0] + w), 0.0
    if direction == "top":
        return 0.0, -a.frame[1]
    if direction in ("bottom", "down"):
        return 0.0, a.H * 1.2
    return (1 - a.x0) * a.frame[0] + w, 0.0


def move_enter(a: Actor, beat: dict, t: float) -> float:
    how = beat.get("how") if beat.get("how") in ("walk", "hop", "slide") else "walk"
    x, y = a.now("x", t), a.now("y", t)
    if abs(y) > 1:  # from above or below: drop or rise in, land
        end = a.body("y", 0.0, t, 0.35, "power2.in" if y < 0 else "power3.out")
        if a.m["squash"] > 0:
            hit = a.squash(1 - a.m["squash"], end, 0.07, "power2.out")
            done = a.squash(1.0, hit, a.m["settle"], "back.out(2)")
        else:
            done = end
        a.impulse(end, 0, 1.0)
        return done
    return _travel(a, t, -x, how, brisk=True)


def move_exit(a: Actor, beat: dict, t: float) -> float:
    direction = str(beat.get("dir") or "right").lower()
    how = beat.get("how") if beat.get("how") in ("walk", "hop", "slide") else "walk"
    ox, oy = _offscreen(a, direction)
    if oy:
        ant = a.squash(1 - 0.8 * a.m["squash"], t, max(a.m["anticipation"], 0.06)) if a.m["squash"] > 0 else t
        return a.body("y", oy, ant, 0.35, "power2.in")
    return _travel(a, t, ox - a.now("x", t), how, leave=True, brisk=True)


def move_walk(a: Actor, beat: dict, t: float) -> float:
    dx = _dx(a, beat, t)
    return _travel(a, t, dx, "walk") if abs(dx) > 1 else t


def move_hop(a: Actor, beat: dict, t: float) -> float:
    return _hop(a, t, 0.22 * a.H * _amount(a, beat), _dx(a, beat, t))


def move_bounce(a: Actor, beat: dict, t: float) -> float:
    h, end = 0.18 * a.H * _amount(a, beat), t
    for k in (1.0, 0.6, 0.35):
        end = _hop(a, end, h * k, 0.0, landing=k)
    return end


def move_take(a: Actor, beat: dict, t: float) -> float:
    m, S, amt = a.m, a.m["squash"], _amount(a, beat)
    back = -3.0 * min(amt, 2.0) * a.face
    rounds = 2 if (beat.get("amount") or 1) >= 1.5 else 1
    end = t
    for i in range(rounds):
        k = 1.0 if i == rounds - 1 else 0.5
        ant = max(m["anticipation"], 0.08) * 1.2
        if S > 0:
            t1 = a.squash(1 - 0.9 * S * k, end, ant, "power2.out")
            pop = a.squash(1 + 1.1 * S * min(amt, 1.8) * k, t1, 0.1, "power3.out")
        else:
            t1 = a.body("rotation", 2.0 * a.face, end, ant, "power2.out")
            pop = t1 + a.p.span(0.1)
        a.body("y", -0.04 * a.H * amt * k, t1, 0.1, "power3.out")
        a.body("rotation", back * k, t1, 0.1, "power3.out")
        a.impulse(t1, 0, k)
        end = pop + (m["hold"] if i == rounds - 1 else 0.06)
    if S > 0:
        a.squash(1.0, end, m["settle"], "back.out(1.7)")
    a.body("y", 0.0, end, m["settle"], "power2.inOut")
    return a.body("rotation", 0.0, end, m["settle"] + 0.08, "sine.inOut")


def _swings(a: Actor, target_part: str | None, prop: str, amp: float, t: float, counts: tuple, per: float) -> float:
    end = t
    for k in counts:
        if target_part:
            end = a.part(target_part, amp * k, end, per, "sine.inOut")
        else:
            end = a.body(prop, amp * k, end, per, "sine.inOut")
    return end


def move_nod(a: Actor, beat: dict, t: float) -> float:
    amt, heads = _amount(a, beat), a.of("head")
    if heads:
        return _swings(a, heads[0], "rotation", 10.0 * amt * a.face, t, (-0.3, 1, 0.15, 0.8, 0), 0.13)
    end = _swings(a, None, "rotation", 4.0 * amt * a.face, t, (-0.3, 1, 0.15, 0.8, 0), 0.13)
    _swings(a, None, "y", 0.015 * a.H * amt, t, (0, 1, 0.1, 0.8, 0), 0.13)
    return end


def move_shake(a: Actor, beat: dict, t: float) -> float:
    amt, heads = _amount(a, beat), a.of("head")
    if heads:
        return _swings(a, heads[0], "rotation", 9.0 * amt, t, (1, -0.9, 0.6, -0.4, 0), 0.11)
    x = a.now("x", t)
    end = t
    for k in (1, -0.9, 0.6, -0.4, 0):
        end = a.body("x", x + 0.022 * a.H * amt * k, end, 0.11, "sine.inOut")
    a.impulse(t, 1, 0.5)
    return end


def move_lean(a: Actor, beat: dict, t: float) -> float:
    m, sign, amt = a.m, _dir_sign(beat, a.face), _amount(a, beat)
    angle = 7.0 * amt * sign
    t1 = a.body("rotation", -0.25 * angle, t, max(m["anticipation"], 0.06), "power2.out")
    over = a.body("rotation", angle * (1 + m["overshoot"]), t1, 0.16, "power3.out")
    held = a.body("rotation", angle, over, m["settle"], "sine.inOut")
    a.impulse(t1, sign, 0.6)
    if beat.get("stay"):
        return held
    hold = beat.get("hold") if isinstance(beat.get("hold"), (int, float)) else m["hold"] * 2
    return a.body("rotation", 0.0, held + hold, m["settle"] + 0.1, "power2.inOut")


def move_gesture(a: Actor, beat: dict, t: float) -> float:
    arms = a.of("arm")
    want = beat.get("part")
    name = want if want in a.parts else next((n for n in arms if str(beat.get("dir") or "") and
                                              n.endswith(str(beat["dir"])[0])), arms[0] if arms else None)
    if not name:
        a.notes.append(f"{a.id}: gesture without an arm part became a lean (draw #arm-l / #arm-r with "
                       "data-pivot, or swap to a pose)")
        return move_lean(a, beat, t)
    m, amt = a.m, _amount(a, beat)
    up = -70.0 * min(amt, 1.6) * (1 if name.endswith("r") else -1)
    t1 = a.part(name, -0.12 * up, t, max(m["anticipation"], 0.06), "power2.out")
    over = a.part(name, up * (1 + m["overshoot"]), t1, 0.18, "power3.out")
    held = a.part(name, up, over, m["settle"], "sine.inOut")
    a.body("rotation", 1.5 * (1 if up < 0 else -1), t1, 0.18, "power2.out")
    if beat.get("stay"):
        return held
    hold = beat.get("hold") if isinstance(beat.get("hold"), (int, float)) else m["hold"] * 2.5
    a.body("rotation", 0.0, held + hold, m["settle"], "sine.inOut")
    return a.part(name, 0.0, held + hold, m["settle"] + 0.1, "power2.inOut")


def move_turn(a: Actor, beat: dict, t: float) -> float:
    m = a.m
    ant = max(m["anticipation"], 0.06) * 0.8
    t1 = a.squash(1 - 0.5 * m["squash"], t, ant) if m["squash"] > 0 else a.p.snap(t + ant)
    a.face = -a.face
    a.body("scaleY", 1.04, t1, 0.08, "power2.out")
    end = a.body("scaleX", float(a.face), t1, 0.16, "power2.inOut")
    a.body("scaleY", 1.0, end, m["settle"], "sine.inOut")
    a.impulse(end, a.face, 0.7)
    return end + m["settle"]


def move_slump(a: Actor, beat: dict, t: float) -> float:
    amt = _amount(a, beat)
    drop = max(a.m["squash"], 0.04) * 0.8 * min(amt, 1.6)
    a.body("rotation", 3.0 * a.face * min(amt, 1.6), t, 0.6, "power2.inOut")
    for name in a.of("head"):
        a.part(name, 8.0 * a.face, t + 0.1, 0.6, "power2.inOut")
    return a.squash(1 - drop, t, 0.6, "power2.inOut")


def move_shiver(a: Actor, beat: dict, t: float) -> float:
    dur = beat.get("dur") if isinstance(beat.get("dur"), (int, float)) else 0.6
    per = a.p.span(0.05)
    n = max(4, int(dur / per))
    x, amp = a.now("x", t), 0.012 * a.H * _amount(a, beat)
    end = t
    for i in range(n):
        k = (1 if i % 2 == 0 else -1) * (1 - i / n)
        end = a.body("x", x + amp * k, end, per, "sine.inOut")
    return a.body("x", x, end, per, "sine.inOut")


def move_laugh(a: Actor, beat: dict, t: float) -> float:
    amt, S = _amount(a, beat), a.m["squash"]
    a.body("rotation", -3.0 * a.face * min(amt, 1.6), t, 0.12, "power2.out")
    end = t
    for i in range(4):
        up = a.body("y", -0.03 * a.H * amt * (1 - 0.15 * i), end, 0.07, "power2.out")
        end = a.body("y", 0.0, up, 0.07, "power2.in")
        if S > 0:
            a.squash(1 - 0.4 * S, end, 0.04, "power2.out")
            a.squash(1.0, end + a.p.span(0.04), 0.06, "power2.out")
    a.impulse(t, 0, 0.5)
    return a.body("rotation", 0.0, end, a.m["settle"], "sine.inOut")


def move_pose(a: Actor, beat: dict, t: float) -> float:
    S = max(a.m["squash"], 0.03)
    low = a.squash(1 - 0.5 * S - 0.02, t, 0.06, "power2.in")
    a.pose_events.append({"t": low, "pose": str(beat.get("pose")),
                          **{k: float(beat[k]) for k in ("x", "y", "h") if isinstance(beat.get(k), (int, float))}})
    up = a.squash(1 + 0.4 * S, low, 0.06, "power3.out")
    a.impulse(low, 0, 0.5)
    return a.squash(1.0, up, a.m["settle"], "back.out(1.7)")


def move_rest(a: Actor, beat: dict, t: float) -> float:
    end = t
    for prop, v in NEUTRAL.items():
        if prop in ("x",):
            continue
        end = max(end, a.body(prop, a.face * v if prop == "scaleX" else v, t, a.m["settle"] + 0.1, "power2.inOut"))
    for name in a.parts:
        a.part(name, 0.0, t, a.m["settle"] + 0.1, "power2.inOut")
    return end


BUILDERS = {"enter": move_enter, "exit": move_exit, "walk": move_walk, "hop": move_hop, "bounce": move_bounce,
            "take": move_take, "nod": move_nod, "shake": move_shake, "lean": move_lean, "gesture": move_gesture,
            "turn": move_turn, "slump": move_slump, "shiver": move_shiver, "laugh": move_laugh, "pose": move_pose,
            "rest": move_rest}
PRINCIPLES = {  # what each move puts on screen, for the check and the report
    "enter": ["anticipation", "slow-in-out", "follow-through", "settle"],
    "exit": ["anticipation", "slow-in-out", "follow-through"],
    "walk": ["anticipation", "slow-in-out", "arcs", "follow-through", "settle"],
    "hop": ["anticipation", "squash-stretch", "arcs", "follow-through", "settle"],
    "bounce": ["anticipation", "squash-stretch", "arcs", "follow-through", "settle"],
    "take": ["anticipation", "squash-stretch", "exaggeration", "follow-through", "settle"],
    "nod": ["anticipation", "slow-in-out"], "shake": ["slow-in-out", "follow-through"],
    "lean": ["anticipation", "overshoot", "follow-through", "settle"],
    "gesture": ["anticipation", "overshoot", "settle"], "turn": ["anticipation", "squash-stretch", "follow-through"],
    "slump": ["slow-in-out", "squash-stretch"], "shiver": ["timing"], "laugh": ["squash-stretch", "follow-through"],
    "pose": ["squash-stretch", "follow-through", "settle"], "rest": ["slow-in-out"],
}


def beat_problems(beats, on_screen: list[str], duration: float | None, where: str = "acting") -> list[str]:
    """What is wrong with a shot's `acting` list as data. `on_screen` are the entity ids the shot shows."""
    if not isinstance(beats, list):
        return [f"{where} is a list of beats ({{who, do, at}}), or \"none\" with a reason"]
    out = []
    for i, b in enumerate(beats):
        at = f"{where}[{i}]"
        if not isinstance(b, dict):
            out.append(f"{at} must be an object {{who, do, at}}")
            continue
        if b.get("do") not in MOVES:
            out.append(f"{at}.do {b.get('do')!r} is not a move; one of: {', '.join(MOVES)}")
        who = str(b.get("who") or "").split("#")[0]
        if not who:
            out.append(f"{at}.who names the character (its bible id)")
        elif on_screen and who not in on_screen:
            out.append(f"{at}.who '{who}' is not on screen in this shot ({', '.join(on_screen)})")
        t = b.get("at")
        if not isinstance(t, (int, float)) or isinstance(t, bool) or t < 0:
            out.append(f"{at}.at is the second in the shot the move starts (0 or more)")
        elif duration and t >= duration:
            out.append(f"{at}.at {t:g} s is past the shot's {duration:g} s")
        if b.get("dir") is not None and str(b["dir"]).lower() not in DIRS:
            out.append(f"{at}.dir must be one of {', '.join(DIRS)}")
        if b.get("do") == "pose" and not str(b.get("pose") or "").strip():
            out.append(f"{at}: a pose beat names the cutout to swap to in `pose`")
        if b.get("do") == "walk" and not (isinstance(b.get("to"), dict) or isinstance(b.get("dx"), (int, float))):
            out.append(f"{at}: a walk needs `to: {{x}}` or `dx` (frame fractions)")
    return out


def ambient_problems(items, where: str = "ambient") -> list[str]:
    if not isinstance(items, list):
        return [f"{where} is a list ({{do, what?, at?}}), or \"none\" with a reason"]
    out = []
    for i, b in enumerate(items):
        at = f"{where}[{i}]"
        if not isinstance(b, dict) or b.get("do") not in AMBIENT:
            out.append(f"{at}.do must be one of: {', '.join(AMBIENT)}")
            continue
        if b["do"] in ("sway", "float", "scroll") and not str(b.get("what") or "").strip():
            out.append(f"{at}: {b['do']} names what moves in `what` (a layer's asset, or #group of an SVG)")
        if b["do"] in ("flicker", "steam", "pulse"):
            p = b.get("at")
            if not (isinstance(p, dict) and all(isinstance(p.get(k), (int, float)) for k in ("x", "y"))):
                out.append(f"{at}: {b['do']} needs `at: {{x, y}}` (frame fractions) for where it sits")
    return out


def plan_acting(beats: list[dict], actors: dict[str, Actor], duration: float) -> list[dict]:
    """Plan every beat on its actor, in time order, one at a time per character. Returns the beat records."""
    out, busy = [], {}
    order = sorted(enumerate(beats), key=lambda x: (float(x[1].get("at") or 0), x[0]))
    first = {}
    for i, b in order:
        first.setdefault(str(b.get("who")), b)
    for who, b in first.items():  # a character whose first beat is an entrance starts off screen
        a = actors.get(who)
        if a and b.get("do") == "enter":
            ox, oy = _offscreen(a, str(b.get("dir") or "left").lower())
            a.p.rest[(a.id, "x")], a.p.rest[(a.id, "y")] = ox, oy
    for i, b in order:
        a = actors.get(str(b.get("who")))
        if not a or b.get("do") not in BUILDERS:
            continue
        want = a.p.snap(float(b.get("at") or 0))
        start = max(want, busy.get(a.id, 0.0))
        end = BUILDERS[b["do"]](a, b, start)
        end = max(end, a.p.end(a.id))
        busy[a.id] = min(end, start + 0.05) if b["do"] in ("slump",) else a.p.snap(end - 0.5 * a.m["settle"])
        rec = {"index": i, "who": str(b.get("who")), "layer": a.id, "do": b["do"], "at": want, "start": start,
               "end": round(end, 4), "principles": PRINCIPLES[b["do"]],
               "sha": hashlib.sha256(json.dumps(b, sort_keys=True).encode()).hexdigest()[:8]}
        if start > want + 1e-6:
            rec["delayed_by"] = round(start - want, 4)
        if end > duration + 0.05:
            rec["runs_past_shot_by"] = round(end - duration, 4)
        if b.get("emotion"):
            rec["emotion"] = b["emotion"]
        out.append(rec)
    return out


def coverage(records: list[dict], layer: str, duration: float) -> float:
    """The longest stretch (seconds) a character goes without a beat starting or running."""
    spans = sorted((r["start"], min(r["end"], duration)) for r in records if r["layer"] == layer)
    gap, cursor = 0.0, 0.0
    for s, e in spans:
        gap, cursor = max(gap, s - cursor), max(cursor, e)
    return round(max(gap, duration - cursor), 3)


# ---------------------------------------------------------------- ambient

def plan_ambient(items: list[dict], sid: str, duration: float, frame: tuple[float, float], m: dict,
                 plan: Plan, seed: int, layer_ids: dict[str, str]) -> tuple[list[dict], list[str]]:
    """Ambient motion as segments on plan targets, plus the overlay elements it needs. Target names:
    `plate`, a layer id, `#<overlay id>`, or `group:<svg group id>`."""
    amb, W, H = max(m["ambient"], 0.05), frame[0], frame[1]
    records, html = [], []

    def cycle(target: str, prop: str, lo: float, hi: float, period: float, phase: float = 0.0,
              ease: str = "sine.inOut") -> None:
        half = plan.span(period / 2)
        plan.rest[(target, prop)] = lo
        t, up = phase % half if phase else 0.0, True
        while t < duration:
            t = plan.to(target, prop, hi if up else lo, t, half, ease)
            up = not up

    for i, it in enumerate(items):
        do, rng = it.get("do"), random.Random(f"{seed}:{sid}:amb:{i}")
        amount = float(it["amount"]) if isinstance(it.get("amount"), (int, float)) else 1.0
        k = amb * amount
        what = str(it.get("what") or "")
        target = ("group:" + what[1:]) if what.startswith("#") else layer_ids.get(what, what)
        p = it.get("at") if isinstance(it.get("at"), dict) else {}
        px, py = float(p.get("x", 0.5)) * 100, float(p.get("y", 0.5)) * 100
        oid = f"v-{sid}-amb-{i}"
        front = "z-index:60;" if it.get("front") else "z-index:0;"
        rec = {"index": i, "do": do, "target": target or "plate",
               "sha": hashlib.sha256(json.dumps(it, sort_keys=True).encode()).hexdigest()[:8]}
        if do == "drift":
            rec["target"] = "plate"
            plan.to("plate", "scale", 1 + 0.05 * k, 0.0, duration, "sine.inOut")
        elif do in ("sway", "float", "scroll"):
            if do == "sway":
                a = 2.6 * k * (1.8 if what.startswith("#") else 1.0)
                cycle(target, "rotation", -a, a, rng.uniform(2.8, 3.8), rng.uniform(0, 1.5))
                rec["origin"] = it.get("origin") or "50% 0%"
            elif do == "float":
                a = 0.012 * H * k
                cycle(target, "y", -a, a, rng.uniform(3.0, 4.2), rng.uniform(0, 1.5))
            else:
                sign = -1.0 if str(it.get("dir") or "left").lower() == "left" else 1.0
                plan.to(target, "x", sign * 0.035 * W * k * duration / 4.0, 0.0, duration, "none")
        elif do == "flicker":
            html.append(f'<div id="{oid}" class="rig-ambient" data-layout-ignore style="position:absolute;inset:0;'
                        f'{front}pointer-events:none;mix-blend-mode:soft-light;opacity:0;background:radial-gradient('
                        f'circle at {px:g}% {py:g}%, {it.get("color") or "rgba(255,214,150,.9)"}, transparent 60%)"></div>')
            t, target = 0.0, "#" + oid
            while t < duration:
                t = plan.to(target, "opacity", round(rng.uniform(0.25, 0.75) * min(1.0, k + 0.3), 3), t,
                            rng.uniform(0.07, 0.22), "sine.inOut")
            rec["target"] = target
        elif do == "pulse":
            html.append(f'<div id="{oid}" class="rig-ambient" data-layout-ignore style="position:absolute;inset:0;'
                        f'{front}pointer-events:none;mix-blend-mode:screen;opacity:0;background:radial-gradient('
                        f'circle at {px:g}% {py:g}%, {it.get("color") or "rgba(160,210,255,.75)"}, transparent 45%)"></div>')
            cycle("#" + oid, "opacity", 0.15 * k, min(0.85, 0.6 * k + 0.2), rng.uniform(2.2, 3.2))
            rec["target"] = "#" + oid
        elif do == "rays":
            for j in range(3):
                rid, left = f"{oid}-{j}", 12 + j * 26 + rng.uniform(-5, 5)
                html.append(f'<div id="{rid}" class="rig-ambient" data-layout-ignore style="position:absolute;top:-10%;'
                            f'left:{left:.1f}%;width:{rng.uniform(9, 16):.1f}%;height:130%;{front}pointer-events:none;'
                            'transform:skewX(-18deg);mix-blend-mode:screen;opacity:0;background:linear-gradient(90deg,'
                            'transparent,rgba(255,240,210,.5),transparent)"></div>')
                cycle("#" + rid, "opacity", 0.05, 0.12 + 0.22 * k, rng.uniform(3.0, 4.6), rng.uniform(0, 2))
            rec["target"] = "#" + oid + "-*"
        elif do in ("motes", "steam"):
            n = 10 if do == "motes" else 4
            for j in range(n):
                mid = f"{oid}-{j}"
                if do == "motes":
                    size, x, y = rng.uniform(4, 8), rng.uniform(4, 96), rng.uniform(15, 95)
                    look = f"width:{size:.1f}px;height:{size:.1f}px;border-radius:50%;background:rgba(255,250,235,.8);filter:blur(1px)"
                    rise, side, life = rng.uniform(0.05, 0.12) * H, rng.uniform(-0.03, 0.03) * W, rng.uniform(3.0, 5.0)
                    peak = 0.25 + 0.5 * k
                else:
                    size, x, y = rng.uniform(0.05, 0.08) * H, px + rng.uniform(-1.5, 1.5), py
                    look = (f"width:{size:.0f}px;height:{size:.0f}px;margin:-{size / 2:.0f}px;border-radius:50%;"
                            "background:radial-gradient(circle,rgba(255,255,255,.75),transparent 70%);filter:blur(3px)")
                    rise, side, life = rng.uniform(0.07, 0.11) * H, rng.uniform(-0.015, 0.015) * W, rng.uniform(1.8, 2.6)
                    peak = 0.3 + 0.5 * k
                html.append(f'<div id="{mid}" class="rig-ambient" data-layout-ignore style="position:absolute;'
                            f'left:{x:.1f}%;top:{y:.1f}%;{front}pointer-events:none;opacity:0;{look}"></div>')
                t, target = rng.uniform(0, life), "#" + mid
                while t < duration:
                    plan.rest.setdefault((target, "opacity"), 0.0)
                    go = plan.to(target, "y", 0.0, t, 0.001, "none")  # back to the start while invisible
                    plan.to(target, "x", 0.0, t, 0.001, "none")
                    plan.to(target, "y", -rise, go, life, "sine.out" if do == "steam" else "none")
                    plan.to(target, "x", side, go, life, "sine.inOut")
                    up = plan.to(target, "opacity", peak, go, life * 0.3, "sine.out")
                    plan.to(target, "opacity", 0.0, up + life * 0.2, life * 0.5, "sine.in")
                    t = go + life + rng.uniform(0.1, 0.6)
            rec["target"] = "#" + oid + "-*"
        records.append(rec)
    return records, html


# ---------------------------------------------------------------- export

def _num(v: float) -> str:
    return f"{round(v, 3) + 0.0:g}"


def t_at(t0: float | str, t: float) -> str:
    """A timeline position: a number, or `T0 + t` when the clip start is the fragment's own constant."""
    if isinstance(t0, str):
        return t0 if abs(t) < 1e-9 else f"{t0} + {_num(t)}"
    return _num(t0 + t)


def to_js(segs: list[dict], selectors: dict[str, str], t0: float | str, step: float | None,
          rest: dict | None = None) -> list[str]:
    """GSAP lines at global time. Smooth styles: one fromTo per segment (immediateRender off, so a later
    segment does not paint its start at time 0). Stepped styles: the pose held at every step."""
    lines = []
    for (target, prop), v in sorted((rest or {}).items()):
        sel = selectors.get(target)
        if sel and abs(v - AT_REST.get(prop, 0.0)) > 1e-9:
            lines.append(f'tl.set({json.dumps(sel)}, {{{prop}: {_num(v)}}}, {t_at(t0, 0)});')
    if not step:
        for s in sorted(segs, key=lambda s: (s["t0"], s["target"], s["prop"])):
            sel = selectors.get(s["target"])
            if not sel:
                continue
            lines.append(f'tl.fromTo({json.dumps(sel)}, {{{s["prop"]}: {_num(s["v0"])}}}, {{{s["prop"]}: '
                         f'{_num(s["v1"])}, duration: {_num(s["t1"] - s["t0"])}, ease: "{s["ease"]}", '
                         f'immediateRender: false}}, {t_at(t0, s["t0"])});')
        return lines
    by_target: dict[str, list[dict]] = {}
    for s in segs:
        by_target.setdefault(s["target"], []).append(s)
    for target in sorted(by_target):
        sel = selectors.get(target)
        if not sel:
            continue
        mine = by_target[target]
        props = sorted({s["prop"] for s in mine})
        start, end = min(s["t0"] for s in mine), max(s["t1"] for s in mine)
        last: dict[str, float] = {p: (rest or {}).get((target, p), AT_REST.get(p, 0.0)) for p in props}
        n0, n1 = round(start / step), round(end / step)
        for n in range(n0, n1 + 1):
            t = round(n * step, 4)
            now = {}
            for prop in props:
                cur = None
                for s in sorted((x for x in mine if x["prop"] == prop), key=lambda x: x["t0"]):
                    if t < s["t0"] - 1e-9:
                        break
                    if t >= s["t1"] - 1e-9:
                        cur = s["v1"]
                    else:
                        cur = s["v0"] + (s["v1"] - s["v0"]) * ease_fn(s["ease"])((t - s["t0"]) / (s["t1"] - s["t0"]))
                if cur is not None and (prop not in last or abs(cur - last[prop]) > 5e-4):
                    now[prop] = cur
            if now:
                last.update(now)
                body = ", ".join(f"{p}: {_num(v)}" for p, v in now.items())
                lines.append(f'tl.set({json.dumps(sel)}, {{{body}}}, {t_at(t0, t)});')
    return lines


def linear_tweens(script: str, id_prefix: str = "v-") -> list[dict]:
    """Hand-written moves on rig or coded elements that travel with no ease: `tl.to('#v-…', {x|y: …,
    duration >= 0.3})` with ease none/linear or no ease at all."""
    found = []
    for m in re.finditer(r"tl\.(to|fromTo)\(\s*(['\"])(#" + re.escape(id_prefix) + r"[^'\"]*)\2\s*,(.*?)\)\s*;", script, re.S):
        body = m.group(4)
        if "immediateRender: false" in body:  # this module's own export
            continue
        if not re.search(r"\b(x|y|left|top|xPercent|yPercent)\s*:", body):
            continue
        dur = re.search(r"duration\s*:\s*([\d.]+)", body)
        if not dur or float(dur.group(1)) < 0.3:
            continue
        ease = re.search(r"ease\s*:\s*['\"]([^'\"]+)", body)
        if not ease or ease.group(1) in ("none", "linear"):
            found.append({"target": m.group(3), "duration": float(dur.group(1)),
                          "ease": ease.group(1) if ease else None})
    return found
