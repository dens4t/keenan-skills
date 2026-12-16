#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Mix measurement and sound-effect levelling for a HyperFrames cut (stdlib + ffmpeg).

Reads the root `index.html` of a composition: every timed `<audio>`, and every `<video data-has-audio="true">`,
with `data-start`, `data-duration`, `data-media-start`, `data-volume` and `data-fade-in/out`. Each clip falls
into a group: `data-audio-group`, else `data-timeline-role="music"`, else its id prefix (`music-`, `vo-`,
`sfx-`), else its lane (11 voice, 12 music, 13 sfx, the suite's convention).

`bounce` sums the clips into one 48 kHz stereo WAV, as the render does for everything it models: volume, trims,
offsets and fades. Volume automation lanes, fx chains, playback rates other than 1 and audio inside
sub-compositions are not modelled; each one present is named in `unmodelled`, because the render's sum then
differs from the bounce there.

`level` sets each sound effect's `data-volume` against the bed (music and voice) playing under it. A sound
effect is heard relative to the music, not at a fixed level: a whoosh at a fixed gain is 40 dB over a quiet
intro and buried under the drop. Each cue's role sets its offset from the bed's short-term loudness (3 s
window centred on the cue): ui and whoosh -8 LU, texture (page, clock, paper, ticks) -12 LU, riser -5 LU,
hit 0 LU. The role comes from `data-sfx-role` on the tag, else from words in its id or file name. A bed
quieter than the floor (-30 LUFS) is measured as the floor and flagged, since a silent stretch under effects
usually wants the music lifted, not the effects dropped. Gains are clamped to the render's range (0 to 3.98,
+12 dB); a clamp is a finding.

`check` measures without writing. A cue more than --tolerance LU over its role's target sticks out and fails;
one more than twice the tolerance under it is listed as buried; a cue over a bed below the floor is listed to
judge by ear, since an effect alone in silence has no bed to sit against. The summed mix's integrated loudness
and true peak are held to --lufs and --peak (the peak is only a warning when a master bus chain, which the
bounce does not model, follows it). Exit 1 on a cue that sticks out or a mix outside the bar.

`loudness` measures the summed mix only.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.

Subcommands:
  bounce    (--comp DIR | --project DIR) --dest WAV [--groups music,voice,sfx,video]
  level     (--comp DIR | --project DIR) [--write] [--report PATH] [--floor -30] [--roles JSON]
  check     (--comp DIR | --project DIR) [--tolerance 4] [--lufs -16,-14] [--peak -1] [--bounce-to WAV]
  loudness  (--comp DIR | --project DIR)

With --project, the composition is {project}/edit/hyperframes and level's report goes to
{project}/edit/sfx-levels.json.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

