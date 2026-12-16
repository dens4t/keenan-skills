#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["faster-whisper>=1.0"]
# ///
"""Word-level transcripts for bikinmotion edits, plus the cuts and
captions derived from them.

Local first: faster-whisper on CPU (int8) with word timestamps. The model
downloads once on first use (small is ~500 MB). `--engine fal` sends the audio
to a fal.ai Whisper endpoint through the bundled fal.py instead (needs FAL_KEY,
costs credit, logs the cost to the project).

If `uv run` cannot install faster-whisper, every subcommand except a local
`run` still works without it: `uv run --no-project python scripts/transcribe.py ...`.

Transcript JSON: {source, engine, model, language, duration,
  segments: [{id, start, end, text, avg_prob, words: [{word, start, end, prob}]}]}

HyperFrames words (`words`): [{id: "w0", text, start, end}], the flat list
`npx hyperframes transcribe` and the registry caption components read.

Paths: with --project, a relative FILE, TRANSCRIPT or --dest resolves under the
project (FILE falls back to the working directory). FILE may be a glob
pattern, expanded here so it works in PowerShell too.

Output: one JSON object on stdout; files are written as UTF-8, atomically.
JSON inputs may be UTF-8 (with or without BOM) or UTF-16. Errors: JSON on
stderr, exit 2.

Subcommands:
  run      [FILE ...] (--project DIR | --dest PATH) [--engine local|fal] [--model small]
           [--language en] [--no-verbatim] [--endpoint fal-ai/whisper] [--units N] [--estimate-usd X]
           [--from-record PATH]
           writes {project}/footage/transcripts/<clip>.json (or --dest for one file); no FILE with
           --project means every clip in footage/proxies/; with fal the raw record stays in
           {project}/fal/transcript-<clip>.json
  film     --project DIR [--composition edit/hyperframes] [--dest edit/captions.json] [--engine local|fal]
           [--model small] [--language en] [--no-timeline]
           one transcript of the cut, no render needed: every voice clip of the composition (lanes 10/11
           or data-audio-group="voice"; <audio>, or a <video> with its own sound) is transcribed over its
           source range (data-media-start/data-duration) and its words are moved to timeline time
           (clip data-start - data-media-start); clip times come from `npx hyperframes timeline --json`,
           else from index.html; adds clips: [{id, file, start, media_start, duration}]
  fillers  TRANSCRIPT [--certain LIST] [--contextual LIST] [--project DIR] [--dest PATH]
           filler words, phrases and stutters with times; "cut": true for certain ones,
           false for contextual ones until you have read the sentence
  retakes  TRANSCRIPT [--similarity 0.72] [--window 6] [--project DIR] [--dest PATH]
           groups of repeated lines (retakes and false starts) with a recommended take
  words    TRANSCRIPT --dest PATH [--project DIR]
           the HyperFrames flat word list
  srt      TRANSCRIPT --dest PATH [--project DIR] [--max-chars 42] [--max-lines 2] [--max-seconds 6]
  ass      TRANSCRIPT --dest PATH [--project DIR] [--width 1080 --height 1920] [--font Arial] [--size N]
           [--margin-v N] [--max-chars 32] [--max-lines 2] [--max-seconds 4]
"""
from __future__ import annotations

import argparse
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAL = HERE / "fal.py"

CERTAIN = ["um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm"]
CONTEXTUAL = ["like", "basically", "actually", "literally", "honestly", "you know", "i mean",
              "sort of", "kind of", "you see"]
# Whisper drops disfluencies unless the prompt shows them; this keeps "um"/"uh" in the transcript.
VERBATIM_PROMPT = "Umm, so, uh, I was like, you know... hmm, I mean, let me, let me think."


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0, dest: Path | None = None) -> None:
    if dest:
        obj = {**obj, "dest": str(dest)}
        write(dest, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def write(dest: Path | str, text: str) -> None:
    """UTF-8 through a temp file and os.replace, so a reader never sees half a file."""
    p = Path(dest)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        for attempt in range(20):  # Windows refuses the replace while a reader holds the file open
            try:
                os.replace(tmp, p)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path: Path) -> object:
    raw = path.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def rooted(path: str | None, project: str | None) -> Path | None:
    """A relative path resolves under --project when one is given."""
    if path is None:
        return None
    p = Path(path)
    return p if p.is_absolute() or not project else Path(project) / p


def load(path: str, project: str | None = None) -> dict:
    p = rooted(path, project)
    if not p.is_file() and Path(path).is_file():
        p = Path(path)
    if not p.is_file():
        raise Fail(f"no such transcript: {p}")
    data = read_json(p)
    if not isinstance(data, dict):
        raise Fail(f"{p} is not a transcript object (run `transcribe.py run` to make one)")
    return data


