#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Polish selected takes for a bikinmotion project: lip-sync,
stabilize, interpolate, upscale, in that order.

Reads shots/selects.json, board/shotlist.json, style/style-lock.json
(visual.animation) and the project's delivery size and fps, and decides per
selected generated take which steps it needs:

  lipsync      lock lip_sync is "model" and the shot has dialogue with a character
               on screen; audio from audio/vo/vo-<shot>.<ext>. Paid (fal).
  stabilize    lock stabilize is true; local ffmpeg vidstab two-pass, free.
  interpolate  lock interpolate is true and the take's fps is below delivery fps. Paid.
  upscale      lock upscale is true and the take is smaller than the delivery size. Paid.

A lock without visual.animation gets defaults from the visual family (the lock's
visual.family, else the sibling bikin-style catalog, else frame_treatment.step),
and the plan says so in `animation_source`.

Paid steps run only through the bundled fal.py: `fal.py run ENDPOINT --args @file
--project DIR --stage generate --units N --out shots/SHOT/polish --name take-NN.STEP`,
so the generate gate, the budget and the cost log apply. Units come from the
endpoint's billing unit (`fal.py price`): seconds or minutes of the input, frames,
or 1 per video/request; any other unit stops and asks for --units STEP=N.

Output: shots/SHOT/take-NN.polished.mp4 and take-NN.polished.json (source, steps
with endpoint, request_id, estimate_usd). Intermediates stay in shots/SHOT/polish/,
named by the steps that made them (take-NN.lipsync-upscale.mp4); one that exists is
reused on a rerun, so a resumed fal request is not paid twice. The polished file
holds the steps of the run that wrote it. Make the polished file the select with `selects.py pick`.

Default endpoints (hints as of 2026-10-29; choose live with `fal.py models`):
  lipsync fal-ai/sync-lipsync/v3, upscale fal-ai/seedvr/upscale/video,
  interpolate fal-ai/film/video. Args builders also know veed/lipsync/v2,
  fal-ai/kling-video/lipsync/audio-to-video, topaz/upscale/video/precision,
  fal-ai/bytedance-upscaler/upscale/video and topaz/interpolate/video; another
  endpoint gets {video_url[, audio_url]} plus --extra-args, after `fal.py schema`.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2. A fal call
blocked by gate or budget, or timed out, exits 1 with fal.py's output (and its
`resume` command) under `fal`.

Subcommands:
  plan --project DIR [SHOT ...] [--width W --height H] [--fps N] [--stabilize]
       [--endpoint STEP=ENDPOINT ...]
  run  --project DIR [SHOT ...] [--step STEP ...] [--endpoint STEP=ENDPOINT ...]
       [--units STEP=N ...] [--estimate-usd STEP=USD ...] [--extra-args STEP=@file ...]
       [--strength N] [--width W --height H] [--fps N] [--stabilize]
       --step limits the run to those steps; naming both a SHOT and a --step runs that
       step on that shot even where the plan skipped it (the user asked), as long as its
       inputs exist.
  stabilize SRC --dest PATH [--strength N]    the vidstab two-pass on any file
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import catalog  # noqa: E402

FAL = HERE / "fal.py"
SELECTS = Path("shots") / "selects.json"
SHOTLIST = Path("board") / "shotlist.json"
LOCK = Path("style") / "style-lock.json"
QUOTE = Path("previz") / "quote.json"
STYLE_SKILL = HERE.parent.parent / "bikin-style"
STYLE_REL = "assets/visual-styles.json"
STYLE_CATALOG = STYLE_SKILL / STYLE_REL
VIDEO = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
AUDIO = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
ORDER = ["lipsync", "stabilize", "interpolate", "upscale"]
PAID = {"lipsync", "interpolate", "upscale"}
DEFAULT_ENDPOINT = {"lipsync": "fal-ai/sync-lipsync/v3", "upscale": "fal-ai/seedvr/upscale/video",
                    "interpolate": "fal-ai/film/video"}
TAKE_RE = re.compile(r"^(take-\d{2,}(?:-\d{2})?)(?:\.polished)?$")
LONG_SIDE = 1920


class Fail(Exception):
    pass


