#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Animation pass for bikinmotion edits: blinks, idle and mouth swaps, acting and ambient motion.

Deterministic: the same project, seed and inputs give the same schedule, so a re-run
after a note changes only what the note changed. Times are snapped to the style's
timing at the project fps (`twos` = 2-frame steps), because a stepped style that
blinks between its drawings reads as a glitch.

Reads (paths relative to the project):
  board/shotlist.json         fps, shots: id, duration, type, generate.mode, layers
                              (ENTITY/POSE), characters, dialogue, vo, speaker, source
  previz/quote.json           shot modes (rig, still), when present
  shots/selects.json          cut shots are skipped
  style/style-lock.json       visual.animation {timing, easing, secondary, idle, blink,
                              lip_sync, stabilize}; missing -> defaults from
                              visual.frame_treatment.step, with a warning
  bible/refs.json             characters (names) and states; state files are also looked
                              up directly: bible/characters/<id>/cutouts/<pose>.<state>.png
  edit/captions.json          word timings in timeline time (transcribe.py run on the rough
                              cut); edit/captions.words.json is the fallback
  edit/hyperframes/index.html the shot's clip v-<shot> (data-start, data-duration) gives its
                              window in the cut; without it, shot-list order end to end

Subcommands:
  schedule --project DIR [SHOT ...] [--seed N] [--fps N] [--speaker SHOT=ID ...] [--html]
           [--allow-silent]
      writes edit/animation/<shot>.json per shot and prints a summary. Rig shots get, per
      character layer: blinks (every 2.5-5 s, 0.10-0.15 s closed, never in the speaker's
      first 0.3 s of a line), idle (breath: 3-4 s period, 1-2 % scale; sway: 1-2 degrees),
      mouth (open on voiced words, flapping every 0.10-0.14 s inside long words, closed in
      gaps >= 0.12 s, holds >= 0.08 s), and the swap events that realise them (a blink wins
      over an open mouth: there is one image per state). Generated shots get no swaps: their
      motion review and lip-sync route (`lip_sync: model` -> bikin-generate polish).
      Footage shots get the stabilize decision only. Stills get none.
      A speaking rig shot in a swap style with no edit/captions.json would get a closed
      mouth: its schedule is written flagged `incomplete: true`, and the run exits 1 with
      `ok: false` and `missing: ["edit/captions.json"]` (transcribe the rough cut, then
      reschedule). --allow-silent accepts the closed mouth and writes a complete schedule.
      --html also prints what `html` prints.
  html --project DIR [SHOT ...] [--copy-assets]
      refuses (exit 1, `incomplete: [...]`) a schedule flagged incomplete.
      From the written schedules: per character layer, a <div> wrapper (same id and box as
      the assembled <img>, transform-origin at the feet) holding the base pose and its state
      images stacked in that box, plus one GSAP snippet per shot at global timeline time
      (window start + shot time) to paste into the main timeline build before it registers.
      --copy-assets hardlinks or copies the state images into edit/hyperframes/assets/.

Acting and ambient (motion.py holds the moves and what each puts on screen):
  A rig or coded shot's `acting` is a list of beats {who, do, at, dir?, amount?, to?, dx?, how?, hold?,
  stay?, pose?, emotion?} and a rig shot's `ambient` a list {do, what?, at?, amount?, color?, front?};
  edit/acting.json ({shot id: {acting, ambient}}) overrides the shot list, so beats can be retimed to the
  cut without touching the board. `schedule` plans them into the schedule's `motion` (segments on each
  character's `-mv` wrapper and on its SVG parts, by the lock's visual.animation.motion numbers; held
  poses on the step grid for twos and threes). `html` then wraps each acting layer's states in
  <div id="<layer>-mv">, inlines an SVG cutout whose groups carry data-pivot so its parts can swing,
  stacks the poses a `pose` beat swaps to, returns the ambient overlays under `append` ({clip id: [html]},
  to put last inside the clip) and adds the motion to the script under a `// paw-motion: <shot> <beat
  hashes>` line.
  move SHOT --project DIR --who ID --target SELECTOR --height PX [--x 0.5] [--part NAME=SEL[:ROLE]] [--t0 T0]
      the same beats for one character of a coded shot, as calls at `T0 + t` for its fragment.
  check --project DIR
      the edit gate's `motion` check. Fails (exit 1) on a rig or coded shot of 1.5 s or more whose cast has
      no acting (or "none" without acting_reason), a rig shot of 3 s or more without ambient, a beat that
      names nobody on screen, a plan older than its beats, beats missing from the composition (no marker),
      a character held more than 4 s on idle alone, a shot without its strips, and any hand-written tween
      that moves a v-* element for 0.3 s or more with no ease. Lists the strips under `looks`.
  strips --project DIR [SHOT ...] [--cols 6] [--width 420]
      edit/animation/strips/<shot>.jpg: each beat sampled every 0.2 s from the composition, in one
      snapshot launch.

Schedule file edit/animation/<shot>.json:
  {shot, kind: rig|generated|footage|still|coded, fps, timing, step_frames, step_seconds, seed,
   duration, window: {start, end, source}, easing, secondary, characters: [{entity, layer,
   id, pose, states, speaker, blinks: [{start, end}], mouth: [{start, end}], idle}],
   events: [{t, id, show}], lipsync, stabilize, checks, warnings, incomplete, missing,
   motion: {source_sha, numbers, beats: [{who, layer, do, at, start, end, principles, sha}], ambient,
            segs: [{target, prop, t0, t1, v0, v1, ease}], rest, selectors, append, poses, parts, gaps}}
  Times are seconds in shot time, on the step grid.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2. Exit 1 when a
speaking shot has no captions (without --allow-silent), a schedule the html step
needs is missing or incomplete, or `check` finds a problem. An unknown shot id is an error (exit 2).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import footage  # noqa: E402  (sibling script: rig geometry, asset paths, composition parser)
import motion  # noqa: E402  (sibling module: the acting moves and ambient motion)

Fail = footage.Fail
CAPTIONS = "edit/captions.json"
ACTING_OVERRIDE = "edit/acting.json"  # {shot id: {acting, ambient}}: the edit's retimed beats, over the board's
STRIPS = "edit/animation/strips"
COMPOSITION = "edit/hyperframes/index.html"
MARK = "paw-motion:"
TIMING_FRAMES = {"ones": 1, "twos": 2, "threes": 3, "smooth": 1}
STEP_TIMING = {1: "ones", 2: "twos", 3: "threes"}
BLINK_EVERY = (2.5, 5.0)
BLINK_LEN = (0.10, 0.15)
BLINK_FIRST = (0.6, 2.5)
LINE_GUARD = 0.3         # no blink in the speaker's first 0.3 s of a line
LINE_GAP = 0.4           # a pause this long starts a new line
BRIDGE_GAP = 0.12        # shorter gaps between words keep the mouth open
FLAP = (0.10, 0.14)      # open/closed alternation inside a long word
LONG_WORD = 0.28         # words longer than this flap
MIN_HOLD = 0.08          # no mouth state shorter than this
BREATH_PERIOD, BREATH_AMP = (3.0, 4.0), (0.01, 0.02)
SWAY_PERIOD, SWAY_DEG = (3.0, 4.0), (1.0, 2.0)


def read(project: Path, rel: str):
    path = project / rel
    return footage.read_json_file(path) if path.is_file() else None


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


# ---------------------------------------------------------------- inputs