def norm(token: str) -> str:
    return re.sub(r"[^\w']+", "", token.lower()).strip("'")


def all_words(tr: dict) -> list[dict]:
    words = []
    for seg in tr.get("segments", []):
        for w in seg.get("words") or []:
            words.append({**w, "segment": seg.get("id")})
    return words


# ---------------------------------------------------------------- run: local

def transcribe_local(path: Path, a) -> dict:
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # ImportError, or a broken native wheel
        raise Fail(f"faster-whisper is not available ({exc}). Fall back to fal: rerun with "
                   "`--engine fal --project <project>` (needs FAL_KEY; billed per the endpoint's price).")
    try:
        model = WhisperModel(a.model, device=a.device, compute_type=a.compute_type)
        segments, info = model.transcribe(str(path), language=a.language, word_timestamps=True,
                                          initial_prompt=None if a.no_verbatim else VERBATIM_PROMPT,
                                          condition_on_previous_text=False)
        segs = []
        for i, s in enumerate(segments):
            words = [{"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3),
                      "prob": round(w.probability, 3)} for w in (s.words or [])]
            segs.append(segment(i, words, s.text.strip(), s.start, s.end))
    except Fail:
        raise
    except Exception as exc:
        raise Fail(f"faster-whisper failed on {path.name} ({exc}). Fall back to fal: rerun with "
                   "`--engine fal --project <project>`.")
    return {"source": str(path), "engine": "faster-whisper", "model": a.model, "language": info.language,
            "duration": round(info.duration, 3), "segments": segs}


def segment(i: int, words: list[dict], text: str | None = None, start: float | None = None,
            end: float | None = None) -> dict:
    probs = [w["prob"] for w in words if w.get("prob") is not None]
    return {"id": i, "start": round(start if start is not None else words[0]["start"], 3),
            "end": round(end if end is not None else words[-1]["end"], 3),
            "text": text if text is not None else " ".join(w["word"] for w in words),
            "avg_prob": round(sum(probs) / len(probs), 3) if probs else None, "words": words}


# ---------------------------------------------------------------- run: fal

def group_words(words: list[dict], max_gap: float = 0.8) -> list[dict]:
    """Split a flat word list into sentence-like segments at end punctuation or long pauses."""
    segs, cur = [], []
    for w in words:
        if cur and (w["start"] - cur[-1]["end"] > max_gap):
            segs.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?]$", w["word"]):
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)
    return [segment(i, s) for i, s in enumerate(segs)]


def normalize_fal(result: dict) -> list[dict]:
    """fal Whisper result (chunk_level=word) -> segments with words."""
    words = []
    for ch in result.get("chunks") or []:
        ts = ch.get("timestamp") or [None, None]
        text = (ch.get("text") or "").strip()
        if ts[0] is None or not text:
            continue
        end = ts[1] if ts[1] is not None else ts[0]
        words.append({"word": text, "start": round(float(ts[0]), 3), "end": round(float(end), 3), "prob": None})
    return group_words(words)


def from_record(path: Path, record_path: str, endpoint: str, language: str | None) -> dict:
    record = read_json(Path(record_path))
    segs = normalize_fal(record.get("result") or {})
    return {"source": str(path), "engine": f"fal:{record.get('endpoint', endpoint)}",
            "model": record.get("endpoint", endpoint), "language": language,
            "duration": segs[-1]["end"] if segs else 0.0, "segments": segs, "request_id": record.get("request_id")}