class Stop(Exception):
    """A fal call was blocked, timed out or failed; carries fal.py's output."""

    def __init__(self, payload: dict, code: int):
        super().__init__(payload.get("error") or "fal call stopped")
        self.payload, self.code = payload, code


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise Fail(f"{tool} not found on PATH. Install FFmpeg (Windows: `winget install Gyan.FFmpeg`; "
                   "macOS: `brew install ffmpeg`), or run bikin-setup.")
    return path


# ---------------------------------------------------------------- animation rules

def _family_from_catalog(style_id: str | None) -> str | None:
    path = catalog.locate(STYLE_SKILL, STYLE_REL) if style_id else None
    data = read_json(path) if path else None
    for s in (data or {}).get("styles") or []:
        if s.get("id") == style_id:
            return s.get("family")
    return None


def fallback_animation(visual: dict) -> tuple[dict, str]:
    """Defaults for a lock that predates visual.animation, by family, else by frame step."""
    ft = visual.get("frame_treatment") or {}
    step = int(ft.get("step") or 1)
    family = visual.get("family") or _family_from_catalog(visual.get("id"))
    timing = {1: "smooth", 2: "twos"}.get(step, "threes")
    if family in ("live-action", "3d", "ai-native"):
        layered = False
    elif family in ("handmade", "2d-animation", "graphic-design"):
        layered = True
    else:
        layered = step >= 2
    smooth = step == 1 and family != "handmade"
    anim = {"timing": timing, "easing": "", "secondary": [], "idle": "breath" if layered else "none",
            "blink": "swap" if layered else "model", "lip_sync": "swap" if layered else "model",
            "interpolate": smooth, "upscale": True, "stabilize": False,
            "notes": "fallback defaults; the style lock has no visual.animation"}
    how = f"family {family}" if family else f"frame_treatment.step {step} (family unknown)"
    return anim, (f"fallback by {how}: the lock predates visual.animation; lip_sync {anim['lip_sync']}, "
                  f"interpolate {str(smooth).lower()}, upscale true, stabilize false")


def animation_rules(project: Path) -> tuple[dict, str]:
    lock = read_json(project / LOCK)
    if lock is None:
        raise Fail(f"no {LOCK.as_posix()} in {project}; the style stage writes it")
    visual = lock.get("visual") or {}
    anim = visual.get("animation")
    if isinstance(anim, dict) and anim:
        return anim, "style-lock visual.animation"
    return fallback_animation(visual)


# ---------------------------------------------------------------- delivery and probing

def parse_aspect(aspect: str | None) -> float:
    try:
        w, h = (float(x) for x in str(aspect).split(":"))
        return w / h
    except (ValueError, ZeroDivisionError):
        return 16 / 9


def even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


def delivery(project: Path, a) -> dict:
    shotlist = read_json(project / SHOTLIST) or {}
    manifest = read_json(project / "production.json") or {}
    lock = read_json(project / LOCK) or {}
    aspect = shotlist.get("aspect") or manifest.get("aspect") or "16:9"
    r = parse_aspect(aspect)
    w, h = (LONG_SIDE, even(LONG_SIDE / r)) if r >= 1 else (even(LONG_SIDE * r), LONG_SIDE)
    if a.width and a.height:
        w, h = a.width, a.height
    fps = a.fps or shotlist.get("fps") or ((lock.get("visual") or {}).get("frame_treatment") or {}).get("fps") or 24
    return {"aspect": aspect, "width": int(w), "height": int(h), "fps": float(fps)}


