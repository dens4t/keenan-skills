#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Beat budgets and script checks for bikinmotion stories.

budget turns a story structure's shares into whole beats in seconds that sum
exactly to the target; the hook, fixed in seconds, takes its own beat at the
front and the shares split what is left. check reads {project}/story/script.md
(scene index plus a Fountain screenplay, beat script, A/V script or music-video
table) and reports what the script gate checks: the total against the target
within the tolerance, index/body mismatches, spoken words over budget per
scene, beat-time gaps, and the character and location ids the bible needs.

Rates: VO and dialogue 2.5 spoken words a second; on-screen text 3 words a
second, no card under 1 s; screenplay dialogue scenes should leave about a
quarter unspoken (a warning, not a problem). Total tolerance: +/-10%.

treatment reads {project}/story/treatment.md and checks its beat budget: the
section whose heading (or `Beat budget:` line) names the beat budget, one beat
per line (`- hook: 3 s`, `- setup 0:03–0:10`, or a table row `| hook | 3 |`),
summing to target_seconds within half a second. Lines without a duration are
prose and ignored.

Subcommands:
  structures                               built-in structures and their beats
  budget   --target N (--structure S | --beats name:share,...) [--hook SEC]
           [--step 1|0.5]                  shares are relative; any numbers work
  check    --project DIR [--script PATH] [--target N]
  treatment --project DIR [--target N]     the treatment's beat budget sums to the target

Output: one JSON object on stdout. `check` and `treatment` exit 1 when there are problems.
Errors: JSON on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VO_RATE = 2.5
TEXT_RATE = 3.0
MIN_CARD = 1.0
DIALOGUE_SHARE = 0.75
TOLERANCE = 0.10
SCRIPT = "story/script.md"
TREATMENT = "story/treatment.md"
BEAT_SUM_TOLERANCE = 0.5

STRUCTURES: dict[str, list[tuple[str, float]]] = {
    "three-act": [("setup", 25), ("confrontation", 50), ("resolution", 25)],
    "save-the-cat": [("setup", 10), ("debate", 10), ("fun-and-games", 30), ("bad-guys-close-in", 25),
                     ("dark-night", 5), ("finale", 19), ("final-image", 1)],
    "kishotenketsu": [("ki", 25), ("sho", 25), ("ten", 25), ("ketsu", 25)],
    "story-circle": [("you", 1), ("need", 1), ("go", 1), ("search", 1), ("find", 1), ("take", 1),
                     ("return", 1), ("change", 1)],
    "hook-story-offer": [("story", 80), ("offer", 20)],
    "pas": [("problem", 10), ("agitate", 30), ("solve", 60)],
    "aida": [("interest", 15), ("desire", 55), ("action", 30)],
    "before-after-bridge": [("before", 20), ("after", 30), ("bridge", 50)],
    "list": [("items", 90), ("bonus-and-cta", 10)],
    "feed-reel": [("context", 15), ("value", 72), ("cta", 13)],
}

ID_RE = re.compile(r"s\d{2,}")
RANGE_RE = re.compile(r"^\s*([\d:.]+)\s*[-–—]\s*([\d:.]+)\s*$")
FOUNTAIN_HEAD_RE = re.compile(r"^\s*(?:INT|EXT|EST|INT\./EXT|I/E)[ .].*#\s*(s\d{2,})\s*#\s*$", re.I)
NOTE_SECONDS_RE = re.compile(r"^\s*\[\[\s*([\d.]+)\s*s(?:ec(?:onds?)?)?\s*\]\]\s*$", re.I)
CUE_RE = re.compile(r"^\s*([A-Z][A-Z0-9 .'\-]*?)\s*(\((?:V\.?O\.?|O\.?S\.?|CONT'D|O\.?C\.?)\))?\s*\^?\s*$")
MARKER_RE = re.compile(r"\b(VO|TEXT|SUPER|SOT|Music|SFX|Audio|Sound)\s*:", re.I)
TOTAL_RE = re.compile(r"^\s*Total\s*:\s*([\d.]+)\s*s", re.I)


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def words(text: str) -> int:
    return len(re.findall(r"[\w'’-]+", text))