def animation_rules(project: Path) -> tuple[dict, list[str]]:
    lock = read(project, "style/style-lock.json") or {}
    visual = lock.get("visual") if isinstance(lock.get("visual"), dict) else {}
    anim = visual.get("animation") if isinstance(visual.get("animation"), dict) else None
    warnings = []
    if anim is None:
        step = (visual.get("frame_treatment") or {}).get("step") if isinstance(visual.get("frame_treatment"), dict) \
            else None
        anim = {"timing": STEP_TIMING.get(step, "smooth"), "idle": "breath", "blink": "swap", "lip_sync": "swap",
                "stabilize": False}
        warnings.append("style lock has no visual.animation; defaults used (timing from frame_treatment.step, "
                        "breath idle, swap blinks and mouths). Re-lock with bikin-style for this style's rules")
    rules = {"timing": anim.get("timing") if anim.get("timing") in TIMING_FRAMES else "smooth",
             "easing": anim.get("easing"), "secondary": anim.get("secondary") or [],
             "idle": anim.get("idle", "breath"), "blink": anim.get("blink", "swap"),
             "lip_sync": anim.get("lip_sync", "swap"), "stabilize": bool(anim.get("stabilize", False)),
             "notes": anim.get("notes"), "motion": motion.motion_numbers(anim)}
    if not isinstance(anim.get("motion"), dict):
        warnings.append("style lock has no visual.animation.motion; default motion numbers for its timing are "
                        "used. Re-lock with bikin-style for this style's squash, anticipation and drag")
    return rules, warnings


# ---------------------------------------------------------------- acting and ambient

def shot_motion(project: Path, shot: dict) -> dict:
    """The shot's acting and ambient: edit/acting.json over the shot list, since beats move with the cut."""
    over = (read(project, ACTING_OVERRIDE) or {}).get(shot.get("id")) or {}
    get = lambda k: over[k] if k in over else shot.get(k)
    return {"acting": get("acting"), "acting_reason": get("acting_reason"),
            "ambient": get("ambient"), "ambient_reason": get("ambient_reason")}


def character_layers(project: Path, shot: dict, refs: dict) -> list[tuple[int, str, str, dict]]:
    chars = refs.get("characters", {}) if isinstance(refs, dict) else {}
    found = []
    for i, layer in enumerate(shot.get("layers") or []):
        asset = layer.get("asset") if isinstance(layer, dict) else None
        if not (isinstance(asset, str) and "/" in asset):
            continue
        ent, pose = asset.split("/", 1)
        if ent in chars or ent in (shot.get("characters") or []) or (project / "bible/characters" / ent).is_dir():
            found.append((i + 1, ent, pose, layer))
    return found


def cutout_file(project: Path, ent: str, pose: str) -> Path | None:
    for kind in ("characters", "props", "locations"):
        for ext in (".png", ".svg"):
            f = project / "bible" / kind / ent / "cutouts" / f"{pose}{ext}"
            if f.is_file():
                return f
    return None


def svg_parts(path: Path | None) -> dict:
    """Movable groups of an SVG cutout: every element with an id and `data-pivot="x y"` (viewBox units).
    The role is `data-role`, else read from the id: head, arm*, leg*, anything else is secondary."""
    if not path or path.suffix.lower() != ".svg":
        return {}
    parts = {}
    for tag in re.findall(r"<[a-zA-Z][^>]*\bdata-pivot=\"[^\"]*\"[^>]*>", path.read_text(encoding="utf-8-sig")):
        ident, pivot = re.search(r'\bid="([^"]+)"', tag), re.search(r'data-pivot="([^"]*)"', tag).group(1)
        nums = pivot.replace(",", " ").split()
        if not ident or len(nums) != 2:
            continue
        role = re.search(r'data-role="([^"]+)"', tag)
        name = ident.group(1)
        guess = "head" if name.startswith("head") else "arm" if name.startswith(("arm", "hand")) else \
            "leg" if name.startswith(("leg", "foot")) else "secondary"
        parts[name] = {"role": role.group(1) if role and role.group(1) in motion.SECONDARY_ROLES else guess,
                       "pivot": " ".join(nums)}
    return parts