RATE = 48000
BED_FLOOR = -30.0
MAX_VOLUME = 3.98  # HyperFrames' data-volume ceiling, +12 dB
SILENT = -70.0
ROLE_OFFSETS = {"ui": -8.0, "whoosh": -8.0, "texture": -12.0, "riser": -5.0, "hit": 0.0}
# first match wins, so "sub-hit" is a hit and "counter-ticks" a texture
ROLE_WORDS = [
    ("hit", ("hit", "impact", "boom", "slam", "thump", "drop", "bass", "kick", "punch")),
    ("riser", ("riser", "rise", "swell", "build", "reverse")),
    ("texture", ("page", "paper", "flip", "clock", "tick", "rustle", "flutter", "typing", "counter", "crowd",
                 "ambience", "room", "muffle")),
    ("whoosh", ("whoosh", "woosh", "swoosh", "swish", "swipe", "rewind", "transition", "zip")),
    ("ui", ("click", "tap", "pop", "thock", "key", "blip", "ding", "chime", "snap", "shine", "sparkle",
            "notif", "bell")),
]
LANE_GROUPS = {11: "voice", 12: "music", 13: "sfx"}
TIME = re.compile(r"^-?\d+(\.\d+)?$")


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def ffmpeg(args: list[str]) -> subprocess.CompletedProcess:
    if not shutil.which("ffmpeg"):
        raise Fail("ffmpeg not found on PATH; run bikin-setup")
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise Fail(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")
    return proc


# ---------------------------------------------------------------- composition

class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.media: list[dict] = []
        self.root: dict | None = None
        self.subs: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        if self.root is None and a.get("data-duration") and ("data-composition-id" in a or a.get("id") == "root"):
            self.root = a
        if a.get("data-composition-src"):
            self.subs.append(a["data-composition-src"])
        if tag in ("audio", "video"):
            self.media.append({"tag": tag, **a})


def num(value, default=None):
    if value is None or value == "":
        return default
    if not TIME.match(str(value).strip()):
        raise ValueError(value)
    return float(value)


def group_of(a: dict) -> str | None:
    if a.get("data-audio-group"):
        return a["data-audio-group"].strip().lower()
    if a.get("data-timeline-role", "").lower() == "music":
        return "music"
    ident = a.get("id", "").lower()
    for prefix, g in (("music", "music"), ("vo-", "voice"), ("vo_", "voice"), ("sfx", "sfx")):
        if ident.startswith(prefix):
            return g
    try:
        return LANE_GROUPS.get(int(a.get("data-track-index", "")))
    except ValueError:
        return None


def role_of(clip: dict) -> tuple[str, bool]:
    """(role, guessed): data-sfx-role wins; otherwise words in the id and file name; unknown is ui, guessed."""
    given = (clip.get("role") or "").strip().lower()
    if given in ROLE_OFFSETS:
        return given, False
    words = re.split(r"[^a-z]+", f"{clip.get('id') or ''} {Path(clip['src']).stem}".lower())
    for role, keys in ROLE_WORDS:
        if any(w.startswith(k) for w in words if w for k in keys):
            return role, False
    return "ui", True


def composition(comp: Path) -> dict:
    index = comp / "index.html"
    if not index.is_file():
        raise Fail(f"no {index}")
    p = Tags()
    p.feed(index.read_text(encoding="utf-8-sig"))
    if not p.root:
        raise Fail(f"{index} has no root element with data-duration")
    duration = float(p.root["data-duration"])
    clips, unmodelled = [], []
    for a in p.media:
        if a["tag"] == "video" and a.get("data-has-audio", "").lower() != "true":
            continue
        if "data-hidden" in a or not a.get("src"):
            continue
        ident = a.get("id") or f"{a['tag']}@{a.get('data-start', '?')}"
        try:
            start = num(a.get("data-start"), 0.0)
            length = num(a.get("data-duration"))
            media_start = num(a.get("data-media-start"), 0.0)
            rate = num(a.get("data-playback-rate"), 1.0)
            volume = num(a.get("data-volume"), 1.0)
            fade_in, fade_out = num(a.get("data-fade-in"), 0.0), num(a.get("data-fade-out"), 0.0)
        except ValueError as exc:
            unmodelled.append(f"{ident}: timing {exc} is an expression; resolve it to seconds to measure the clip")
            continue
        src = (comp / a["src"]).resolve()
        if not src.is_file():
            raise Fail(f"{ident}: {a['src']} not found under {comp}")
        if rate != 1:
            unmodelled.append(f"{ident}: playback rate {rate:g}")
        if a.get("data-automation"):
            unmodelled.append(f"{ident}: volume automation lane")
        if a.get("data-fx-chain"):
            unmodelled.append(f"{ident}: fx chain")
        clips.append({"id": a.get("id"), "label": ident, "tag": a["tag"], "src": str(src),
                      "rel": a["src"], "start": start, "duration": length, "media_start": media_start,
                      "volume": volume, "fade_in": fade_in, "fade_out": fade_out, "group": group_of(a) or "other",
                      "role": a.get("data-sfx-role"), "automated": bool(a.get("data-automation"))})
    if p.root.get("data-fx-chain") or p.root.get("data-automation"):
        unmodelled.append("master bus fx chain or automation on the root")
    unmodelled += [f"audio inside sub-composition {s} is not read" for s in p.subs]
    return {"index": index, "duration": duration, "clips": clips, "unmodelled": unmodelled}


def resolve_comp(a) -> tuple[Path, Path | None]:
    if a.comp:
        return Path(a.comp), Path(a.project) if a.project else None
    if not a.project:
        raise Fail("pass --comp DIR or --project DIR")
    return Path(a.project) / "edit" / "hyperframes", Path(a.project)


# ---------------------------------------------------------------- bounce and measure

def clip_filter(i: int, c: dict, film: float, volume: float | None = None, place: bool = True) -> str:
    length = c["duration"] if c["duration"] is not None else max(0.0, film - c["start"])
    length = min(length, max(0.0, film - c["start"])) if place else length
    chain = [f"atrim=start={c['media_start']:.6f}:duration={length:.6f}", "asetpts=PTS-STARTPTS",
             f"aresample={RATE}", "aformat=sample_fmts=fltp:channel_layouts=stereo",
             f"volume={c['volume'] if volume is None else volume:.6f}"]
    if c["fade_in"] > 0:
        chain.append(f"afade=t=in:st=0:d={c['fade_in']:.4f}")
    if c["fade_out"] > 0:
        chain.append(f"afade=t=out:st={max(0.0, length - c['fade_out']):.4f}:d={c['fade_out']:.4f}")
    if place:
        ms = int(round(c["start"] * 1000))
        chain.append(f"adelay={ms}|{ms}")
    return f"[{i}:a]" + ",".join(chain) + f"[a{i}]"


def bounce(clips: list[dict], film: float, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not clips:
        ffmpeg(["-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=stereo", "-t", f"{film:.6f}",
                "-c:a", "pcm_s16le", str(dest)])
        return dest
    inputs, parts = [], []
    for i, c in enumerate(clips):
        inputs += ["-i", c["src"]]
        parts.append(clip_filter(i, c, film))
    graph = ";".join(parts) + ";" + "".join(f"[a{i}]" for i in range(len(clips))) + \
        f"amix=inputs={len(clips)}:normalize=0:dropout_transition=0,apad=pad_dur={film:.6f},atrim=0:{film:.6f}[m]"
    # NOTE (2026-11-26 fix run): bare `apad` after `amix` livelocks on this
    # ffmpeg build — it writes ~44.37 s of a 45 s mix then spins forever with
    # no I/O. Bounding the pad to the film length keeps the padding intent
    # (short mixes still pad to the cut) and terminates in ~2 s.
    ffmpeg(["-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", "[m]", "-c:a", "pcm_f32le",
            str(dest)])
    return dest


FRAME = re.compile(r"t:\s*([\d.]+)\s+TARGET:.*?M:\s*(-?[\d.inf]+)\s+S:\s*(-?[\d.inf]+)")


def _db(value: str) -> float:
    try:
        v = float(value)
    except ValueError:
        return SILENT
    return max(SILENT, v) if math.isfinite(v) else SILENT


def ebur128(path: Path, filters: str = "") -> dict:
    """Momentary and short-term series (10 Hz), integrated loudness, true peak and LRA of one file."""
    af = (filters + "," if filters else "") + "ebur128=framelog=verbose:peak=true"
    log = ffmpeg(["-v", "verbose", "-nostats", "-i", str(path), "-af", af, "-f", "null", "-"]).stderr
    series = [(float(t), _db(m), _db(s)) for t, m, s in FRAME.findall(log)]
    summary = log[log.rfind("Summary:"):] if "Summary:" in log else ""
    grab = lambda pat: (lambda m: _db(m.group(1)) if m else None)(re.search(pat, summary, re.S))
    return {"series": series, "integrated": grab(r"Integrated loudness:\s*I:\s*(-?[\d.inf]+)"),
            "true_peak": grab(r"True peak:\s*Peak:\s*(-?[\d.inf]+)"), "lra": grab(r"LRA:\s*(-?[\d.]+)\s*LU")}


def cue_level(c: dict, film: float, cache: dict) -> float:
    """Loudest 400 ms (momentary) of the cue as placed, at volume 1, padded so a short click still fills a
    momentary window."""
    key = (c["src"], c["media_start"], c["duration"], c["fade_in"], c["fade_out"])
    if key not in cache:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "cue.wav"
            graph = clip_filter(0, c, film, volume=1.0, place=False) + ";[a0]apad=pad_dur=0.5[m]"
            ffmpeg(["-y", "-v", "error", "-i", c["src"], "-filter_complex", graph, "-map", "[m]",
                    "-c:a", "pcm_f32le", str(wav)])
            m = ebur128(wav)
        cache[key] = max((x[1] for x in m["series"]), default=SILENT)
    return cache[key]


def bed_at(series: list[tuple], t: float) -> float:
    """Short-term loudness of a 3 s window centred on t (the S value logged 1.5 s later)."""
    if not series:
        return SILENT
    want = t + 1.5
    best = min(series, key=lambda x: abs(x[0] - want))
    return best[2]


def db_of(volume: float) -> float:
    return 20 * math.log10(volume) if volume > 0 else SILENT


def measure_cues(comp_info: dict, floor: float, offsets: dict) -> tuple[list[dict], dict]:
    film, clips = comp_info["duration"], comp_info["clips"]
    bed_clips = [c for c in clips if c["group"] in ("music", "voice", "video")]
    with tempfile.TemporaryDirectory() as tmp:
        bed = ebur128(bounce(bed_clips, film, Path(tmp) / "bed.wav"))
    cache: dict = {}
    rows = []
    for c in clips:
        if c["group"] != "sfx":
            continue
        role, guessed = role_of(c)
        raw = cue_level(c, film, cache)
        bed_lufs = bed_at(bed["series"], c["start"])
        ref = max(bed_lufs, floor)
        target = ref + offsets[role]
        placed = raw + db_of(c["volume"])
        rows.append({"id": c["id"], "label": c["label"], "t": round(c["start"], 3), "role": role,
                     **({"role_guessed": True} if guessed else {}), "bed_lufs": round(bed_lufs, 1),
                     "quiet_bed": bed_lufs < floor, "cue_lufs_at_1": round(raw, 1), "target_lufs": round(target, 1),
                     "volume": c["volume"], "placed_lufs": round(placed, 1),
                     "vs_bed": round(placed - ref, 1), "want_vs_bed": offsets[role], "automated": c["automated"]})
    return rows, bed


# ---------------------------------------------------------------- commands

def load_offsets(raw: str | None) -> dict:
    offsets = dict(ROLE_OFFSETS)
    if raw:
        given = json.loads(Path(raw).read_text(encoding="utf-8")) if Path(raw).is_file() else json.loads(raw)
        offsets.update({k: float(v) for k, v in given.items()})
    return offsets


def cmd_bounce(a) -> None:
    comp, _ = resolve_comp(a)
    info = composition(comp)
    groups = {g.strip() for g in a.groups.split(",")} if a.groups else None
    clips = [c for c in info["clips"] if groups is None or c["group"] in groups]
    dest = bounce(clips, info["duration"], Path(a.dest))
    m = ebur128(dest)
    out({"ok": True, "dest": str(dest), "clips": len(clips), "duration": info["duration"],
         "integrated_lufs": m["integrated"], "true_peak_db": m["true_peak"], "lra": m["lra"],
         "unmodelled": info["unmodelled"]})


def set_volume(html: str, ident: str, volume: float) -> tuple[str, bool]:
    pat = re.compile(r"<(audio|video)\b[^>]*\bid=([\"'])" + re.escape(ident) + r"\2[^>]*>", re.I)
    m = pat.search(html)
    if not m:
        return html, False
    tag = m.group(0)
    value = f'data-volume="{volume:.3f}"'
    new = re.sub(r"data-volume=([\"'])[^\"']*\1", value, tag) if "data-volume=" in tag else \
        tag[:-1].rstrip("/").rstrip() + f" {value}>"
    return html[:m.start()] + new + html[m.end():], True


def cmd_level(a) -> None:
    comp, project = resolve_comp(a)
    info = composition(comp)
    rows, _ = measure_cues(info, a.floor, load_offsets(a.roles))
    findings, html = [], info["index"].read_text(encoding="utf-8-sig")
    for r in rows:
        gain = r["target_lufs"] - r["cue_lufs_at_1"]
        volume = 10 ** (gain / 20)
        if volume > MAX_VOLUME:
            findings.append(f"{r['label']} at {r['t']:g}s needs {gain:+.1f} dB, over the render's +12 dB: "
                            "use a louder take or normalise the file")
            volume = MAX_VOLUME
        r["new_volume"] = round(volume, 3)
        if r["automated"]:
            findings.append(f"{r['label']}: has a volume automation lane; set its level there, not in data-volume")
            r["new_volume"] = r["volume"]
            continue
        if r["quiet_bed"]:
            findings.append(f"{r['label']} at {r['t']:g}s: the bed is {r['bed_lufs']:g} LUFS, under the "
                            f"{a.floor:g} floor; consider lifting the music there")
        if r.get("role_guessed"):
            findings.append(f"{r['label']}: role guessed as ui; set data-sfx-role if it is a hit, riser, "
                            "whoosh or texture")
        if a.write:
            if not r["id"]:
                findings.append(f"{r['label']}: no id, so its level was not written")
                continue
            html, done = set_volume(html, r["id"], r["new_volume"])
            if not done:
                findings.append(f"{r['label']}: tag not found to write")
    if a.write:
        info["index"].write_text(html, encoding="utf-8")
    report = Path(a.report) if a.report else (project / "edit" / "sfx-levels.json" if project else None)
    res = {"ok": True, "written": bool(a.write), "cues": rows, "findings": findings, "floor_lufs": a.floor,
           "offsets": load_offsets(a.roles), "unmodelled": info["unmodelled"]}
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        res["report"] = str(report)
    out(res)


def parse_range(raw: str) -> tuple[float, float]:
    lo, hi = sorted(float(x) for x in raw.split(","))
    return lo, hi


def cmd_check(a) -> None:
    comp, _ = resolve_comp(a)
    info = composition(comp)
    rows, _ = measure_cues(info, a.floor, load_offsets(a.roles))
    misses, buried, by_ear = [], [], []
    for r in rows:
        off = r["vs_bed"] - r["want_vs_bed"]
        where = f"{r['label']} at {r['t']:g}s ({r['role']}) sits {r['vs_bed']:+.1f} LU vs the bed, want {r['want_vs_bed']:+g}"
        if r["quiet_bed"]:
            if abs(off) > a.tolerance:
                by_ear.append(where + f"; the bed is {r['bed_lufs']:g} LUFS, under the floor, so listen to it")
        elif off > a.tolerance:
            misses.append(where)
        elif off < -2 * a.tolerance:
            buried.append(where)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(a.bounce_to) if a.bounce_to else Path(tmp) / "mix.wav"
        mix = ebur128(bounce(info["clips"], info["duration"], wav))
    master_chain = any(u.startswith("master bus") for u in info["unmodelled"])
    lo, hi = parse_range(a.lufs)
    problems, warnings = [], []
    if mix["integrated"] is not None and not lo <= mix["integrated"] <= hi:
        problems.append(f"integrated {mix['integrated']:g} LUFS is outside {lo:g}..{hi:g}")
    if mix["true_peak"] is not None and mix["true_peak"] > a.peak:
        line = f"true peak {mix['true_peak']:g} dBTP is over {a.peak:g}"
        if master_chain:
            warnings.append(line + " before the master bus chain, which the bounce does not model")
        else:
            problems.append(line + "; put a truepeak limiter last on the master bus")
    ok = not misses and not problems
    summary = (f"mix {mix['integrated']} LUFS, {mix['true_peak']} dBTP, LRA {mix['lra']}; "
               f"{len(misses)} of {len(rows)} sfx cues stick out by more than {a.tolerance:g} LU, "
               f"{len(buried)} buried, {len(by_ear)} over a quiet bed to judge by ear")
    out({"ok": ok, "summary": summary, "integrated_lufs": mix["integrated"], "true_peak_db": mix["true_peak"],
         "lra": mix["lra"], "problems": problems, "misses": misses, "buried": buried, "by_ear": by_ear,
         "warnings": warnings, "cues": rows, "unmodelled": info["unmodelled"],
         **({"bounce": str(a.bounce_to)} if a.bounce_to else {})}, 0 if ok else 1)


def cmd_loudness(a) -> None:
    comp, _ = resolve_comp(a)
    info = composition(comp)
    with tempfile.TemporaryDirectory() as tmp:
        m = ebur128(bounce(info["clips"], info["duration"], Path(tmp) / "mix.wav"))
    out({"ok": True, "integrated_lufs": m["integrated"], "true_peak_db": m["true_peak"], "lra": m["lra"],
         "clips": len(info["clips"]), "unmodelled": info["unmodelled"]})


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s):
        s.add_argument("--comp", help="composition folder (holds index.html)")
        s.add_argument("--project", help="project folder; the composition is edit/hyperframes")

    s = sub.add_parser("bounce", help="sum the composition's audio into one WAV")
    common(s)
    s.add_argument("--dest", required=True)
    s.add_argument("--groups", help="only these groups, e.g. music,voice")
    s.set_defaults(fn=cmd_bounce)

    for name, fn, helptext in (("level", cmd_level, "set each sfx's data-volume against the bed"),
                               ("check", cmd_check, "sfx levels against their roles and the summed mix's bar")):
        s = sub.add_parser(name, help=helptext)
        common(s)
        s.add_argument("--floor", type=float, default=BED_FLOOR, help="quietest bed a cue is levelled against")
        s.add_argument("--roles", help="JSON (or a file) of role offsets in LU, e.g. '{\"hit\": -2}'")
        if name == "level":
            s.add_argument("--write", action="store_true", help="write data-volume into index.html")
            s.add_argument("--report", help="default {project}/edit/sfx-levels.json with --project")
        else:
            s.add_argument("--tolerance", type=float, default=4.0)
            s.add_argument("--lufs", default="-16,-14", help="integrated loudness range, LUFS")
            s.add_argument("--peak", type=float, default=-1.0, help="true peak ceiling, dBTP")
            s.add_argument("--bounce-to", help="keep the summed mix WAV here (for Earshot)")
        s.set_defaults(fn=fn)

    s = sub.add_parser("loudness", help="integrated loudness, true peak and LRA of the summed mix")
    common(s)
    s.set_defaults(fn=cmd_loudness)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