def seconds(token: str) -> float:
    """`12`, `12.5`, `0:12`, `1:02:03` -> seconds."""
    token = token.strip()
    if not re.fullmatch(r"\d+(?::\d{1,2})*(?:\.\d+)?", token):
        raise ValueError(token)
    total = 0.0
    for part in token.split(":"):
        total = total * 60 + float(part)
    return total


def snap(x: float, step: float) -> float:
    return round(round(x / step) * step, 3)


# ---------- budget ----------

def budget(target: float, beats: list[tuple[str, float]], hook: float, step: float) -> list[dict]:
    if target <= 0:
        raise Fail("--target must be positive")
    if hook < 0 or hook >= target:
        raise Fail("--hook must be at least 0 and shorter than --target")
    if not beats or any(s <= 0 for _, s in beats):
        raise Fail("every beat needs a positive share")
    rows = [{"beat": "hook", "seconds": hook}] if hook else []
    rest = target - hook
    whole = sum(s for _, s in beats)
    for name, share in beats:
        rows.append({"beat": name, "seconds": max(step, snap(rest * share / whole, step))})
    rows[-1]["seconds"] = round(rows[-1]["seconds"] + target - sum(r["seconds"] for r in rows), 3)
    if rows[-1]["seconds"] <= 0:
        raise Fail("the target is too short for this many beats at this step; merge beats or use --step 0.5")
    t = 0.0
    for r in rows:
        r["start"], r["end"] = round(t, 3), round(t + r["seconds"], 3)
        t += r["seconds"]
    return rows


def parse_beats(raw: str) -> list[tuple[str, float]]:
    beats = []
    for item in raw.split(","):
        name, _, share = item.partition(":")
        try:
            beats.append((name.strip(), float(share)))
        except ValueError:
            raise Fail(f"--beats takes name:share pairs, comma-separated; not valid: '{item}'")
        if not name.strip():
            raise Fail(f"--beats item without a name: '{item}'")
    return beats


def cmd_budget(a) -> None:
    if bool(a.structure) == bool(a.beats):
        raise Fail("give one of --structure or --beats")
    if a.structure:
        if a.structure not in STRUCTURES:
            raise Fail(f"unknown structure '{a.structure}'; built-in: {', '.join(STRUCTURES)}; "
                       "or pass your own shares with --beats")
        beats = STRUCTURES[a.structure]
    else:
        beats = parse_beats(a.beats)
    rows = budget(a.target, beats, a.hook, a.step)
    out({"ok": True, "structure": a.structure or "custom", "target_seconds": a.target, "step": a.step,
         "beats": rows, "total_seconds": round(sum(r["seconds"] for r in rows), 3)})


# ---------- check ----------

def table_rows(lines: list[str], start: int) -> tuple[list[str], list[list[str]], int]:
    """Header cells and body rows of the Markdown table starting at lines[start]."""
    def cells(line: str) -> list[str]:
        return [c.strip() for c in line.strip().strip("|").split("|")]

    header = [c.lower() for c in cells(lines[start])]
    rows, i = [], start + 1
    while i < len(lines) and lines[i].strip().startswith("|"):
        row = cells(lines[i])
        if not all(re.fullmatch(r":?-{2,}:?", c) for c in row if c):
            rows.append(row)
        i += 1
    return header, rows, i


def find_tables(lines: list[str]) -> list[tuple[list[str], list[list[str]], int]]:
    tables, i, fenced = [], 0, False
    while i < len(lines):
        if lines[i].lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and lines[i].strip().startswith("|"):
            header, rows, end = table_rows(lines, i)
            tables.append((header, rows, i))
            i = end
            continue
        i += 1
    return tables


def col(header: list[str], *names: str) -> int | None:
    for n in names:
        for i, h in enumerate(header):
            if h.startswith(n):
                return i
    return None