def transcribe_fal(path: Path, a) -> dict:
    if a.from_record:
        return from_record(path, a.from_record, a.endpoint, a.language)
    if not a.project:
        raise Fail("--engine fal needs --project so the gate is checked and the cost is logged")
    if a.units is None:
        raise Fail("--engine fal needs --units: the billing units of the transcription (`fal.py price "
                   f"{a.endpoint}` names the unit, e.g. the audio's seconds or minutes)")
    if not FAL.is_file():
        raise Fail(f"fal.py is not bundled beside this script ({FAL})")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise Fail("ffmpeg not found on PATH; install FFmpeg or run bikin-setup")
    uv = shutil.which("uv")
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / f"{path.stem}.mp3"
        proc = subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                               "-b:a", "64k", str(audio)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise Fail(f"could not extract audio from {path.name}: {proc.stderr.strip()[-400:]}")
        args = {"audio_url": str(audio), "chunk_level": "word", "task": "transcribe"}
        if a.language:
            args["language"] = a.language
        if not a.no_verbatim:
            args["prompt"] = VERBATIM_PROMPT
        args_file = Path(tmp) / "args.json"
        args_file.write_text(json.dumps(args, ensure_ascii=False), encoding="utf-8")
        cmd = ([uv, "run", str(FAL)] if uv else [sys.executable, str(FAL)]) + [
            "run", a.endpoint, "--args", f"@{args_file}", "--project", a.project, "--stage", "edit",
            "--out", str(Path(a.project) / "fal"), "--name", f"transcript-{path.stem}"]
        cmd += ["--units", str(a.units)]
        if a.estimate_usd is not None:
            cmd += ["--estimate-usd", str(a.estimate_usd)]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 1:
            try:
                res = json.loads(proc.stdout)
            except json.JSONDecodeError:
                res = {"reasons": [proc.stdout.strip()]}
            if res.get("timeout"):
                raise Fail(f"fal request {res.get('request_id')} is still running; fetch it with "
                           f"`{res.get('resume')}`, then rerun this command with --from-record "
                           f"{Path(a.project) / 'fal' / ('transcript-' + path.stem + '.json')} (no new charge)")
            raise Fail("fal call blocked: " + "; ".join(res.get("reasons", [])))
        if proc.returncode == 2 and '"download_failed"' in (proc.stdout or ""):
            res = json.loads(proc.stdout)
            raise Fail(f"fal request {res.get('request_id')} finished but its result was not saved; fetch it "
                       f"with `{res.get('resume')}`, then rerun this command with --from-record "
                       f"{Path(a.project) / 'fal' / ('transcript-' + path.stem + '.json')} (no new charge)")
        if proc.returncode != 0:
            raise Fail(f"fal.py failed: {(proc.stderr or proc.stdout).strip()[-600:]}")
        record_path = json.loads(proc.stdout)["record"]
    return from_record(path, record_path, a.endpoint, a.language)


MEDIA = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}


def resolve_files(patterns: list[str], project: str | None) -> list[Path]:
    """Project-relative first, then the working directory; glob patterns expanded here."""
    if not patterns:
        if not project:
            raise Fail("give FILE(s), or --project to transcribe every clip in footage/proxies/")
        proxies = Path(project) / "footage" / "proxies"
        files = sorted(p for p in proxies.glob("*") if p.is_file() and p.suffix.lower() in MEDIA) \
            if proxies.is_dir() else []
        if not files:
            raise Fail(f"no clips in {proxies}; make proxies first with `footage.py proxy --project {project}`")
        return files
    files: list[Path] = []
    for raw in patterns:
        bases = [Path(project) / raw, Path(raw)] if project and not Path(raw).is_absolute() else [Path(raw)]
        hit: list[Path] = []
        for base in bases:
            if glob.has_magic(str(base)):
                hit = sorted(Path(x) for x in glob.glob(str(base)) if Path(x).is_file())
            elif base.is_file():
                hit = [base]
            if hit:
                break
        if not hit:
            raise Fail(f"no such file: {raw}" + (f" (looked under {project} and the working directory)"
                                                  if project else ""))
        files.extend(h for h in hit if h not in files)
    return files


def cmd_run(a) -> None:
    files = resolve_files(a.files, a.project)
    if a.from_record:
        rec = rooted(a.from_record, a.project)
        a.from_record = str(rec if rec.is_file() or not Path(a.from_record).is_file() else Path(a.from_record))
    if a.dest and len(files) > 1:
        raise Fail("--dest takes one file; use --project for several")
    if not a.dest and not a.project:
        raise Fail("give --project (writes footage/transcripts/<clip>.json) or --dest")
    written = []
    for f in files:
        tr = transcribe_file(f, a)
        dest = rooted(a.dest, a.project) if a.dest else Path(a.project) / "footage" / "transcripts" / f"{f.stem}.json"
        write(dest, json.dumps(tr, indent=2, ensure_ascii=False) + "\n")
        words = sum(len(s["words"]) for s in tr["segments"])
        written.append({"source": str(f), "transcript": str(dest), "engine": tr["engine"],
                        "language": tr["language"], "segments": len(tr["segments"]), "words": words})
    out({"ok": True, "transcripts": written})


# ---------------------------------------------------------------- film

VOICE_LANES = {10.0, 11.0}
TIMELINE_TIMEOUT = 120


def transcribe_file(path: Path, a) -> dict:
    """One media file through the chosen engine; the per-file hook `film` calls."""
    return transcribe_fal(path, a) if a.engine == "fal" or getattr(a, "from_record", None) else transcribe_local(path, a)


