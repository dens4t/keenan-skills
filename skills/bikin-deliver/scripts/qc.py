#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Technical QC and last-mile fixes for bikinmotion exports (stdlib + ffmpeg/ffprobe).

`check` measures a finished file against one platform's entry in
assets/platform-specs.json: duration, resolution, fps, codec and pixel format,
bitrate, audio codec/rate/channels, integrated loudness and true peak (ebur128),
black frames, frozen frames, silence gaps, file size and faststart. Each check
is pass, warn (listed, may be intended) or fail, with the measured value, the
expectation and the fix.

`loudnorm` is a two-pass linear loudness normalisation that copies the video
stream. `silent-track` muxes a silent stereo AAC track at the platform rate into
a file with no audio stream, for a cut that has no audio at all: platforms want
an audio stream, and `check --project` then passes its silence as by design.
A black frame is one where 99.5% of the pixels are near black, so a dark title
card with a legible line is picture and a fade from black is not. `canvas-blur` reframes an already-rendered file onto another aspect
with a blurred, scaled copy filling the bars (or black bars with --fill black);
HyperFrames is the primary reframe path, this is for finished files.

`plan` groups the project's platforms into render masters (canvas size and
fps) rendered from the approved composition (edit/hyperframes: nothing is
rendered before deliver unless the user asks; an edit/picture-lock.mp4 the
user asked for overrides the composition as the picture's measurements),
names the aspect conversions and caption files each needs (a master's
`commands` run in order: the render, then `silent-track` when the
composition has no audio; with music or VO the render carries the mix), the effect
ranges in edit/fx.json to snapshot, and the music licences in
audio/music/*.license.json. `note` writes deliver/delivery-note.md from the
qc.json files, keeping the note's `## Decisions` section (reframe choice,
accepted warnings) from an earlier session.

Platforms: a spec key or one of its `aliases` in platform-specs.json
(instagram -> reels, twitter -> x); case, spaces and underscores are ignored.
Paths: with --project, a relative FILE, --out or --dest resolves under it.

Output: one JSON object on stdout. `check` exits 1 when any check fails,
`loudnorm` when the result is still outside the target, `plan` when a
platform is unknown. Errors: JSON on stderr, exit 2.

Subcommands:
  check       FILE --platform P [--project DIR] [--specs PATH] [--target-seconds N] [--out qc.json]
  loudnorm    FILE --platform P --dest PATH [--specs PATH]
  silent-track FILE [--rate 48000] [--dest PATH] [--project DIR]   in place without --dest
  canvas-blur IN --aspect 9:16 --dest PATH [--size 1080x1920] [--fill blur|black] [--blur 40]
  plan        --project DIR [--specs PATH] [--gpu auto|on|off] [--workers auto|off|N]
  vtt         SRT --dest PATH [--project DIR]           WebVTT from an SRT file
  faststart   FILE [--dest PATH] [--project DIR]        moov atom first (in place without --dest)
  note        --project DIR [--dest PATH] [--specs PATH]
              default dest deliver/delivery-note.md
  patch       --project DIR --span START-END [--span ...] [--master PATH] [--margin 0.25] [--force]
              [--no-finals] [--gpu auto|on|off]   re-render only the changed spans and splice them in
  serve       --project DIR [--host 127.0.0.1] [--port 8090]   deliver/ over HTTP, no-store

`patch` is the revision path once a master exists: each span is snapped to whole frames, rendered by
HyperFrames with --margin seconds past each edge, and the margins are compared with the master (picture
SSIM; sound RMS level on the half next to the seam). A margin that differs means the change reaches past the span, and nothing is
replaced (exit 1) unless --force. Otherwise the spans' picture is spliced in on exact frames and their sound
on exact samples with a 20 ms crossfade at each seam, the old master is kept as <size>.prev.mp4, the patch is logged in <size>.patches.json, and each
platform fed by the master gets its final rebuilt (loudnorm) and checked. A changed cut length needs a full
render. `serve` blocks; run it in the background.

GPU: with --gpu auto (the default) `plan` and `patch` add HyperFrames' `--gpu --browser-gpu` when the machine has
a GPU (macOS, an NVIDIA card, a Linux /dev/dri render node) and report it under `gpu`. Without one, Chrome draws
WebGL in software, about 1.4 s per frame for a three.js film. --gpu off renders in software anyway, for a GPU
render that fails or looks wrong.

Workers: without a GPU, HyperFrames' own choice falls back to one capture worker, so `plan` adds `--workers N`
to each master's render (two cores left free, six at most, one per 3 GB of memory) and reports it under
`workers`. On an 8-core machine that renders a film about twice as fast. It adds nothing on a GPU, with 8 GB
of memory or less, or under four cores. --workers off leaves the choice to HyperFrames, for a render that
runs the machine out of memory. A span render ignores workers, so `patch` passes none.
"""
from __future__ import annotations

import argparse
import json
import math
import glob
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

SPECS = Path(__file__).resolve().parent.parent / "assets" / "platform-specs.json"
BLACK_PICTURE = 0.995  # blackdetect pic_th: the share of near-black pixels that makes a frame black
SILENT_KBPS = 192
SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350),
         "4:3": (1440, 1080), "3:4": (1080, 1440), "2.39:1": (1920, 804)}


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    if not shutil.which(cmd[0]):
        raise Fail(f"{cmd[0]} not found on PATH. Install FFmpeg (https://ffmpeg.org/download.html; "
                   "Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`), or run bikin-setup.")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise Fail(f"{cmd[0]} failed: {proc.stderr.strip()[-800:]}")
    return proc


def rooted(path: str | None, project: str | None) -> Path | None:
    """A relative path resolves under --project when one is given."""
    if path is None:
        return None
    p = Path(path)
    return p if p.is_absolute() or not project else Path(project) / p


def existing(path: str, project: str | None = None) -> Path:
    p = rooted(path, project)
    if not p.is_file() and Path(path).is_file():
        p = Path(path)
    if not p.is_file():
        raise Fail(f"no such file: {p}")
    return p


def read_json(path: Path):
    """JSON from UTF-8 (BOM or not) or UTF-16 with a BOM, as PowerShell redirection writes it."""
    raw = path.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def write_atomic(path: Path, text: str) -> None:
    """UTF-8 through a temp file and os.replace, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def replace(tmp: str | Path, path: Path) -> None:
    for attempt in range(20):  # Windows refuses the replace while a reader holds the file open
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def load_specs(path: str | None) -> dict:
    p = Path(path) if path else SPECS
    if not p.is_file():
        raise Fail(f"no platform specs at {p}")
    return read_json(p)


def platform_key(data: dict, platform: str) -> str | None:
    """A spec key or one of its aliases; case, spaces and underscores ignored."""
    want = re.sub(r"[\s_]+", "-", platform.strip().lower())
    plats = data.get("platforms", {})
    if want in plats:
        return want
    return next((k for k, v in plats.items() if want in (v.get("aliases") or [])), None)


def load_spec(path: str | None, platform: str) -> tuple[dict, dict]:
    data = load_specs(path)
    key = platform_key(data, platform)
    if key is None:
        raise Fail(f"unknown platform '{platform}'; known: {', '.join(data.get('platforms', {}))}. "
                   "Use the nearest one and name it as a stand-in in the delivery note.")
    return {**data.get("common", {}), **data["platforms"][key], "key": key}, data


def rate(value: str | None) -> float | None:
    if not value or value in ("0/0", "N/A"):
        return None
    if "/" in value:
        n, d = value.split("/", 1)
        return float(n) / float(d) if float(d) else None
    return float(value)


def probe(path: Path) -> dict:
    res = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    return {"duration": float(fmt.get("duration") or 0), "size": int(fmt.get("size") or path.stat().st_size),
            "bit_rate": int(fmt["bit_rate"]) if fmt.get("bit_rate") else None, "video": v, "audio": a}


def aspect_of(w: int, h: int) -> str:
    r = w / h
    for name, (aw, ah) in SIZES.items():
        if abs(r - aw / ah) < 0.01:
            return name
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}"


# ---------------------------------------------------------------- analysis

def analyse(path: Path, has_audio: bool, spec: dict) -> dict:
    vf = (f"[0:v]blackdetect=d={spec['black_min_seconds']}:pix_th=0.10:pic_th={BLACK_PICTURE},"
          f"freezedetect=n=-60dB:d={spec['freeze_min_seconds']}[v]")
    graph, maps = vf, ["-map", "[v]"]
    if has_audio:
        graph += f";[0:a:0]ebur128=peak=true:framelog=quiet,silencedetect=n=-50dB:d={spec['silence_min_seconds']}[a]"
        maps += ["-map", "[a]"]
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-filter_complex", graph, *maps,
               "-f", "null", "-"]).stderr
    return {"black": spans(log, r"black_start:\s*([\d.]+)", r"black_end:\s*([\d.]+)"),
            "freeze": spans(log, r"freeze_start:\s*([\d.]+)", r"freeze_end:\s*([\d.]+)"),
            "silence": spans(log, r"silence_start:\s*(-?[\d.]+)", r"silence_end:\s*([\d.]+)"),
            **(loudness(log) if has_audio else {"lufs": None, "true_peak": None, "lra": None})}


def spans(log: str, start_re: str, end_re: str) -> list[list[float | None]]:
    found, start = [], None
    for line in log.splitlines():
        m = re.search(start_re, line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(end_re, line)
        if m and start is not None:
            found.append([round(start, 3), round(float(m.group(1)), 3)])
            start = None
    if start is not None:
        found.append([round(start, 3), None])  # runs to the end of the file
    return found


def loudness(log: str) -> dict:
    summary = log[log.rfind("Summary:"):] if "Summary:" in log else ""

    def grab(pattern: str) -> float | None:
        m = re.search(pattern, summary, re.S)
        if not m:
            return None
        return -math.inf if m.group(1) in ("-inf", "inf") else float(m.group(1))

    return {"lufs": grab(r"I:\s*(-?[\d.]+|-inf)\s*LUFS"), "lra": grab(r"LRA:\s*(-?[\d.]+)\s*LU"),
            "true_peak": grab(r"True peak:.*?Peak:\s*(-?[\d.]+|-inf)\s*dBFS")}


def faststart(path: Path) -> bool | None:
    """True when the moov atom precedes mdat (progressive playback)."""
    with open(path, "rb") as fh:
        pos, size = 0, path.stat().st_size
        while pos < size:
            fh.seek(pos)
            head = fh.read(16)
            if len(head) < 8:
                return None
            n, kind = struct.unpack(">I4s", head[:8])
            if n == 1:
                n = struct.unpack(">Q", head[8:16])[0]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if n < 8:
                return None
            pos += n
    return None


# ---------------------------------------------------------------- check

def check(path: Path, platform: str, spec: dict, target: float | None,
          silent_by_design: bool = False) -> tuple[list[dict], dict]:
    """`silent_by_design`: the cut has no audio (no <audio>, no unmuted <video>), so a silent track passes."""
    info = probe(path)
    v, a = info["video"], info["audio"]
    checks: list[dict] = []

    def add(cid, status, measured, expected, fix=None):
        checks.append({"id": cid, "status": status, "measured": measured, "expected": expected,
                       **({"fix": fix} if fix and status != "pass" else {})})

    if not v:
        add("video_stream", "fail", None, "one video stream", "re-render; the file has no picture")
        return checks, {}
    dur = info["duration"]
    lo, hi = spec.get("min_seconds"), spec.get("max_seconds")
    ok = (lo is None or dur >= lo) and (hi is None or dur <= hi)
    add("duration", "pass" if ok else "fail", round(dur, 3), {"min": lo, "max": hi},
        f"{spec['name']} takes {lo}-{hi} s; shorten or split the cut (reopen edit)")
    if target:
        dev = abs(dur - target) / target
        add("target_length", "pass" if dev <= 0.10 else "warn", round(dur, 3),
            {"target": target, "tolerance": "10%"}, "confirm the length with the user or reopen edit")

    w, h = int(v["width"]), int(v["height"])
    formats = spec["formats"]
    accepted = [tuple(r) for res in formats.values() for r in res]
    pref = formats[spec["preferred"]][0]
    add("resolution", "pass" if (w, h) in accepted else "fail", {"size": f"{w}x{h}", "aspect": aspect_of(w, h)},
        [f"{x}x{y}" for x, y in accepted],
        f"render at {pref[0]}x{pref[1]} ({spec['preferred']}); convert the aspect per references/reframe.md")

    fps, avg = rate(v.get("r_frame_rate")), rate(v.get("avg_frame_rate"))
    fps_ok = fps is not None and any(abs(fps - f) < 0.01 for f in spec["fps"])
    add("fps", "pass" if fps_ok else "fail", round(fps, 3) if fps else None, spec["fps"],
        "render with --fps set to the composition's standard rate")
    if fps and avg and abs(fps - avg) > 0.01:
        add("constant_frame_rate", "warn", {"r": round(fps, 3), "avg": round(avg, 3)}, "constant",
            "re-render; variable frame rate can drift audio sync after platform re-encode")
    add("video_codec", "pass" if v.get("codec_name") == spec["video_codec"] else "fail", v.get("codec_name"),
        spec["video_codec"], "re-render as MP4 (H.264)")
    add("pix_fmt", "pass" if v.get("pix_fmt") == spec["pix_fmt"] else "fail", v.get("pix_fmt"), spec["pix_fmt"],
        "re-encode with -pix_fmt yuv420p; other formats play black or wrong-coloured on phones")

    vbr = int(v["bit_rate"]) if v.get("bit_rate") else info["bit_rate"]
    if vbr and spec.get("bitrate_mbps"):
        mbps = vbr / 1e6
        bmin, bmax = spec["bitrate_mbps"]
        status = "warn" if mbps < bmin * 0.6 or mbps > bmax * 2 else "pass"
        add("bitrate", status, round(mbps, 2), {"guidance_mbps": [bmin, bmax]},
            "render with --quality delivery or --video-bitrate inside the guidance range")

    if not a:
        add("audio_stream", "fail", None, "one AAC stereo track",
            "the cut lost its audio; check every <audio> has an id and re-render")
    else:
        add("audio_codec", "pass" if a.get("codec_name") == spec["audio_codec"] else "fail", a.get("codec_name"),
            spec["audio_codec"], "re-encode audio as AAC (qc.py loudnorm does this)")
        sr = int(a.get("sample_rate") or 0)
        add("audio_rate", "pass" if sr == spec["audio_rate"] else ("warn" if sr == 44100 else "fail"), sr,
            spec["audio_rate"], "re-encode audio at 48 kHz (qc.py loudnorm does this)")
        ch = int(a.get("channels") or 0)
        add("audio_channels", "pass" if ch == spec["audio_channels"] else "warn", ch, spec["audio_channels"],
            "mono plays on one side in some players; mix to stereo")

    m = analyse(path, bool(a), spec)
    if a:
        lufs, tp, target_lufs, tol = m["lufs"], m["true_peak"], spec["lufs"], spec["lufs_tolerance"]
        fix = (f"qc.py loudnorm {path} --platform {platform} "
               f"--dest {path.with_name(path.stem + '-normalised' + path.suffix)}, then replace the file")
        silent = lufs is None or lufs == -math.inf or lufs <= -69
        if silent and silent_by_design:
            add("loudness", "pass", lufs, "silent by design: the composition has no audio")
        elif silent:
            add("loudness", "fail", lufs, target_lufs, "the track is silent; check the mix and re-render")
        else:
            add("loudness", "pass" if abs(lufs - target_lufs) <= tol else "fail", lufs,
                {"lufs": target_lufs, "tolerance": tol}, fix)
            add("true_peak", "pass" if tp is not None and tp <= spec["true_peak_max"] else "fail", tp,
                {"max_dbtp": spec["true_peak_max"]}, fix)
        gaps = [] if silent_by_design else [
            s for s in m["silence"] if (s[1] if s[1] is not None else dur) - s[0] >= spec["silence_min_seconds"]]
        add("silence_gaps", "warn" if gaps else "pass", gaps, f"no silence over {spec['silence_min_seconds']} s",
            "confirm the gaps are intended (a beat of silence) or fill them in the edit")

    black_start = [b for b in m["black"] if b[0] < 0.05]
    black_other = [b for b in m["black"] if b[0] >= 0.05]
    add("black_first_frame", spec.get("black_start", "fail") if black_start else "pass", black_start,
        "picture on frame 0", "frame 0 is the thumbnail and the hook; start on picture (reopen edit)")
    add("black_frames", "warn" if black_other else "pass", black_other,
        f"no black runs over {spec['black_min_seconds']} s", "confirm fades to black are intended")
    whole = [f for f in m["freeze"] if ((f[1] if f[1] is not None else dur) - f[0]) >= 0.95 * dur]
    add("frozen_frames", "fail" if whole else ("warn" if m["freeze"] else "pass"), m["freeze"],
        f"no frozen picture over {spec['freeze_min_seconds']} s",
        "a frozen run is a stalled clip or a held still; confirm holds are intended, else fix the clip")

    mb = info["size"] / 1048576
    if spec.get("max_mb"):
        add("file_size", "pass" if mb <= spec["max_mb"] else "fail", round(mb, 1), {"max_mb": spec["max_mb"]},
            "lower --video-bitrate toward the guidance range or split the video")
    fs = faststart(path)
    add("faststart", "pass" if fs else "warn", fs, True,
        f"qc.py faststart {path} (moov first for progressive playback)")
    media = {"size": f"{w}x{h}", "fps": round(fps, 3) if fps else None, "duration": round(dur, 3),
             "mb": round(mb, 1)}
    return checks, {**{k: m[k] for k in ("lufs", "true_peak", "lra")}, "media": media}


def qc_file(path: Path, platform: str, specs: str | None, project: str | None, target: float | None = None,
            out_path: Path | None = None) -> dict:
    spec, data = load_spec(specs, platform)
    if target is None and project:
        manifest = Path(project) / "production.json"
        target = (read_json(manifest) if manifest.is_file() else {}).get("target_seconds")
    checks, measured = check(path, spec["key"], spec, target,
                             silent_by_design=bool(project) and not cut_has_audio(Path(project)))
    media = measured.pop("media", None)
    failed = [c["id"] for c in checks if c["status"] == "fail"]
    warned = [c["id"] for c in checks if c["status"] == "warn"]
    res = {"ok": not failed, "file": str(path), "platform": spec["key"],
           **({"requested": platform} if platform != spec["key"] else {}),
           "specs_updated": data.get("updated"), "failed": failed, "warnings": warned, "media": media,
           "loudness": measured, "checks": checks}
    if out_path:
        write_atomic(out_path, json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    return res


def cmd_check(a) -> None:
    path = existing(a.file, a.project)
    res = qc_file(path, a.platform, a.specs, a.project, a.target_seconds, rooted(a.out, a.project))
    out(res, 1 if res["failed"] else 0)


# ---------------------------------------------------------------- loudnorm

def measure(path: Path) -> dict:
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
               "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"]).stderr
    return loudness(log)


def normalise(src: Path, dest: Path, spec: dict) -> dict:
    """Two-pass linear loudnorm to the platform target; the video stream is copied."""
    if dest.resolve() == src.resolve():
        raise Fail("--dest must differ from the input")
    if not probe(src)["audio"]:
        raise Fail(f"{src.name} has no audio stream")
    target, tp = spec["lufs"], spec["true_peak_max"] - 0.5  # headroom for AAC inter-sample overshoot
    first = f"loudnorm=I={target}:TP={tp}:LRA=11:print_format=json"
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-map", "0:a:0", "-af", first,
               "-f", "null", "-"]).stderr
    blob = log[log.rfind("{"): log.rfind("}") + 1]
    try:
        m1 = json.loads(blob)
    except json.JSONDecodeError:
        raise Fail("could not read loudnorm's first-pass measurement")
    lra = max(11.0, math.ceil(float(m1["input_lra"]) + 1))  # a target LRA below the source forces dynamic mode
    second = (f"loudnorm=I={target}:TP={tp}:LRA={lra}:measured_I={m1['input_i']}:measured_TP={m1['input_tp']}:"
              f"measured_LRA={m1['input_lra']}:measured_thresh={m1['input_thresh']}:offset={m1['target_offset']}:"
              "linear=true:print_format=summary")
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-map", "0:v:0?", "-map", "0:a:0", "-c:v", "copy",
         "-af", second, "-c:a", "aac", "-b:a", f"{spec.get('audio_kbps', 192)}k", "-ar", "48000",
         "-movflags", "+faststart", str(dest)])
    after = measure(dest)
    ok = after["lufs"] is not None and abs(after["lufs"] - target) <= spec["lufs_tolerance"] \
        and after["true_peak"] is not None and after["true_peak"] <= spec["true_peak_max"]
    return ({"ok": ok, "source": str(src), "dest": str(dest), "platform": spec["key"], "target_lufs": target,
         "true_peak_ceiling": tp,
         "before": {"lufs": float(m1["input_i"]), "true_peak": float(m1["input_tp"]), "lra": float(m1["input_lra"])},
         "after": after, **({} if ok else {"note": "still outside target; the mix likely needs a limiter "
                                                    "(truepeak on the master bus) before normalising, "
                                                    "which is edit's to fix (reopen edit)"})})


def cmd_loudnorm(a) -> None:
    spec, _ = load_spec(a.specs, a.platform)
    res = normalise(existing(a.file), Path(a.dest), spec)
    out(res, 0 if res["ok"] else 1)


# ---------------------------------------------------------------- canvas-blur

def parse_size(raw: str | None, aspect: str) -> tuple[int, int]:
    if raw:
        m = re.fullmatch(r"(\d+)x(\d+)", raw)
        if not m:
            raise Fail("--size is WIDTHxHEIGHT, e.g. 1080x1920")
        w, h = int(m.group(1)), int(m.group(2))
    elif aspect in SIZES:
        w, h = SIZES[aspect]
    else:
        m = re.fullmatch(r"([\d.]+):([\d.]+)", aspect)
        if not m:
            raise Fail("--aspect is W:H, e.g. 9:16")
        aw, ah = float(m.group(1)), float(m.group(2))
        w, h = (1920, round(1920 * ah / aw)) if aw >= ah else (round(1920 * aw / ah), 1920)
    return w - w % 2, h - h % 2


def cmd_canvas_blur(a) -> None:
    src = existing(a.file)
    dest = Path(a.dest)
    if dest.resolve() == src.resolve():
        raise Fail("--dest must differ from the input")
    info = probe(src)
    if not info["video"]:
        raise Fail(f"{src.name} has no video stream")
    w, h = parse_size(a.size, a.aspect)
    if a.fill == "black":
        graph = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                 f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p[v]")
    else:
        sw, sh = max(2, (w // 4) - (w // 4) % 2), max(2, (h // 4) - (h // 4) % 2)
        graph = (f"[0:v]split=2[bg][fg];"
                 f"[bg]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh},"
                 f"gblur=sigma={max(1, a.blur // 4)},eq=brightness=-0.05,scale={w}:{h}[bgb];"
                 f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fgs];"
                 f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]")
    audio = []
    if info["audio"]:
        audio = ["-map", "0:a:0"] + (["-c:a", "copy"] if info["audio"].get("codec_name") == "aac"
                                     else ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-filter_complex", graph, "-map", "[v]", *audio,
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-movflags", "+faststart", str(dest)])
    out({"ok": True, "source": str(src), "dest": str(dest), "size": f"{w}x{h}", "fill": a.fill})


# ---------------------------------------------------------------- plan

class Root(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root: dict | None = None

    def handle_starttag(self, tag, attrs):
        if self.root is None and any(k == "data-composition-id" for k, _ in attrs):
            self.root = dict(attrs)


COMPOSITION = "edit/hyperframes"
PICTURE_LOCK = "edit/picture-lock.mp4"
AUDIO_TAG = re.compile(r"<audio\b|<video\b(?![^>]*\bmuted\b)[^>]*>", re.I)


def cut_has_audio(project: Path) -> bool:
    """The approved cut carries sound: the picture lock has an audio stream, or the composition an <audio> or an
    unmuted <video>. No composition at all counts as audio, so nothing is waived by default."""
    lock = project / PICTURE_LOCK
    if lock.is_file():
        return bool(probe(lock)["audio"])
    index = project / COMPOSITION / "index.html"
    return not index.is_file() or bool(AUDIO_TAG.search(index.read_text(encoding="utf-8-sig")))


def silence_track(path: Path, rate: int, dest: Path) -> None:
    """Mux a silent stereo AAC track at `rate` under the picture (stream copy) into dest."""
    if probe(path)["audio"]:
        raise Fail(f"{path} already has an audio stream; the cut's own mix is the one to ship")
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.stem}.", suffix=dest.suffix)
    os.close(fd)
    res = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-f", "lavfi",
               "-i", f"anullsrc=channel_layout=stereo:sample_rate={rate}", "-map", "0:v:0", "-map", "1:a:0",
               "-c:v", "copy", "-c:a", "aac", "-b:a", f"{SILENT_KBPS}k", "-ac", "2", "-ar", str(rate), "-shortest",
               "-movflags", "+faststart", tmp])
    if res.returncode != 0:
        Path(tmp).unlink(missing_ok=True)
        raise Fail(f"ffmpeg could not add the silent track: {res.stderr.strip()[-400:]}")
    replace(tmp, dest)


def cmd_silent_track(a) -> None:
    path = existing(a.file, a.project)
    dest = rooted(a.dest, a.project) if a.dest else path
    silence_track(path, a.rate, dest)
    info = probe(dest)
    out({"ok": True, "file": str(dest), "audio": {k: info["audio"].get(k) for k in ("codec_name", "sample_rate",
                                                                                  "channels")}})


def picture(project: Path) -> dict:
    """Canvas, fps and length of the approved cut. The source is the composition root
    (edit/hyperframes/index.html: data-width/data-height/data-duration, fps from board/shotlist.json);
    an edit/picture-lock.mp4 the user asked to render overrides it when present (`override` names it)."""
    lock = project / PICTURE_LOCK
    index = project / COMPOSITION / "index.html"
    if lock.is_file():
        info = probe(lock)
        v = info["video"] or {}
        if v:
            return {"source": PICTURE_LOCK, "composition": COMPOSITION if index.is_file() else None,
                    "override": PICTURE_LOCK, "width": int(v["width"]), "height": int(v["height"]),
                    "fps": round(rate(v.get("r_frame_rate")) or 30, 3), "duration": round(info["duration"], 3)}
    if not index.is_file():
        raise Fail(f"no {COMPOSITION}/index.html in {project} (nor a {PICTURE_LOCK} render); deliver renders "
                   "the masters from the approved composition (bikin-edit)")
    parser = Root()
    parser.feed(index.read_text(encoding="utf-8-sig"))
    r = parser.root or {}
    try:
        w, h = int(float(r["data-width"])), int(float(r["data-height"]))
    except (KeyError, ValueError):
        raise Fail(f"{index} root has no data-width/data-height")
    board = project / "board" / "shotlist.json"
    fps = (read_json(board) if board.is_file() else {}).get("fps") or 30
    return {"source": f"{COMPOSITION}/index.html", "composition": COMPOSITION, "override": None,
            "width": w, "height": h, "fps": fps,
            "duration": float(r["data-duration"]) if r.get("data-duration") else None}


def fx_snapshots(project: Path) -> list[dict]:
    path = project / "edit" / "fx.json"
    if not path.is_file():
        return []
    snaps = []
    for e in read_json(path).get("applied") or []:
        s, t = e.get("start"), e.get("end")
        if isinstance(s, (int, float)) and isinstance(t, (int, float)):
            snaps.append({"id": e.get("id"), "start": s, "end": t, "at": round((s + t) / 2, 3)})
    return sorted(snaps, key=lambda x: x["start"])


def music_licences(project: Path) -> list[dict]:
    folder = project / "audio" / "music"
    if not folder.is_dir():
        return []
    found = []
    for f in sorted(folder.iterdir()):
        if not f.is_file() or f.suffix.lower() == ".json" or f.name.startswith("."):
            continue
        side = folder / f"{f.stem}.license.json"
        entry = {"file": f"audio/music/{f.name}"}
        if side.is_file():
            entry.update({k: read_json(side).get(k) for k in ("source", "title", "license", "risk")})
        else:
            entry["warning"] = f"no {side.name}; ask bikin-edit (or the user) for the source and licence"
        found.append(entry)
    return found


def detect_gpu() -> dict:
    """Whether this machine has a GPU Chrome and the encoder can use: macOS (Metal), an NVIDIA card
    (`nvidia-smi -L`), or a Linux render node (/dev/dri/renderD*)."""
    if platform.system() == "Darwin":
        return {"available": True, "kind": "apple", "reason": "macOS: Metal GPU"}
    if shutil.which("nvidia-smi"):
        try:
            proc = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=15)
            if proc.returncode == 0 and "GPU" in proc.stdout:
                return {"available": True, "kind": "nvidia", "reason": proc.stdout.strip().splitlines()[0]}
        except (OSError, subprocess.TimeoutExpired):
            pass
    if sys.platform.startswith("linux") and glob.glob("/dev/dri/renderD*"):
        return {"available": True, "kind": "dri", "reason": "a /dev/dri render node"}
    return {"available": False, "kind": None,
            "reason": "no GPU found (no nvidia-smi GPU, no /dev/dri render node), so Chrome draws WebGL in software"}


def gpu_flags(mode: str = "auto") -> tuple[list[str], dict]:
    """HyperFrames flags for the GPU: `--browser-gpu` (WebGL capture, the slow part of a three.js render) and
    `--gpu` (encoding) when the machine has one (auto) or the user forces it (on)."""
    info = detect_gpu() if mode == "auto" else {"available": mode == "on", "kind": None, "reason": f"--gpu {mode}"}
    use = mode == "on" or (mode == "auto" and info["available"])
    return (["--gpu", "--browser-gpu"] if use else []), {**info, "mode": mode, "used": use}


MAX_WORKERS, GB_PER_WORKER = 6, 3


def machine() -> tuple[int, float]:
    """Usable cores and total memory in GB."""
    try:
        cores = len(os.sched_getaffinity(0))
    except AttributeError:  # macOS and Windows
        cores = os.cpu_count() or 1
    try:
        gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except (AttributeError, ValueError, OSError):
        gb = 0.0
    return cores, gb


def worker_flags(mode: str = "auto", gpu_used: bool = False) -> tuple[list[str], dict]:
    """`--workers N` for a whole-film render. HyperFrames calibrates a software capture as slow and falls
    back to one worker; measured on 8 cores, six workers render a coded film and a three.js film about twice
    as fast, and eight are no faster. On a GPU its own choice is already parallel, and with 8 GB or less it
    pins one worker to keep the machine out of swap, so both are left alone."""
    cores, gb = machine()
    if mode == "off":
        count, reason = None, "--workers off: HyperFrames chooses"
    elif mode != "auto":
        count, reason = max(1, int(mode)), f"--workers {mode}"
    elif gpu_used:
        count, reason = None, "GPU render: HyperFrames chooses"
    elif gb <= 8 or cores < 4:
        count, reason = None, f"{cores} cores and {gb:.0f} GB: too small to add workers, HyperFrames chooses"
    else:
        count = max(2, min(cores - 2, MAX_WORKERS, int(gb // GB_PER_WORKER)))
        reason = f"no GPU, {cores} cores, {gb:.0f} GB"
    return (["--workers", str(count)] if count else []), {"count": count, "mode": mode, "reason": reason}


def build_plan(project: Path, data: dict, gpu: str = "auto", workers: str = "auto") -> dict:
    manifest_path = project / "production.json"
    if not manifest_path.is_file():
        raise Fail(f"no production.json in {project}")
    manifest = read_json(manifest_path)
    requested = manifest.get("platforms") or []
    if isinstance(requested, str):
        requested = [x for x in re.split(r"[,\s]+", requested) if x]
    pic = picture(project)
    w, h, fps = pic["width"], pic["height"], pic["fps"]
    comp_aspect = aspect_of(w, h)
    has_srt = (project / "edit" / "captions.srt").is_file()
    has_audio = cut_has_audio(project)
    masters: dict[str, dict] = {}
    gflags, gpu_info = gpu_flags(gpu)
    wflags, worker_info = worker_flags(workers, gpu_info["used"])
    gpu_tail = "".join(f" {f}" for f in gflags + wflags)

    def master(mw: int, mh: int) -> str:
        key = f"{mw}x{mh}"
        if key not in masters:
            flag = " --resolution landscape-4k" if (mw, mh) != (w, h) else ""
            masters[key] = {"size": key, "fps": fps, "output": f"deliver/_master/{key}.mp4", "platforms": [],
                            "feeds_conversions": [],
                            "source": COMPOSITION,
                            "render": f"npx hyperframes render {project / COMPOSITION} --quality delivery "
                                      f"--fps {fps:g}{flag}{gpu_tail} --output {project / 'deliver' / '_master' / key}.mp4"}
            masters[key]["commands"] = [masters[key]["render"]]
            if not has_audio:
                masters[key]["audio"] = "silent"
                masters[key]["commands"].append(
                    f"uv run {Path(__file__).resolve()} silent-track {project / 'deliver' / '_master' / key}.mp4 "
                    f"--rate {data.get('common', {}).get('audio_rate', 48000)}")
            else:
                masters[key]["audio"] = "mix"
        return key

    plats, unknown, warnings = [], [], []
    for raw in requested:
        key = platform_key(data, str(raw))
        if key is None:
            unknown.append(raw)
            continue
        spec = {**data.get("common", {}), **data["platforms"][key]}
        formats = spec["formats"]
        accepted = [tuple(r) for r in formats.get(comp_aspect, [])]
        entry = {"platform": key, "name": spec["name"], **({"requested": raw} if raw != key else {}),
                 "final": f"deliver/{key}/final.mp4", "qc": f"deliver/{key}/qc.json", "conversion": None,
                 "safe_zone": spec.get("safe_zone"), "caption_band": spec.get("caption_band"), "lufs": spec["lufs"]}
        if (w, h) in accepted:
            entry["master"] = master(w, h)
            masters[entry["master"]]["platforms"].append(key)
        elif accepted and (w, h) == (1920, 1080) and (3840, 2160) in accepted:
            entry["master"] = master(3840, 2160)
            masters[entry["master"]]["platforms"].append(key)
        else:
            to = spec["preferred"] if not accepted else comp_aspect
            tw, th = formats[to][0]
            src = master(w, h)
            masters[src]["feeds_conversions"].append(key)
            entry["master"] = src
            entry["conversion"] = {"from": comp_aspect, "to": to, "size": f"{tw}x{th}",
                                   "project": f"deliver/_reframe/{to.replace(':', 'x')}/"}
        if not any(abs(fps - f) < 0.01 for f in spec["fps"]):
            warnings.append(f"{key}: {fps:g} fps is not among its accepted rates")
        kind = spec.get("caption_file")
        if kind and has_srt:
            entry["caption_file"] = f"deliver/{key}/captions.{kind}"
            entry["caption_action"] = (f"copy edit/captions.srt to deliver/{key}/captions.srt" if kind == "srt" else
                                       f"qc.py vtt edit/captions.srt --dest deliver/{key}/captions.vtt "
                                       f"--project {project}")
        else:
            entry["caption_file"] = None
        plats.append(entry)
    if requested and not has_srt:
        warnings.append("no edit/captions.srt: no caption files to ship")
    if not has_audio:
        warnings.append("the cut has no audio: each master gets a silent stereo track (`commands`), so platforms "
                        "that require an audio stream accept it; add music or VO in the edit for sound")
    return {"ok": not unknown, "project": str(project), "picture": {**pic, "aspect": comp_aspect},
            "target_seconds": manifest.get("target_seconds"), "spent_usd": manifest.get("spent_usd"),
            "platforms": plats, "masters": list(masters.values()), "unknown": unknown,
            "fx_snapshots": fx_snapshots(project), "music": music_licences(project), "warnings": warnings,
            "gpu": gpu_info, "workers": worker_info,
            "specs_updated": data.get("updated")}


def workers_arg(raw: str) -> str:
    if raw in ("auto", "off") or (raw.isdigit() and int(raw) >= 1):
        return raw
    raise argparse.ArgumentTypeError("auto, off or a count of 1 or more")


def cmd_plan(a) -> None:
    res = build_plan(Path(a.project), load_specs(a.specs), a.gpu, a.workers)
    if res["unknown"]:
        res["reason"] = (f"unknown platform(s) {', '.join(map(str, res['unknown']))}: pick the nearest spec key "
                         "as a stand-in and name it in the note, or change platforms with production.py set")
    out(res, 0 if res["ok"] else 1)


# ---------------------------------------------------------------- vtt / faststart

def srt_to_vtt(text: str) -> str:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    stamp = re.compile(r"^(\d{1,2}:\d{2}:\d{2}),(\d{3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}),(\d{3})(.*)$")
    lines = []
    for line in text.split("\n"):
        m = stamp.match(line.strip())
        lines.append(f"{m.group(1)}.{m.group(2)} --> {m.group(3)}.{m.group(4)}{m.group(5)}" if m else line)
    return "WEBVTT\n\n" + "\n".join(lines) + "\n"


def cmd_vtt(a) -> None:
    src = existing(a.srt, a.project)
    raw = src.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    vtt = srt_to_vtt(text)
    dest = rooted(a.dest, a.project)
    write_atomic(dest, vtt)
    out({"ok": True, "source": str(src), "dest": str(dest), "cues": vtt.count(" --> ")})


def cmd_faststart(a) -> None:
    src = existing(a.file, a.project)
    dest = rooted(a.dest, a.project) if a.dest else src
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.stem}.", suffix=dest.suffix)
    os.close(fd)
    try:
        run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-map", "0", "-c", "copy", "-movflags", "+faststart",
             tmp])
        if not faststart(Path(tmp)):
            raise Fail("ffmpeg wrote the file but the moov atom is still not first")
        replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    out({"ok": True, "source": str(src), "dest": str(dest), "faststart": True})


# ---------------------------------------------------------------- note

def cell(v) -> str:
    return "–" if v is None or v == "" else str(v).replace("|", "\\|").replace("\n", " ")


def kept_decisions(path: Path) -> str | None:
    if not path.is_file():
        return None
    m = re.search(r"^## Decisions[ \t]*\n(.*?)(?=^## |\Z)", path.read_text(encoding="utf-8-sig"), re.S | re.M)
    return m.group(1).strip() if m else None


def cmd_note(a) -> None:
    project = Path(a.project)
    data = load_specs(a.specs)
    plan = build_plan(project, data)
    dest = rooted(a.dest, a.project) if a.dest else project / "deliver" / "delivery-note.md"
    manifest = read_json(project / "production.json")
    conversions = [p for p in plan["platforms"] if p["conversion"]]
    decisions = kept_decisions(dest)
    kept = bool(decisions)
    if not decisions:
        reframe = ("not needed; every platform takes the cut's aspect" if not conversions else
                   "to choose for " + ", ".join(f"{p['platform']} ({p['conversion']['to']})" for p in conversions)
                   + " (references/reframe.md)")
        decisions = f"- Reframe: {reframe}\n- Accepted QC warnings and failures: none yet"
    rows, findings, status = [], [], []
    for p in plan["platforms"]:
        qc_path = project / p["qc"]
        qc = read_json(qc_path) if qc_path.is_file() else None
        conv = f"{p['conversion']['from']} to {p['conversion']['to']}" if p["conversion"] else "none"
        caption = f"`{p['caption_file']}`" if p["caption_file"] else "burned in only"
        if not qc:
            rows.append(f"| {cell(p['name'])} | `{p['final']}` | – | – | – | – | – | – | not checked | {conv} | {caption} |")
            status.append({"platform": p["platform"], "qc": "missing"})
            continue
        checks = {c["id"]: c for c in qc.get("checks", [])}
        media = qc.get("media") or {}
        size = media.get("size") or (checks.get("resolution", {}).get("measured") or {}).get("size")
        fps = media.get("fps", checks.get("fps", {}).get("measured"))
        dur = media.get("duration", checks.get("duration", {}).get("measured"))
        mb = media.get("mb", checks.get("file_size", {}).get("measured"))
        loud = qc.get("loudness") or {}
        result = "pass" if qc.get("ok") else "fail: " + ", ".join(qc.get("failed", []))
        if qc.get("warnings"):
            result += f"; {len(qc['warnings'])} warning(s)"
        rows.append(f"| {cell(p['name'])} | `{p['final']}` | {cell(size)} | {cell(fps)} | "
                    f"{cell(f'{dur:g} s' if isinstance(dur, (int, float)) else dur)} | "
                    f"{cell(f'{mb:g} MB' if isinstance(mb, (int, float)) else mb)} | "
                    f"{cell(loud.get('lufs'))} LUFS | {cell(loud.get('true_peak'))} dBTP | {result} | {conv} | "
                    f"{caption} |")
        found = [c for c in qc.get("checks", []) if c.get("status") in ("fail", "warn")]
        if found:
            findings.append(f"### {p['name']}\n")
            for c in found:
                findings.append(f"- **{c['status']}** `{c['id']}`: measured {json.dumps(c.get('measured'))}, "
                                f"expected {json.dumps(c.get('expected'))}. Fix: {c.get('fix', '–')}")
            findings.append("")
        status.append({"platform": p["platform"], "qc": "pass" if qc.get("ok") else "fail",
                       "failed": qc.get("failed", []), "warnings": qc.get("warnings", [])})
    music = ["| File | Source | Title | Licence | Risk |", "|---|---|---|---|---|"]
    for m in plan["music"]:
        if "warning" in m:
            music.append(f"| `{m['file']}` | **no licence recorded** | – | – | – |")
        else:
            music.append(f"| `{m['file']}` | {cell(m.get('source'))} | {cell(m.get('title'))} | "
                         f"{cell(m.get('license'))} | {cell(m.get('risk'))} |")
    title = manifest.get("title") or manifest.get("slug") or project.name
    spent = manifest.get("spent_usd")
    parts = [f"# Delivery note: {title}", "", "## Decisions", "", decisions, "",
             "## Exports", "",
             "| Platform | File | Resolution | fps | Duration | Size | Loudness | True peak | QC | Conversion | Captions |",
             "|---|---|---|---|---|---|---|---|---|---|---|", *rows, "",
             "## QC findings", "", *(findings or ["Every check passes.", ""]),
             "## Music and credits", "", *(music if plan["music"] else ["No music files in `audio/music/`."]), "",
             "## Spend", "", f"Total fal.ai spend: ${spent:.2f} (production.json)." if isinstance(spent, (int, float))
             else "Spend: see `production.py status`.", ""]
    write_atomic(dest, "\n".join(parts))
    missing = [s["platform"] for s in status if s["qc"] == "missing"]
    failing = {s["platform"]: s["failed"] for s in status if s["qc"] == "fail"}
    out({"ok": True, "dest": str(dest), "platforms": status, "missing_qc": missing, "failing": failing,
         "all_pass": not missing and not failing, "decisions_kept": kept,
         "unlicensed_music": [m["file"] for m in plan["music"] if "warning" in m]})


# ---------------------------------------------------------------- patch

PATCH_MARGIN = 0.25    # seconds rendered past each span edge, compared with the master, then dropped
EDGE_SSIM = 0.97       # picture in a margin at or above this matches the master
EDGE_AUDIO_DB = 3.0    # sound next to a seam within this RMS level of the master matches it
SEAM_FADE = 0.02       # seconds of audio crossfade at each seam, taken from inside the margin
DOT_DIRS = (".hyperframes", ".thumbnails", ".waveform-cache", "node_modules", "renders")


def composition_sha(comp: Path) -> str:
    """sha256 over the composition's files, skipping HyperFrames' caches and render output."""
    import hashlib
    h = hashlib.sha256()
    for f in sorted(comp.rglob("*")):
        rel = f.relative_to(comp)
        if not f.is_file() or rel.parts[0] in DOT_DIRS or any(p.startswith(".") for p in rel.parts):
            continue
        h.update(rel.as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def parse_spans(raw: list[str], fps: float, duration: float) -> list[tuple[float, float]]:
    """START-END seconds, snapped outward to whole frames, clamped to the film and merged where they touch."""
    spans = []
    for item in raw:
        m = re.fullmatch(r"\s*([\d.]+)\s*[-:,]\s*([\d.]+)\s*", item)
        if not m:
            raise Fail(f"--span {item!r}: write START-END in seconds, e.g. 31.5-36.5")
        a, b = sorted((float(m.group(1)), float(m.group(2))))
        a = max(0.0, math.floor(a * fps + 1e-6) / fps)
        b = min(duration, math.ceil(b * fps - 1e-6) / fps)
        if b - a < 1 / fps:
            raise Fail(f"--span {item!r} is shorter than one frame")
        spans.append((round(a, 6), round(b, 6)))
    spans.sort()
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 2 * PATCH_MARGIN:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def render_span(comp: Path, start: float, end: float, fps: float, dest: Path, resolution: str | None,
                gpu: list[str] | None = None) -> None:
    """One span of the composition through HyperFrames, picture and sound, starting at 0 in the output."""
    # a quarter frame early: HyperFrames rounds --start up to a frame, and 593/30 printed as 19.766667 is
    # a hair past frame 593, so it would begin a frame late
    nudge = 0.25 / fps
    cmd = ["npx", "hyperframes", "render", str(comp), "--quality", "delivery", "--fps", f"{fps:g}",
           "--start", f"{max(0.0, start - nudge):.6f}", "--end", f"{end - nudge:.6f}", "--output", str(dest)]
    if resolution:
        cmd += ["--resolution", resolution]
    cmd += gpu or []
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not dest.is_file():
        raise Fail(f"render of {start:g}-{end:g} s failed: {(proc.stderr or proc.stdout).strip()[-800:]}")


def ssim(a: Path, a_start: float, b: Path, b_start: float, length: float) -> float | None:
    graph = (f"[0:v]trim=start={a_start:.6f}:duration={length:.6f},setpts=PTS-STARTPTS[x];"
             f"[1:v]trim=start={b_start:.6f}:duration={length:.6f},setpts=PTS-STARTPTS[y];[x][y]ssim")
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(a), "-i", str(b), "-filter_complex", graph,
               "-f", "null", "-"]).stderr
    m = re.search(r"All:\s*([\d.]+)", log)
    return float(m.group(1)) if m else None


def rms_db(path: Path, start: float, length: float) -> float | None:
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0?", "-af",
               f"atrim=start={start:.6f}:duration={length:.6f},astats=measure_perchannel=none",
               "-f", "null", "-"]).stderr
    m = re.findall(r"RMS level dB:\s*(-?[\d.]+|-inf)", log)
    if not m:
        return None
    return -120.0 if m[-1] == "-inf" else float(m[-1])


def seg_start(master: Path, seg: Path, r0: float, fps: float, probe_at: float, length: float) -> tuple[float, float | None]:
    """Where a span render really begins, in film seconds: r0, or one frame either side when the renderer rounded
    its start differently. Matched on a stretch of margin, which is unchanged by definition."""
    best, score = r0, None
    for k in (0, -1, 1):
        start = r0 + k / fps
        local = probe_at - start
        if local < 0:
            continue
        v = ssim(master, probe_at, seg, local, length)
        if v is not None and (score is None or v > score + 0.002):
            best, score = start, v
    return round(best, 6), score


def edge_checks(master: Path, seg: Path, render_start: float, edges: list[tuple[str, float, float]],
                has_audio: bool, fps: float) -> list[dict]:
    """Each margin of a span render against the master over the same film seconds. The window stops half a
    frame short of the span edge, so the span's own first or last frame, the changed one, never counts, and a
    frame short of the render's end."""
    found = []
    for side, film_t, length in edges:
        if length <= 0:
            continue
        if side == "after":  # also clear of the render's last frame, which can differ from the film's
            film_t += 0.5 / fps
            length -= 1.0 / fps
        length -= 0.5 / fps
        local = film_t - render_start
        score = ssim(master, film_t, seg, local, length)
        row = {"side": side, "at": round(film_t, 3), "seconds": round(length, 3), "ssim": score,
               "picture_ok": score is not None and score >= EDGE_SSIM}
        if has_audio:  # the half next to the seam: a render's first moments ramp in sounds already playing
            half = length / 2
            a_film, a_local = (film_t + half, local + half) if side == "before" else (film_t, local)
            m_db, s_db = rms_db(master, a_film, half), rms_db(seg, a_local, half)
            row.update(master_rms_db=m_db, span_rms_db=s_db,
                       sound_ok=m_db is None or s_db is None or max(m_db, s_db) < -60
                       or abs(m_db - s_db) <= EDGE_AUDIO_DB)
        else:
            row["sound_ok"] = True
        found.append(row)
    return found


def splice(master: Path, pieces: list[tuple[str, Path, float, float]], fps: float, has_audio: bool,
           dest: Path) -> None:
    """pieces: (kind, file, from, to) in film order. The picture is cut on exact frames and re-encoded once at
    delivery quality. The sound is cut on exact samples, each span piece reaching SEAM_FADE into its margin
    on each inner side so every seam gets a short crossfade instead of a hard cut between two encodes."""
    inputs, index = [], {}
    for _, f, _, _ in pieces:
        if str(f) not in index:
            index[str(f)] = len(index)
            inputs += ["-i", str(f)]
    parts, vlabels = [], []
    for n, (_, f, t0, t1) in enumerate(pieces):
        parts.append(f"[{index[str(f)]}:v]trim=start={t0:.6f}:end={t1:.6f},setpts=PTS-STARTPTS[v{n}]")
        vlabels.append(f"[v{n}]")
    parts.append("".join(vlabels) + f"concat=n={len(pieces)}:v=1:a=0,fps={fps:g},format=yuv420p[vo]")
    if has_audio:
        last = len(pieces) - 1
        for n, (kind, f, t0, t1) in enumerate(pieces):
            if kind == "span":
                t0 -= SEAM_FADE if n > 0 else 0
                t1 += SEAM_FADE if n < last else 0
            s0, s1 = round(t0 * 48000), round(t1 * 48000)
            parts.append(f"[{index[str(f)]}:a]aresample=48000,aformat=channel_layouts=stereo,"
                         f"atrim=start_sample={s0}:end_sample={s1},asetpts=PTS-STARTPTS[a{n}]")
        cur = "a0"
        for n in range(1, len(pieces)):
            nxt = f"x{n}"
            parts.append(f"[{cur}][a{n}]acrossfade=d={SEAM_FADE}:c1=tri:c2=tri[{nxt}]")
            cur = nxt
        parts.append(f"[{cur}]anull[ao]")
    maps = ["-map", "[vo]"] + (["-map", "[ao]", "-c:a", "aac", "-b:a", "320k", "-ar", "48000"] if has_audio else [])
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts), *maps, "-c:v", "libx264",
         "-preset", "medium", "-crf", "16", "-movflags", "+faststart", str(dest)])


def cmd_patch(a) -> None:
    project = Path(a.project)
    data = load_specs(a.specs)
    plan = build_plan(project, data, a.gpu)
    gflags = ["--gpu", "--browser-gpu"] if plan["gpu"]["used"] else []
    masters = {m["output"]: m for m in plan["masters"]}
    key = a.master or next((o for o in masters if (project / o).is_file()), None)
    if key not in masters or not (project / key).is_file():
        raise Fail(f"no rendered master to patch ({', '.join(masters) or 'none planned'}); render it first "
                   "with the plan's commands")
    m = masters[key]
    master = project / key
    fps, film = float(plan["picture"]["fps"]), float(plan["picture"]["duration"] or probe(master)["duration"])
    have = probe(master)["duration"]
    if abs(have - film) > 1.5 / fps:
        raise Fail(f"{key} is {have:.3f} s but the composition is {film:.3f} s: the cut's length changed, "
                   "so render the master in full")
    spans = parse_spans(a.span, fps, film)
    has_audio = bool(probe(master)["audio"])
    comp = project / plan["picture"]["composition"]
    resolution = "landscape-4k" if "--resolution landscape-4k" in m["render"] else None
    work = project / "deliver" / "_master" / ".patch"
    work.mkdir(parents=True, exist_ok=True)
    rendered, edges = [], []
    margin = max(1, round(a.margin * fps)) / fps  # whole frames, or every span frame lands one frame late
    for n, (s, e) in enumerate(spans):
        r0, r1 = round(max(0.0, s - margin), 6), round(min(film, e + margin), 6)
        seg = work / f"span-{n:02d}.mp4"
        render_span(comp, r0, r1, fps, seg, resolution, gflags)
        probe_at = r0 + 1 / fps if s > r0 else e + 1 / fps  # inside a margin, clear of the span's own frames
        start, _ = seg_start(master, seg, r0, fps, probe_at, min(margin, 0.2) - 1 / fps)
        found = edge_checks(master, seg, start, [("before", r0, s - r0), ("after", e, r1 - e)], has_audio, fps)
        edges.append({"span": [s, e], "edges": found, "render_started_at": start})
        rendered.append((seg, start, r1, s, e))
    leaks = [f"{x['span'][0]:g}-{x['span'][1]:g} s, {r['side']} edge at {r['at']:g} s" +
             ("" if r["picture_ok"] else f" (picture ssim {r['ssim']})") +
             ("" if r["sound_ok"] else f" (sound {r.get('span_rms_db')} vs {r.get('master_rms_db')} dB)")
             for x in edges for r in x["edges"] if not (r["picture_ok"] and r["sound_ok"])]
    if leaks and not a.force:
        shutil.rmtree(work, ignore_errors=True)
        out({"ok": False, "master": key, "spans": spans, "edges": edges,
             "reason": "the change reaches past these span edges, so the master would show a seam: widen the "
                       "span(s) or render the master in full. Nothing was replaced. " + "; ".join(leaks)}, 1)
    pieces, cursor = [], 0.0
    for seg, r0, _r1, s, e in rendered:
        if s > cursor:
            pieces.append(("master", master, cursor, s))
        pieces.append(("span", seg, s - r0, e - r0))
        cursor = e
    if cursor < film:
        pieces.append(("master", master, cursor, film))
    tmp = work / "patched.mp4"
    splice(master, pieces, fps, has_audio, tmp)
    got = probe(tmp)["duration"]
    if abs(got - film) > 1.5 / fps:
        raise Fail(f"the patched master is {got:.3f} s, not {film:.3f} s; the master was left as it was")
    prev = master.with_name(master.stem + ".prev.mp4")
    replace(master, prev)
    replace(tmp, master)
    log_path = master.with_name(master.stem + ".patches.json")
    history = read_json(log_path) if log_path.is_file() else []
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "spans": spans, "margin": round(margin, 6),
             "composition_sha256": composition_sha(comp), "forced": bool(leaks), "edges": edges,
             "previous": prev.name}
    write_atomic(log_path, json.dumps(history + [entry], indent=1) + "\n")
    finals, redo = [], []
    if not a.no_finals:
        for p in plan["platforms"]:
            if p["master"] != m["size"]:
                continue
            if p["conversion"]:
                redo.append(f"{p['platform']}: re-run its {p['conversion']['to']} conversion from the master")
                continue
            spec = {**data.get("common", {}), **data["platforms"][p["platform"]], "key": p["platform"]}
            dest = project / p["final"]
            norm = normalise(master, dest, spec) if has_audio else None
            if norm is None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(master, dest)
            res = qc_file(dest, p["platform"], a.specs, str(project), out_path=project / p["qc"])
            finals.append({"platform": p["platform"], "final": p["final"], "qc_ok": res["ok"],
                           "failed": res["failed"], **({"loudnorm_ok": norm["ok"]} if norm else {})})
    shutil.rmtree(work, ignore_errors=True)
    ok = all(f["qc_ok"] for f in finals)
    out({"ok": ok, "master": key, "previous": str(prev.relative_to(project)), "spans": spans, "gpu": plan["gpu"],
         "seconds_rendered": round(sum(r1 - r0 for _, r0, r1, _, _ in rendered), 3),
         "edges": edges, "forced_past": leaks, "finals": finals, "redo": redo,
         "log": str(log_path.relative_to(project)),
         "next": "production.py gate-check deliver, then re-approve deliver; edit's approval still covers the "
                 "composition only when it was re-approved after the change"}, 0 if ok else 1)


# ---------------------------------------------------------------- serve

def serve_index(deliver: Path) -> str:
    rows = []
    for final in sorted(deliver.glob("*/final.mp4")):
        st = final.stat()
        rel = final.relative_to(deliver).as_posix()
        v = int(st.st_mtime)
        rows.append(f"<section><h2>{final.parent.name}</h2><p>{st.st_size / 1e6:.1f} MB, "
                    f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))} "
                    f"<a href='/{rel}?v={v}'>open</a></p>"
                    f"<video controls preload=metadata src='/{rel}?v={v}' style='max-width:100%;max-height:70vh'>"
                    "</video></section>")
    body = "".join(rows) or "<p>No deliver/&lt;platform&gt;/final.mp4 yet.</p>"
    return ("<!doctype html><meta charset=utf-8><title>deliver</title><body style='font:15px system-ui;"
            f"background:#111;color:#eee;margin:24px'>{body}</body>")