def ids(cell: str) -> list[str]:
    return [x for x in re.split(r"[,;/]\s*|\s+and\s+", cell.strip()) if x and x not in ("-", "—")]


def spoken_and_text(cell: str) -> tuple[str, str]:
    """Split a VO/audio cell into spoken words (VO:, SOT:) and on-screen text (TEXT:, SUPER:)."""
    spoken, text = [], []
    parts = MARKER_RE.split(cell)
    # parts: [lead, marker, body, marker, body, ...]
    for k in range(1, len(parts) - 1, 2):
        marker, body = parts[k].upper(), parts[k + 1]
        if marker in ("VO", "SOT"):
            spoken.append(body)
        elif marker in ("TEXT", "SUPER"):
            text.append(body)
    return " ".join(spoken), " ".join(text)


def parse_fountain(lines: list[str]) -> dict[str, dict]:
    scenes: dict[str, dict] = {}
    inside, cur, cue, dialogue_kind = False, None, None, None
    for idx, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            inside = line.strip().lower().startswith("```fountain") if not inside else False
            cue = None
            continue
        if not inside:
            continue
        m = FOUNTAIN_HEAD_RE.match(line)
        if m:
            cur = m.group(1).lower()
            scenes[cur] = {"seconds": None, "spoken": 0, "dialogue": 0, "cues": [], "line": idx + 1}
            cue = None
            continue
        if cur is None:
            continue
        sc = scenes[cur]
        n = NOTE_SECONDS_RE.match(line)
        if n and sc["seconds"] is None:
            sc["seconds"] = float(n.group(1))
            continue
        if not line.strip():
            cue = None
            continue
        if cue is None:
            c = CUE_RE.match(line)
            prev_blank = idx == 0 or not lines[idx - 1].strip()
            if c and prev_blank and any(ch.isalpha() for ch in c.group(1)) and len(c.group(1)) <= 40:
                cue = c.group(1).strip()
                dialogue_kind = "vo" if c.group(2) and "V" in c.group(2).upper() else "dialogue"
                if cue not in sc["cues"]:
                    sc["cues"].append(cue)
            continue
        if line.strip().startswith("(") and line.strip().endswith(")"):
            continue  # parenthetical
        w = words(line)
        sc["spoken"] += w
        if dialogue_kind == "dialogue":
            sc["dialogue"] += w
    return scenes


def parse_timed_table(header, rows, kind) -> tuple[dict[str, dict], list[dict], list[str]]:
    """Per-scene seconds and words from a beat, A/V or music-video table; also the timed rows."""
    ci, ti = col(header, "scene"), col(header, "time")
    if kind == "beat":
        si, xi = col(header, "vo"), None
    elif kind == "av":
        si, xi = col(header, "audio"), col(header, "video")
    else:
        si, xi = None, None
    scenes: dict[str, dict] = {}
    timed, problems = [], []
    for row in rows:
        if ci is None or ti is None or max(ci, ti) >= len(row):
            continue
        sid = row[ci].lower()
        m = RANGE_RE.match(row[ti])
        if not m:
            problems.append(f"{sid}: time '{row[ti]}' is not a start–end range")
            continue
        try:
            start, end = seconds(m.group(1)), seconds(m.group(2))
        except ValueError:
            problems.append(f"{sid}: time '{row[ti]}' is not a start–end range")
            continue
        sc = scenes.setdefault(sid, {"seconds": 0.0, "spoken": 0, "text": 0, "short_cards": 0})
        sc["seconds"] = round(sc["seconds"] + end - start, 3)
        spoken = text = ""
        if si is not None and si < len(row):
            spoken, text = spoken_and_text(row[si])
        if xi is not None and xi < len(row):
            text = " ".join(filter(None, [text, spoken_and_text(row[xi])[1]]))
        sc["spoken"] += words(spoken)
        sc["text"] += words(text)
        if text.strip() and end - start < MIN_CARD:
            sc["short_cards"] += 1
        timed.append({"scene": sid, "start": start, "end": end})
    return scenes, timed, problems