def probe(path: Path) -> dict | None:
    """width, height, fps, duration of the first video stream; None when ffprobe cannot read it."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not path.is_file():
        return None
    res = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, encoding="utf-8", errors="replace")
    try:
        data = json.loads(res.stdout)
        st = data["streams"][0]
        num, _, den = st["r_frame_rate"].partition("/")
        fps = float(num) / float(den or 1)
        return {"width": int(st["width"]), "height": int(st["height"]), "fps": round(fps, 3),
                "duration": round(float(data["format"]["duration"]), 3)}
    except (KeyError, IndexError, ValueError, ZeroDivisionError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- planning

def take_stem(path: str) -> str | None:
    m = TAKE_RE.match(Path(path).stem)
    return m.group(1) if m else None


def original_of(project: Path, shot: str, select: str, selects: dict) -> str:
    """The unpolished take behind a select."""
    if Path(select).stem.endswith(".polished"):
        orig = (selects.get("originals") or {}).get(shot)
        if orig:
            return orig
        stem = take_stem(select)
        for ext in VIDEO:
            cand = Path(select).with_name(f"{stem}{ext}").as_posix()
            if (project / cand).is_file():
                return cand
    return select


def vo_audio(project: Path, shot: str) -> str | None:
    folder = project / "audio" / "vo"
    for ext in AUDIO:
        if (folder / f"vo-{shot}{ext}").is_file():
            return f"audio/vo/vo-{shot}{ext}"
    return None


def text(v) -> str:
    if isinstance(v, list):
        return " ".join(str(x) for x in v if x)
    return str(v or "").strip()


def plan_shot(project: Path, shot: dict, select: str, selects: dict, anim: dict, deliv: dict,
              a, forced: set[str]) -> dict:
    sid = shot["id"]
    original = original_of(project, sid, select, selects)
    info = probe(project / original)
    row = {"shot": sid, "source": original, "select": select, "take": info, "steps": [], "skipped": [],
           "notes": []}
    endpoints = endpoint_map(a)

    def add(step, why, **extra):
        entry = {"step": step, "why": why}
        if step in PAID:
            entry["endpoint"] = endpoints[step]
        entry.update(extra)
        row["steps"].append(entry)

    def skip(step, why):
        row["skipped"].append({"step": step, "why": why})

    if info is None:
        row["notes"].append(f"could not probe {original} (missing, or no ffprobe); size and fps steps undecided")

    # lipsync
    dialogue, vo, chars = text(shot.get("dialogue")), text(shot.get("vo")), shot.get("characters") or []
    audio = vo_audio(project, sid)
    want = anim.get("lip_sync") == "model" and bool(dialogue) and bool(chars)
    if "lipsync" in forced and (dialogue or vo):
        want = True
    if want:
        if audio:
            add("lipsync", "dialogue on screen and lip_sync model" if "lipsync" not in forced else "asked for",
                audio=audio)
        else:
            row["notes"].append(f"lipsync blocked: no audio/vo/vo-{sid}.* yet; make the line first with the "
                                "voice in audio/vo/voice.json")
            skip("lipsync", "no audio yet")
    elif dialogue and chars and anim.get("lip_sync") == "swap":
        skip("lipsync", "lip_sync swap: mouth swaps need a rig shot")
        row["notes"].append("a generated take in a swap style gets no mouth motion; run the model lipsync "
                            "(name the shot with --step lipsync) or make the shot a rig shot")
    elif vo and not dialogue:
        skip("lipsync", "VO only; name the shot with --step lipsync if the speaker is on screen")
    else:
        skip("lipsync", "no dialogue on screen" if anim.get("lip_sync") == "model" else
             f"lip_sync {anim.get('lip_sync')}")

    # stabilize
    if anim.get("stabilize") or a.stabilize or "stabilize" in forced:
        add("stabilize", "lock stabilize true" if anim.get("stabilize") else "asked for")
    else:
        skip("stabilize", "lock stabilize false")

    # interpolate
    if info and info["fps"] + 0.01 < deliv["fps"]:
        if anim.get("interpolate") or "interpolate" in forced:
            add("interpolate", f"take {info['fps']:g} fps < delivery {deliv['fps']:g} fps")
        else:
            skip("interpolate", "lock interpolate false (stepped look; the edit holds frames instead)")
    else:
        skip("interpolate", "take fps meets delivery" if info else "take fps unknown")

    # upscale
    if info and (max(info["width"], info["height"]) < max(deliv["width"], deliv["height"])
                 or min(info["width"], info["height"]) < min(deliv["width"], deliv["height"])):
        if anim.get("upscale", True) or "upscale" in forced:
            add("upscale", f"take {info['width']}x{info['height']} < delivery {deliv['width']}x{deliv['height']}")
        else:
            skip("upscale", "lock upscale false")
    else:
        skip("upscale", "take meets delivery size" if info else "take size unknown")

    polished = f"shots/{sid}/{take_stem(original)}.polished.mp4"
    row["output"] = polished
    if not row["steps"]:
        row["status"] = "nothing to do"
    elif select == polished and (project / polished).is_file():
        row["status"] = "polished select"
    elif (project / polished).is_file():
        row["status"] = "polished, not picked"
    else:
        row["status"] = "pending"
    return row


def endpoint_map(a) -> dict[str, str]:
    m = dict(DEFAULT_ENDPOINT)
    for item in getattr(a, "endpoint", None) or []:
        step, _, ep = item.partition("=")
        if step not in PAID or "/" not in ep:
            raise Fail(f"--endpoint expects lipsync|interpolate|upscale=ENDPOINT, got '{item}'")
        m[step] = ep.strip()
    return m


def build_plan(project: Path, a, forced_steps: set[str] | None = None) -> dict:
    shots = (read_json(project / SHOTLIST) or {}).get("shots")
    if shots is None:
        raise Fail(f"no {SHOTLIST.as_posix()} in {project}")
    selects = read_json(project / SELECTS) or {}
    chosen = selects.get("selects") or {}
    quote = {r.get("id"): r for r in (read_json(project / QUOTE) or {}).get("shots") or [] if isinstance(r, dict)}
    anim, source = animation_rules(project)
    deliv = delivery(project, a)
    wanted = set(a.shots or [])
    known = {s.get("id") for s in shots}
    unknown = sorted(wanted - known)
    if unknown:
        raise Fail(f"no shot {', '.join(unknown)} in {SHOTLIST.as_posix()}")
    rows, waiting = [], []
    for s in shots:
        sid = s.get("id")
        if wanted and sid not in wanted:
            continue
        gen = s.get("generate")
        mode = (quote.get(sid) or {}).get("mode") or (gen.get("mode") if isinstance(gen, dict) else None)
        if gen is None or mode in ("still", "rig") or sid in (selects.get("cut") or {}):
            continue
        select = chosen.get(sid)
        if not select or Path(select).suffix.lower() not in VIDEO:
            waiting.append(sid)
            continue
        forced = (forced_steps or set()) if sid in wanted else set()
        rows.append(plan_shot(project, s, select, selects, anim, deliv, a, forced))
    todo = [r["shot"] for r in rows if r["status"] in ("pending", "polished, not picked")]
    return {"ok": True, "animation": anim, "animation_source": source, "delivery": deliv,
            "shots": rows, "no_select_yet": waiting, "to_polish": todo, "complete": not todo and not waiting,
            "order": ORDER}


def cmd_plan(a) -> None:
    out(build_plan(Path(a.project), a))


# ---------------------------------------------------------------- stabilize

def stabilize(src: Path, dest: Path, strength: int = 10) -> dict:
    """ffmpeg vidstabdetect then vidstabtransform; audio copied. strength = smoothing frames each side."""
    ffmpeg = need("ffmpeg")
    if strength < 1:
        raise Fail("--strength must be at least 1 (vidstab smoothing, frames each side)")
    if not src.is_file():
        raise Fail(f"no such file: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        # A bare filename in the filter avoids escaping a Windows drive colon; ffmpeg runs in tmp.
        shakiness = min(10, max(1, round(strength / 2)))
        r1 = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src.resolve()),
                             "-vf", f"vidstabdetect=shakiness={shakiness}:accuracy=15:result=t.trf",
                             "-f", "null", "-"], cwd=tmp, capture_output=True, encoding="utf-8", errors="replace")
        if r1.returncode != 0 or not (Path(tmp) / "t.trf").is_file():
            raise Fail(f"vidstabdetect failed: {r1.stderr.strip()[-600:]}")
        out_tmp = Path(tmp) / f"out{dest.suffix or '.mp4'}"
        r2 = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src.resolve()),
                             "-vf", f"vidstabtransform=input=t.trf:smoothing={strength}:optzoom=1:interpol=bicubic,"
                                    "unsharp=5:5:0.6:3:3:0.3",
                             "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-crf", "16", "-preset", "medium",
                             "-pix_fmt", "yuv420p", "-c:a", "copy", out_tmp.name],
                            cwd=tmp, capture_output=True, encoding="utf-8", errors="replace")
        if r2.returncode != 0 or not out_tmp.is_file() or not out_tmp.stat().st_size:
            raise Fail(f"vidstabtransform failed: {r2.stderr.strip()[-600:]}")
        shutil.move(str(out_tmp), dest)
    return {"src": str(src), "dest": str(dest), "smoothing": strength, "shakiness": shakiness}


def cmd_stabilize(a) -> None:
    res = stabilize(Path(a.src), Path(a.dest), a.strength)
    out({"ok": True, **res})


# ---------------------------------------------------------------- paid steps

UPSCALE_TARGETS = {"fal-ai/seedvr/upscale/video": [(720, "720p"), (1080, "1080p"), (1440, "1440p"), (2160, "2160p")],
                   "fal-ai/bytedance-upscaler/upscale/video": [(1080, "1080p"), (1440, "2k"), (2160, "4k")]}


def build_args(step: str, endpoint: str, video: str, info: dict | None, deliv: dict,
               audio: str | None = None) -> tuple[dict, list[str]]:
    """Request args for an endpoint, from its schema as read 2026-10-29; warnings for unknown endpoints."""
    warn: list[str] = []
    args: dict = {"video_url": video}
    if step == "lipsync":
        args["audio_url"] = audio
        if endpoint == "fal-ai/sync-lipsync/v3":
            args["sync_mode"] = "cut_off"  # the line is cut to the take; the edit times the shot to the line
        elif endpoint == "fal-ai/kling-video/lipsync/audio-to-video" and info:
            if not 2 <= info["duration"] <= 10 or not 720 <= min(info["width"], info["height"]) <= 1920:
                warn.append("kling lipsync takes 2-10 s video at 720-1920 px; this take is outside that")
    elif step == "upscale":
        short = min(deliv["width"], deliv["height"])
        factor = 2.0
        if info:
            factor = max(deliv["width"] / info["width"], deliv["height"] / info["height"])
            factor = math.ceil(factor * 4) / 4
        if endpoint in UPSCALE_TARGETS:
            targets = UPSCALE_TARGETS[endpoint]
            target = next((name for px, name in targets if px >= short), targets[-1][1])
            args["target_resolution"] = target
            if endpoint == "fal-ai/seedvr/upscale/video":
                args.update(upscale_mode="target", output_format="X264 (.mp4)")
            else:
                args["target_fps"] = deliv["fps"]  # its default 30 would retime the take
        elif endpoint.startswith("topaz/upscale/video"):
            args.update(upscale_factor=factor, H264_output=True)
        else:
            warn.append(f"no args builder for {endpoint}; check `fal.py schema` and pass --extra-args upscale=@file")
    elif step == "interpolate":
        src_fps = (info or {}).get("fps") or deliv["fps"]
        if endpoint == "fal-ai/film/video":
            args.update(num_frames=max(1, math.ceil(deliv["fps"] / src_fps) - 1), use_calculated_fps=True,
                        use_scene_detection=False)
        elif endpoint == "topaz/interpolate/video":
            args.update(target_fps=int(round(deliv["fps"])), H264_output=True, slowdown_factor=1)
        else:
            warn.append(f"no args builder for {endpoint}; check `fal.py schema` and pass --extra-args "
                        "interpolate=@file")
    if step == "lipsync" and endpoint not in ("fal-ai/sync-lipsync/v3", "veed/lipsync/v2",
                                                 "fal-ai/kling-video/lipsync/audio-to-video"):
        warn.append(f"no args builder for {endpoint}; sent video_url and audio_url, check `fal.py schema`")
    return args, warn


def fal_cmd(*args: str) -> list[str]:
    uv = shutil.which("uv")
    return [uv, "run", "--quiet", str(FAL), *args] if uv else [sys.executable, str(FAL), *args]


def call_fal(args: list[str], stdlib_only: bool = False) -> tuple[int, dict]:
    """Run the bundled fal.py; returns (exit code, parsed JSON from stdout or stderr)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, str(FAL), *args] if stdlib_only else fal_cmd(*args)
    res = subprocess.run(cmd, capture_output=True, env=env)
    stdout = res.stdout.decode("utf-8", errors="replace").strip()
    stderr = res.stderr.decode("utf-8", errors="replace").strip()
    for text_ in (stdout, stderr.splitlines()[-1] if stderr else ""):
        try:
            return res.returncode, json.loads(text_)
        except json.JSONDecodeError:
            continue
    return res.returncode, {"ok": False, "error": (stderr or stdout)[-600:]}