def number(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class CompositionClips(HTMLParser):
    """The root and every <audio>/<video> (or laned element) of a HyperFrames index.html, with attributes."""

    def __init__(self):
        super().__init__()
        self.root: dict | None = None
        self.clips: list[dict] = []
        self._media: list[dict] = []  # open <audio>/<video> elements, for a nested <source src>

    def handle_starttag(self, tag, attrs):
        d = {k: (v if v is not None else "") for k, v in attrs}
        if self.root is None and "data-composition-id" in d:
            self.root = d
            return
        if tag == "source" and self._media and not self._media[-1].get("src"):
            self._media[-1]["src"] = d.get("src", "")
            return
        if tag in ("audio", "video") or "data-track-index" in d or "data-audio-group" in d:
            clip = {"tag": tag, **d}
            self.clips.append(clip)
            if tag in ("audio", "video"):
                self._media.append(clip)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("audio", "video") and self._media:
            self._media.pop()

    def handle_endtag(self, tag):
        if tag in ("audio", "video") and self._media:
            self._media.pop()


def is_voice_clip(clip: dict) -> bool:
    """Lane 10/11, or data-audio-group="voice"; an <audio>, or a <video> that still carries its sound."""
    if clip.get("tag") not in ("audio", "video"):
        return False
    lane = number(clip.get("data-track-index"))
    group = (clip.get("data-audio-group") or "").strip().lower()
    if group and group != "voice":
        return False
    if lane not in VOICE_LANES and group != "voice":
        return False
    if clip.get("tag") == "video" and ("muted" in clip or number(clip.get("data-volume")) == 0):
        return False
    return True


def timeline_times(comp_dir: Path) -> tuple[dict[str, tuple[float, float]] | None, str]:
    """{id: (absStart, absEnd)} for every row of `npx hyperframes timeline --json`, or (None, why)."""
    cmd = ["npx", "--yes", "--", "hyperframes", "timeline", str(comp_dir), "--json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=TIMELINE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"npx hyperframes timeline could not run: {exc}"
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return None, f"npx hyperframes timeline failed (exit {proc.returncode}): {tail[-1] if tail else ''}"
    text_ = proc.stdout or ""
    start = text_.find("{")
    try:
        data = json.loads(text_[start:]) if start >= 0 else None
    except json.JSONDecodeError:
        data = None
    tracks = (data or {}).get("timeline", {}).get("tracks") if isinstance(data, dict) else None
    if not isinstance(tracks, list):
        return None, "npx hyperframes timeline printed no timeline JSON"
    times: dict[str, tuple[float, float]] = {}
    for track in tracks:  # audio tracks number their own lanes, so rows are matched by id, never by trackIndex
        for row in (track.get("rows") or []) if isinstance(track, dict) else []:
            if not isinstance(row, dict) or not row.get("id") or row.get("id") in times:
                continue
            s0 = number(row.get("absStart"))
            if s0 is None:
                s0 = number(row.get("start"))
            s1 = number(row.get("absEnd"))
            if s1 is None and s0 is not None and number(row.get("duration")) is not None:
                s1 = s0 + number(row.get("duration"))
            if s0 is not None and s1 is not None:
                times[str(row["id"])] = (s0, s1)
    return times, "npx hyperframes timeline --json"


def voice_clips(index: Path, no_timeline: bool = False) -> tuple[dict, list[dict], str]:
    """(root attributes, voice clips in timeline order, where the times came from)."""
    parser = CompositionClips()
    parser.feed(index.read_text(encoding="utf-8-sig"))
    if not parser.root:
        raise Fail(f"{index} has no root element with data-composition-id")
    voice = [c for c in parser.clips if is_voice_clip(c)]
    if not voice:
        raise Fail(f'{index} has no voice clips (lanes 10/11 or data-audio-group="voice")')
    times, how = (None, "--no-timeline") if no_timeline else timeline_times(index.parent)
    clips, unresolved, missing_id = [], [], []
    for n, c in enumerate(voice):
        cid = c.get("id") or ""
        if not cid:
            missing_id.append(f"{c['tag']} src={c.get('src') or '?'}")
            continue
        start, end = (times or {}).get(cid, (None, None))
        if start is None:
            s0, d = number(c.get("data-start")), number(c.get("data-duration"))
            if s0 is None or d is None:
                unresolved.append(cid)
                continue
            start, end = s0, s0 + d
        media_start = number(c.get("data-media-start")) or 0.0
        clips.append({"id": cid, "file": (c.get("src") or c.get("data-src") or "").strip(), "start": round(start, 3),
                      "media_start": round(media_start, 3), "duration": round(end - start, 3), "tag": c["tag"],
                      "lane": number(c.get("data-track-index")), "order": n})
    if missing_id:
        raise Fail("voice clips without an id: " + ", ".join(missing_id))
    if unresolved:
        raise Fail(f"{how}; and these voice clips have no numeric data-start/data-duration in index.html: "
                   + ", ".join(unresolved))
    clips.sort(key=lambda c: (c["start"], c["order"]))
    return parser.root, clips, how


def trim_media(src: Path, start: float, duration: float, dest: Path) -> None:
    """The clip's source range as 16 kHz mono WAV, so only the part that plays is transcribed."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise Fail("ffmpeg not found on PATH; install FFmpeg or run bikin-setup")
    proc = subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src),
                           "-vn", "-ac", "1", "-ar", "16000", str(dest)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise Fail(f"could not trim {src.name} ({start:.3f}+{duration:.3f} s): {proc.stderr.strip()[-400:]}")


def transcribe_clip(clip: dict, media: Path, a) -> dict:
    """The clip's transcript with times in SOURCE seconds (as if the whole file had been transcribed)."""
    if shutil.which("ffmpeg"):
        with tempfile.TemporaryDirectory() as tmp:
            part = Path(tmp) / f"{clip['id']}.wav"
            trim_media(media, clip["media_start"], clip["duration"], part)
            tr = transcribe_file(part, a)
        shift = clip["media_start"]
    else:  # whole file; words outside the range are dropped by place_clip
        tr = transcribe_file(media, a)
        shift = 0.0
    return {**tr, "segments": shift_transcript(tr, shift)}


def shift_transcript(tr: dict, delta: float, lo: float | None = None, hi: float | None = None) -> list[dict]:
    """Segments with every time moved by delta. With a range, only words starting inside [lo, hi) of the
    ORIGINAL times stay (word ends are clamped to hi); a segment left without words is dropped."""
    def inside(t: float) -> bool:
        return (lo is None or t >= lo) and (hi is None or t < hi)

    def move(t: float, clamp: bool = False) -> float:
        return round((min(t, hi) if clamp and hi is not None else t) + delta, 3)

    segs = []
    for seg in tr.get("segments", []):
        words = seg.get("words") or []
        kept = [{**w, "start": move(w["start"]), "end": move(w["end"], clamp=True)} for w in words if inside(w["start"])]
        if words and not kept:
            continue
        if not words:  # segment-level transcript: keep it by its own start
            if not inside(seg["start"]):
                continue
            segs.append({**seg, "id": len(segs), "start": move(seg["start"]), "end": move(seg["end"], clamp=True),
                         "words": []})
            continue
        whole = len(kept) == len(words)
        segs.append(segment(len(segs), kept, seg.get("text") if whole else None,
                            move(seg["start"]) if whole else None, move(seg["end"], clamp=True) if whole else None))
    return segs


def place_clip(clip: dict, tr: dict) -> list[dict]:
    """A clip's source-time transcript -> timeline-time segments: keep [media_start, media_start+duration),
    move by (start - media_start), and tag each with the clip id."""
    lo, hi = clip["media_start"], clip["media_start"] + clip["duration"]
    placed = shift_transcript(tr, clip["start"] - clip["media_start"], lo, hi)
    return [{**s, "clip": clip["id"]} for s in placed]


def cmd_film(a) -> None:
    project = Path(a.project)
    comp = Path(a.composition)
    comp_dir = comp if comp.is_absolute() else project / comp
    index = comp_dir / "index.html" if comp_dir.is_dir() else comp_dir
    if not index.is_file():
        raise Fail(f"no index.html at {comp_dir}; build the composition first (coded.py build)")
    comp_dir = index.parent
    root, clips, how = voice_clips(index, a.no_timeline)
    missing = [c for c in clips if not c["file"] or not (comp_dir / c["file"]).is_file()]
    if missing:
        raise Fail("media missing for voice clips: " + ", ".join(
            f"{c['id']} ({c['file'] or 'no src'})" for c in missing) + f"; paths resolve from {comp_dir}")
    segments: list[dict] = []
    engine = model = language = None
    for c in clips:
        tr = transcribe_clip(c, comp_dir / c["file"], a)
        engine, model = engine or tr.get("engine"), model or tr.get("model")
        language = language or tr.get("language")
        segments.extend(place_clip(c, tr))
    segments.sort(key=lambda s: (s["start"], s["end"]))
    for i, s in enumerate(segments):
        s["id"] = i
    rel_index = index.relative_to(project).as_posix() if index.is_relative_to(project) else str(index)
    duration = number(root.get("data-duration"))
    if duration is None:
        duration = max((c["start"] + c["duration"] for c in clips), default=0.0)
    out_clips = [{k: c[k] for k in ("id", "file", "start", "media_start", "duration")} for c in clips]
    tr = {"source": rel_index, "engine": engine, "model": model, "language": a.language or language,
          "duration": round(duration, 3), "times_from": how, "clips": out_clips, "segments": segments}
    dest = rooted(a.dest, a.project)
    write(dest, json.dumps(tr, indent=2, ensure_ascii=False) + "\n")
    words = sum(len(s["words"]) for s in segments)
    out({"ok": True, "dest": str(dest), "source": rel_index, "engine": engine, "times_from": how,
         "clips": [{"id": c["id"], "start": c["start"], "duration": c["duration"]} for c in clips],
         "segments": len(segments), "words": words})


# ---------------------------------------------------------------- fillers

def find_fillers(tr: dict, certain: list[str], contextual: list[str]) -> list[dict]:
    words = all_words(tr)
    toks = [norm(w["word"]) for w in words]
    phrases = sorted({p for p in certain + contextual if " " in p}, key=lambda p: -len(p.split()))
    singles_certain = {p for p in certain if " " not in p}
    singles_context = {p for p in contextual if " " not in p}
    found, i = [], 0
    while i < len(words):
        hit = None
        for ph in phrases:
            parts = ph.split()
            if toks[i:i + len(parts)] == parts:
                hit = (len(parts), "certain" if ph in certain else "contextual")
                break
        if hit is None and toks[i] in singles_certain:
            hit = (1, "certain")
        elif hit is None and toks[i] in singles_context:
            hit = (1, "contextual")
        elif hit is None and i + 1 < len(words) and toks[i] and toks[i] == toks[i + 1] \
                and words[i].get("segment") == words[i + 1].get("segment"):
            hit = (1, "repeat")
        if hit:
            n, kind = hit
            span = words[i:i + n]
            ctx = " ".join(w["word"] for w in words[max(0, i - 4):i + n + 4])
            found.append({"text": " ".join(w["word"] for w in span), "start": span[0]["start"],
                          "end": span[-1]["end"], "kind": kind, "cut": kind != "contextual",
                          "segment": span[0].get("segment"), "context": ctx})
            i += n
        else:
            i += 1
    return found


def split_list(raw: str | None, default: list[str]) -> list[str]:
    if raw is None:
        return default
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


def cmd_fillers(a) -> None:
    tr = load(a.transcript, a.project)
    if not all_words(tr):
        raise Fail("transcript has no word timings; rerun `transcribe.py run` (word timestamps are on by default)")
    found = find_fillers(tr, split_list(a.certain, CERTAIN), split_list(a.contextual, CONTEXTUAL))
    out({"ok": True, "transcript": a.transcript, "fillers": found,
         "cut_seconds": round(sum(f["end"] - f["start"] for f in found if f["cut"]), 3)},
        dest=rooted(a.dest, a.project))


# ---------------------------------------------------------------- retakes

def find_retakes(tr: dict, similarity: float = 0.72, window: int = 6) -> list[dict]:
    segs = tr.get("segments", [])
    texts = [" ".join(norm(t) for t in s.get("text", "").split() if norm(t)) for s in segs]
    used: set[int] = set()
    groups = []
    for i in range(len(segs)):
        if i in used or not texts[i]:
            continue
        members = [i]
        for j in range(i + 1, min(len(segs), i + 1 + window)):
            if j in used or not texts[j]:
                continue
            a_, b_ = texts[members[-1]], texts[j]
            ratio = difflib.SequenceMatcher(None, a_, b_).ratio()
            shorter, longer = sorted((a_, b_), key=len)
            false_start = len(shorter.split()) >= 2 and longer.startswith(shorter)
            if ratio >= similarity or false_start:
                members.append(j)
        if len(members) > 1:
            used.update(members)
            best = members[-1]
            probs = {m: segs[m].get("avg_prob") for m in members}
            top = max((m for m in members if probs[m] is not None), key=lambda m: probs[m], default=None)
            reason = "last take (creators usually repeat a line until it lands)"
            if top is not None and probs[best] is not None and probs[top] - probs[best] > 0.1:
                best, reason = top, "clearest take by word confidence; the last take was notably less clear"
            if len(texts[best].split()) < 0.6 * max(len(texts[m].split()) for m in members):
                best = max(members, key=lambda m: len(texts[m].split()))
                reason = "longest take; the later ones look like false starts"
            groups.append({"takes": [{"segment": segs[m]["id"], "start": segs[m]["start"], "end": segs[m]["end"],
                                      "text": segs[m]["text"], "avg_prob": probs[m]} for m in members],
                           "recommended": segs[best]["id"], "reason": reason})
    return groups


def cmd_retakes(a) -> None:
    tr = load(a.transcript, a.project)
    groups = find_retakes(tr, a.similarity, a.window)
    cuts = [{"start": t["start"], "end": t["end"], "segment": t["segment"]}
            for g in groups for t in g["takes"] if t["segment"] != g["recommended"]]
    out({"ok": True, "transcript": a.transcript, "groups": groups, "ranges": cuts}, dest=rooted(a.dest, a.project))


# ---------------------------------------------------------------- words

def hyperframes_words(tr: dict) -> list[dict]:
    """The flat HyperFrames list: [{id: "w0", text, start, end}], in time order."""
    result = []
    for w in sorted(all_words(tr), key=lambda x: (x["start"], x["end"])):
        text = str(w.get("word") or w.get("text") or "").strip()
        if not text:
            continue
        result.append({"id": f"w{len(result)}", "text": text, "start": round(float(w["start"]), 3),
                       "end": round(float(w["end"]), 3)})
    return result


def cmd_words(a) -> None:
    tr = load(a.transcript, a.project)
    found = hyperframes_words(tr)
    if not found:
        raise Fail("transcript has no word timings; rerun `transcribe.py run` (word timestamps are on by default)")
    dest = rooted(a.dest, a.project)
    write(dest, json.dumps(found, indent=2, ensure_ascii=False) + "\n")
    out({"ok": True, "dest": str(dest), "words": len(found), "end": found[-1]["end"]})


# ---------------------------------------------------------------- captions

def cues(tr: dict, max_chars: int, max_lines: int, max_seconds: float, pause: float = 0.6) -> list[dict]:
    words = all_words(tr)
    if not words:  # segment-level fallback
        return [{"start": s["start"], "end": s["end"], "lines": wrap(s["text"].strip(), max_chars, max_lines)}
                for s in tr.get("segments", []) if s.get("text", "").strip()]
    limit = max_chars * max_lines
    result, cur = [], []

    def flush():
        if cur:
            text = " ".join(w["word"] for w in cur)
            result.append({"start": cur[0]["start"], "end": cur[-1]["end"], "lines": wrap(text, max_chars, max_lines)})
            cur.clear()

    for w in words:
        if cur:
            text = " ".join(x["word"] for x in cur + [w])
            if (len(text) > limit or w["end"] - cur[0]["start"] > max_seconds
                    or w["start"] - cur[-1]["end"] > pause or w.get("segment") != cur[-1].get("segment")):
                flush()
        cur.append(w)
        if re.search(r"[.!?]$", w["word"]) and len(" ".join(x["word"] for x in cur)) > max_chars * 0.5:
            flush()
    flush()
    for a, b in zip(result, result[1:]):  # no overlaps
        a["end"] = min(a["end"], b["start"])
    return result


def wrap(text: str, max_chars: int, max_lines: int) -> list[str]:
    words = text.split()
    if len(text) <= max_chars or max_lines == 1:
        return [text]
    best, best_score = [text], None
    for k in range(1, len(words)):  # balanced two-line split
        l1, l2 = " ".join(words[:k]), " ".join(words[k:])
        score = max(len(l1), len(l2))
        if best_score is None or score < best_score:
            best, best_score = [l1, l2], score
    return best


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def to_srt(cue_list: list[dict]) -> str:
    blocks = [f"{i}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n" + "\n".join(c["lines"])
              for i, c in enumerate(cue_list, 1)]
    return "\n\n".join(blocks) + "\n"


def to_ass(cue_list: list[dict], width: int, height: int, font: str, size: int, margin_v: int) -> str:
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,"
            f"{max(2, size // 14)},0,2,{width // 10},{width // 10},{margin_v},1\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = [f"Dialogue: 0,{ass_time(c['start'])},{ass_time(c['end'])},Default,,0,0,0,,"
             + "\\N".join(x.replace("{", "(").replace("}", ")") for x in c["lines"]) for c in cue_list]
    return head + "\n".join(lines) + "\n"


def cmd_srt(a) -> None:
    c = cues(load(a.transcript, a.project), a.max_chars, a.max_lines, a.max_seconds)
    dest = rooted(a.dest, a.project)
    write(dest, to_srt(c))
    out({"ok": True, "dest": str(dest), "cues": len(c)})


def cmd_ass(a) -> None:
    c = cues(load(a.transcript, a.project), a.max_chars, a.max_lines, a.max_seconds)
    size = a.size or round(a.height * 0.045)
    margin = a.margin_v if a.margin_v is not None else round(a.height * (0.3 if a.height > a.width else 0.08))
    dest = rooted(a.dest, a.project)
    write(dest, to_ass(c, a.width, a.height, a.font, size, margin))
    out({"ok": True, "dest": str(dest), "cues": len(c), "font_size": size, "margin_v": margin})


# ---------------------------------------------------------------- main

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("run", help="transcribe media files with word timestamps")
    s.add_argument("files", nargs="*", help="files or glob patterns; none with --project = every proxy")
    s.add_argument("--project", help="roots relative paths; transcripts go to footage/transcripts/")
    s.add_argument("--dest", help="one transcript file (relative: under --project)")
    s.add_argument("--engine", choices=["local", "fal"], default="local")
    s.add_argument("--model", default="small", help="faster-whisper size: tiny, base, small, medium, large-v3")
    s.add_argument("--language", help="ISO code; detected when omitted")
    s.add_argument("--device", default="cpu")
    s.add_argument("--compute-type", default="int8")
    s.add_argument("--no-verbatim", action="store_true", help="let Whisper drop um/uh (they are kept by default)")
    s.add_argument("--endpoint", default="fal-ai/whisper", help="fal speech-to-text endpoint for --engine fal")
    s.add_argument("--units", type=float, help="billing units for the fal estimate; see `fal.py price ENDPOINT`")
    s.add_argument("--estimate-usd", type=float, help="cost per call when fal publishes no unit price")
    s.add_argument("--from-record", help="normalise a finished fal record (fal.py result) without a new call")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("film", help="one transcript of the cut from the composition's voice clips (no render)")
    s.add_argument("--project", required=True, help="roots --composition and --dest; needed for --engine fal")
    s.add_argument("--composition", default="edit/hyperframes", help="composition dir or its index.html")
    s.add_argument("--dest", default="edit/captions.json", help="the merged transcript (relative: under --project)")
    s.add_argument("--engine", choices=["local", "fal"], default="local")
    s.add_argument("--model", default="small", help="faster-whisper size: tiny, base, small, medium, large-v3")
    s.add_argument("--language", help="ISO code; detected when omitted")
    s.add_argument("--device", default="cpu")
    s.add_argument("--compute-type", default="int8")
    s.add_argument("--no-verbatim", action="store_true", help="let Whisper drop um/uh (they are kept by default)")
    s.add_argument("--endpoint", default="fal-ai/whisper", help="fal speech-to-text endpoint for --engine fal")
    s.add_argument("--units", type=float, help="billing units for the fal estimate; see `fal.py price ENDPOINT`")
    s.add_argument("--estimate-usd", type=float, help="cost per call when fal publishes no unit price")
    s.add_argument("--no-timeline", action="store_true",
                   help="read data-start/data-duration from index.html instead of npx hyperframes timeline")
    s.set_defaults(fn=cmd_film, from_record=None)

    s = sub.add_parser("fillers", help="filler words, phrases and stutters")
    s.add_argument("transcript")
    s.add_argument("--certain", help="comma list cut by default (replaces the built-in list)")
    s.add_argument("--contextual", help="comma list flagged for review (replaces the built-in list)")
    s.add_argument("--project", help="roots relative TRANSCRIPT and --dest")
    s.add_argument("--dest", help="also write the result here, e.g. footage/transcripts/<clip>.fillers.json")
    s.set_defaults(fn=cmd_fillers)

    s = sub.add_parser("retakes", help="repeated lines and false starts")
    s.add_argument("transcript")
    s.add_argument("--similarity", type=float, default=0.72)
    s.add_argument("--window", type=int, default=6, help="how many following segments to compare")
    s.add_argument("--project", help="roots relative TRANSCRIPT and --dest")
    s.add_argument("--dest", help="also write the result here, e.g. footage/transcripts/<clip>.retakes.json")
    s.set_defaults(fn=cmd_retakes)

    s = sub.add_parser("words", help="export the HyperFrames flat word list")
    s.add_argument("transcript")
    s.add_argument("--dest", required=True, help="e.g. edit/captions.words.json")
    s.add_argument("--project", help="roots relative TRANSCRIPT and --dest")
    s.set_defaults(fn=cmd_words)

    for name, fn in (("srt", cmd_srt), ("ass", cmd_ass)):
        s = sub.add_parser(name, help=f"export captions as {name.upper()}")
        s.add_argument("transcript")
        s.add_argument("--dest", required=True)
        s.add_argument("--project", help="roots relative TRANSCRIPT and --dest")
        s.add_argument("--max-chars", type=int, default=42 if name == "srt" else 32)
        s.add_argument("--max-lines", type=int, default=2)
        s.add_argument("--max-seconds", type=float, default=6.0 if name == "srt" else 4.0)
        if name == "ass":
            s.add_argument("--width", type=int, default=1080)
            s.add_argument("--height", type=int, default=1920)
            s.add_argument("--font", default="Arial")
            s.add_argument("--size", type=int)
            s.add_argument("--margin-v", type=int)
        s.set_defaults(fn=fn)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # an unexpected failure exits 2 with JSON, never a bare traceback
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