def motion_source(data: dict, rules: dict, duration: float) -> str:
    blob = json.dumps([data.get("acting"), data.get("ambient"), rules["motion"], rules["timing"],
                       round(duration, 3)], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def beat_shas(items) -> list[str]:
    return [hashlib.sha256(json.dumps(b, sort_keys=True).encode()).hexdigest()[:8]
            for b in items if isinstance(b, dict)] if isinstance(items, list) else []


def plan_motion(project: Path, shot: dict, kind: str, duration: float, rules: dict, fps: float, seed: int,
                refs: dict, canvas: tuple[int, int]) -> dict:
    """The shot's acting and ambient as planned segments (rig shots), or just their record (coded shots, whose
    fragment applies them with `animate.py move`)."""
    data = shot_motion(project, shot)
    sid, m = shot["id"], rules["motion"]
    acting = data["acting"] if isinstance(data["acting"], list) else []
    ambient = data["ambient"] if isinstance(data["ambient"], list) else []
    res = {"source_sha": motion_source(data, rules, duration), "numbers": m, "beats": [], "ambient": [],
           "segs": [], "rest": [], "selectors": {}, "append": [], "poses": {}, "parts": {}, "origins": {},
           "inline": [], "gaps": {}, "notes": [], "shas": beat_shas(acting) + beat_shas(ambient)}
    if kind != "rig":
        res["beats"] = [{"index": i, "who": b.get("who"), "do": b.get("do"), "at": b.get("at"), "sha": sha}
                        for i, (b, sha) in enumerate(zip(acting, beat_shas(acting)))]
        return res
    frames = TIMING_FRAMES[rules["timing"]]
    plan = motion.Plan(frames / fps if frames > 1 else None)
    layers = character_layers(project, shot, refs)
    actors, layer_ids = {}, {}
    for n, ent, pose, layer in layers:
        lid = f"v-{sid}-{ent}-{n}"
        parts = svg_parts(cutout_file(project, ent, pose))
        actor = motion.Actor(plan, lid, float(layer["h"]) * canvas[1], canvas, float(layer["x"]), m,
                             {k: v["role"] for k, v in parts.items()})
        actors.setdefault(ent, actor)
        actors[f"{ent}#{n}"] = actor
        res["selectors"][lid] = f"#{lid}-mv"
        for name, part in parts.items():
            res["selectors"][f"{lid}/{name}"] = f'#{lid}-mv [data-part="{name}"]'
            res["parts"].setdefault(lid, {})[name] = part
    for i, layer in enumerate(shot.get("layers") or []):
        if isinstance(layer, dict) and isinstance(layer.get("asset"), str) and "/" in layer["asset"]:
            layer_ids.setdefault(layer["asset"], f"v-{sid}-{layer['asset'].split('/', 1)[0]}-{i + 1}")
    res["beats"] = motion.plan_acting(acting, actors, duration)
    seen = set()
    for n, ent, pose, layer in layers:
        actor = actors[f"{ent}#{n}"]
        if actor.id in seen:
            continue
        seen.add(actor.id)
        res["gaps"][actor.id] = motion.coverage(res["beats"], actor.id, duration)
        res["notes"] += actor.notes
        for ev in actor.pose_events:
            if cutout_file(project, ent, ev["pose"]):
                res["poses"].setdefault(actor.id, []).append(ev)
            else:
                res["notes"].append(f"{sid}: pose beat names {ent}/{ev['pose']}, which has no cutout; the swap "
                                    "is skipped (bikin-bible makes poses)")
        cut = cutout_file(project, ent, pose)
        if acting and cut and cut.suffix.lower() == ".svg" and not res["parts"].get(actor.id) and m["drag"] > 0:
            res["notes"].append(f"{sid}: {ent}/{pose} has no data-pivot groups, so it moves as one piece and "
                                "follow-through is a skew drag; give its tail, ears or hair a data-pivot")
    res["ambient"], res["append"] = motion.plan_ambient(ambient, sid, duration, canvas, m, plan, seed, layer_ids)
    for rec, item in zip(res["ambient"], ambient):
        target = rec["target"]
        if target == "plate":
            res["selectors"]["plate"] = f"#v-{sid}-plate"
        elif target.startswith("group:"):
            res["selectors"][target] = f'#v-{sid} [data-part="{target[6:]}"]'
            res["inline"].append(target[6:])
            res["origins"][target] = item.get("origin") or "50% 0%"
        elif target.startswith("#"):
            pass
        else:
            res["selectors"][target] = f"#{target}"
            if rec.get("origin"):
                res["origins"][target] = rec["origin"]
    for s in plan.segs:
        if s["target"].startswith("#"):
            res["selectors"].setdefault(s["target"], s["target"])
    res["segs"] = plan.segs
    res["rest"] = [[t, p, v] for (t, p), v in sorted(plan.rest.items())]
    res["step"] = plan.step
    return res


def word_timings(project: Path) -> list[tuple[float, float]] | None:
    """Voiced words in timeline time, from edit/captions.json (segments) or captions.words.json."""
    data = read(project, "edit/captions.json")
    words = []
    if isinstance(data, dict):
        for seg in data.get("segments") or []:
            for w in seg.get("words") or []:
                words.append(w)
        if not words and isinstance(data.get("words"), list):
            words = data["words"]
    if not words:
        flat = read(project, "edit/captions.words.json")
        if isinstance(flat, list):
            words = flat
        elif isinstance(flat, dict) and isinstance(flat.get("words"), list):
            words = flat["words"]
    if data is None and not words:
        return None
    found = []
    for w in words:
        try:
            s, e = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if e > s:
            found.append((s, e))
    return sorted(found)


def shot_kind(shot: dict, quoted: dict) -> str:
    sid = shot.get("id")
    mode = quoted.get(sid) or (shot["generate"].get("mode") if isinstance(shot.get("generate"), dict) else None)
    if shot.get("generate") is None and shot.get("source"):
        return "footage"
    if mode == "rig":
        return "rig"
    if mode == "still":
        return "still"
    if mode == "coded":
        return "coded"
    return "generated"


def windows(project: Path, shots: list[dict], cut: dict, fps: float) -> dict:
    """Each shot's [start, end] in the cut: from the composition's v-<shot> clip, else shot-list order."""
    found = {}
    index = project / "edit" / "hyperframes" / "index.html"
    if index.is_file():
        tl = footage.Timeline()
        tl.feed(index.read_text(encoding="utf-8-sig"))
        for c in tl.clips:
            cid = c.get("id") or ""
            start, dur = footage.number(c.get("data-start")), footage.number(c.get("data-duration"))
            if cid.startswith("v-") and start is not None and dur is not None:
                found[cid[2:]] = {"start": start, "end": round(start + dur, 4), "source": "composition"}
    cursor = 0.0
    for shot in shots:
        sid = shot.get("id")
        if sid in cut:
            continue
        dur = float(shot.get("duration") or 0)
        if sid not in found:
            found[sid] = {"start": round(cursor, 4), "end": round(cursor + dur, 4), "source": "shot-list"}
        cursor = round(round((cursor + dur) * fps) / fps, 4)
    return found


def speakers(shot: dict, on_screen: list[str], names: dict, override: str | None) -> list[str]:
    """Who speaks: --speaker, the shot's `speaker`, a NAME: prefix on dialogue or vo, else the one on screen."""
    if override:
        return [override]
    found = []
    sp = shot.get("speaker")
    for s in [sp] if isinstance(sp, str) else sp if isinstance(sp, list) else []:
        if slug(s) not in found:
            found.append(slug(s))
    if not found:
        for field in ("dialogue", "vo"):
            for line in str(shot.get(field) or "").splitlines():
                m = re.match(r"^\s*([^:]{1,40}):", line)
                if not m:
                    continue
                who = slug(re.sub(r"\(.*?\)", "", m.group(1)))
                for cid in on_screen:
                    name = slug(names.get(cid) or cid)
                    if who and who in (cid, name, name.split("-")[0]) and cid not in found:
                        found.append(cid)
    if not found and str(shot.get("dialogue") or "").strip() and len(on_screen) == 1:
        found.append(on_screen[0])
    return found


# ---------------------------------------------------------------- timing

class Grid:
    def __init__(self, fps: float, frames: int):
        self.fps, self.frames = fps, frames
        self.step = frames / fps

    def snap(self, t: float) -> float:
        return round(round(t / self.step) * self.step, 4)

    def ceil(self, t: float) -> float:
        return round(math.ceil(t / self.step - 1e-9) * self.step, 4)

    def ceil_len(self, length: float) -> float:
        return round(max(1, math.ceil(length / self.step - 1e-9)) * self.step, 4)


def union(intervals: list[tuple[float, float]]) -> list[list[float]]:
    merged: list[list[float]] = []
    for s, e in sorted(intervals):
        if e <= s:
            continue
        if merged and s <= merged[-1][1] + 1e-9:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


def mouth_schedule(words: list[tuple[float, float]], duration: float, grid: Grid,
                   rng: random.Random) -> list[list[float]]:
    """Open-mouth intervals in shot time from word timings already mapped to the shot."""
    raw: list[tuple[float, float]] = []
    prev_end = None
    for s, e in words:
        if prev_end is not None and 0 < s - prev_end < BRIDGE_GAP:
            raw.append((prev_end, s))  # a short gap inside speech keeps the mouth open
        if e - s > LONG_WORD:
            t, opening = s, True
            while t < e - 1e-9:
                seg = rng.uniform(*FLAP)
                if opening:
                    raw.append((t, min(t + seg, e)))
                t += seg
                opening = not opening
        else:
            raw.append((s, e))
        prev_end = e if prev_end is None else max(prev_end, e)
    hold = grid.ceil_len(MIN_HOLD)
    end_limit = math.floor(duration / grid.step + 1e-9) * grid.step
    snapped = []
    for s, e in union(raw):
        s2, e2 = grid.snap(s), grid.snap(e)
        if e2 - s2 < hold - 1e-9:
            e2 = grid.snap(s2 + hold)
        snapped.append((s2, min(e2, grid.snap(end_limit))))
    merged = union(snapped)
    closed_ok: list[list[float]] = []
    for s, e in merged:  # a closed moment shorter than the hold flickers: keep the mouth open through it
        if closed_ok and s - closed_ok[-1][1] < hold - 1e-9:
            closed_ok[-1][1] = e
        else:
            closed_ok.append([s, e])
    return [[round(s, 4), round(e, 4)] for s, e in closed_ok if e - s > 1e-9]


def lines_of(words: list[tuple[float, float]]) -> list[float]:
    """Start times of lines: speech after a pause of LINE_GAP or more."""
    starts, prev = [], None
    for s, e in words:
        if prev is None or s - prev >= LINE_GAP:
            starts.append(s)
        prev = e if prev is None else max(prev, e)
    return starts


def blink_schedule(duration: float, grid: Grid, rng: random.Random, line_starts: list[float]) -> list[list[float]]:
    blinks = []
    t = rng.uniform(*BLINK_FIRST)
    while True:
        length = grid.ceil_len(rng.uniform(*BLINK_LEN))
        start = grid.snap(t)
        for ls in line_starts:  # a blink as a line begins reads as a flinch: move it past the guard
            if ls - length < start < ls + LINE_GUARD:
                start = grid.ceil(ls + LINE_GUARD)
        end = grid.snap(start + length)
        if end > duration - grid.step + 1e-9:
            break
        if not blinks or start >= blinks[-1][1]:
            blinks.append([start, end])
        t = max(t, start) + rng.uniform(*BLINK_EVERY)
    return blinks


def idle_motion(kind: str, duration: float, grid: Grid, rng: random.Random) -> dict | None:
    if kind not in ("breath", "sway"):
        return None
    period = rng.uniform(*(BREATH_PERIOD if kind == "breath" else SWAY_PERIOD))
    half = max(grid.step, grid.snap(period / 2))
    amp = rng.uniform(*(BREATH_AMP if kind == "breath" else SWAY_DEG))
    phase = grid.snap(rng.uniform(0, half))
    prop, rest, peak = ("scale", 1.0, round(1 + amp, 4)) if kind == "breath" else ("rotation", round(-amp, 3),
                                                                                    round(amp, 3))
    keys = [{"t": 0.0, prop: rest}] + ([{"t": phase, prop: rest}] if phase > 0 else [])
    t, up = phase, True  # rest until the phase, then rest and peak alternate every half period
    while grid.snap(t + half) <= duration + 1e-9:
        t = grid.snap(t + half)
        keys.append({"t": t, prop: peak if up else rest})
        up = not up
    return {"type": kind, "property": prop, "period": round(2 * half, 4), "amplitude": round(amp, 4),
            "phase": phase, "origin": "50% 100%", "keys": keys,
            "ease": "sine.inOut" if grid.frames == 1 else f"steps({max(1, round(half / grid.step))})"}


def swap_events(lid: str, duration: float, blinks: list, mouth: list) -> list[dict]:
    """State changes for one layer: eyes-closed wins over mouth-open, base otherwise."""
    points = sorted({0.0, *[x for iv in blinks + mouth for x in iv]})
    events, current = [], "base"
    for t in points:
        if t >= duration - 1e-9:
            break
        if any(s <= t < e for s, e in blinks):
            state = "eyes-closed"
        elif any(s <= t < e for s, e in mouth):
            state = "mouth-open"
        else:
            state = "base"
        if state != current:
            events.append({"t": round(t, 4), "id": lid, "show": state})
            current = state
    return events


# ---------------------------------------------------------------- schedule

def state_files(project: Path, ent: str, pose: str, refs: dict) -> list[str]:
    folder = project / "bible" / "characters" / ent / "cutouts"
    found = set((refs.get("characters", {}).get(ent, {}).get("states") or {}).get(pose, []))
    if folder.is_dir():
        for p in folder.glob(f"{pose}.*.png"):
            found.add(p.stem[len(pose) + 1:])
    return sorted(s for s in found if (folder / f"{pose}.{s}.png").is_file())


def schedule_shot(project: Path, shot: dict, kind: str, win: dict, rules: dict, fps: float, seed: int,
                  refs: dict, words: list | None, override: str | None, allow_silent: bool = False,
                  canvas: tuple[int, int] = (1920, 1080)) -> dict:
    sid, dur = shot["id"], float(shot.get("duration") or 0)
    grid = Grid(fps, TIMING_FRAMES[rules["timing"]])
    duration = round(win["end"] - win["start"], 4) if win else dur
    res = {"shot": sid, "kind": kind, "fps": fps, "timing": rules["timing"], "step_frames": grid.frames,
           "step_seconds": round(grid.step, 6), "seed": seed, "duration": duration, "window": win,
           "easing": rules["easing"], "secondary": rules["secondary"], "characters": [], "events": [],
           "lipsync": None, "stabilize": None, "checks": [], "warnings": [], "incomplete": False, "missing": []}
    chars = refs.get("characters", {}) if isinstance(refs, dict) else {}
    names = {cid: e.get("name") or cid for cid, e in chars.items()}
    has_lines = bool(str(shot.get("dialogue") or "").strip() or str(shot.get("vo") or "").strip())

    if kind == "footage":
        res["stabilize"] = {"run": rules["stabilize"], "why": "style lock visual.animation.stabilize"}
        if rules["stabilize"]:
            src = footage.parse_source(shot["source"])[0]
            res["checks"].append(f"stabilize: footage.py stabilize {src} --dest footage/stabilized/"
                                 f"{Path(src).stem}.mp4, then point the clip at it")
        else:
            res["checks"].append("no stabilize: the lock keeps the camera as shot; stabilize only if the user asks")
        return res
    if kind == "still":
        res["checks"].append("still: the camera move only; no swaps")
        return res
    if kind == "coded":
        res["motion"] = plan_motion(project, shot, kind, duration, rules, fps, seed, refs, canvas)
        res["checks"].append("coded: the fragment's own tweens on tl carry the motion; its acting beats come "
                             "from `animate.py move` (one call per character); snapshot the clip at its start, "
                             "middle and end against the board frame; no swaps")
        if has_lines and str(shot.get("dialogue") or "").strip():
            res["checks"].append("speaking coded shot: the fragment animates its own mouth on the caption "
                                 "words (edit/captions.words.json); check the mouth is closed in every pause")
        return res
    if kind == "generated":
        res["checks"].append("compare the select's motion with the board frame and action (footage.py contact): "
                             "identity, screen side, feet on the ground band, no morphing")
        if rules["lip_sync"] == "model" and has_lines and shot.get("characters"):
            res["lipsync"] = {"route": "bikin-generate polish.py (lipsync step)", "done": False}
            res["checks"].append("speaking shot: lip-sync comes from generate's polish; check the polished select")
        elif rules["lip_sync"] == "swap" and str(shot.get("dialogue") or "").strip():
            res["warnings"].append(f"{sid}: generated shot with dialogue in a swap style; its mouth cannot be "
                                   "swapped, so make it a rig shot or lip-sync it with a model")
        return res

    on_screen, layers = [], []
    for i, layer in enumerate(shot.get("layers") or []):
        asset = layer.get("asset") if isinstance(layer, dict) else None
        if not (isinstance(asset, str) and "/" in asset):
            continue
        ent, pose = asset.split("/", 1)
        if ent in chars or ent in (shot.get("characters") or []) or (project / "bible/characters" / ent).is_dir():
            layers.append((i + 1, ent, pose))
            if ent not in on_screen:
                on_screen.append(ent)
    talking = speakers(shot, on_screen, names, override)
    if len(talking) > 1:
        res["warnings"].append(f"{sid}: several speakers ({', '.join(talking)}); captions do not say who says "
                               f"which word, so all mouths go to {talking[0]}; split the shot or pass --speaker")
        talking = talking[:1]
    if has_lines and not talking and str(shot.get("dialogue") or "").strip():
        res["warnings"].append(f"{sid}: dialogue but no speaker on screen is known; add `speaker` to the shot "
                               "or pass --speaker SHOT=ID")
    shot_words = []
    if words is not None and win:
        for s, e in words:
            s2, e2 = max(s, win["start"]), min(e, win["end"])
            if e2 > s2:
                shot_words.append((round(s2 - win["start"], 4), round(e2 - win["start"], 4)))
    elif talking and rules["lip_sync"] == "swap":
        if allow_silent:
            res["warnings"].append(f"{sid}: no edit/captions.json; --allow-silent keeps {', '.join(talking)}'s "
                                   "mouth closed through the line")
        else:
            res["incomplete"] = True
            res["missing"] = [CAPTIONS]
            res["warnings"].append(f"{sid}: {', '.join(talking)} speaks in a swap style but there is no "
                                   f"{CAPTIONS}: the mouth would stay closed. Transcribe the rough cut "
                                   "(transcribe.py run) and reschedule, or pass --allow-silent")
    line_starts = lines_of(shot_words)

    for n, ent, pose in layers:
        lid = f"v-{sid}-{ent}-{n}"
        rng = random.Random(f"{seed}:{sid}:{ent}:{n}")
        states = state_files(project, ent, pose, refs)
        speaking = ent in talking
        entry = {"entity": ent, "layer": n, "id": lid, "pose": pose, "states": states, "speaker": speaking,
                 "blinks": [], "mouth": [], "idle": idle_motion(rules["idle"], duration, grid, rng)}
        if rules["blink"] == "swap":
            if "eyes-closed" in states:
                entry["blinks"] = blink_schedule(duration, grid, rng, line_starts if speaking else [])
            else:
                res["warnings"].append(f"{sid}: {ent}/{pose} has no {pose}.eyes-closed cutout; no blinks "
                                       "(bikin-bible makes state cutouts)")
        if speaking and rules["lip_sync"] == "swap":
            if "mouth-open" not in states:
                res["warnings"].append(f"{sid}: {ent}/{pose} speaks but has no {pose}.mouth-open cutout "
                                       "(bikin-bible makes state cutouts)")
            elif shot_words:
                entry["mouth"] = mouth_schedule(shot_words, duration, grid, rng)
        elif speaking and rules["lip_sync"] == "model":
            res["lipsync"] = {"route": "bikin-generate polish.py (lipsync step)", "done": False}
        res["characters"].append(entry)
        res["events"].extend(swap_events(lid, duration, entry["blinks"], entry["mouth"]))
    res["events"].sort(key=lambda e: (e["t"], e["id"]))
    res["motion"] = plan_motion(project, shot, kind, duration, rules, fps, seed, refs, canvas)
    res["warnings"] += res["motion"]["notes"]
    res["checks"].append("snapshots across the shot: each character on its side, feet on the ground band, "
                         "nothing popping; `animate.py strips` shows each acting beat every 0.2 s")
    return res


def project_canvas(project: Path) -> tuple[int, int]:
    board = read(project, "board/shotlist.json") or {}
    manifest = read(project, "production.json") or {}
    return footage.canvas_size(board.get("aspect") or manifest.get("aspect") or "16:9")


def load(project: Path, fps_arg: float | None):
    board = read(project, "board/shotlist.json")
    shots = board.get("shots") if isinstance(board, dict) else None
    if not isinstance(shots, list) or not shots:
        raise Fail(f"no shots in {project / 'board/shotlist.json'}")
    manifest = read(project, "production.json") or {}
    fps = float(fps_arg or board.get("fps") or manifest.get("fps") or 30)
    sel = read(project, "shots/selects.json") or {}
    quote = read(project, "previz/quote.json") or {}
    quoted = {q.get("id"): q.get("mode") for q in quote.get("shots") or [] if isinstance(q, dict)}
    return shots, fps, sel.get("cut") or {}, quoted


def pick(shots: list[dict], cut: dict, wanted: list[str]) -> list[dict]:
    known = {s.get("id") for s in shots}
    unknown = [w for w in wanted if w not in known]
    if unknown:
        raise Fail(f"no shot {', '.join(unknown)} in the shot list")
    return [s for s in shots if s.get("id") not in cut and (not wanted or s.get("id") in wanted)]


def cmd_schedule(a) -> None:
    project = Path(a.project)
    shots, fps, cut, quoted = load(project, a.fps)
    rules, warnings = animation_rules(project)
    refs = read(project, "bible/refs.json") or {}
    words = word_timings(project)
    wins = windows(project, shots, cut, fps)
    overrides = footage.pairs(a.speaker, "--speaker")
    dest = project / "edit" / "animation"
    canvas = project_canvas(project)
    summary, incomplete = [], []
    for shot in pick(shots, cut, a.shots):
        sid = shot["id"]
        res = schedule_shot(project, shot, shot_kind(shot, quoted), wins.get(sid), rules, fps, a.seed, refs,
                            words, overrides.get(sid), a.allow_silent, canvas)
        footage.write_atomic(dest / f"{sid}.json", json.dumps(res, indent=2, ensure_ascii=False) + "\n")
        if res["incomplete"]:
            incomplete.append(sid)
        summary.append({"shot": sid, "kind": res["kind"], "file": f"edit/animation/{sid}.json",
                        "characters": len(res["characters"]),
                        "blinks": sum(len(c["blinks"]) for c in res["characters"]),
                        "mouth_opens": sum(len(c["mouth"]) for c in res["characters"]),
                        "events": len(res["events"]), "lipsync": res["lipsync"], "stabilize": res["stabilize"],
                        "beats": len((res.get("motion") or {}).get("beats", [])),
                        "ambient": len((res.get("motion") or {}).get("ambient", [])),
                        "incomplete": res["incomplete"], "warnings": res["warnings"]})
    result = {"ok": not incomplete, "seed": a.seed, "fps": fps, "timing": rules["timing"], "rules": rules,
              "warnings": warnings, "shots": summary}
    if incomplete:
        result["incomplete"] = incomplete
        result["missing"] = [CAPTIONS]
        result["reason"] = (f"{', '.join(incomplete)} speak in a swap style but {CAPTIONS} is missing; their "
                            "schedules are written flagged incomplete and `html` refuses them. Transcribe the "
                            "rough cut (transcribe.py run) and reschedule, or pass --allow-silent")
    elif a.html:
        result["html"] = build_html(project, [s["shot"] for s in summary], False)
    footage.out(result, 1 if incomplete else 0)


# ---------------------------------------------------------------- html

def inline_svg(path: Path, prefix: str, attrs: str) -> str:
    """An SVG file as inline markup the timeline can reach into: ids prefixed (several copies share a page),
    every id kept as `data-part`, the root sized by `attrs`."""
    text = path.read_text(encoding="utf-8-sig")
    text = re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->", "", text, flags=re.S).strip()
    m = re.match(r"<svg\b([^>]*)>", text)
    if not m:
        raise Fail(f"{path} has no root <svg>")
    root = re.sub(r'\s(?:width|height|style|class|id)="[^"]*"', "", m.group(1))
    body = text[m.end():]
    body = re.sub(r'\bid="([^"]+)"', lambda x: f'id="{prefix}-{x.group(1)}" data-part="{x.group(1)}"', body)
    body = re.sub(r"url\(#([^)]+)\)", lambda x: f"url(#{prefix}-{x.group(1)})", body)
    body = re.sub(r'((?:xlink:)?href)="#([^"]+)"', lambda x: f'{x.group(1)}="#{prefix}-{x.group(2)}"', body)
    return f"<svg{root} {attrs}>{body}"


def state_rel(base_rel: str, state: str) -> str:
    stem, ext = base_rel.rsplit(".", 1)
    return base_rel if state == "base" else f"{stem}.{state}.{ext}"


def motion_script(sid: str, mo: dict, t0: float | str) -> list[str]:
    """The acting and ambient of one shot as timeline calls, under a marker line the gate looks for."""
    if not (mo.get("segs") or mo.get("rest")):
        return []
    js = [f"// {MARK} {sid} {' '.join(mo['shas'])}"]
    for lid, parts in sorted((mo.get("parts") or {}).items()):
        for name, part in sorted(parts.items()):
            js.append(f'tl.set({json.dumps(mo["selectors"][f"{lid}/{name}"])}, {{svgOrigin: "{part["pivot"]}"}}, '
                      f'{motion.t_at(t0, 0)});')
    for target, origin in sorted((mo.get("origins") or {}).items()):
        if target in mo["selectors"]:
            js.append(f'tl.set({json.dumps(mo["selectors"][target])}, {{transformOrigin: "{origin}"}}, '
                      f'{motion.t_at(t0, 0)});')
    rest = {(t, p): v for t, p, v in mo.get("rest") or []}
    return js + motion.to_js(mo["segs"], mo["selectors"], t0, mo.get("step"), rest)


def build_html(project: Path, wanted: list[str], copy: bool) -> dict:
    shots, fps, cut, quoted = load(project, None)
    width, height = project_canvas(project)
    by_id = {s.get("id"): s for s in shots}
    out_shots, missing, incomplete, placed = [], [], [], {}
    ids = wanted or [s.get("id") for s in pick(shots, cut, [])
                     if (project / "edit" / "animation" / f"{s.get('id')}.json").is_file()]

    def place(rel: str) -> str:
        src = footage.asset_path(rel)
        if copy and (project / rel).is_file():
            placed[src] = footage.place_asset(project, rel, src)
        return src

    for sid in ids:
        path = project / "edit" / "animation" / f"{sid}.json"
        if not path.is_file():
            missing.append(sid)
            continue
        sched = footage.read_json_file(path)
        if sched.get("incomplete"):
            incomplete.append(sid)
            continue
        mo = sched.get("motion") or {}
        if sched.get("kind") != "rig" or not (sched.get("characters") or mo.get("segs")):
            continue
        all_parts = footage.rig_parts(project, by_id[sid], width, height)[0]
        parts = {p["id"]: p for p in all_parts}
        t0 = float((sched.get("window") or {}).get("start") or 0)
        replace, js = {}, [f"// bikinmotion animation pass: {sid} (clip starts at {t0:g} s, seed {sched['seed']}, "
                           f"{sched['timing']})"]
        for ch in sched["characters"]:
            part = parts.get(ch["id"])
            if not part:
                continue
            lid = ch["id"]
            style, flip = part["style"], ""
            for f in (";transform:scaleX(-1)", ";transform:translateX(-50%) scaleX(-1)",
                      ";transform:translateX(-50%)"):
                if style.endswith(f):
                    style, flip = style[: -len(f)], f
            flipped = "scaleX(-1)" in flip
            img_t = "transform:scaleX(-1);" if flipped else ""
            if "translateX" in flip:
                style += ";transform:translateX(-50%)"
            shown = {e["show"] for e in sched["events"] if e["id"] == lid}
            states = ["base"] + [s for s in ch["states"] if s in shown]
            moves = any(s["target"] == lid or s["target"].startswith(lid + "/") for s in mo.get("segs", [])) or \
                any(t == lid for t, _p, _v in mo.get("rest") or [])
            svg_parts_here = (mo.get("parts") or {}).get(lid)
            pose_events = (mo.get("poses") or {}).get(lid) or []
            lines = [f'<div id="{lid}" class="rig-layer" data-asset="{part.get("asset", "")}" '
                     f'style="{style};transform-origin:50% 100%">']
            pad = "  "
            if moves:
                # a character that walks in or out is meant to leave its box; the layout audit should not flag it
                leaves = any(b["layer"] == lid and b["do"] in ("enter", "exit") for b in mo.get("beats", []))
                lines.append(f'  <div id="{lid}-mv" class="rig-move"{" data-layout-ignore" if leaves else ""} '
                             'style="position:absolute;inset:0;transform-origin:50% 100%">')
                pad = "    "
            ent = part.get("asset", "/").split("/", 1)[0]
            poses = [None] + [p for p in dict.fromkeys(e["pose"] for e in pose_events)]
            pose_states: dict = {}
            placing = {e["pose"]: e for e in pose_events}
            layer = (by_id[sid].get("layers") or [])[ch["layer"] - 1]
            for pose in poses:
                base_rel = part["file"] if pose is None else str(cutout_file(project, ent, pose).relative_to(project))
                own = states if pose is None else ["base"] + [
                    st for st in states[1:] if (project / state_rel(base_rel, st)).is_file()]
                pose_states[pose] = own
                for st in own:
                    rel = state_rel(base_rel, st)
                    vis = "" if (st == "base" and pose is None) else "opacity:0;visibility:hidden;"
                    tag = f'data-state="{st}"' + (f' data-pose="{pose or "base"}"' if pose_events else "")
                    if pose is None:
                        box = "position:absolute;left:0;top:0;width:100%;height:100%;"
                    else:  # another pose stands on the same feet unless the beat places it (x, y, h as a layer)
                        at = placing[pose]
                        dx = (at.get("x", layer["x"]) - layer["x"]) * width
                        up = (layer["y"] - at.get("y", layer["y"])) * height
                        tall = at.get("h", layer["h"]) / layer["h"] * 100
                        box = (f"position:absolute;left:calc(50% + {dx:.1f}px);bottom:{up:.1f}px;"
                               f"height:{tall:.2f}%;width:auto;")
                    tr = img_t if pose is None else \
                        f"transform:translateX(-50%){' scaleX(-1)' if flipped else ''};"
                    if svg_parts_here and rel.endswith(".svg") and (project / rel).is_file():
                        lines.append(pad + inline_svg(project / rel, f"{lid}-{pose or 'base'}-{st}",
                                                      f'class="rig-state" {tag} style="{box}overflow:visible;{vis}{tr}"'))
                    else:
                        lines.append(f'{pad}<img class="rig-state" {tag} src="{place(rel)}" style="{box}{vis}{tr}">')
            if moves:
                lines.append("  </div>")
            lines.append("</div>")
            replace[lid] = "\n".join(lines)
            if pose_events:
                sel = f'#{lid} [data-pose="%s"][data-state="%s"]'
                marks = sorted([(e["t"], "state", e["show"]) for e in sched["events"] if e["id"] == lid] +
                               [(e["t"], "pose", e["pose"]) for e in pose_events])
                pose, state, visible = None, "base", (None, "base")
                for t, what, value in marks:
                    pose, state = (value, state) if what == "pose" else (pose, value)
                    now = (pose, state if state in pose_states[pose] else "base")
                    if now != visible:
                        at = round(t0 + t, 4)
                        js.append(f'tl.set(\'{sel % (visible[0] or "base", visible[1])}\', {{autoAlpha: 0}}, {at});')
                        js.append(f'tl.set(\'{sel % (now[0] or "base", now[1])}\', {{autoAlpha: 1}}, {at});')
                        visible = now
            else:
                sel = f'#{lid} [data-state="%s"]'
                for ev in (e for e in sched["events"] if e["id"] == lid):
                    t = round(t0 + ev["t"], 4)
                    for st in states:
                        js.append(f'tl.set(\'{sel % st}\', {{autoAlpha: {1 if st == ev["show"] else 0}}}, {t});')
            idle = ch.get("idle")
            if idle and len(idle["keys"]) > 1:
                prop = idle["property"]
                js.append(f'tl.set("#{lid}", {{transformOrigin: "{idle["origin"]}", {prop}: '
                          f'{idle["keys"][0][prop]}}}, {t0:g});')
                for k0, k1 in zip(idle["keys"], idle["keys"][1:]):
                    if k1[prop] == k0[prop]:
                        continue
                    js.append(f'tl.to("#{lid}", {{{prop}: {k1[prop]}, duration: {round(k1["t"] - k0["t"], 4)}, '
                              f'ease: "{idle["ease"]}"}}, {round(t0 + k0["t"], 4)});')
        # SVG groups the ambient names live in the plate, else in a prop layer: inline whichever holds them
        for group in mo.get("inline") or []:
            for p in all_parts:
                f = project / p["file"]
                if p["id"] in replace or f.suffix.lower() != ".svg" or not f.is_file():
                    continue
                if re.search(rf'\bid="{re.escape(group)}"', f.read_text(encoding="utf-8-sig")):
                    replace[p["id"]] = (f'<div id="{p["id"]}" class="rig-{p["role"]}" style="{p["style"]}">' +
                                        inline_svg(f, p["id"], 'style="position:absolute;left:0;top:0;width:100%;'
                                                               'height:100%;overflow:visible"') + "</div>")
                    break
        js += motion_script(sid, mo, t0)
        entry = {"shot": sid, "replace": replace, "script": "\n".join(js)}
        if mo.get("append"):
            entry["append"] = {f"v-{sid}": mo["append"]}
        out_shots.append(entry)
    res = {"shots": out_shots, "missing_schedules": missing, "incomplete": incomplete}
    if placed:
        res["assets"] = placed
    return res


def cmd_html(a) -> None:
    project = Path(a.project)
    res = build_html(project, a.shots, a.copy_assets)
    reasons = []
    if res["missing_schedules"]:
        reasons.append("no schedule for " + ", ".join(res["missing_schedules"]) + "; run animate.py schedule first")
    if res["incomplete"]:
        reasons.append("the schedule of " + ", ".join(res["incomplete"]) + f" is incomplete (no {CAPTIONS} for a "
                       "speaking shot); transcribe the rough cut and reschedule, or reschedule with --allow-silent")
    code = 1 if reasons else 0
    if code:
        res["reason"] = "; ".join(reasons)
    footage.out({"ok": code == 0, **res}, code)


# ---------------------------------------------------------------- move (coded fragments)

def cmd_move(a) -> None:
    """A character's acting beats in a coded shot as timeline calls for its fragment, at `T0 + t`."""
    project = Path(a.project)
    shots, fps, cut, quoted = load(project, None)
    shot = next((s for s in shots if s.get("id") == a.shot), None)
    if not shot:
        raise Fail(f"no shot {a.shot} in board/shotlist.json")
    rules, warnings = animation_rules(project)
    canvas = project_canvas(project)
    data = shot_motion(project, shot)
    beats = [b for b in (data["acting"] if isinstance(data["acting"], list) else [])
             if isinstance(b, dict) and str(b.get("who") or "").split("#")[0] == a.who]
    problems = motion.beat_problems(beats, [a.who], float(shot.get("duration") or 0) or None)
    if not beats or problems:
        footage.out({"ok": False, "reason": "; ".join(problems) or
                     f"shot {a.shot} has no acting beats for '{a.who}' (board/shotlist.json or {ACTING_OVERRIDE})"}, 1)
    frames = TIMING_FRAMES[rules["timing"]]
    plan = motion.Plan(frames / fps if frames > 1 else None)
    parts, selectors = {}, {"actor": a.target}
    for spec in a.part or []:
        name, _, rest = spec.partition("=")
        sel, _, role = rest.rpartition(":") if rest.count(":") and rest.rsplit(":", 1)[1] in motion.SECONDARY_ROLES \
            else (rest, "", "secondary")
        if not name or not sel:
            raise Fail(f"--part {spec!r}: write NAME=SELECTOR or NAME=SELECTOR:ROLE (head, arm, leg, secondary)")
        parts[name], selectors[f"actor/{name}"] = role, sel
    actor = motion.Actor(plan, "actor", a.height, canvas, a.x, rules["motion"], parts)
    records = motion.plan_acting(beats, {a.who: actor}, float(shot.get("duration") or 0))
    mo = {"segs": plan.segs, "rest": [[t, p, v] for (t, p), v in sorted(plan.rest.items())], "selectors": selectors,
          "step": plan.step, "shas": beat_shas(beats)}
    footage.out({"ok": True, "shot": a.shot, "who": a.who, "timing": rules["timing"], "numbers": rules["motion"],
                 "beats": records, "notes": actor.notes, "warnings": warnings,
                 "script": "\n".join(motion_script(a.shot, mo, a.t0)),
                 "place": f"inside the fragment's script, after `const {a.t0} = <clip start>`; {a.target} is the "
                          "character's own wrapper with transform-origin at its feet (50% 100%), free of other "
                          "tweens on x, y, rotation, scale and skew"})


# ---------------------------------------------------------------- check (the edit gate's motion check)

def composition_marks(text: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for m in re.finditer(r"//\s*" + re.escape(MARK) + r"\s*(\S+)((?:[ \t]+[0-9a-f]{8})*)", text):
        found.setdefault(m.group(1), set()).update(m.group(2).split())
    return found


def cmd_check(a) -> None:
    project = Path(a.project)
    shots, fps, cut, quoted = load(project, None)
    rules, rule_warnings = animation_rules(project)
    refs = read(project, "bible/refs.json") or {}
    wins = windows(project, shots, cut, fps)
    comp = project / COMPOSITION
    text = comp.read_text(encoding="utf-8-sig") if comp.is_file() else ""
    marks = composition_marks(text)
    failures, warnings, rows, looks, waived = [], list(rule_warnings), [], [], 0
    for shot in pick(shots, cut, []):
        sid, kind = shot["id"], shot_kind(shot, quoted)
        if kind not in ("rig", "coded"):
            continue
        win = wins.get(sid)
        duration = round(win["end"] - win["start"], 4) if win else float(shot.get("duration") or 0)
        cast = list(dict.fromkeys(e for _n, e, _p, _l in character_layers(project, shot, refs))) if kind == "rig" \
            else [c for c in shot.get("characters") or [] if isinstance(c, str)]
        data = shot_motion(project, shot)
        row = {"shot": sid, "kind": kind, "seconds": duration, "characters": cast, "beats": 0, "ambient": 0}
        bad: list[str] = []
        for key, need, why in (("acting", bool(cast) and duration >= motion.ACT_MIN_SHOT,
                                f"{', '.join(cast)} on screen {duration:g} s with no acting beats"),
                               ("ambient", kind == "rig" and duration >= motion.AMBIENT_MIN_SHOT,
                                f"a {duration:g} s shot on a plate with no ambient motion")):
            value = data[key]
            if value == "none":
                if not str(data.get(f"{key}_reason") or "").strip():
                    bad.append(f'"{key}": "none" needs "{key}_reason"')
                else:
                    waived += 1
            elif isinstance(value, list) and value:
                bad += motion.beat_problems(value, cast, duration) if key == "acting" else \
                    motion.ambient_problems(value)
                row["beats" if key == "acting" else "ambient"] = len(value)
            elif need:
                bad.append(f"{why}: add `{key}` to the shot (or to {ACTING_OVERRIDE}), or \"none\" with "
                           f"`{key}_reason`")
        has = row["beats"] or row["ambient"]
        if has and not bad:
            sched = read(project, f"edit/animation/{sid}.json") or {}
            mo = sched.get("motion") or {}
            if mo.get("source_sha") != motion_source(data, rules, duration):
                bad.append("its acting changed since the schedule was written (or none exists): "
                           "`animate.py schedule`, then place `animate.py html` again")
            else:
                for lid, gap in (mo.get("gaps") or {}).items():
                    if gap > motion.ACT_EVERY and data["acting"] != "none":
                        bad.append(f"{lid} holds {gap:g} s with nothing but idle (more than "
                                   f"{motion.ACT_EVERY:g} s reads as a cardboard stand): add a beat")
                for b in mo.get("beats") or []:
                    if b.get("runs_past_shot_by", 0) > 0.25:
                        warnings.append(f"{sid}: {b['who']} {b['do']} runs {b['runs_past_shot_by']:g} s past "
                                        "the cut; start it earlier")
                    if b.get("delayed_by", 0) > 0.5:
                        warnings.append(f"{sid}: {b['who']} {b['do']} waits {b['delayed_by']:g} s for the beat "
                                        "before it; space them")
                row["principles"] = sorted({p for b in mo.get("beats") or [] for p in b.get("principles", [])})
                unplaced = [sha for sha in mo.get("shas") or [] if sha not in marks.get(sid, set())]
                if unplaced:
                    bad.append(f"{len(unplaced)} of {len(mo.get('shas') or [])} beats are not in the composition: "
                               + ("place `animate.py html` for this shot" if kind == "rig" else
                                  "paste `animate.py move` for each character into its fragment"))
                elif row["beats"]:
                    strip = f"{STRIPS}/{sid}.jpg"
                    if (project / strip).is_file():
                        looks.append(strip)
                    else:
                        bad.append(f"no {strip}: `animate.py strips` makes the 0.2 s action strips to review")
        row["ok"] = not bad
        if bad:
            row["problems"] = bad
            failures += [f"{sid}: {b}" for b in bad]
        rows.append(row)
    linear = motion.linear_tweens(text)
    for t in linear[:12]:
        failures.append(f"{t['target']} travels {t['duration']:g} s with "
                        f"{'no ease' if not t['ease'] else 'ease ' + t['ease']}: give the move a slow in and out")
    acted = [r for r in rows if r["characters"]]
    if acted and waived > len(acted) / 2:
        warnings.append(f"{waived} acting or ambient entries are \"none\" across {len(acted)} character shots; "
                        "a cast that rarely acts is the stiffness this check exists for")
    summary = (f"{sum(r['beats'] for r in rows)} acting beats and {sum(r['ambient'] for r in rows)} ambient "
               f"motions over {len(rows)} rig or coded shots; {len(failures)} problem(s)") if rows else \
        "no rig or coded shots: nothing to check"
    footage.out({"ok": not failures, "summary": summary, "failures": failures, "warnings": warnings,
                 "looks": looks, "numbers": rules["motion"], "timing": rules["timing"], "shots": rows},
                0 if not failures else 1)


# ---------------------------------------------------------------- strips (review)

def cmd_strips(a) -> None:
    """One sheet per acted shot: each beat sampled every 0.2 s, in order, from the composition."""
    import coded  # sibling script: the one-launch snapshot

    project = Path(a.project)
    shots, fps, cut, _quoted = load(project, None)
    wins = windows(project, shots, cut, fps)
    comp = project / "edit" / "hyperframes"
    if not (comp / "index.html").is_file():
        raise Fail(f"no {COMPOSITION}")
    wanted, plan = [], []
    for shot in pick(shots, cut, a.shots):
        sid = shot["id"]
        mo = (read(project, f"edit/animation/{sid}.json") or {}).get("motion") or {}
        win = wins.get(sid)
        if not mo.get("beats") or not win:
            continue
        dur, frames = win["end"] - win["start"], []
        for b in mo["beats"]:
            start = max(0.0, float(b.get("start", b.get("at") or 0)) - 0.1)
            end = min(dur - 0.02, float(b.get("end", start + 1.0)) + 0.1)
            n = max(2, min(12, int((end - start) / 0.2) + 1))
            for i in range(n):
                t = round(win["start"] + start + (end - start) * i / (n - 1), 3)
                frames.append({"t": t, "beat": f"{b['who']} {b['do']}"})
        plan.append((sid, frames))
        wanted += [f["t"] for f in frames]
    if not wanted:
        footage.out({"ok": True, "sheets": [], "note": "no shot has planned acting beats; run animate.py schedule"})
    snap = coded.snapshot_many(comp, wanted, a.timeout)
    dest = project / STRIPS
    dest.mkdir(parents=True, exist_ok=True)
    sheets, missing = [], []
    for sid, frames in plan:
        pngs = [snap["pngs"].get(round(f["t"], 3)) for f in frames]
        if any(p is None for p in pngs):
            missing.append(sid)
            continue
        cols = min(a.cols, len(pngs))
        rows = math.ceil(len(pngs) / cols)
        with tempfile.TemporaryDirectory() as tmp:
            for i, png in enumerate(pngs):
                shutil.copyfile(png, Path(tmp) / f"{i:03d}.png")
            out_file = dest / f"{sid}.jpg"
            proc = subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", "1", "-i", str(Path(tmp) / "%03d.png"),
                                   "-vf", f"scale={a.width}:-2,tile={cols}x{rows}:padding=4:color=black",
                                   "-frames:v", "1", "-update", "1", "-q:v", "3", str(out_file)],
                                  capture_output=True, text=True)
            if proc.returncode != 0:
                raise Fail(f"ffmpeg could not tile {sid}: {proc.stderr.strip()[-300:]}")
        sheets.append({"shot": sid, "file": f"{STRIPS}/{sid}.jpg", "cols": cols, "frames": frames})
    ok = snap["ok"] and not missing
    footage.out({"ok": ok, "sheets": sheets, "missing": missing, "log_tail": snap.get("log_tail", ""),
                 "look_for": "read each row left to right: a counter-move before the action, the action in few "
                             "frames, a landing that squashes or settles, loose parts arriving late, feet on the "
                             "ground band, and nothing sliding at one speed"}, 0 if ok else 1)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("schedule", help="write edit/animation/<shot>.json schedules")
    s.add_argument("--project", required=True)
    s.add_argument("shots", nargs="*", help="shot ids (default: every shot not cut)")
    s.add_argument("--seed", type=int, default=1, help="same seed, same schedule (default 1)")
    s.add_argument("--fps", type=float, help="default: the shot list's fps, else production.json, else 30")
    s.add_argument("--speaker", action="append", default=[], help="SHOT=CHARACTER_ID: who speaks in a shot")
    s.add_argument("--html", action="store_true", help="also print the HyperFrames elements and timeline calls")
    s.add_argument("--allow-silent", action="store_true",
                   help="accept a closed mouth on a speaking swap shot when edit/captions.json is missing")
    s.set_defaults(fn=cmd_schedule)
    s = sub.add_parser("html", help="HyperFrames state stacks and timeline calls from the schedules")
    s.add_argument("--project", required=True)
    s.add_argument("shots", nargs="*", help="shot ids (default: every scheduled rig shot)")
    s.add_argument("--copy-assets", action="store_true", help="hardlink or copy state images into assets/")
    s.set_defaults(fn=cmd_html)
    s = sub.add_parser("move", help="a coded shot's acting beats for one character, as timeline calls for its fragment")
    s.add_argument("--project", required=True)
    s.add_argument("shot")
    s.add_argument("--who", required=True, help="the character's id, as the beats name it")
    s.add_argument("--target", required=True, help="CSS selector of the character's wrapper in the fragment")
    s.add_argument("--height", type=float, required=True, help="the character's height on screen, px")
    s.add_argument("--x", type=float, default=0.5, help="where its feet stand, as a fraction of the frame width")
    s.add_argument("--part", action="append", help="NAME=SELECTOR[:head|arm|leg|secondary], a movable piece "
                   "with its own transform-origin; repeat")
    s.add_argument("--t0", default="T0", help="the fragment's clip-start constant (default T0)")
    s.set_defaults(fn=cmd_move)
    s = sub.add_parser("check", help="the edit gate's motion check: every rig and coded shot acts, and it is applied")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("strips", help="0.2 s frame strips of every acting beat, one sheet per shot")
    s.add_argument("--project", required=True)
    s.add_argument("shots", nargs="*")
    s.add_argument("--cols", type=int, default=6)
    s.add_argument("--width", type=int, default=420, help="px per frame in the sheet")
    s.add_argument("--timeout", type=int, default=600)
    s.set_defaults(fn=cmd_strips)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "blocked"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