def billing_units(endpoint: str, unit: str | None, info: dict | None) -> float | None:
    u = (unit or "").lower()
    dur = (info or {}).get("duration")
    if any(w in u for w in ("video", "request", "clip", "generation")):
        return 1.0
    if dur is None:
        return None
    if "minute" in u:
        return round(dur / 60, 4)
    if "second" in u:
        return round(dur, 3)
    if "frame" in u:
        return float(math.ceil(dur * info["fps"]))
    return None


def parse_kv(items: list[str] | None, flag: str, conv=str) -> dict:
    result = {}
    for item in items or []:
        k, sep, v = item.partition("=")
        if not sep or k not in ORDER:
            raise Fail(f"{flag} expects STEP=VALUE with STEP one of {', '.join(ORDER)}, got '{item}'")
        try:
            result[k] = conv(v)
        except ValueError:
            raise Fail(f"{flag} needs a number in '{item}'")
    return result


def run_paid(project: Path, sid: str, base: str, step: str, endpoint: str, cur: str, info: dict | None,
             deliv: dict, audio: str | None, units_over: dict, est_over: dict, extra: dict) -> dict:
    folder = Path("shots") / sid / "polish"
    existing = [p for p in (project / folder).glob(f"{base}.*") if p.suffix.lower() in VIDEO]
    if existing:
        side = read_json(project / folder / f"{base}.json") or {}
        return {"step": step, "endpoint": side.get("endpoint", endpoint), "output": existing[0].relative_to(project)
                .as_posix(), "request_id": side.get("request_id"), "estimate_usd": side.get("estimate_usd"),
                "reused": True}
    args, warn = build_args(step, endpoint, cur, info, deliv, audio)
    args.update(extra.get(step) or {})
    if step in units_over:
        units = units_over[step]
    else:
        code, price = call_fal(["price", endpoint], stdlib_only=True)
        rows = {p.get("endpoint_id"): p for p in price.get("prices") or []} if code == 0 else {}
        unit = (rows.get(endpoint) or {}).get("unit")
        units = billing_units(endpoint, unit, info) if unit else None
        if units is None and step not in est_over:
            raise Fail(f"{endpoint}: cannot tell billing units (price unit {unit!r}"
                       f"{'' if code == 0 else ', price lookup failed: ' + str(price.get('error'))}); "
                       f"pass --units {step}=N from the model page")
        units = units if units is not None else 1.0
    req = folder / f"{base}.request.json"
    write_json(project / req, args)
    cmd = ["run", endpoint, "--args", f"@{req.as_posix()}", "--project", str(project), "--stage", "generate",
           "--units", f"{units:g}", "--out", folder.as_posix(), "--name", base]
    if step in est_over:
        cmd += ["--estimate-usd", f"{est_over[step]:g}"]
    code, res = call_fal(cmd)
    if code != 0 or not res.get("ok"):
        raise Stop({"step": step, "shot": sid, "endpoint": endpoint, "fal": res}, 1 if code == 1 else 2)
    videos = [f for f in res.get("files") or [] if Path(f).suffix.lower() in VIDEO]
    if not videos:
        raise Stop({"step": step, "shot": sid, "endpoint": endpoint, "error": "fal returned no video file",
                    "fal": res}, 2)
    produced = Path(videos[0])
    try:
        rel = produced.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        rel = str(produced)
    return {"step": step, "endpoint": endpoint, "output": rel, "request_id": res.get("request_id"),
            "estimate_usd": res.get("estimate_usd"), "units": units, "warnings": warn}