def check(script_path: Path, target: float | None) -> dict:
    if not script_path.is_file():
        raise Fail(f"no script at {script_path}")
    lines = script_path.read_text(encoding="utf-8-sig").splitlines()
    problems: list[str] = []
    warnings: list[str] = []

    tables = find_tables(lines)
    index = next(((h, r, at) for h, r, at in tables if h and h[0] == "scene" and col(h, "seconds") is not None),
                 None)
    if index is None:
        raise Fail("script.md has no scene index (a table whose columns are Scene | Location | Characters | Seconds)")
    h, rows, at = index
    li, chi, sei = col(h, "location"), col(h, "character"), col(h, "seconds")
    scenes: list[dict] = []
    for row in rows:
        sid = row[0].lower()
        try:
            secs = float(re.sub(r"[^\d.]", "", row[sei])) if sei < len(row) else None
        except ValueError:
            secs = None
        entry = {"id": sid, "location": row[li] if li is not None and li < len(row) else "",
                 "characters": ids(row[chi]) if chi is not None and chi < len(row) else [], "seconds": secs}
        if not ID_RE.fullmatch(sid):
            problems.append(f"scene index: '{row[0]}' is not a scene id (s01, s02 …)")
        if secs is None:
            problems.append(f"{sid}: scene index has no seconds")
        scenes.append(entry)
    order = [s["id"] for s in scenes]
    if len(set(order)) != len(order):
        problems.append("scene index repeats a scene id")
    if order != sorted(order):
        warnings.append("scene index ids are not in order")
    total = round(sum(s["seconds"] or 0 for s in scenes), 3)
    for line in lines[at:]:
        m = TOTAL_RE.match(line)
        if m:
            if abs(float(m.group(1)) - total) > 0.05:
                problems.append(f"scene index says Total {m.group(1)} s but its rows sum to {total:g} s")
            break

    # body
    fmt, body, timed = None, {}, []
    if any(ln.strip().lower().startswith("```fountain") for ln in lines):
        fmt, body = "screenplay", parse_fountain(lines)
    else:
        for th, tr, tat in tables:
            if tat == at:
                continue
            kind = ("beat" if col(th, "visual") is not None else "av" if col(th, "video") is not None
                    else "music-video" if col(th, "section") is not None else None)
            if kind and col(th, "time") is not None:
                fmt = {"beat": "beat-script", "av": "av-script", "music-video": "music-video"}[kind]
                body, timed, p = parse_timed_table(th, tr, kind)
                problems += p
                break
    if fmt is None:
        problems.append("no script body found: a ```fountain block, a beat table (Scene | Time | Visual | "
                        "VO / on-screen text | Audio cue), an A/V table (Scene | Time | Video | Audio) or a "
                        "music-video table (Scene | Section | Time | ...)")

    if fmt:
        for sid in order:
            if sid not in body:
                problems.append(f"{sid} is in the scene index but not in the script body")
        for sid in body:
            if sid not in order:
                problems.append(f"{sid} is in the script body but not in the scene index")

    for s in scenes:
        b = body.get(s["id"])
        if not b or s["seconds"] is None:
            continue
        bsec = b.get("seconds")
        s["body_seconds"] = bsec
        if bsec is None:
            problems.append(f"{s['id']}: the scene heading has no [[N s]] note under it")
        elif abs(bsec - s["seconds"]) > 0.5:
            problems.append(f"{s['id']}: the body runs {bsec:g} s but the scene index says {s['seconds']:g} s")
        secs = bsec if bsec is not None else s["seconds"]
        s["spoken_words"], s["word_budget"] = b["spoken"], int(secs * VO_RATE)
        if b["spoken"] > secs * VO_RATE:
            problems.append(f"{s['id']}: {b['spoken']} spoken words in {secs:g} s; the budget is "
                            f"{int(secs * VO_RATE)} at {VO_RATE} words a second")
        elif b.get("dialogue") and b["spoken"] > secs * VO_RATE * DIALOGUE_SHARE:
            warnings.append(f"{s['id']}: dialogue fills more than {int(DIALOGUE_SHARE * 100)}% of the scene; "
                            "reactions and movement need the rest")
        if b.get("text"):
            s["text_words"] = b["text"]
            if b["text"] > secs * TEXT_RATE:
                problems.append(f"{s['id']}: {b['text']} on-screen words in {secs:g} s; readable is about "
                                f"{int(secs * TEXT_RATE)}")
        if b.get("short_cards"):
            warnings.append(f"{s['id']}: {b['short_cards']} text card(s) shorter than {MIN_CARD:g} s")
        if b.get("cues"):
            s["cues"] = b["cues"]

    if timed and fmt in ("beat-script", "av-script"):
        t = 0.0
        for r in timed:
            if abs(r["start"] - t) > 0.05:
                problems.append(f"{r['scene']}: {'gap' if r['start'] > t else 'overlap'} at {t:g} s "
                                f"(row starts at {r['start']:g} s)")
            t = r["end"]
        if abs(t - total) > 0.05:
            problems.append(f"the timed rows end at {t:g} s but the scene index totals {total:g} s")

    within = None
    if target:
        within = abs(total - target) <= target * TOLERANCE + 1e-9
        if not within:
            problems.append(f"total {total:g} s is outside ±{int(TOLERANCE * 100)}% of the {target:g} s "
                            "target; cut, or agree a new length and run `production.py set target_seconds=N`")
    else:
        warnings.append("no target_seconds known; pass --target")

    chars = sorted({c for s in scenes for c in s["characters"]})
    locs = sorted({s["location"] for s in scenes if s["location"] and s["location"] not in ("-", "—")})
    bad_ids = [x for x in chars + locs if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", x)]
    if bad_ids:
        problems.append(f"ids must be kebab-case so the bible can file them: {bad_ids}")
    return {"ok": True, "clean": not problems, "script": str(script_path), "format": fmt,
            "target_seconds": target, "total_seconds": total, "tolerance": TOLERANCE,
            "within_tolerance": within, "scenes": scenes, "characters": chars, "locations": locs,
            "problems": problems, "warnings": warnings}


BUDGET_HEAD = re.compile(r"^\s*(#+\s*|\*\*)?[^|]*beat budget", re.I)
DURATION = re.compile(r"(?<![\d:.])(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)\b", re.I)
SPAN = re.compile(r"(\d+(?::\d+)?(?:\.\d+)?)\s*(?:s\s*)?[-–—]\s*(\d+(?::\d+)?(?:\.\d+)?)\s*(?:s|sec|secs|seconds)?\b")


def beat_seconds(line: str) -> float | None:
    """A beat line's length: a table row's last numeric cell, else the last `N s` outside a time span, else
    the span's length (`0:03–0:10`)."""
    text = line.strip()
    if text.startswith("|"):
        cells = [c.strip() for c in text.strip("|").split("|")]
        for cell in reversed(cells[1:]):
            m = DURATION.fullmatch(cell) or re.fullmatch(r"\d+(?:\.\d+)?", cell)
            if m:
                return float(m.group(1) if m.groups() else m.group(0))
            span = SPAN.fullmatch(cell)
            if span:
                return round(seconds(span.group(2)) - seconds(span.group(1)), 3)
        return None
    spans = list(SPAN.finditer(text))
    rest = SPAN.sub(" ", text)
    found = DURATION.findall(rest)
    if found:
        return float(found[-1])
    if spans:
        return round(seconds(spans[-1].group(2)) - seconds(spans[-1].group(1)), 3)
    return None


def treatment_budget(text: str) -> list[dict] | None:
    """The beats of the treatment's beat-budget section, or None when it has none."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if BUDGET_HEAD.match(line)), None)
    if start is None:
        return None
    head = lines[start]
    level = len(head) - len(head.lstrip("#")) if head.lstrip().startswith("#") else 0
    beats = []
    for line in lines[start + 1:]:
        stripped = line.strip()
        if stripped.startswith("#") and (not level or len(stripped) - len(stripped.lstrip("#")) <= level):
            break
        if not stripped or set(stripped) <= set("|-: "):
            continue
        secs = beat_seconds(stripped)
        if secs is None:
            continue
        name = re.split(r"[:(|]|\s[-–—]\s|\d", stripped.lstrip("-*0123456789. |"), maxsplit=1)[0].strip(" *") or stripped
        beats.append({"beat": name, "seconds": secs, "line": stripped})
    return beats


def cmd_treatment(a) -> None:
    project = Path(a.project)
    target = a.target
    manifest = project / "production.json"
    if target is None and manifest.is_file():
        target = json.loads(manifest.read_text(encoding="utf-8-sig")).get("target_seconds")
    path = project / TREATMENT
    problems: list[str] = []
    beats: list[dict] = []
    if not path.is_file():
        problems.append(f"no {TREATMENT}")
    else:
        found = treatment_budget(path.read_text(encoding="utf-8-sig"))
        if not found:
            problems.append(f"no beat budget in {TREATMENT}: add a `## Beat budget` section, one `- beat: N s` line "
                            "per beat (`script.py budget` does the arithmetic)")
        else:
            beats = found
    total = round(sum(b["seconds"] for b in beats), 3)
    if beats and target and abs(total - float(target)) > BEAT_SUM_TOLERANCE:
        problems.append(f"the beat budget sums to {total:g} s, target_seconds is {float(target):g} s; rebalance it "
                        "or agree a new length with `production.py set target_seconds=`")
    out({"ok": True, "clean": not problems, "treatment": str(path), "target_seconds": target, "total_seconds": total,
         "beats": beats, "problems": problems}, 0 if not problems else 1)


def cmd_check(a) -> None:
    project = Path(a.project)
    target = a.target
    manifest = project / "production.json"
    if target is None and manifest.is_file():
        try:
            target = json.loads(manifest.read_text(encoding="utf-8-sig")).get("target_seconds")
        except json.JSONDecodeError as exc:
            raise Fail(f"{manifest} is not valid JSON: {exc}")
    path = Path(a.script) if a.script else project / SCRIPT
    if a.script and not path.is_absolute() and not path.exists() and (project / path).exists():
        path = project / path
    res = check(path, float(target) if target else None)
    out(res, 0 if res["clean"] else 1)


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="script.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("structures", help="built-in structures and their beat shares")
    s.set_defaults(fn=lambda a: out({"ok": True, "structures": {k: [{"beat": n, "share": v} for n, v in b]
                                                                for k, b in STRUCTURES.items()}}))
    s = sub.add_parser("budget", help="beat seconds that sum exactly to the target")
    s.add_argument("--target", type=float, required=True, help="seconds, usually target_seconds")
    s.add_argument("--structure", help=f"one of {', '.join(STRUCTURES)}")
    s.add_argument("--beats", help="your own shares, e.g. 'tension:30,twist:30,payoff:40'")
    s.add_argument("--hook", type=float, default=0.0, help="seconds for a hook beat at the front (e.g. 0.5, 3)")
    s.add_argument("--step", type=float, default=1.0, choices=[1.0, 0.5], help="round to whole or half seconds")
    s.set_defaults(fn=cmd_budget)
    s = sub.add_parser("check", help="check story/script.md against the target and its own scene index")
    s.add_argument("--project", required=True)
    s.add_argument("--script", help=f"script file (default {{project}}/{SCRIPT})")
    s.add_argument("--target", type=float, help="target seconds (default the manifest's target_seconds)")
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("treatment", help="check story/treatment.md's beat budget against the target")
    s.add_argument("--project", required=True)
    s.add_argument("--target", type=float, help="target seconds (default the manifest's target_seconds)")
    s.set_defaults(fn=cmd_treatment)
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "problems found"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