def make_server(project: Path, host: str, port: int):
    import functools
    import http.server
    deliver = (project / "deliver").resolve()
    if not deliver.is_dir():
        raise Fail(f"no {deliver}; render the finals first")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            self.send_header("Cache-Control", "no-store, max-age=0")
            super().end_headers()

        def do_GET(self):
            if self.path.split("?")[0] in ("/", "/index.html"):
                page = serve_index(deliver).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return
            super().do_GET()

        def log_message(self, *args):
            pass

    return http.server.ThreadingHTTPServer((host, port), functools.partial(Handler, directory=str(deliver)))


def cmd_serve(a) -> None:
    server = make_server(Path(a.project), a.host, a.port)
    host, port = server.server_address[:2]
    print(json.dumps({"ok": True, "url": f"http://{host}:{port}/", "serving": str(Path(a.project) / "deliver"),
                      "cache": "no-store; each video link carries ?v=<mtime>"}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------- main

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("check", help="QC a file against a platform spec")
    s.add_argument("file")
    s.add_argument("--platform", required=True, help="spec key or alias, e.g. tiktok, instagram")
    s.add_argument("--project", help="roots relative FILE and --out; target_seconds from production.json")
    s.add_argument("--specs", help=f"platform specs JSON (default {SPECS.name} in assets/)")
    s.add_argument("--target-seconds", type=float, help="the project's target length (production.json)")
    s.add_argument("--out", help="also write the result here, e.g. deliver/<platform>/qc.json")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("loudnorm", help="two-pass loudness normalisation to the platform target")
    s.add_argument("file")
    s.add_argument("--platform", required=True)
    s.add_argument("--dest", required=True)
    s.add_argument("--specs")
    s.set_defaults(fn=cmd_loudnorm)

    s = sub.add_parser("silent-track", help="mux a silent stereo AAC track into a file with no audio")
    s.add_argument("file")
    s.add_argument("--rate", type=int, default=48000)
    s.add_argument("--dest", help="default: replace FILE")
    s.add_argument("--project")
    s.set_defaults(fn=cmd_silent_track)
    s = sub.add_parser("canvas-blur", help="reframe a finished file onto another aspect")
    s.add_argument("file")
    s.add_argument("--aspect", required=True, help="target aspect, e.g. 9:16")
    s.add_argument("--dest", required=True)
    s.add_argument("--size", help="WIDTHxHEIGHT (default from the aspect, long edge 1920)")
    s.add_argument("--fill", choices=["blur", "black"], default="blur")
    s.add_argument("--blur", type=int, default=40, help="blur strength (gaussian sigma at full size)")
    s.set_defaults(fn=cmd_canvas_blur)

    s = sub.add_parser("plan", help="masters, conversions, caption files, fx snapshots and music licences")
    s.add_argument("--project", required=True)
    s.add_argument("--specs")
    s.add_argument("--gpu", choices=["auto", "on", "off"], default="auto",
                   help="render on the GPU: auto when this machine has one (default), on, or off")
    s.add_argument("--workers", default="auto", type=workers_arg,
                   help="capture workers: auto from cores and memory when there is no GPU (default), off, or N")
    s.set_defaults(fn=cmd_plan)

    s = sub.add_parser("vtt", help="WebVTT from an SRT file")
    s.add_argument("srt")
    s.add_argument("--dest", required=True)
    s.add_argument("--project", help="roots relative SRT and --dest")
    s.set_defaults(fn=cmd_vtt)

    s = sub.add_parser("faststart", help="move the moov atom first (stream copy)")
    s.add_argument("file")
    s.add_argument("--dest", help="default: replace FILE in place")
    s.add_argument("--project", help="roots relative FILE and --dest")
    s.set_defaults(fn=cmd_faststart)

    s = sub.add_parser("note", help="write deliver/delivery-note.md from the qc.json files")
    s.add_argument("--project", required=True)
    s.add_argument("--dest", help="default deliver/delivery-note.md (relative: under --project)")
    s.add_argument("--specs")
    s.set_defaults(fn=cmd_note)

    s = sub.add_parser("patch", help="re-render changed spans and splice them into the rendered master")
    s.add_argument("--project", required=True)
    s.add_argument("--span", action="append", required=True, help="START-END seconds; repeat for several")
    s.add_argument("--master", help="deliver/_master/<size>.mp4 (default: the plan's first rendered master)")
    s.add_argument("--margin", type=float, default=PATCH_MARGIN, help="seconds rendered past each edge and "
                   "compared with the master")
    s.add_argument("--force", action="store_true", help="splice even when an edge differs from the master")
    s.add_argument("--no-finals", action="store_true", help="patch the master only")
    s.add_argument("--gpu", choices=["auto", "on", "off"], default="auto")
    s.add_argument("--specs")
    s.set_defaults(fn=cmd_patch)

    s = sub.add_parser("serve", help="serve deliver/ for review, uncached")
    s.add_argument("--project", required=True)
    s.add_argument("--host", default="127.0.0.1", help="0.0.0.0 only when the user asks to share it")
    s.add_argument("--port", type=int, default=8090)
    s.set_defaults(fn=cmd_serve)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "failed a check"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