def cmd_run(a) -> None:
    project = Path(a.project)
    steps_filter = set(a.step or [])
    bad = steps_filter - set(ORDER)
    if bad:
        raise Fail(f"--step must be one of {', '.join(ORDER)}")
    plan = build_plan(project, a, forced_steps=steps_filter)
    units_over = parse_kv(a.units, "--units", float)
    est_over = parse_kv(a.estimate_usd, "--estimate-usd", float)
    extra = {}
    for step, ref in parse_kv(a.extra_args, "--extra-args").items():
        src = Path(ref[1:] if ref.startswith("@") else ref)
        src = src if src.is_absolute() or src.is_file() else project / src
        data = read_json(src)
        if not isinstance(data, dict):
            raise Fail(f"--extra-args {step}: {src} is not a JSON object file")
        extra[step] = data
    done = []
    for row in plan["shots"]:
        steps = [s for s in row["steps"] if not steps_filter or s["step"] in steps_filter]
        if not steps:
            continue
        sid, take = row["shot"], take_stem(row["source"])
        cur, info = row["source"], row["take"]
        record = {"shot": sid, "source": row["source"], "animation_source": plan["animation_source"],
                  "created": now(), "steps": []}
        chain: list[str] = []
        try:
            for s in sorted(steps, key=lambda s: ORDER.index(s["step"])):
                chain.append(s["step"])
                base = f"{take}.{'-'.join(chain)}"  # named by the chain, so a reuse is the same work
                if s["step"] == "stabilize":
                    dest = Path("shots") / sid / "polish" / f"{base}.mp4"
                    if not (project / dest).is_file():
                        stabilize(project / cur, project / dest, a.strength)
                        rec = {"step": "stabilize", "engine": "ffmpeg vidstab", "smoothing": a.strength,
                               "output": dest.as_posix(), "estimate_usd": 0}
                    else:
                        rec = {"step": "stabilize", "output": dest.as_posix(), "reused": True, "estimate_usd": 0}
                else:
                    rec = run_paid(project, sid, base, s["step"], s["endpoint"], cur, info, plan["delivery"],
                                   s.get("audio"), units_over, est_over, extra)
                record["steps"].append(rec)
                cur = rec["output"]
                info = probe(project / cur) or info
        except Stop as stop:
            write_json(project / "shots" / sid / "polish" / f"{take}.partial.json", record)
            out({"ok": False, "stopped": True, "shot": sid, **stop.payload, "done": done,
                 "completed_steps": [r["step"] for r in record["steps"]],
                 "next": "fix or resume the fal request (its `resume` command), then rerun polish.py run; "
                         "finished steps are reused"}, stop.code)
        final = project / row["output"]
        shutil.copyfile(project / cur, final)
        record["output"] = row["output"]
        record["probe"] = probe(final)
        record["spent_usd"] = round(sum(float(r.get("estimate_usd") or 0) for r in record["steps"]
                                        if not r.get("reused")), 4)
        write_json(final.with_suffix(".json"), record)
        (project / "shots" / sid / "polish" / f"{take}.partial.json").unlink(missing_ok=True)
        done.append({"shot": sid, "output": row["output"], "steps": [r["step"] for r in record["steps"]],
                     "spent_usd": record["spent_usd"]})
    out({"ok": True, "polished": done,
         "next": "review each polished file (selects.py sheet), then "
                 "selects.py pick SHOT shots/SHOT/take-NN.polished.mp4"})


