#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build and check bible/refs.json for a bikinmotion project.

refs.json is derived from the bible folders and never hand-edited, so the
anchor text storyboard and generate paste into prompts is always the text in
the sheet. Run `sync` after any sheet or image change.

Reads:
  {project}/bible/{characters,locations,props}/<id>/sheet.md
  {project}/bible/.../<id>/canonical.png and other images (.png .jpg .jpeg .webp .svg),
    keyed by file stem; subfolders such as candidates/ are ignored. In a coded project
    (providers.image coded) the assets are .svg; a .png of the same stem beside one is
    its review snapshot and the .svg is the one indexed
  {project}/bible/locations/<id>/plates/*.png|svg  background plates, keyed by stem
  {project}/bible/.../<id>/cutouts/*.png|svg       transparent cutouts, keyed by stem
    (cutouts/raw/ and any candidates/ folder are ignored); `<pose>.<state>.png`
    (front.mouth-open, front.eyes-closed) is a state of pose <pose>
  {project}/style/style-lock.json   visual.animation.blink / lip_sync ("swap" = state cutouts)
  {project}/board/shotlist.json     shot type, layers (ENTITY/POSE), characters, dialogue, vo, speaker
  canonical.json (fal.py sidecar: endpoint, args.seed, result.seed) when present;
    a legacy canonical.args.json is still read for the seed

sheet.md headings read (case-insensitive):
  # <Name>
  ## Prompt anchor            -> anchor, whitespace collapsed to one paragraph
  ## Wardrobe | ## Lighting   -> variants, one per `### <variant>` (first = default)
  ## Voice                    -> voice
  ## Do not change            -> locks, one per list item
  ## Layout                   -> layout (locations), the section verbatim: camera side,
                                 bands, screen-left/right, 180-degree line, fixed props

refs.json:
  {"version": 1, "updated": ISO-8601,
   "characters": {id: entry}, "locations": {id: entry}, "props": {id: entry}}
  entry: {"name", "sheet", "anchor", "variants": {variant: text}, "default_variant",
          "voice", "locks": [...], "canonical", "images": {stem: path},
          "endpoint", "seed", "cutouts": {name: path}, "states": {pose: [state, ...]}}
  cutouts keeps flat names (front, front.mouth-open); states groups them by pose.
  locations also carry "layout" (text) and "plates": {name: path}.
  Paths are relative to the project folder, with forward slashes.

Subcommands:
  sync  --project DIR   write bible/refs.json and report problems and warnings
  check --project DIR [--script [PATH]]
                        report problems, warnings and staleness; write nothing.
                        --script (default story/script.md) also checks that every
                        character and location id in the script's scene index has
                        an entry; an id bible.md names as an extra is a warning.
  pick  --project DIR --entity KIND/ID --name NAME --take NN
                        keep take NN of a multi-output fal.py run (NAME-NN.png
                        becomes NAME.png), move the other takes and any previous
                        NAME image into candidates/, update the NAME.json record,
                        then sync

Problems (block the bible): bad id, sheet without a name or prompt anchor,
a character or prop without a canonical image, a character without a turnaround,
a location without a `## Layout` section or without a plate (refs.py cannot see
whether the plate agrees with the layout; review the image against the table).
Warnings: a character without voice, expressions, outfits or cutouts; an anchor
under 20 or over 120 words; a state cutout with no base pose; in a style whose
lock sets blink or lip_sync to "swap", a pose the board uses in a close or medium
shot (MS, MCU, CU, ECU, OTS, 2S) without `eyes-closed`, and for a character who
speaks (the shot's `speaker`, a `NAME:` prefix on `dialogue` or `vo`, or the one
character on screen in a dialogue shot) without `mouth-open`; with no board yet,
a character with a `## Voice` and no states at all; (check) refs.json older than
a sheet or image under bible/, so a regenerated image may not have been synced.

Output: one JSON object on stdout; `clean` is false when there are problems.
`check` exits 1 when there are problems or refs.json is stale.
Errors: JSON on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

KINDS = {"characters": "character", "locations": "location", "props": "prop"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".svg"}  # .svg: coded assets (providers.image coded)
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
VARIANT_SECTIONS = {"wardrobe", "lighting"}
VERBATIM_SECTIONS = {"layout"}  # tables and sub-headings kept as written
SKIP_DIRS = {"candidates", "raw"}
CLOSE_TYPES = {"MS", "MCU", "CU", "ECU", "OTS", "2S"}  # shot codes where a face reads: blinks and mouths show


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def collapse(lines: list[str]) -> str:
    return " ".join(" ".join(lines).split())


def parse_sheet(text: str) -> dict:
    """Name, anchor, variants, voice and locks from a sheet's headings."""
    name = None
    sections: dict[str, list[str]] = {}
    variants: dict[str, list[str]] = {}
    h2 = h3 = None
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            m = re.match(r"^(#{1,3})\s+(.*?)\s*#*\s*$", line)
            if m:
                level, title = len(m.group(1)), m.group(2)
                if level == 1:
                    name = name or title
                    h2 = h3 = None
                elif level == 2:
                    h2, h3 = title.lower(), None
                    sections.setdefault(h2, [])
                elif h2 in VERBATIM_SECTIONS:
                    sections[h2].append(line)
                else:
                    h3 = slug(title)
                    if h2 in VARIANT_SECTIONS and h3:
                        variants.setdefault(h3, [])
                continue
        if h2 is None:
            continue
        if h2 in VERBATIM_SECTIONS:
            sections[h2].append(line)
        elif h2 in VARIANT_SECTIONS and h3:
            variants[h3].append(line)
        elif h3 is None:
            sections[h2].append(line)

    locks = []
    for line in sections.get("do not change", []):
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)", line)
        if m:
            locks.append(m.group(1))
    var_text = {k: collapse(v) for k, v in variants.items()}
    return {
        "name": name,
        "anchor": collapse(sections.get("prompt anchor", [])) or None,
        "variants": var_text,
        "default_variant": next(iter(var_text), None),
        "voice": collapse(sections.get("voice", [])) or None,
        "locks": locks,
        "layout": "\n".join(sections.get("layout", [])).strip() or None,
    }


def read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        val = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return {}
    return val if isinstance(val, dict) else {}


def rel(project: Path, path: Path) -> str:
    return path.relative_to(project).as_posix()


def prefer(paths: list[Path]) -> list[Path]:
    """One file per stem: the SVG when a coded asset has a PNG snapshot beside it (the edit uses the SVG)."""
    by_stem: dict[str, Path] = {}
    for p in sorted(paths):
        cur = by_stem.get(p.stem)
        if cur is None or (p.suffix.lower() == ".svg" and cur.suffix.lower() != ".svg"):
            by_stem[p.stem] = p
    return [by_stem[s] for s in sorted(by_stem)]


def images_in(project: Path, folder: Path) -> dict:
    if not folder.is_dir():
        return {}
    return {p.stem: rel(project, p) for p in prefer([p for p in folder.iterdir()
                                                       if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES])}


def build(project: Path) -> tuple[dict, list[dict], list[dict]]:
    bible = project / "bible"
    if not bible.is_dir():
        raise Fail(f"no bible/ folder in {project}")
    refs: dict = {"version": 1}
    problems: list[dict] = []
    warnings: list[dict] = []

    for folder, kind in KINDS.items():
        refs[folder] = {}
        base = bible / folder
        if not base.is_dir():
            continue
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            eid = d.name

            def problem(msg, _eid=eid):
                problems.append({"kind": kind, "id": _eid, "message": msg})

            def warn(msg, _eid=eid):
                warnings.append({"kind": kind, "id": _eid, "message": msg})

            if not ID_RE.fullmatch(eid):
                problem("id must be lowercase letters, digits and hyphens; rename the folder")
            sheet_path = d / "sheet.md"
            if not sheet_path.is_file():
                problem("no sheet.md")
                sheet = parse_sheet("")
            else:
                sheet = parse_sheet(sheet_path.read_text(encoding="utf-8-sig"))
            images = {}
            canonical = None
            for img in prefer([p for p in d.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]):
                if img.stem == "canonical":
                    canonical = rel(project, img)
                else:
                    images[img.stem] = rel(project, img)
            args = read_json(d / "canonical.args.json")
            record = read_json(d / "canonical.json")
            result = record.get("result") if isinstance(record.get("result"), dict) else {}
            sent = record.get("args") if isinstance(record.get("args"), dict) else {}
            seed = args.get("seed", sent.get("seed", result.get("seed")))

            if sheet_path.is_file() and not sheet["name"]:
                problem("sheet.md has no `# <Name>` heading")
            if sheet_path.is_file() and not sheet["anchor"]:
                problem("sheet.md has no `## Prompt anchor` paragraph")
            cutouts = images_in(project, d / "cutouts")
            plates = images_in(project, d / "plates") if kind == "location" else {}
            if not canonical and kind != "location":
                problem("no canonical image (canonical.png)")
            if kind == "location":
                if sheet_path.is_file() and not sheet["layout"]:
                    problem("sheet.md has no `## Layout` section (camera side, bands, screen-left/right, "
                            "180-degree line, fixed props)")
                if not plates:
                    problem("no plate in plates/; generate a master plate per camera setup from the layout")
            if kind == "character":
                if "turnaround" not in images:
                    problem("no turnaround.png")
                for img in ("expressions", "outfits"):
                    if img not in images:
                        warn(f"no {img}.png")
                if sheet_path.is_file() and not sheet["voice"]:
                    warn("sheet.md has no `## Voice` section")
                if not cutouts:
                    warn("no cutouts/ yet; composite and rig shots need a starter pose set")
            if sheet["anchor"]:
                words = len(sheet["anchor"].split())
                if words < 20 or words > 120:
                    warn(f"prompt anchor is {words} words; 40-80 holds identity without crowding the shot")

            states = pose_states(cutouts)
            for st_name in sorted(states):
                if st_name not in cutouts:
                    warn(f"cutouts {', '.join(f'{st_name}.{x}' for x in states[st_name])} have no base pose "
                         f"{st_name}.png; states are made by editing the base raw and cut with it (--group)")

            entry = {
                "name": sheet["name"] or eid,
                "sheet": rel(project, sheet_path) if sheet_path.is_file() else None,
                "anchor": sheet["anchor"],
                "variants": sheet["variants"],
                "default_variant": sheet["default_variant"],
                "voice": sheet["voice"],
                "locks": sheet["locks"],
                "canonical": canonical,
                "images": images,
                "endpoint": record.get("endpoint"),
                "seed": seed,
                "cutouts": cutouts,
                "states": {k: v for k, v in states.items() if k in cutouts},
            }
            if kind == "location":
                entry["layout"] = sheet["layout"]
                entry["plates"] = plates
            refs[folder][eid] = entry
    warnings.extend(state_warnings(project, refs))
    return refs, problems, warnings


def pose_states(cutouts: dict) -> dict:
    """{pose: [state, ...]} from flat cutout names such as front.mouth-open."""
    states: dict[str, list[str]] = {}
    for name in cutouts:
        pose, dot, state = name.partition(".")
        if dot and pose and state:
            states.setdefault(pose, []).append(state)
    return {k: sorted(v) for k, v in sorted(states.items())}


def speakers(shot: dict, on_screen: list[str], names: dict) -> set[str]:
    """Character ids who speak in a shot: `speaker`, a NAME: prefix on dialogue or vo, or the one on screen."""
    found = set()
    sp = shot.get("speaker")
    for s in ([sp] if isinstance(sp, str) else sp if isinstance(sp, list) else []):
        found.add(slug(str(s)))
    for field in ("dialogue", "vo"):
        text = str(shot.get(field) or "")
        for line in text.splitlines():
            m = re.match(r"^\s*([^:]{1,40}):", line)
            if not m:
                continue
            who = slug(re.sub(r"\(.*?\)", "", m.group(1)))
            for cid, name in names.items():
                if who and who in (cid, slug(name), slug(name).split("-")[0]):
                    found.add(cid)
    if not found and str(shot.get("dialogue") or "").strip() and len(on_screen) == 1:
        found.add(on_screen[0])
    return found


def state_warnings(project: Path, refs: dict) -> list[dict]:
    """Missing mouth/eye states for the poses a swap style shows close or medium."""
    lock = read_json(project / "style" / "style-lock.json")
    visual = lock.get("visual") if isinstance(lock.get("visual"), dict) else {}
    anim = visual.get("animation") if isinstance(visual.get("animation"), dict) else {}
    blink, lips = anim.get("blink") == "swap", anim.get("lip_sync") == "swap"
    if not (blink or lips):
        return []
    chars = refs.get("characters", {})
    names = {cid: e.get("name") or cid for cid, e in chars.items()}
    board = read_json(project / "board" / "shotlist.json")
    shots = [s for s in board.get("shots") or [] if isinstance(s, dict)]
    warnings: list[dict] = []
    if not shots:
        for cid, e in chars.items():
            if e.get("voice") and not e.get("states"):
                warnings.append({"kind": "character", "id": cid, "message": (
                    "the style swaps mouths and eyes, and this character speaks: make <pose>.mouth-open and "
                    "<pose>.eyes-closed for each pose the board will use close or medium")})
        return warnings
    needs: dict[tuple[str, str], dict] = {}
    for shot in shots:
        if str(shot.get("type") or "").strip().upper() not in CLOSE_TYPES:
            continue
        posed = []
        for layer in shot.get("layers") or []:
            asset = layer.get("asset") if isinstance(layer, dict) else None
            if isinstance(asset, str) and "/" in asset and asset.split("/", 1)[0] in chars:
                posed.append(tuple(asset.split("/", 1)))
        on_screen = sorted({c for c, _ in posed} | {c for c in shot.get("characters") or [] if c in chars})
        talking = speakers(shot, on_screen, names)
        for cid, pose in posed:
            need = needs.setdefault((cid, pose), {"states": set(), "shots": []})
            need["shots"].append(shot.get("id"))
            if blink:
                need["states"].add("eyes-closed")
            if lips and cid in talking:
                need["states"].add("mouth-open")
    for (cid, pose), need in sorted(needs.items()):
        have = set(chars[cid].get("states", {}).get(pose, []))
        lacking = sorted(need["states"] - have)
        if lacking:
            shots_ = ", ".join(str(s) for s in need["shots"][:4]) + (" ..." if len(need["shots"]) > 4 else "")
            warnings.append({"kind": "character", "id": cid, "message": (
                f"pose {pose} is used close or medium ({shots_}) in a swap style but has no "
                f"{' or '.join(f'{pose}.{s}' for s in lacking)} cutout; edit the base raw and cut them "
                f"together with `layers.py cut --group`")})
    return warnings


def newer_than_refs(project: Path) -> list[str]:
    """Sheets and images under bible/ modified after refs.json was written."""
    path = project / "bible" / "refs.json"
    if not path.is_file():
        return []
    written = path.stat().st_mtime
    newer = []
    for folder in KINDS:
        base = project / "bible" / folder
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if (f.is_file() and (f.name == "sheet.md" or f.suffix.lower() in IMAGE_SUFFIXES)
                    and not SKIP_DIRS.intersection(f.relative_to(base).parts[:-1])
                    and f.stat().st_mtime > written):
                newer.append(rel(project, f))
    return newer


def counts(refs: dict) -> dict:
    return {folder: len(refs.get(folder, {})) for folder in KINDS}


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def sync(project: Path) -> dict:
    refs, problems, warnings = build(project)
    refs["updated"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    path = project / "bible" / "refs.json"
    write_atomic(path, refs)
    return {"ok": True, "clean": not problems, "refs": str(path), "counts": counts(refs),
            "problems": problems, "warnings": warnings}


def cmd_sync(a) -> None:
    out(sync(Path(a.project)))


NONE_CELLS = ("", "-", "\u2014")


def scene_index(script: Path) -> tuple[list[str], list[str]]:
    """Character and location ids from the scene index table of story/script.md."""
    if not script.is_file():
        raise Fail(f"no script at {script}")
    chars, locs = set(), set()
    header = None
    for line in script.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip().startswith("|"):
            if header:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            low = [c.lower() for c in cells]
            if low and low[0] == "scene" and any(c.startswith("seconds") for c in low):
                header = low
            continue
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        row = dict(zip(header, cells))
        loc = next((v for k, v in row.items() if k.startswith("location")), "")
        cast = next((v for k, v in row.items() if k.startswith("character")), "")
        if loc not in NONE_CELLS:
            locs.add(loc)
        chars.update(x for x in re.split(r"[,;/]\s*|\s+and\s+", cast.strip()) if x not in NONE_CELLS)
    if header is None:
        raise Fail(f"{script} has no scene index (Scene | Location | Characters | Seconds)")
    return sorted(chars), sorted(locs)


def script_coverage(project: Path, script: Path, refs: dict) -> tuple[list[dict], list[dict]]:
    chars, locs = scene_index(script)
    index = project / "bible" / "bible.md"
    extras = index.read_text(encoding="utf-8-sig").lower() if index.is_file() else ""
    problems, warnings = [], []
    for folder, ids in (("characters", chars), ("locations", locs)):
        for eid in ids:
            if eid in refs.get(folder, {}):
                continue
            item = {"kind": KINDS[folder], "id": eid}
            if re.search(rf"(?<![a-z0-9-]){re.escape(eid.lower())}(?![a-z0-9-])", extras):
                warnings.append({**item, "message": "in the script with no sheet; bible.md names it, "
                                                    "so it is treated as an extra"})
            else:
                problems.append({**item, "message": f"in the script's scene index but has no bible/{folder}/"
                                                    f"{eid}/ entry; add a sheet, or list it as an extra in bible.md"})
    return problems, warnings


def cmd_check(a) -> None:
    project = Path(a.project)
    refs, problems, warnings = build(project)
    if a.script:
        script = Path(a.script)
        if not script.is_absolute() and not script.exists():
            script = project / script
        p2, w2 = script_coverage(project, script, refs)
        problems, warnings = problems + p2, warnings + w2
    path = project / "bible" / "refs.json"
    current = read_json(path)
    current.pop("updated", None)
    stale = current != refs
    newer = newer_than_refs(project)
    if newer:
        shown = ", ".join(newer[:5]) + (f" and {len(newer) - 5} more" if len(newer) > 5 else "")
        warnings = warnings + [{"kind": "refs", "id": "refs.json",
                                "message": f"refs.json is older than {shown}; run `refs.py sync` after "
                                           "regenerating images so storyboard and generate read the current set"}]
    clean = not problems and not stale
    out({"ok": True, "clean": not problems, "stale": stale, "refs": str(path), "counts": counts(refs),
         "problems": problems, "warnings": warnings,
         **({"hint": "run `refs.py sync` to rebuild refs.json"} if stale else {})}, 0 if clean else 1)


def _unique(path: Path) -> Path:
    n, cand = 1, path
    while cand.exists():
        n += 1
        cand = path.with_name(f"{path.stem}-{n}{path.suffix}")
    return cand


def cmd_pick(a) -> None:
    project = Path(a.project)
    kind, _, eid = a.entity.replace("\\", "/").strip("/").partition("/")
    if kind not in KINDS or not eid or "/" in eid:
        raise Fail(f"--entity must be KIND/ID with KIND one of {', '.join(KINDS)}, e.g. characters/mira")
    folder = project / "bible" / kind / eid
    if not folder.is_dir():
        raise Fail(f"no entity folder {folder}")
    try:
        take = int(a.take)
    except ValueError:
        raise Fail("--take is the take number, e.g. 02")
    takes = {}
    pattern = re.compile(rf"{re.escape(a.name)}-(\d+)")
    for f in folder.iterdir():
        m = pattern.fullmatch(f.stem)
        if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES and m:
            takes[int(m.group(1))] = f
    if take not in takes:
        raise Fail(f"no take {take:02d} of {a.name} in {folder}; takes found: "
                   f"{', '.join(f'{k:02d}' for k in sorted(takes)) or 'none'}")
    candidates = folder / "candidates"
    candidates.mkdir(exist_ok=True)
    previous, others = [], []
    for f in sorted(folder.iterdir()):  # an earlier pick under the final name
        if f.is_file() and f.stem == a.name and f.suffix.lower() in IMAGE_SUFFIXES:
            dest = _unique(candidates / f"{a.name}-previous{f.suffix}")
            shutil.move(str(f), dest)
            previous.append(rel(project, dest))
    picked = folder / f"{a.name}{takes[take].suffix.lower()}"
    shutil.move(str(takes[take]), picked)
    for k, f in sorted(takes.items()):
        if k != take:
            dest = _unique(candidates / f.name)
            shutil.move(str(f), dest)
            others.append(rel(project, dest))
    record_path = folder / f"{a.name}.json"
    record = read_json(record_path)
    if record:
        record["picked"] = {"take": take, "file": rel(project, picked)}
        record["files"] = [rel(project, picked), *others]
        write_atomic(record_path, record)
    res = sync(project)
    out({**res, "picked": rel(project, picked), "moved": previous + others,
         "record": rel(project, record_path) if record else None})


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, help_ in (("sync", cmd_sync, "write bible/refs.json"),
                            ("check", cmd_check, "report problems and staleness"),
                            ("pick", cmd_pick, "keep one take of a multi-output run, then sync")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("--project", required=True, help="project folder (holds bible/)")
        s.set_defaults(fn=fn)
        if name == "check":
            s.add_argument("--script", nargs="?", const="story/script.md",
                           help="also check the script's scene index ids (default story/script.md)")
        if name == "pick":
            s.add_argument("--entity", required=True, help="KIND/ID, e.g. characters/mira")
            s.add_argument("--name", required=True, help="image name, e.g. canonical")
            s.add_argument("--take", required=True, help="take number to keep, e.g. 02")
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
