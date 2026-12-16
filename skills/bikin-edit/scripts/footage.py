#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Footage preparation for bikinmotion edits (stdlib + ffmpeg/ffprobe).

Prepares and analyses footage; it never renders the cut (HyperFrames does).
Originals in {project}/footage/source/ are never modified: every command
reads them and writes elsewhere.

Output: one JSON object on stdout; --dest also writes it there (UTF-8, atomic).
JSON inputs may be UTF-8 (with or without BOM) or UTF-16. Errors: JSON on
stderr, exit 2. Exit 1 means a check failed or the assembly is blocked; the
reasons are in the output.

Subcommands:
  probe    FILE [FILE ...]              duration, fps, VFR flag, resolution, rotation, codecs, audio streams
  proxy    --project DIR [FILE ...]     copy FILEs into footage/source (when outside it), then make
                                        720p proxies in footage/proxies (all source clips when no FILE)
  conform  FILE --dest PATH [--fps N]   full-resolution constant-frame-rate H.264/AAC 48 kHz copy for
                                        HEVC, HDR, 10-bit or variable-frame-rate sources the render
                                        browser may not decode or seek cleanly
  silences FILE [--threshold -35dB] [--min 0.4] [--pad 0.12] [--min-speech 0.1] [--dest PATH]
                                        silencedetect, returned as silences and padded speech segments
  beats    FILE [--min-bpm 60 --max-bpm 180] [--dest PATH]
                                        onsets, tempo and a beat grid from the energy envelope
  grid build --beats FILE [--smooth 17] [--bar 4] [--dest board/beats.json]
                                        the project's beat grid from `npx hyperframes beats FILE --json`
                                        (beatTimes), `npx hyperframes audio FILE --only beats --json` or
                                        `footage.py beats` output: each beat time is smoothed by a linear
                                        least-squares fit over its --smooth neighbours (a tracker's
                                        +/-23 ms jitter would otherwise land cuts off the pulse), beat =
                                        the median gap, first = the smoothed first beat
  grid at K[,K...] --grid board/beats.json [--bar 4]
                                        source seconds of beat K (fractional beats interpolate, beats past
                                        the grid extrapolate at `beat`) with its bar.beat label
  grid snap T[,T...] --grid board/beats.json [--bar 4]
                                        the nearest beat to each time in seconds, its seconds and label
  grid join --grid board/beats.json --segments 0-40,144-176,368- --music FILE --dest PATH [--end S]
                                        one music track from blocks of the source (beat ranges; an open
                                        end runs to the song's end) joined with ffmpeg atrim/afade/concat,
                                        8 ms fades at each splice and a 1.5 s tail; returns the video-beat
                                        to source-seconds map the cut is built on
  trim     FILE --in S --out S --dest PATH [--fps N]   frame-accurate re-encode of one range
  stabilize FILE --dest PATH [--strength 5] [--zoom 0]
                                        two-pass vidstab (vidstabdetect, then vidstabtransform with
                                        optimal zoom), local and free; strength 1-10 sets shakiness
                                        and smoothing. For footage whose shake is not the look
                                        (never found footage, VHS or handheld UGC unless asked)
  scenes   FILE [--threshold 0.3] [--dest PATH]
                                        scene-change timestamps with scores
  contact  FILE --dest PNG [--fps 1] [--cols 4] [--width 320] [--start S] [--end S]
                                        one contact-sheet image of frames sampled at --fps,
                                        with each tile's timestamp, row and column
  cutlist  --source assets/PATH [--keep JSON] [--remove JSON] [--duration S] [--fps N]
           [--start S] [--prefix ID] [--min-clip 0.12] [--merge-gap 0.08] [--html]
                                        keep ranges (speech minus removed fillers/retakes) placed
                                        end to end on the timeline; --html also prints linked
                                        <video>/<audio> clip pairs for the HyperFrames composition
  assemble --project DIR [--fps N] [--window SHOT=S ...] [--sound SHOT=on|off ...] [--copy-assets]
                                        lane-0 clips for every shot in shot-list order, frame-snapped
                                        and placed end to end: generated selects (window from the
                                        "usable range A-Bs" in selects notes, else 0), footage
                                        ranges (source#t=a,b, linked lane-10 sound), stills
                                        (quote.json mode still, or an image select: the board frame
                                        held for the shot's duration), coded shots (mode "coded": a
                                        <div class="clip coded" data-code=...> the edit fills with the
                                        shot's fragment from board/code/, copied into assets/),
                                        rig shots (quote.json mode,
                                        else generate.mode "rig": no select; a <div> clip holding
                                        the shot's plate, framed by its view, and one <img> per
                                        layer, placed from the x/y/h fractions, for keyframing).
                                        Skips cut shots, lists alternate takes, and exits 1 naming
                                        shots with neither a select nor a cut, or files (selects,
                                        plates, cutouts) that are missing.
                                        --copy-assets hardlinks or copies each file into
                                        edit/hyperframes/assets/ (an existing file, such as a
                                        conformed clip, is kept)
  stats    COMPOSITION_DIR [--project DIR] [--render FILE]
                                        runtime, shots, cuts and average shot length from
                                        index.html lanes 0 and 1 (a b-roll cutaway adds two cuts),
                                        and lane-0 gaps; with --project, against target_seconds
                                        (+/-10%) and edit.avg_shot_seconds; with --render, its
                                        ffprobe duration against the root data-duration.
                                        Exits 1 when a check fails
  canvas   --aspect A                   composition width and height for an aspect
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
import time
from array import array
from html.parser import HTMLParser
from pathlib import Path


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0, dest: str | None = None) -> None:
    if dest:
        obj = {**obj, "dest": str(dest)}
        write_atomic(Path(dest), json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def write_atomic(path: Path, text: str) -> None:
    """UTF-8 through a temp file and os.replace, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        for attempt in range(20):  # Windows refuses the replace while a reader holds the file open
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json_file(path: Path | str):
    """JSON from UTF-8 (BOM or not) or UTF-16 with a BOM, as PowerShell redirection writes it."""
    p = Path(path)
    if not p.is_file():
        raise Fail(f"no such file: {path}")
    raw = p.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise Fail(f"{tool} not found on PATH. Install FFmpeg (https://ffmpeg.org/download.html; "
                   "Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`), or run bikin-setup.")
    return path


def run(cmd: list[str], binary: bool = False) -> subprocess.CompletedProcess:
    need(cmd[0])
    if binary:
        proc = subprocess.run(cmd, capture_output=True)
    else:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        err = proc.stderr if not binary else proc.stderr.decode(errors="replace")
        raise Fail(f"{cmd[0]} failed: {err.strip()[-800:]}")
    return proc


def ffmpeg_log(args: list[str]) -> str:
    """Run ffmpeg for its analysis log (stderr) and return it."""
    return run(["ffmpeg", "-hide_banner", "-nostats", *args]).stderr


def rate(value: str | None) -> float | None:
    if not value or value in ("0/0", "N/A"):
        return None
    if "/" in value:
        num, den = value.split("/", 1)
        return float(num) / float(den) if float(den) else None
    return float(value)


def rnd(x: float | None, n: int = 3) -> float | None:
    return None if x is None else round(x, n)


def existing(path: str) -> Path:
    p = Path(path)
    if not p.is_file():
        raise Fail(f"no such file: {path}")
    return p


# ---------------------------------------------------------------- probe

def probe_file(path: Path) -> dict:
    res = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    data = json.loads(res.stdout or "{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    info: dict = {"file": str(path), "duration": rnd(float(fmt["duration"])) if fmt.get("duration") else None,
                  "size_bytes": int(fmt.get("size", 0) or 0), "container": fmt.get("format_name"),
                  "bit_rate": int(fmt["bit_rate"]) if fmt.get("bit_rate") else None, "video": None, "audio": []}
    if video:
        fps = rate(video.get("r_frame_rate"))
        avg = rate(video.get("avg_frame_rate"))
        rotation = 0
        for sd in video.get("side_data_list", []) or []:
            if "rotation" in sd:
                rotation = int(float(sd["rotation"]))
        if not rotation and video.get("tags", {}).get("rotate"):
            rotation = int(video["tags"]["rotate"])
        w, h = video.get("width"), video.get("height")
        dw, dh = (h, w) if abs(rotation) % 180 == 90 else (w, h)
        info["video"] = {
            "codec": video.get("codec_name"), "profile": video.get("profile"), "pix_fmt": video.get("pix_fmt"),
            "width": w, "height": h, "rotation": rotation, "display_width": dw, "display_height": dh,
            "fps": rnd(fps), "avg_fps": rnd(avg),
            "vfr": bool(fps and avg and abs(fps - avg) > 0.01),
            "color_transfer": video.get("color_transfer"),
            "hdr": video.get("color_transfer") in ("smpte2084", "arib-std-b67"),
            "bit_depth": int(video["bits_per_raw_sample"]) if str(video.get("bits_per_raw_sample", "")).isdigit() else None,
            "duration": rnd(float(video["duration"])) if video.get("duration") else None,
        }
    for s in streams:
        if s.get("codec_type") == "audio":
            info["audio"].append({"index": s.get("index"), "codec": s.get("codec_name"),
                                  "sample_rate": int(s["sample_rate"]) if s.get("sample_rate") else None,
                                  "channels": s.get("channels"), "layout": s.get("channel_layout"),
                                  "duration": rnd(float(s["duration"])) if s.get("duration") else None})
    v = info["video"]
    if v:
        reasons = []
        if v["vfr"]:
            reasons.append("variable frame rate")
        if v["codec"] not in ("h264", "vp8", "vp9", "av1"):
            reasons.append(f"{v['codec']} codec")
        if v["hdr"]:
            reasons.append("HDR transfer")
        if v["pix_fmt"] and v["pix_fmt"] not in ("yuv420p", "yuvj420p"):
            reasons.append(f"{v['pix_fmt']} pixels")
        info["needs_conform"] = reasons
    return info


def cmd_probe(a) -> None:
    out({"ok": True, "files": [probe_file(existing(f)) for f in a.files]})


# ---------------------------------------------------------------- encode helpers

def encode(src: Path, dest: Path, start: float | None = None, dur: float | None = None,
           fps: float | None = None, scale: str | None = None, crf: int = 16, preset: str = "medium",
           audio_kbps: int = 192) -> None:
    if dest.resolve() == src.resolve():
        raise Fail("destination is the input file; originals are never overwritten")
    parent = dest.resolve().parent
    if parent.name == "source" and parent.parent.name == "footage":
        raise Fail("destination is inside footage/source; that folder holds untouched originals only")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-map", "0:v:0", "-map", "0:a:0?"]
    filters = []
    if scale:
        filters.append(scale)
    if fps:
        filters.append(f"fps={fps:g}")
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p"]
    if fps:
        cmd += ["-fps_mode", "cfr"]
    cmd += ["-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ar", "48000", "-movflags", "+faststart", str(dest)]
    run(cmd)


def standard_fps(fps: float | None) -> float:
    if not fps:
        return 30.0
    for std in (23.976, 24, 25, 29.97, 30, 48, 50, 59.94, 60):
        if abs(fps - std) < 0.05:
            return std
    return round(fps)


# ---------------------------------------------------------------- proxy / conform

def cmd_proxy(a) -> None:
    project = Path(a.project)
    src_dir, proxy_dir = project / "footage" / "source", project / "footage" / "proxies"
    src_dir.mkdir(parents=True, exist_ok=True)
    proxy_dir.mkdir(parents=True, exist_ok=True)
    sources: list[Path] = []
    copied = []
    if a.files:
        for f in a.files:
            p = existing(f)
            if p.resolve().parent == src_dir.resolve():
                sources.append(p)
                continue
            dest = src_dir / p.name
            n = 2
            while dest.exists() and dest.stat().st_size != p.stat().st_size:
                dest = src_dir / f"{p.stem}-{n}{p.suffix}"
                n += 1
            if not dest.exists():
                shutil.copy2(p, dest)
                copied.append({"from": str(p), "to": str(dest)})
            sources.append(dest)
    else:
        sources = sorted(x for x in src_dir.iterdir() if x.is_file() and not x.name.startswith("."))
    stems: dict[str, Path] = {}
    for s in sources:
        if s.stem in stems and stems[s.stem] != s:
            raise Fail(f"two source clips share the name '{s.stem}' ({stems[s.stem].name}, {s.name}); "
                       "rename one so proxies and transcripts stay one-to-one")
        stems[s.stem] = s
    made, skipped = [], []
    for s in sources:
        info = probe_file(s)
        v = info.get("video")
        dest = proxy_dir / f"{s.stem}.mp4"
        if dest.exists() and dest.stat().st_mtime >= s.stat().st_mtime:
            skipped.append(str(dest))
            continue
        if not v:
            raise Fail(f"{s.name} has no video stream")
        dw, dh = v["display_width"], v["display_height"]
        scale = None
        if min(dw, dh) > 720:
            scale = "scale=-2:720" if dw >= dh else "scale=720:-2"
        encode(s, dest, scale=scale, crf=23, preset="veryfast", audio_kbps=128)
        made.append({"source": str(s), "proxy": str(dest), "needs_conform": info.get("needs_conform", [])})
    out({"ok": True, "copied": copied, "proxies": made, "up_to_date": skipped})


def cmd_conform(a) -> None:
    src = existing(a.file)
    info = probe_file(src)
    if not info.get("video"):
        raise Fail(f"{src.name} has no video stream")
    fps = a.fps or standard_fps(info["video"]["fps"])
    encode(src, Path(a.dest), fps=fps, crf=a.crf)
    out({"ok": True, "source": str(src), "dest": a.dest, "fps": fps, "fixed": info.get("needs_conform", []),
         "probe": probe_file(Path(a.dest))})


# ---------------------------------------------------------------- stabilize

def cmd_stabilize(a) -> None:
    src = existing(a.file).resolve()
    dest = Path(a.dest).resolve()
    if not 1 <= a.strength <= 10:
        raise Fail("--strength is 1 (gentle) to 10 (locked off)")
    if dest == src:
        raise Fail("destination is the input file; originals are never overwritten")
    if dest.parent.name == "source" and dest.parent.parent.name == "footage":
        raise Fail("destination is inside footage/source; that folder holds untouched originals only")
    info = probe_file(src)
    if not info.get("video"):
        raise Fail(f"{src.name} has no video stream")
    need("ffmpeg")
    if "vidstabdetect" not in run(["ffmpeg", "-hide_banner", "-filters"]).stdout:
        raise Fail("this ffmpeg build has no vidstab filters (libvidstab); install a full build "
                   "(Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`)")
    shakiness, smoothing = a.strength, a.strength * 3
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        # the transforms file is passed by bare name with cwd=tmp: a Windows drive colon breaks filter syntax
        def ff(args):
            proc = subprocess.run(["ffmpeg", "-y", "-v", "error", *args], cwd=tmp, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                raise Fail(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")
        ff(["-i", str(src), "-vf", f"vidstabdetect=shakiness={shakiness}:accuracy=15:result=t.trf",
            "-f", "null", "-"])
        vf = (f"vidstabtransform=input=t.trf:smoothing={smoothing}:zoom={a.zoom:g}:optzoom={0 if a.zoom else 1},"
              "unsharp=5:5:0.8:3:3:0.4")
        ff(["-i", str(src), "-vf", vf, "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "medium",
            "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart", str(dest)])
    out({"ok": True, "source": str(src), "dest": str(dest), "strength": a.strength,
         "filters": {"shakiness": shakiness, "smoothing": smoothing, "zoom": a.zoom, "optzoom": not a.zoom},
         "probe": probe_file(dest)})


# ---------------------------------------------------------------- silences

def parse_silences(log: str, duration: float) -> list[dict]:
    silences, start = [], None
    for line in log.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
            continue
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and start is not None:
            silences.append({"start": round(start, 3), "end": round(float(m.group(1)), 3)})
            start = None
    if start is not None:
        silences.append({"start": round(start, 3), "end": round(duration, 3)})
    return silences


def speech_from_silences(silences: list[dict], duration: float, pad: float, min_speech: float) -> list[dict]:
    speech, cursor = [], 0.0
    for s in silences:
        if s["start"] > cursor:
            speech.append([cursor, s["start"]])
        cursor = max(cursor, s["end"])
    if cursor < duration:
        speech.append([cursor, duration])
    padded: list[list[float]] = []
    for s, e in speech:
        if e - s < min_speech:
            continue
        s, e = max(0.0, s - pad), min(duration, e + pad)
        if padded and s <= padded[-1][1]:
            padded[-1][1] = max(padded[-1][1], e)
        else:
            padded.append([s, e])
    return [{"start": round(s, 3), "end": round(e, 3)} for s, e in padded]


def media_duration(path: Path) -> float:
    info = probe_file(path)
    dur = info.get("duration") or (info["audio"][0]["duration"] if info["audio"] else None)
    if not dur:
        raise Fail(f"cannot read the duration of {path}")
    return float(dur)


def cmd_silences(a) -> None:
    src = existing(a.file)
    info = probe_file(src)
    if not info["audio"]:
        raise Fail(f"{src.name} has no audio stream")
    duration = float(info["duration"])
    log = ffmpeg_log(["-i", str(src), "-vn", "-af", f"silencedetect=noise={a.threshold}:d={a.min}", "-f", "null", "-"])
    silences = parse_silences(log, duration)
    speech = speech_from_silences(silences, duration, a.pad, a.min_speech)
    kept = sum(s["end"] - s["start"] for s in speech)
    out({"ok": True, "file": str(src), "duration": duration, "threshold": a.threshold, "min_silence": a.min,
         "pad": a.pad, "silences": silences, "speech": speech, "speech_seconds": round(kept, 3),
         "removed_seconds": round(duration - kept, 3)}, dest=a.dest)


# ---------------------------------------------------------------- beats

SR, HOP = 11025, 256  # ~23 ms frames


def envelope(samples: array) -> list[float]:
    env = []
    for i in range(0, max(0, len(samples) - HOP), HOP):
        acc = 0
        for x in samples[i:i + HOP]:
            acc += x * x
        rms = math.sqrt(acc / HOP) / 32768.0
        env.append(math.log10(1.0 + 1000.0 * rms))
    return env


def onset_strength(env: list[float]) -> list[float]:
    return [0.0] + [max(0.0, env[i] - env[i - 1]) for i in range(1, len(env))]


def pick_onsets(flux: list[float], fps: float, min_gap: float = 0.1) -> list[int]:
    if not flux:
        return []
    peak = max(flux) or 1.0
    half = int(fps * 0.5)
    gap = int(fps * min_gap)
    picks: list[int] = []
    for i in range(1, len(flux) - 1):
        v = flux[i]
        if v < 0.08 * peak or v < flux[i - 1] or v < flux[i + 1]:
            continue
        lo, hi = max(0, i - half), min(len(flux), i + half)
        local = flux[lo:hi]
        mean = sum(local) / len(local)
        if v < mean * 1.5:
            continue
        if picks and i - picks[-1] < gap:
            if v > flux[picks[-1]]:
                picks[-1] = i
            continue
        picks.append(i)
    return picks


def estimate_period(flux: list[float], fps: float, min_bpm: float, max_bpm: float) -> float | None:
    n = len(flux)
    lo, hi = int(fps * 60 / max_bpm), int(fps * 60 / min_bpm) + 1
    if n < hi * 2:
        return None
    mean = sum(flux) / n
    x = [v - mean for v in flux]
    best, best_lag = -1e18, None
    for lag in range(max(1, lo), hi + 1):
        ac = sum(x[i] * x[i - lag] for i in range(lag, n)) / (n - lag)
        bpm = 60 * fps / lag
        weight = math.exp(-0.5 * (math.log2(bpm / 120.0) / 1.0) ** 2)  # mild prior against octave errors
        if ac * weight > best:
            best, best_lag = ac * weight, lag
    if best_lag is None:
        return None
    # refine to a fractional lag with a parabola over the neighbours
    def score(lag: int) -> float:
        return sum(x[i] * x[i - lag] for i in range(lag, n)) / (n - lag)
    if lo < best_lag < hi:
        y0, y1, y2 = score(best_lag - 1), score(best_lag), score(best_lag + 1)
        denom = y0 - 2 * y1 + y2
        if denom:
            return best_lag + 0.5 * (y0 - y2) / denom
    return float(best_lag)


def track_beats(flux: list[float], period: float, tightness: float = 100.0) -> list[int]:
    """Dynamic-programming beat tracker (Ellis 2007) over the onset envelope."""
    n = len(flux)
    if n == 0:
        return []
    peak = max(flux) or 1.0
    local = [v / peak for v in flux]
    score = local[:]
    back = [-1] * n
    lo, hi = int(round(period / 2)), int(round(period * 2))
    for i in range(n):
        best, arg = -1e18, -1
        for prev in range(max(0, i - hi), i - lo + 1):
            if prev < 0:
                continue
            penalty = -tightness * (math.log((i - prev) / period)) ** 2
            if score[prev] + penalty > best:
                best, arg = score[prev] + penalty, prev
        if arg >= 0 and best > 0:
            score[i] = local[i] + best
            back[i] = arg
    tail = range(max(0, n - int(period)), n)
    i = max(tail, key=lambda k: score[k])
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    return beats[::-1]


def cmd_beats(a) -> None:
    src = existing(a.file)
    raw = run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
              binary=True).stdout
    if not raw:
        raise Fail(f"{src.name} has no decodable audio")
    samples = array("h")
    samples.frombytes(raw[: len(raw) - len(raw) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    fps = SR / HOP
    flux = onset_strength(envelope(samples))
    onsets = pick_onsets(flux, fps)
    period = estimate_period(flux, fps, a.min_bpm, a.max_bpm)
    beats = track_beats(flux, period) if period else []
    out({"ok": True, "file": str(src), "duration": round(len(samples) / SR, 3),
         "bpm": round(60 * fps / period, 1) if period else None,
         "beats": [round(b / fps, 3) for b in beats],
         "onsets": [{"t": round(i / fps, 3), "strength": round(flux[i], 4)} for i in onsets],
         "accuracy": "times within ~23 ms; assumes a steady tempo; half/double-tempo errors possible; "
                     "no downbeats or bars. Cross-check with `npx hyperframes audio FILE --only beats --json`."},
        dest=a.dest)


# ---------------------------------------------------------------- grid

GRID_SMOOTH = 17
SPLICE_FADE_IN, SPLICE_FADE_OUT, TAIL_FADE = 0.008, 0.012, 1.5


def beat_times(data) -> tuple[list[float], float | None]:
    """(beat times, reported bpm) from hyperframes beats/audio output or footage.py beats output."""
    bpm = None
    found = None
    queue = [data]
    while queue and found is None:
        item = queue.pop(0)
        if isinstance(item, list):
            if item and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in item):
                found = [float(x) for x in item]
            elif item and all(isinstance(x, dict) for x in item):
                times = []
                for x in item:
                    t = next((x[k] for k in ("t", "time", "start", "seconds") if isinstance(x.get(k), (int, float))),
                             None)
                    if t is None:
                        break
                    times.append(float(t))
                else:
                    found = times
            continue
        if not isinstance(item, dict):
            continue
        if bpm is None and isinstance(item.get("bpm"), (int, float)):
            bpm = float(item["bpm"])
        for key in ("beatTimes", "beat_times", "times", "beats"):
            if key in item and item[key] is not None:
                queue.insert(0, item[key])
                break
        else:
            for key in ("audio", "analysis", "result", "data"):
                if isinstance(item.get(key), (dict, list)):
                    queue.append(item[key])
    if not found:
        raise Fail("no beat times found: expected beatTimes (npx hyperframes beats FILE --json), beats "
                   "(footage.py beats) or a list of {t} objects")
    times = sorted(found)
    if len(times) < 2:
        raise Fail("a beat grid needs at least two beats")
    if any(b - a <= 0 for a, b in zip(times, times[1:])):
        raise Fail("beat times must be strictly increasing")
    return times, bpm


def smooth_beats(times: list[float], window: int) -> list[float]:
    """Each beat refitted by a linear least-squares line over its `window` neighbours (index -> time)."""
    n = len(times)
    if window <= 1 or n < 3:
        return [round(t, 4) for t in times]
    half = window // 2
    smoothed = []
    for k in range(n):
        lo, hi = max(0, k - half), min(n, k + half + 1)
        xs = range(lo, hi)
        m = hi - lo
        mx = sum(xs) / m
        my = sum(times[lo:hi]) / m
        sxx = sum((x - mx) ** 2 for x in xs)
        sxy = sum((x - mx) * (times[lo + i] - my) for i, x in enumerate(xs))
        slope = sxy / sxx if sxx else 0.0
        smoothed.append(round(my + slope * (k - mx), 4))
    return smoothed


def median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


class Grid:
    """Beat k -> source seconds, as the coded promo's build.py computed it (fractional beats interpolate)."""

    def __init__(self, data: dict):
        times = data.get("times") if isinstance(data, dict) else None
        if not isinstance(times, list) or len(times) < 2:
            raise Fail("the grid needs \"times\" with at least two beats; run `footage.py grid build`")
        self.times = [float(t) for t in times]
        self.beat = float(data.get("beat") or median([b - a for a, b in zip(self.times, self.times[1:])]))
        self.bar = int(data.get("bar") or 4)
        if self.beat <= 0 or self.bar < 1:
            raise Fail("the grid's beat must be > 0 and bar >= 1")

    def at(self, k: float) -> float:
        t = self.times
        if k <= 0:
            return round(t[0] + k * self.beat, 3)
        i = int(math.floor(k))
        if i >= len(t) - 1:
            return round(t[-1] + (k - len(t) + 1) * self.beat, 3)
        return round(t[i] + (k - i) * (t[i + 1] - t[i]), 3)

    def beat_of(self, seconds: float) -> int:
        """The nearest beat index to a time in seconds (may fall outside the tracked range)."""
        t = self.times
        if seconds <= t[0]:
            return int(round((seconds - t[0]) / self.beat))
        if seconds >= t[-1]:
            return len(t) - 1 + int(round((seconds - t[-1]) / self.beat))
        lo, hi = 0, len(t) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if t[mid] <= seconds:
                lo = mid
            else:
                hi = mid
        return lo if seconds - t[lo] <= t[hi] - seconds else hi

    def label(self, k: float) -> str:
        """bar.beat of beat k, 1-based (beat 0 = 1.1); a fraction is shown as +0.5."""
        whole = int(math.floor(k + 1e-9))
        bar, beat = divmod(whole, self.bar)
        frac = k - whole
        return f"{bar + 1}.{beat + 1}" + (f"+{frac:g}" if frac > 1e-9 else "")


def parse_beat_list(text: str, what: str) -> list[float]:
    values = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(float(part))
        except ValueError:
            raise Fail(f"{what} takes numbers separated by commas, got '{part}'")
    if not values:
        raise Fail(f"{what} needs at least one value")
    return values


def parse_segments(text: str) -> list[tuple[float, float | None]]:
    """'0-40,144-176,368-' -> [(0, 40), (144, 176), (368, None)]; beats, an open end means the song's end."""
    segs = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        a, sep, b = part.partition("-")
        if not sep:
            raise Fail(f"--segments takes START-END beat ranges, got '{part}'")
        try:
            start = float(a)
            end = None if b.strip() in ("", "end") else float(b)
        except ValueError:
            raise Fail(f"--segments takes START-END beat ranges, got '{part}'")
        if end is not None and end <= start:
            raise Fail(f"segment '{part}' ends before it starts")
        if end is None and part != text.split(",")[-1].strip():
            raise Fail("only the last segment may run to the song's end")
        segs.append((start, end))
    if not segs:
        raise Fail("--segments needs at least one START-END beat range")
    return segs


def cmd_grid_build(a) -> None:
    data = read_json_file(a.beats)
    times, reported = beat_times(data)
    if a.smooth < 0 or (a.smooth and a.smooth % 2 == 0):
        raise Fail("--smooth is an odd window size (default 17) or 0 for none")
    if a.bar < 1:
        raise Fail("--bar must be at least 1")
    smoothed = smooth_beats(times, a.smooth)
    beat = round(median([b - a_ for a_, b in zip(smoothed, smoothed[1:])]), 4)
    jitter = max(abs(s - t) for s, t in zip(smoothed, times))
    res = {"ok": True, "bpm": round(60 / beat, 1), "beat": beat, "first": smoothed[0], "count": len(smoothed),
           "bar": a.bar, "bars": math.ceil(len(smoothed) / a.bar), "times": smoothed, "smooth": a.smooth,
           "source": str(a.beats), "bpm_reported": reported, "max_shift": round(jitter, 4),
           "note": "times are source seconds of beats 0..count-1; `grid at K` and `grid snap T` read them"}
    out(res, dest=a.dest)


def cmd_grid_at(a) -> None:
    grid = Grid(read_json_file(a.grid))
    if a.bar:
        grid.bar = a.bar
    beats = parse_beat_list(a.beats, "K")
    out({"ok": True, "grid": str(a.grid), "beat": grid.beat, "bar": grid.bar,
         "beats": [{"beat": k, "seconds": grid.at(k), "label": grid.label(k),
                    "tracked": 0 <= k <= len(grid.times) - 1} for k in beats]})


def cmd_grid_snap(a) -> None:
    grid = Grid(read_json_file(a.grid))
    if a.bar:
        grid.bar = a.bar
    rows = []
    for t in parse_beat_list(a.times, "T"):
        k = grid.beat_of(t)
        snapped = grid.at(k)
        rows.append({"seconds": t, "beat": k, "snapped": snapped, "delta": round(snapped - t, 3),
                     "label": grid.label(k)})
    out({"ok": True, "grid": str(a.grid), "beat": grid.beat, "bar": grid.bar, "times": rows})


def join_filter(segments: list[tuple[float, float]]) -> str:
    """ffmpeg filter_complex joining source ranges (seconds) with short fades at every splice."""
    parts, labels = [], []
    last = len(segments) - 1
    for i, (a0, a1) in enumerate(segments):
        d = a1 - a0
        fin = "" if i == 0 else f",afade=t=in:d={SPLICE_FADE_IN:g}"
        if i < last:
            fout = f",afade=t=out:st={max(0.0, d - SPLICE_FADE_OUT):.3f}:d={SPLICE_FADE_OUT:g}"
        else:
            tail = min(TAIL_FADE, d)
            fout = f",afade=t=out:st={max(0.0, d - tail):.3f}:d={tail:g}"
        parts.append(f"[0:a]atrim=start={a0:.3f}:end={a1:.3f},asetpts=PTS-STARTPTS{fin}{fout}[a{i}]")
        labels.append(f"[a{i}]")
    return ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(segments)}:v=0:a=1[out]"


def cmd_grid_join(a) -> None:
    grid = Grid(read_json_file(a.grid))
    if a.bar:
        grid.bar = a.bar
    music = existing(a.music)
    dest = Path(a.dest)
    if dest.resolve() == music.resolve():
        raise Fail("destination is the music file; sources are never overwritten")
    segs = parse_segments(a.segments)
    song_end = a.end
    if any(end is None for _, end in segs) and song_end is None:
        song_end = media_duration(music)
    ranges, rows, video_t, video_k = [], [], 0.0, 0.0
    for start, end in segs:
        src0 = 0.0 if start == 0 else grid.at(start)
        src1 = song_end if end is None else grid.at(end)
        if src1 <= src0:
            raise Fail(f"segment {start:g}-{'end' if end is None else f'{end:g}'} is empty "
                       f"({src0:.3f}-{src1:.3f} s)")
        length = round(src1 - src0, 3)
        beats = (end - start) if end is not None else (src1 - src0) / grid.beat
        rows.append({"beats": [start, end], "source": [round(src0, 3), round(src1, 3)],
                     "video": [round(video_t, 3), round(video_t + length, 3)],
                     "video_beats": [round(video_k, 3), round(video_k + beats, 3)]})
        ranges.append((src0, src1))
        video_t, video_k = video_t + length, video_k + beats
    fc = join_filter(ranges)
    dest.parent.mkdir(parents=True, exist_ok=True)
    codec = ["-c:a", "libmp3lame", "-b:a", "256k"] if dest.suffix.lower() == ".mp3" else \
        ["-c:a", "aac", "-b:a", "256k"] if dest.suffix.lower() in (".m4a", ".aac", ".mp4") else []
    run(["ffmpeg", "-v", "error", "-y", "-i", str(music), "-filter_complex", fc, "-map", "[out]", *codec, str(dest)])
    beat_map = []
    for seg in rows:
        k0, k1 = seg["video_beats"]
        v0, s0 = seg["video"][0], seg["source"][0]
        k = int(math.ceil(k0 - 1e-9))
        while k < k1 - 1e-9:
            src = grid.at(seg["beats"][0] + (k - k0))
            beat_map.append({"video_beat": k, "video_seconds": round(v0 + src - s0, 3),
                             "source_beat": round(seg["beats"][0] + (k - k0), 3), "source_seconds": src,
                             "label": grid.label(k)})
            k += 1
    out({"ok": True, "dest": str(dest), "music": str(music), "duration": round(video_t, 3),
         "beat": grid.beat, "bar": grid.bar, "video_beats": round(video_k, 3), "segments": rows,
         "map": beat_map, "filter": fc,
         "note": "video_seconds of a video beat = segment video start + (source seconds - segment source start); "
                 "place the track on lane 12 at data-start 0 with no data-media-start"})


# ---------------------------------------------------------------- trim / scenes

def cmd_trim(a) -> None:
    src = existing(a.file)
    if a.out_ <= a.in_:
        raise Fail("--out must be after --in")
    encode(src, Path(a.dest), start=a.in_, dur=a.out_ - a.in_, fps=a.fps)
    out({"ok": True, "source": str(src), "in": a.in_, "out": a.out_, "dest": a.dest,
         "duration": probe_file(Path(a.dest))["duration"]})


def parse_scenes(log: str) -> list[dict]:
    scenes, t = [], None
    for line in log.splitlines():
        m = re.search(r"pts_time:\s*([\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"lavfi\.scene_score=([\d.]+)", line)
        if m and t is not None:
            scenes.append({"t": round(t, 3), "score": round(float(m.group(1)), 3)})
            t = None
    return scenes


def cmd_scenes(a) -> None:
    src = existing(a.file)
    log = ffmpeg_log(["-i", str(src), "-an", "-vf", f"select='gt(scene,{a.threshold})',metadata=print",
                      "-f", "null", "-"])
    out({"ok": True, "file": str(src), "threshold": a.threshold, "scenes": parse_scenes(log)}, dest=a.dest)


# ---------------------------------------------------------------- cutlist

def load_ranges(path: str | None, keys: tuple[str, ...]) -> list[tuple[float, float]] | None:
    if not path:
        return None
    data = read_json_file(path)
    items = data
    if isinstance(data, dict):
        items = next((data[k] for k in keys if k in data), None)
        if items is None:
            raise Fail(f"{path} has none of {', '.join(keys)}")
    ranges = []
    for it in items:
        if isinstance(it, dict):
            if it.get("cut") is False:
                continue
            ranges.append((float(it["start"]), float(it["end"])))
        else:
            ranges.append((float(it[0]), float(it[1])))
    return sorted(ranges)


def subtract(keep: list[tuple[float, float]], remove: list[tuple[float, float]]) -> list[tuple[float, float]]:
    result = []
    for ks, ke in keep:
        pieces = [(ks, ke)]
        for rs, re_ in remove:
            nxt = []
            for ps, pe in pieces:
                if re_ <= ps or rs >= pe:
                    nxt.append((ps, pe))
                    continue
                if rs > ps:
                    nxt.append((ps, rs))
                if re_ < pe:
                    nxt.append((re_, pe))
            pieces = nxt
        result.extend(pieces)
    return result


def build_cutlist(keep: list[tuple[float, float]], remove: list[tuple[float, float]], fps: float | None,
                  start: float, prefix: str, min_clip: float, merge_gap: float) -> list[dict]:
    ranges = subtract(sorted(keep), remove)
    merged: list[list[float]] = []
    for s, e in ranges:
        if merged and s - merged[-1][1] < merge_gap:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    def snap(t: float) -> float:
        return round(round(t * fps) / fps, 4) if fps else round(t, 3)

    clips, cursor, n = [], start, 0
    for s, e in merged:
        s, e = snap(s), snap(e)
        if e - s < min_clip:
            continue
        n += 1
        dur = round(e - s, 4)
        clips.append({"id": f"{prefix}-{n:03d}", "media_start": s, "duration": dur, "start": round(cursor, 4)})
        cursor = snap(cursor + dur) if fps else round(cursor + dur, 4)
    return clips


def clip_html(clips: list[dict], src: str, video_track: int = 0, audio_track: int = 10,
              group: str = "voice") -> str:
    lines = []
    for c in clips:
        t = f'data-start="{c["start"]}" data-duration="{c["duration"]}" data-media-start="{c["media_start"]}"'
        link = f'data-link="{c["id"]}" data-sync-origin="{c["id"]}"'
        lines.append(f'<video id="{c["id"]}" class="clip" src="{src}" muted playsinline {t} '
                     f'data-track-index="{video_track}" {link}></video>')
        lines.append(f'<audio id="{c["id"]}-a" src="{src}" {t} data-track-index="{audio_track}" '
                     f'data-audio-group="{group}" {link}></audio>')
    return "\n".join(lines)


def cmd_cutlist(a) -> None:
    keep = load_ranges(a.keep, ("speech", "keep", "ranges"))
    if keep is None:
        if a.duration is None:
            raise Fail("give --keep (e.g. the silences output) or --duration for the whole clip")
        keep = [(0.0, a.duration)]
    remove = load_ranges(a.remove, ("fillers", "remove", "ranges", "cuts")) or []
    clips = build_cutlist(keep, remove, a.fps, a.start, a.prefix, a.min_clip, a.merge_gap)
    total = round(sum(c["duration"] for c in clips), 3)
    res = {"ok": True, "source": a.source, "clips": clips, "count": len(clips), "duration": total,
           "timeline_end": round(a.start + total, 3),
           "source_seconds": round(sum(e - s for s, e in keep), 3)}
    if a.html:
        res["html"] = clip_html(clips, a.source)
    out(res)


# ---------------------------------------------------------------- contact

def cmd_contact(a) -> None:
    src = existing(a.file)
    if a.fps <= 0 or a.cols < 1 or a.width < 16:
        raise Fail("--fps must be > 0, --cols >= 1 and --width >= 16")
    duration = media_duration(src)
    start = max(0.0, a.start or 0.0)
    end = min(duration, a.end) if a.end is not None else duration
    if end <= start:
        raise Fail(f"nothing to sample between {start} s and {end} s (the file is {duration} s)")
    n = max(1, math.ceil((end - start) * a.fps - 1e-6))
    cols = min(a.cols, n)
    rows = math.ceil(n / cols)
    dest = Path(a.dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(src),
         "-vf", f"fps={a.fps:g},scale={a.width}:-2,tile={cols}x{rows}", "-frames:v", "1", "-update", "1",
         str(dest)])
    if not dest.is_file():
        raise Fail(f"ffmpeg wrote no image to {dest}")
    tiles = [{"t": round(start + k / a.fps, 3), "row": k // cols, "col": k % cols} for k in range(n)]
    out({"ok": True, "file": str(src), "dest": str(dest), "fps": a.fps, "cols": cols, "rows": rows,
         "tile_width": a.width, "tiles": tiles})


# ---------------------------------------------------------------- canvas

CANVAS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350),
          "4:3": (1440, 1080), "3:4": (1080, 1440), "2.39:1": (1920, 804)}


def canvas_size(aspect: str) -> tuple[int, int]:
    """Named aspects from the table; any other W:H gets a long side of 1920, even pixels."""
    if aspect in CANVAS:
        return CANVAS[aspect]
    m = re.fullmatch(r"\s*([\d.]+)\s*[:x/]\s*([\d.]+)\s*", aspect or "")
    if not m or not float(m.group(1)) or not float(m.group(2)):
        raise Fail(f"aspect '{aspect}' is not W:H, e.g. 9:16")
    aw, ah = float(m.group(1)), float(m.group(2))
    w, h = (1920, 1920 * ah / aw) if aw >= ah else (1920 * aw / ah, 1920)
    w, h = int(round(w / 2) * 2), int(round(h / 2) * 2)
    return w, h


def cmd_canvas(a) -> None:
    w, h = canvas_size(a.aspect)
    out({"ok": True, "aspect": a.aspect, "width": w, "height": h})


# ---------------------------------------------------------------- assemble

IMAGE = {".png", ".jpg", ".jpeg", ".webp"}
USABLE_RE = re.compile(r"(?:usable|range)\D*?(\d+(?:\.\d+)?)\s*s?\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)", re.I)
ALT_RE = re.compile(r"^\s*(take-\d{2,}(?:-\d{2})?)[^:]*:\s*alternate\s*:?\s*(.*)$", re.I)


def project_json(project: Path, rel: str, required: bool = False):
    path = project / rel
    if not path.is_file():
        if required:
            raise Fail(f"missing {path}")
        return None
    return read_json_file(path)


def usable_range(note: str | None) -> tuple[float, float] | None:
    m = USABLE_RE.search(note or "")
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    return (lo, hi) if hi > lo else None


def asset_path(rel: str) -> str:
    """Where a project file sits inside the composition: footage/source/X -> assets/footage/X."""
    rel = rel.replace("\\", "/").lstrip("./")
    if rel.startswith("footage/source/"):
        return "assets/footage/" + rel[len("footage/source/"):]
    return "assets/" + rel


def parse_source(src: str) -> tuple[str, float | None, float | None]:
    path, _, frag = src.partition("#")
    m = re.fullmatch(r"t=([\d.]+)(?:,([\d.]+))?", frag) if frag else None
    if frag and not m:
        raise Fail(f"source '{src}' has a fragment other than #t=start,end")
    start = float(m.group(1)) if m else None
    end = float(m.group(2)) if m and m.group(2) else None
    return path, start, end


def media_info(path: Path) -> dict | None:
    if not path.is_file() or not shutil.which("ffprobe"):
        return None
    try:
        info = probe_file(path)
    except Fail:
        return None
    return {"duration": info.get("duration"), "audio": bool(info.get("audio"))}


def alternates(project: Path, sid: str, rejected: list) -> list[dict]:
    found = []
    for entry in rejected or []:
        m = ALT_RE.match(str(entry))
        if not m:
            continue
        take = m.group(1)
        folder = project / "shots" / sid
        files = sorted(p for p in folder.glob(f"{take}.*") if p.suffix.lower() != ".json") if folder.is_dir() else []
        found.append({"take": take, "path": files[0].relative_to(project).as_posix() if files else None,
                      "note": m.group(2).strip()})
    return found


def pairs(values: list[str], flag: str) -> dict[str, str]:
    result = {}
    for v in values or []:
        if "=" not in v:
            raise Fail(f"{flag} takes SHOT=VALUE, got '{v}'")
        k, val = v.split("=", 1)
        result[k.strip()] = val.strip()
    return result


def wants_native(shot: dict) -> bool:
    cues_ = shot.get("audio_cues") or []
    if isinstance(cues_, str):
        cues_ = [cues_]
    return bool(str(shot.get("dialogue") or "").strip()) or any(
        re.search(r"\b(native|sync)\b", str(c), re.I) for c in cues_)


def png_size(path: Path) -> tuple[float, float] | None:
    """Pixel size of a PNG, or the viewBox (else width/height) of an SVG; None when unreadable."""
    if path.suffix.lower() == ".svg":
        import xml.etree.ElementTree as ET
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            return None
        parts = (root.get("viewBox") or "").replace(",", " ").split()
        try:
            if len(parts) == 4 and float(parts[2]) > 0 and float(parts[3]) > 0:
                return float(parts[2]), float(parts[3])
            w = re.match(r"\s*([0-9.]+)", root.get("width") or "")
            h = re.match(r"\s*([0-9.]+)", root.get("height") or "")
            return (float(w.group(1)), float(h.group(1))) if w and h else None
        except ValueError:
            return None
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    w, h = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return (w, h) if w and h else None


def bible_file(project: Path, rel_png: str) -> str:
    """A bible asset's project-relative path: the .svg when the coded project has one, else the .png."""
    svg = rel_png[:-4] + ".svg"
    return svg if (project / svg).is_file() and not (project / rel_png).is_file() else rel_png


def pct(v: float) -> str:
    return f"{round(v * 100, 3) + 0.0:g}%"  # + 0.0 turns -0 into 0


def rig_parts(project: Path, shot: dict, width: int, height: int) -> tuple[list[dict], list[str]]:
    """Plate and layer images of a rig shot, placed as layers.py compose places them.

    Each part: id, file (project-relative), role, style. The plate covers the frame, then the
    view crops it (cx/cy a point of the plate, zoom >= 1); a layer's feet stand at y.
    """
    sid, notes, parts = shot.get("id"), [], []
    plate = shot.get("plate")
    if not isinstance(plate, str) or "/" not in plate:
        raise Fail(f"rig shot {sid} has no plate (LOC/NAME); route it to bikin-storyboard")
    loc, name = plate.split("/", 1)
    plate_rel = bible_file(project, f"bible/locations/{loc}/plates/{name}.png")
    view = shot.get("view") if isinstance(shot.get("view"), dict) else {}
    cx, cy = float(view.get("cx", 0.5)), float(view.get("cy", 0.5))
    zoom = max(1.0, float(view.get("zoom", 1.0)))
    size = png_size(project / plate_rel) or (width, height)
    scale = max(width / size[0], height / size[1])
    bw, bh = size[0] * scale / width, size[1] * scale / height  # the covering plate, in frame units
    x0 = min(max(cx * bw - 0.5 / zoom, 0.0), bw - 1 / zoom)
    y0 = min(max(cy * bh - 0.5 / zoom, 0.0), bh - 1 / zoom)
    parts.append({"id": f"v-{sid}-plate", "file": plate_rel, "role": "plate",
                  "style": f"position:absolute;left:{pct(-x0 * zoom)};top:{pct(-y0 * zoom)};"
                           f"width:{pct(bw * zoom)};height:{pct(bh * zoom)};z-index:0"})
    if view.get("blur") or shot.get("grade"):
        notes.append(f"{sid}: the view's blur or the grade is not rebuilt here; use a plate derived with it "
                     "(layers.py derive) or a media treatment")
    for i, layer in enumerate(shot.get("layers") or []):
        if not (isinstance(layer, dict) and isinstance(layer.get("asset"), str) and "/" in layer["asset"]
                and all(isinstance(layer.get(f), (int, float)) for f in ("x", "y", "h"))):
            raise Fail(f"rig shot {sid} layer {i} needs asset ENTITY/CUTOUT and numeric x, y, h")
        ent, cut = layer["asset"].split("/", 1)
        rel = next((f"bible/{kind}/{ent}/cutouts/{cut}{ext}" for kind in ("characters", "props", "locations")
                    for ext in (".png", ".svg") if (project / f"bible/{kind}/{ent}/cutouts/{cut}{ext}").is_file()),
                   f"bible/characters/{ent}/cutouts/{cut}.png")
        x, y, h = float(layer["x"]), float(layer["y"]), float(layer["h"])
        st = png_size(project / rel)
        if st:
            w = h * height * st[0] / st[1] / width
            box = f"left:{pct(x - w / 2)};width:{pct(w)};"
            flip = ";transform:scaleX(-1)" if layer.get("flip") else ""
        else:
            box = f"left:{pct(x)};"
            flip = ";transform:translateX(-50%)" + (" scaleX(-1)" if layer.get("flip") else "")
        parts.append({"id": f"v-{sid}-{ent}-{i + 1}", "file": rel, "role": "layer", "asset": layer["asset"],
                      "style": f"position:absolute;{box}top:{pct(y - h)};height:{pct(h)};z-index:{i + 1}{flip}"})
    return parts, notes


def element(c: dict) -> list[str]:
    t = f'data-start="{c["start"]}" data-duration="{c["duration"]}"'
    if c["kind"] == "rig":
        cam = f' data-camera="{c["camera"]}"' if c.get("camera") else ""
        lines = [f'<div id="{c["id"]}" class="clip rig" {t} data-track-index="0"{cam} style="overflow:hidden">']
        for part in c["parts"]:
            asset = f' data-asset="{part["asset"]}"' if part.get("asset") else ""
            lines.append(f'  <img id="{part["id"]}" class="rig-{part["role"]}" src="{part["src"]}"{asset} '
                         f'style="{part["style"]}">')
        return lines + ["</div>"]
    if c["kind"] == "coded":
        return [f'<div id="{c["id"]}" class="clip coded" {t} data-track-index="0" data-code="{c["src"]}" '
                f'style="position:absolute;inset:0;overflow:hidden">',
                f'  <!-- bikin-edit: inline the fragment {c["src"]} here (its style, markup and script), with '
                f'`const T0 = {c["start"]};` before its script so its tweens on tl land at this clip -->',
                "</div>"]
    if c["kind"] == "still":
        cam = f' data-camera="{c["camera"]}"' if c.get("camera") else ""
        return [f'<img id="{c["id"]}" class="clip" src="{c["src"]}" {t} data-track-index="0"{cam}>']
    t += f' data-media-start="{c["media_start"]}"'
    if not c["audio"]:
        return [f'<video id="{c["id"]}" class="clip" src="{c["src"]}" muted playsinline {t} data-track-index="0">'
                f'</video>']
    link = f'data-link="{c["id"]}" data-sync-origin="{c["id"]}"'
    return [f'<video id="{c["id"]}" class="clip" src="{c["src"]}" muted playsinline {t} data-track-index="0" '
            f'{link}></video>',
            f'<audio id="{c["id"]}-a" src="{c["src"]}" {t} data-track-index="10" data-audio-group="voice" '
            f'{link}></audio>']


def place_asset(project: Path, rel: str, asset: str) -> str:
    src, dest = project / rel, project / "edit" / "hyperframes" / asset
    if dest.exists():
        return "kept"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dest)
        return "linked"
    except OSError:
        shutil.copy2(src, dest)
        return "copied"


def cmd_assemble(a) -> None:
    project = Path(a.project)
    board = project_json(project, "board/shotlist.json", required=True)
    shots = board.get("shots") if isinstance(board, dict) else None
    if not isinstance(shots, list) or not shots:
        raise Fail("board/shotlist.json has no shots")
    manifest = project_json(project, "production.json") or {}
    sel = project_json(project, "shots/selects.json") or {}
    selects, cut = sel.get("selects") or {}, sel.get("cut") or {}
    notes, rejected = sel.get("notes") or {}, sel.get("rejected") or {}
    quote = project_json(project, "previz/quote.json") or {}
    still_ids = {q.get("id") for q in quote.get("shots") or [] if q.get("mode") == "still"}
    quoted = {q.get("id"): q.get("mode") for q in quote.get("shots") or [] if isinstance(q, dict)}

    def mode_of(shot: dict) -> str | None:
        if shot.get("id") in quoted:
            return quoted[shot["id"]]
        return shot["generate"].get("mode") if isinstance(shot.get("generate"), dict) else None

    def is_rig(shot: dict) -> bool:
        return mode_of(shot) == "rig"

    def is_coded(shot: dict) -> bool:
        return mode_of(shot) == "coded"
    fps = a.fps or board.get("fps") or 30
    aspect = board.get("aspect") or manifest.get("aspect") or "16:9"
    width, height = canvas_size(aspect)
    windows = {k: float(v) for k, v in pairs(a.window, "--window").items()}
    sound = pairs(a.sound, "--sound")
    for k, v in sound.items():
        if v not in ("on", "off"):
            raise Fail(f"--sound {k}={v}: use on or off")
    known = {s.get("id") for s in shots}
    for k in list(windows) + list(sound):
        if k not in known:
            raise Fail(f"no shot '{k}' in the shot list")

    def snap(t: float) -> float:
        return round(round(t * fps) / fps, 4)

    clips, missing, missing_files, warnings, skipped = [], [], [], [], []
    cursor = 0.0
    for shot in shots:
        sid = shot.get("id")
        if sid in cut:
            skipped.append({"shot": sid, "cut": cut[sid]})
            continue
        dur = shot.get("duration")
        if not isinstance(dur, (int, float)) or dur <= 0:
            raise Fail(f"shot {sid} has no duration")
        note = notes.get(sid)
        usable = usable_range(note)
        clip = {"id": f"v-{sid}", "shot": sid, "note": note, "usable": list(usable) if usable else None,
                "alternates": alternates(project, sid, rejected.get(sid))}
        pick = selects.get(sid)
        if shot.get("generate") is None and shot.get("source"):
            rel, ms, me = parse_source(shot["source"])
            length = (me - ms) if ms is not None and me is not None else dur
            if abs(length - dur) > 1 / fps:
                warnings.append(f"{sid}: footage range is {length:g} s, the shot list says {dur:g} s; "
                                "the range is used")
            clip.update(kind="footage", file=rel, media_start=snap(windows.get(sid, ms or 0.0)),
                        duration=snap(length), audio=sound.get(sid, "on") == "on")
        elif is_rig(shot) and not pick:
            parts, rig_notes = rig_parts(project, shot, width, height)
            warnings.extend(rig_notes)
            clip.update(kind="rig", file=None, media_start=None, duration=snap(dur), audio=False,
                        camera=shot.get("camera"), action=shot.get("action"), parts=parts)
        elif is_coded(shot) and not pick:
            code = shot.get("code") if isinstance(shot.get("code"), str) and shot.get("code").strip() else None
            if not code:
                raise Fail(f"coded shot {sid} has no \"code\" (board/code/{sid}.html); route it to bikin-storyboard")
            clip.update(kind="coded", file=code, media_start=None, duration=snap(dur), audio=False,
                        camera=shot.get("camera"), action=shot.get("action"))
        elif sid in still_ids or (pick and Path(pick).suffix.lower() in IMAGE):
            rel = pick if pick and Path(pick).suffix.lower() in IMAGE else (shot.get("frame")
                                                                           or f"board/frames/{sid}.png")
            clip.update(kind="still", file=rel, media_start=None, duration=snap(dur), audio=False,
                        camera=shot.get("camera"))
        elif pick:
            info = media_info(project / pick)
            start = windows.get(sid, usable[0] if usable else 0.0)
            if usable and start + dur > usable[1] + 1 / fps:
                warnings.append(f"{sid}: the window {start:g}-{start + dur:g} s runs past the usable range "
                                f"{usable[0]:g}-{usable[1]:g} s; choose a window inside it or ask for a new take")
            if info and info["duration"] and start + dur > info["duration"] + 1 / fps:
                warnings.append(f"{sid}: the take is {info['duration']:g} s; a window from {start:g} s for "
                                f"{dur:g} s runs past its end and shows black")
            native = sound.get(sid) == "on" or (sid not in sound and wants_native(shot)
                                                 and bool(info and info["audio"]))
            clip.update(kind="generated", file=pick, media_start=snap(start), duration=snap(dur), audio=native)
        else:
            missing.append(sid)
            continue
        if clip["kind"] == "rig":
            for part in clip["parts"]:
                part["src"] = asset_path(part["file"])
                if not (project / part["file"]).is_file():
                    missing_files.append(part["file"])
        else:
            clip["src"] = asset_path(clip["file"])
            if not (project / clip["file"]).is_file():
                missing_files.append(clip["file"])
        clip["start"] = round(cursor, 4)
        cursor = snap(cursor + clip["duration"])
        clips.append(clip)

    placed = {}
    if a.copy_assets and not missing and not missing_files:
        for c in clips:
            for item in c["parts"] if c["kind"] == "rig" else [c]:
                placed[item["src"]] = place_asset(project, item["file"], item["src"])
    html = "\n".join(line for c in clips for line in element(c))
    blocked = bool(missing or missing_files)
    res = {"ok": not blocked, "fps": fps, "aspect": aspect, "canvas": {"width": width, "height": height},
           "duration": round(cursor, 4), "count": len(clips), "clips": clips, "skipped_cut": skipped,
           "missing": missing, "missing_files": missing_files, "warnings": warnings, "html": html}
    if placed:
        res["assets"] = placed
    if missing:
        res["reason"] = ("no select and no cut entry for " + ", ".join(missing)
                         + "; route to bikin-generate (a rejected take was rejected for a reason the user saw)")
    elif missing_files:
        res["reason"] = ("files named in the shot list or selects are missing: " + ", ".join(missing_files)
                         + "; a missing plate or cutout goes back to bikin-storyboard")
    out(res, 1 if blocked else 0)


# ---------------------------------------------------------------- stats

class Timeline(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root: dict | None = None
        self.clips: list[dict] = []

    def handle_starttag(self, tag, attrs):
        d = {k: v for k, v in attrs}
        if self.root is None and "data-composition-id" in d:
            self.root = d
            return
        if "data-track-index" in d and "data-start" in d:
            self.clips.append({"tag": tag, **d})

    handle_startendtag = handle_starttag


def number(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def cmd_stats(a) -> None:
    comp = Path(a.composition)
    index = comp / "index.html" if comp.is_dir() else comp
    if not index.is_file():
        raise Fail(f"no index.html at {comp}")
    tl = Timeline()
    tl.feed(index.read_text(encoding="utf-8-sig"))
    if not tl.root:
        raise Fail(f"{index} has no root element with data-composition-id")
    runtime = number(tl.root.get("data-duration"))
    lanes: dict[int, list[dict]] = {}
    unresolved = []
    for c in tl.clips:
        lane = number(c.get("data-track-index"))
        start, dur = number(c.get("data-start")), number(c.get("data-duration"))
        if lane is None:
            continue
        if start is None or dur is None:
            unresolved.append(c.get("id"))
            continue
        lanes.setdefault(int(lane), []).append({"id": c.get("id"), "start": start, "end": start + dur})
    a_roll, b_roll = sorted(lanes.get(0, []), key=lambda x: x["start"]), lanes.get(1, [])
    shots = len(a_roll) + len(b_roll)
    cuts = max(0, len(a_roll) - 1) + 2 * len(b_roll)
    avg = round(runtime / (cuts + 1), 3) if runtime and shots else None
    gaps, cursor = [], 0.0
    for c in a_roll:
        if c["start"] - cursor > 0.02:
            gaps.append([round(cursor, 3), round(c["start"], 3)])
        cursor = max(cursor, c["end"])
    if runtime and runtime - cursor > 0.02 and a_roll:
        gaps.append([round(cursor, 3), round(runtime, 3)])
    res = {"ok": True, "composition": str(index), "runtime": runtime,
           "canvas": {"width": number(tl.root.get("data-width")), "height": number(tl.root.get("data-height"))},
           "shots": shots, "cuts": cuts, "avg_shot_seconds": avg, "lane0_gaps": gaps,
           "unresolved_times": unresolved, "checks": []}

    def check(cid: str, ok: bool, **kw):
        res["checks"].append({"id": cid, "ok": ok, **kw})

    if gaps:
        check("picture_gaps", False, gaps=gaps, note="lane 0 is empty here; the render shows black unless "
                                                    "another lane covers it")
    if a.project:
        project = Path(a.project)
        target = (project_json(project, "production.json") or {}).get("target_seconds")
        if target and runtime:
            dev = (runtime - target) / target
            check("target_length", abs(dev) <= 0.10, runtime=runtime, target=target,
                  deviation=f"{dev:+.1%}", tolerance="10%")
        style = (project_json(project, "style/style-lock.json") or {}).get("edit") or {}
        want = style.get("avg_shot_seconds")
        if want and avg:
            res["style_avg_shot_seconds"] = want
            res["avg_vs_style"] = round(avg / want, 2)
    if a.render:
        dur = media_duration(existing(a.render))
        ok = runtime is not None and abs(dur - runtime) <= 0.05
        check("render_duration", ok, render=round(dur, 3), root=runtime,
              note=None if ok else "the render's length differs from the root data-duration; a clip ends "
                                   "early or the root is wrong")
    res["ok"] = all(c["ok"] for c in res["checks"])
    out(res, 0 if res["ok"] else 1)


# ---------------------------------------------------------------- main

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("probe", help="describe media files")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_probe)

    s = sub.add_parser("proxy", help="copy clips into footage/source and make 720p proxies")
    s.add_argument("--project", required=True)
    s.add_argument("files", nargs="*")
    s.set_defaults(fn=cmd_proxy)

    s = sub.add_parser("conform", help="full-res CFR H.264 copy of a hard-to-decode source")
    s.add_argument("file")
    s.add_argument("--dest", required=True)
    s.add_argument("--fps", type=float, help="target frame rate (default: nearest standard to the source)")
    s.add_argument("--crf", type=int, default=16)
    s.set_defaults(fn=cmd_conform)

    s = sub.add_parser("silences", help="silences and padded speech segments")
    s.add_argument("file")
    s.add_argument("--threshold", default="-35dB", help="noise floor; raise toward -30dB in noisy rooms")
    s.add_argument("--min", type=float, default=0.4, help="shortest silence to cut, seconds")
    s.add_argument("--pad", type=float, default=0.12, help="seconds kept either side of speech")
    s.add_argument("--min-speech", type=float, default=0.1, help="drop speech blips shorter than this")
    s.add_argument("--dest", help="also write the result here, e.g. footage/transcripts/<clip>.silences.json")
    s.set_defaults(fn=cmd_silences)

    s = sub.add_parser("beats", help="onsets, tempo and beat grid")
    s.add_argument("file")
    s.add_argument("--min-bpm", type=float, default=60)
    s.add_argument("--max-bpm", type=float, default=180)
    s.add_argument("--dest", help="also write the result here")
    s.set_defaults(fn=cmd_beats)

    g = sub.add_parser("grid", help="the project's beat grid: build, at, snap, join")
    gs = g.add_subparsers(dest="grid_cmd", required=True)
    s = gs.add_parser("build", help="smooth a beat tracker's times into board/beats.json")
    s.add_argument("--beats", required=True, help="hyperframes beats/audio JSON or footage.py beats output")
    s.add_argument("--smooth", type=int, default=GRID_SMOOTH, help="odd least-squares window in beats (default 17)")
    s.add_argument("--bar", type=int, default=4, help="beats per bar for labels (default 4)")
    s.add_argument("--dest", help="also write the grid here, e.g. board/beats.json")
    s.set_defaults(fn=cmd_grid_build)
    s = gs.add_parser("at", help="source seconds and bar.beat of beats")
    s.add_argument("beats", help="K[,K...] beat indexes, fractions allowed (0 = the first beat)")
    s.add_argument("--grid", required=True, help="board/beats.json from `grid build`")
    s.add_argument("--bar", type=int, help="beats per bar (default: the grid's)")
    s.set_defaults(fn=cmd_grid_at)
    s = gs.add_parser("snap", help="nearest beat to times in seconds")
    s.add_argument("times", help="T[,T...] seconds")
    s.add_argument("--grid", required=True, help="board/beats.json from `grid build`")
    s.add_argument("--bar", type=int, help="beats per bar (default: the grid's)")
    s.set_defaults(fn=cmd_grid_snap)
    s = gs.add_parser("join", help="join source blocks (beat ranges) into one track with ffmpeg")
    s.add_argument("--grid", required=True, help="board/beats.json from `grid build`")
    s.add_argument("--segments", required=True, help="A-B[,C-D,...] source beats; a trailing 'E-' runs to the end")
    s.add_argument("--music", required=True, help="the source track")
    s.add_argument("--dest", required=True, help="the joined track, e.g. edit/hyperframes/assets/music.mp3")
    s.add_argument("--end", type=float, help="the song's end in seconds for an open segment (default: ffprobe)")
    s.add_argument("--bar", type=int, help="beats per bar (default: the grid's)")
    s.add_argument("--json", action="store_true", help="accepted for symmetry; JSON is always printed")
    s.set_defaults(fn=cmd_grid_join)

    s = sub.add_parser("trim", help="frame-accurate re-encode of one range")
    s.add_argument("file")
    s.add_argument("--in", dest="in_", type=float, required=True)
    s.add_argument("--out", dest="out_", type=float, required=True)
    s.add_argument("--dest", required=True)
    s.add_argument("--fps", type=float, help="force constant frame rate")
    s.set_defaults(fn=cmd_trim)

    s = sub.add_parser("stabilize", help="two-pass vidstab stabilization of a clip")
    s.add_argument("file")
    s.add_argument("--dest", required=True)
    s.add_argument("--strength", type=int, default=5, help="1 gentle .. 10 locked off (default 5)")
    s.add_argument("--zoom", type=float, default=0, help="fixed zoom percent; 0 = optimal zoom to hide borders")
    s.set_defaults(fn=cmd_stabilize)

    s = sub.add_parser("scenes", help="scene-change timestamps")
    s.add_argument("file")
    s.add_argument("--threshold", type=float, default=0.3)
    s.add_argument("--dest", help="also write the result here")
    s.set_defaults(fn=cmd_scenes)

    s = sub.add_parser("contact", help="contact sheet of sampled frames")
    s.add_argument("file")
    s.add_argument("--dest", required=True, help="PNG or JPG path")
    s.add_argument("--fps", type=float, default=1.0, help="frames sampled per second")
    s.add_argument("--cols", type=int, default=4)
    s.add_argument("--width", type=int, default=320, help="tile width in pixels")
    s.add_argument("--start", type=float, help="first second to sample")
    s.add_argument("--end", type=float, help="last second to sample")
    s.set_defaults(fn=cmd_contact)

    s = sub.add_parser("assemble", help="lane-0 clips for every shot, from the shot list and selects")
    s.add_argument("--project", required=True)
    s.add_argument("--fps", type=float, help="default: the shot list's fps, else 30")
    s.add_argument("--window", action="append", default=[],
                   help="SHOT=SECONDS: data-media-start inside the take (default: start of the usable range)")
    s.add_argument("--sound", action="append", default=[],
                   help="SHOT=on|off: keep or drop a clip's own sound (default: footage on; generated on "
                        "when the take has audio and the shot has dialogue or a native/sync audio cue)")
    s.add_argument("--copy-assets", action="store_true",
                   help="hardlink or copy each file into edit/hyperframes/assets/")
    s.set_defaults(fn=cmd_assemble)

    s = sub.add_parser("stats", help="runtime, cuts and average shot length of a composition")
    s.add_argument("composition", help="the composition folder (or its index.html)")
    s.add_argument("--project", help="compare with target_seconds and edit.avg_shot_seconds")
    s.add_argument("--render", help="a render to compare with the root data-duration")
    s.set_defaults(fn=cmd_stats)

    s = sub.add_parser("canvas", help="composition size for an aspect")
    s.add_argument("--aspect", required=True)
    s.set_defaults(fn=cmd_canvas)

    s = sub.add_parser("cutlist", help="keep ranges placed on the timeline")
    s.add_argument("--source", required=True, help="the clip's path as the composition will reference it")
    s.add_argument("--keep", help="JSON with speech/keep ranges (silences output) or a list of {start,end}")
    s.add_argument("--remove", help="JSON with fillers/ranges to cut; items with \"cut\": false are kept")
    s.add_argument("--duration", type=float, help="whole-clip length when --keep is not given")
    s.add_argument("--fps", type=float, help="snap cut points to this frame rate")
    s.add_argument("--start", type=float, default=0.0, help="timeline time of the first clip")
    s.add_argument("--prefix", default="a01", help="clip id prefix, e.g. the source clip id")
    s.add_argument("--min-clip", type=float, default=0.12, help="drop kept slivers shorter than this")
    s.add_argument("--merge-gap", type=float, default=0.08, help="join keeps separated by less than this")
    s.add_argument("--html", action="store_true", help="also print linked <video>/<audio> clip pairs")
    s.set_defaults(fn=cmd_cutlist)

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