# ---------------------------------------------------------------- cli

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s):
        s.add_argument("--project", required=True)
        s.add_argument("shots", nargs="*", metavar="SHOT")
        s.add_argument("--width", type=int, help="delivery width (default: aspect at long side 1920)")
        s.add_argument("--height", type=int)
        s.add_argument("--fps", type=float, help="delivery fps (default: shot list fps)")
        s.add_argument("--stabilize", action="store_true", help="stabilize every take, whatever the lock says")
        s.add_argument("--endpoint", action="append", default=[], help="STEP=ENDPOINT; repeatable")

    s = sub.add_parser("plan", help="which polish steps each selected take needs")
    common(s)
    s.set_defaults(fn=cmd_plan)

    s = sub.add_parser("run", help="run the planned steps and write take-NN.polished.mp4")
    common(s)
    s.add_argument("--step", action="append", choices=ORDER, help="limit to these steps; repeatable")
    s.add_argument("--units", action="append", default=[], help="STEP=N billing units when the price unit is unknown")
    s.add_argument("--estimate-usd", action="append", default=[], help="STEP=USD when the pricing API has no price")
    s.add_argument("--extra-args", action="append", default=[], help="STEP=@file.json merged over the built args")
    s.add_argument("--strength", type=int, default=10, help="stabilize smoothing, frames each side (default 10)")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("stabilize", help="vidstab two-pass on one file")
    s.add_argument("src")
    s.add_argument("--dest", required=True)
    s.add_argument("--strength", type=int, default=10)
    s.set_defaults(fn=cmd_stabilize)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    catalog.use_project(getattr(a, "project", None))
    if (getattr(a, "width", None) is None) != (getattr(a, "height", None) is None):
        p.error("--width and --height go together")
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # an unexpected failure must not look like a result
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
