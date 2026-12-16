#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Effects catalog for bikinmotion (bikin-fx).

Reads assets/effects.json through catalog.py: CapCut-style effects mapped to HyperFrames
implementations, plus the effect presets the style lock names in edit.fx_preset. Only the effects
and presets the project stored (`catalog.py put`) are there; browse the whole catalog with the
bikinmotion list_recipes tool. Pass --project (before the subcommand) or run inside the project.

Subcommands:
  list     [--family F | --category C | --all]
                                 by default one row per family and per shot category: count and one
                                 example id (families[], shot_categories[]). --family F or --category C
                                 expands to one row per entry (id, name, family, engine, cost,
                                 verified); --all expands every entry. Family `shot` holds motion
                                 recipes for promo and launch films, each with a recipe file at impl.ref.
  search   QUERY [--limit 10]    rank by id, name and aliases (CapCut names and the style lock's
                                 captions.style values included), then description
  show     ID [ID ...] [--full]  full entries, plus the HyperFrames skill that implements each engine.
                                 A `shot` entry also carries its recipe's Timing and Tuning tables
                                 (`timing`/`tuning`: {columns, rows}; `traps`: its Traps bullets; null when the recipe has none);
                                 --full adds the whole recipe Markdown as `recipe`.
  add      --entry FILE.json [--dry-run]
                                 validate one new entry with the rules `validate` applies (unique
                                 kebab-case id, known family, engine and cost, a shot's category and
                                 recipe file at references/shots/<category>/<id>.md) and append it to
                                 assets/effects.json with verified: false. Prints the entry; refused
                                 entries print the reasons and exit 1. --dry-run validates only.
  preset   [ID]                  one preset with its effects expanded; no ID lists all presets
  validate [--registry FILE] [--treatments FILE]
                                 schema, preset ids, family coverage, blur family, shot recipe files.
                                 With --registry
                                 (`npx hyperframes catalog --json > FILE`) every registry ref is checked
                                 against the live catalog; with --treatments
                                 (`npx hyperframes media-treatment --all --json > FILE`) every
                                 media-treatment ref is checked against the capability list.
  ramp     (--points P | --shape NAME) --duration D --media-start S --source-duration SD
           [--words FILE --clip-start T [--old-duration D0] [--base-rate R] [--dest PATH]]
                                 source a `rate` lane consumes (log interpolation, held before the
                                 first and after the last point), whether it fits the source left
                                 after data-media-start, and the data-automation string to paste.
                                 P is t:v pairs (`0:1,2:4`), a JSON list or lane object, or @file.
                                 --shape takes a velocity curve (montage, hero, bullet, jump-cut,
                                 flash-in, flash-out) scaled to D. With --words (flat
                                 [{id,text,start,end}] or a transcribe.py transcript, timeline time,
                                 the clip spoken at --base-rate from --clip-start for D0 seconds)
                                 the clip's words are retimed through the ramp, words past the
                                 source dropped, and later words shifted by D - D0; --dest writes
                                 the whole updated list.
  beats    (--beats FILE | --bpm B [--offset O]) --clip-start T --clip-duration D
           [--music-start S] [--music-media-start M] [--music-rate R] [--every N]
                                 beats inside one clip, as timeline and clip-relative times. FILE
                                 is any beat output (`npx hyperframes beats` file,
                                 `npx hyperframes audio --only beats --json`, footage.py beats);
                                 its times are music-file seconds, mapped through the music clip's
                                 data-start, data-media-start and rate. --bpm builds the grid from
                                 each beat's index (offset + i*60/bpm), so rounding never drifts.
  log add    (--project DIR | --dir DIR) --id ID --target SEL --start S --end E
             [--params JSON|@file] [--preset P] [--elements N] [--custom]
                                 record an applied effect in DIR/edit/fx.json (--dir: a standalone
                                 HyperFrames project's DIR/fx.json); prints the element ids to use
                                 (fx-<id>-<n>). --custom logs an effect composed outside the catalog.
  log remove (--project DIR | --dir DIR) ELEMENT
                                 drop the application that owns ELEMENT
  log list   (--project DIR | --dir DIR) [--id ID]

Output: one JSON object on stdout; objects and lists made only of scalars (table rows, list rows)
print on one line. Errors: JSON on stderr, exit 2.
`validate` exits 1 (report on stdout) when the catalog has errors; `add` exits 1 (reasons on stdout)
when the entry is refused.
JSON options take @file: PowerShell strips the quotes from inline JSON.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import catalog as catalog_files  # noqa: E402

# `add` writes here, the skill's own file; every read goes through catalog_files.asset
CATALOG = HERE.parent / "assets" / "effects.json"
CATALOG_REL = "assets/effects.json"

FAMILIES = ["transition", "camera", "speed", "captions", "overlay", "color", "blur", "glitch",
            "light", "sticker", "layout", "compositing", "motion-graphics", "audio", "shot"]
# Shot recipes (family "shot") carry a category and a recipe file under references/shots/.
SHOT_CATEGORIES = ["opening", "camera", "transition", "typography", "ui-entrance", "interaction", "data",
                   "effects", "rhythm", "outro"]
SKILL_ROOT = CATALOG.parent.parent
ENGINES = ["hyperframes-registry", "hyperframes-keyframes", "hyperframes-css", "hyperframes-core",
           "hyperframes-media-treatment", "hyperframes-audio", "ffmpeg"]
COSTS = ["local", "fal"]
BLUR_REQUIRED = ["canvas-blur", "portrait-blur", "motion-blur", "zoom-blur", "tilt-shift",
                 "privacy-blur", "frosted-glass"]
WARNING_REQUIRED = ["strobe", "flash-pulse-beat"]
PRESET_IDS = ["velocity-pack", "talking-head-pack", "vlog-pack", "cinematic-pack", "trailer-pack",
              "anime-opener", "retro-vhs-pack", "glitch-pack", "brainrot-pack", "explainer-pack",
              "documentary-pack", "music-video-pack", "kids-story-pack", "handmade-pack", "minimal-pack"]
REQUIRED = {"id": str, "name": str, "family": str, "aliases": list, "what": str, "use_when": str,
            "impl": dict, "cost": str, "verified": bool, "notes": str}
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
RATE_MIN, RATE_MAX = 0.1, 10.0
# Velocity curve shapes: (fraction of the clip, rate). references/speed.md names their feel.
SHAPES = {
    "montage": [(0, 2), (0.25, 0.4), (0.5, 3), (0.75, 0.4), (1, 2)],
    "hero": [(0, 1.5), (0.4, 0.25), (0.6, 0.25), (1, 1.5)],
    "bullet": [(0, 4), (0.45, 0.15), (0.55, 0.15), (1, 4)],
    "jump-cut": [(0, 1), (0.45, 1), (0.5, 6), (0.55, 1), (1, 1)],
    "flash-in": [(0, 6), (0.3, 1), (1, 1)],
    "flash-out": [(0, 1), (0.7, 1), (1, 6)],
}
EPS = 1e-9
TREATMENT_REF = re.compile(r"^(preset:[a-z0-9-]+|effects\.[A-Za-z]+|details\.[A-Za-z]+|adjust(\.[A-Za-z]+)?"
                           r"|wheels|curves|hueCurves|secondaries|lut)$")


class Fail(Exception):
    pass


def _scalar(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def dumps(obj, level: int = 0) -> str:
    """JSON with two-space indent, except that a dict or list holding only scalars stays on one line
    (one row per effect, family or table row keeps the output short for the model reading it)."""
    enc = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    pad, inner = "  " * level, "  " * (level + 1)
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        if all(_scalar(v) for v in obj.values()):
            return "{" + ", ".join(f"{enc(k)}: {enc(v)}" for k, v in obj.items()) + "}"
        return "{\n" + ",\n".join(f"{inner}{enc(k)}: {dumps(v, level + 1)}" for k, v in obj.items()) + f"\n{pad}}}"
    if isinstance(obj, (list, tuple)):
        if not obj:
            return "[]"
        if all(_scalar(v) for v in obj):
            return enc(list(obj))
        return "[\n" + ",\n".join(f"{inner}{dumps(v, level + 1)}" for v in obj) + f"\n{pad}]"
    return enc(obj)


def out(obj: dict, code: int = 0) -> None:
    print(dumps(obj))
    sys.exit(code)


def load(path: Path | None = None) -> dict:
    path = path or catalog_files.asset(SKILL_ROOT, CATALOG_REL)
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise Fail(f"catalog not found: {path}")
    except json.JSONDecodeError as exc:
        raise Fail(f"catalog is not valid JSON: {exc}")


def index(cat: dict) -> dict[str, dict]:
    return {e["id"]: e for e in cat.get("effects", []) if isinstance(e, dict) and "id" in e}


def skill_for(cat: dict, engine: str) -> str | None:
    return (cat.get("engines", {}).get(engine) or {}).get("skill")


def summary(e: dict) -> dict:
    s = {"id": e["id"], "name": e["name"], "family": e["family"], "engine": e["impl"]["engine"],
         "cost": e["cost"], "verified": e["verified"]}
    if "category" in e:
        s["category"] = e["category"]
    return s


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def score(e: dict, query: str) -> tuple[int, str]:
    q = norm(query)
    if not q:
        return 0, ""
    words = set(q.split())
    best, why = 0, ""
    names = [("id", norm(e["id"])), ("name", norm(e["name"]))] + [("alias", norm(a)) for a in e["aliases"]]
    for kind, text in names:
        if text == q:
            pts = 100 if kind != "name" else 95
        elif re.search(rf"\b{re.escape(q)}\b", text):
            pts = 70
        elif words and words <= set(text.split()):
            pts = 60
        elif words & set(text.split()):
            pts = 20 * len(words & set(text.split())) // max(1, len(words)) + 10
        else:
            continue
        if pts > best:
            best, why = pts, f"{kind}: {text}"
    prose = set(norm(e["what"] + " " + e["use_when"]).split())
    hits = len(words & prose)
    if hits:
        pts = 5 * hits
        if pts > best:
            best, why = pts, "description"
        else:
            best += 2 * hits
    return best, why


def _group_rows(effects: list[dict], key: str, values: list[str]) -> list[dict]:
    rows = []
    for v in values:
        members = [e for e in effects if e.get(key) == v]
        rows.append({key: v, "count": len(members), "example": members[0]["id"] if members else None})
    return rows


def cmd_list(cat: dict, family: str | None = None, category: str | None = None, all_entries: bool = False) -> dict:
    effects = cat["effects"]
    presets = [p["id"] for p in cat["presets"]]
    if not (family or category or all_entries):
        shots = [e for e in effects if e.get("family") == "shot"]
        return {"ok": True, "count": len(effects),
                "families": _group_rows(effects, "family", FAMILIES),
                "shot_categories": _group_rows(shots, "category", SHOT_CATEGORIES),
                "presets": presets,
                "next": "list --family F or --category C for the entries of one group, --all for every entry; "
                        "search QUERY; show ID; preset [ID]"}
    if family:
        if family not in FAMILIES:
            raise Fail(f"unknown family {family!r}; families: {', '.join(FAMILIES)}")
        effects = [e for e in effects if e["family"] == family]
    if category:
        if category not in SHOT_CATEGORIES:
            raise Fail(f"unknown shot category {category!r}; categories: {', '.join(SHOT_CATEGORIES)}")
        effects = [e for e in effects if e.get("category") == category]
    counts = {f: sum(1 for e in cat["effects"] if e["family"] == f) for f in FAMILIES}
    res = {"ok": True, "count": len(effects), "families": counts, "effects": [summary(e) for e in effects],
           "presets": presets}
    if family == "shot" or category:
        res["categories"] = {c: sum(1 for e in cat["effects"] if e.get("category") == c) for c in SHOT_CATEGORIES}
    return res


def cmd_search(cat: dict, query: str, limit: int) -> dict:
    ranked = []
    for e in cat["effects"]:
        s, why = score(e, query)
        if s:
            ranked.append((s, e, why))
    ranked.sort(key=lambda x: (-x[0], x[1]["id"]))
    results = [dict(summary(e), score=s, matched=why) for s, e, why in ranked[:limit]]
    res = {"ok": True, "query": query, "count": len(results), "results": results}
    if not results:
        res["hint"] = ("nothing in the catalog matches; search the HyperFrames registry "
                       "(`npx hyperframes catalog --query \"<the move>\" --json`) and compose from primitives")
    return res


# ---------- shot recipes: Timing and Tuning tables ----------

HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
BOLD_HEADING_RE = re.compile(r"^\s*\*\*(.+?)\*\*:?\s*$")
SEP_CELL_RE = re.compile(r"^:?-+:?$")


def _heading(line: str) -> tuple[int, str] | None:
    """(level, text) for a Markdown heading line; a lone bold line counts as level 2."""
    m = HEADING_RE.match(line)
    if m:
        return len(m.group(1)), m.group(2)
    m = BOLD_HEADING_RE.match(line)
    if m:
        return 2, m.group(1)
    return None


def _cells(line: str) -> list[str]:
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") else s
    return [c.strip() for c in s.split("|")]


def md_tables(lines: list[str]) -> list[dict]:
    """Every Markdown table in LINES as {"columns": [...], "rows": [[...], ...]}."""
    tables, block = [], []

    def flush():
        if block:
            body = block[1:]
            if body and all(SEP_CELL_RE.match(c) for c in body[0] if c):
                body = body[1:]
            tables.append({"columns": block[0], "rows": body})
            block.clear()

    for line in lines:
        if line.lstrip().startswith("|"):
            block.append(_cells(line))
        else:
            flush()
    flush()
    return tables


def section_table(text: str, name: str) -> dict | None:
    """The first Markdown table under the first heading whose text contains NAME (case-insensitive);
    None when the recipe has no such heading or no table under it. The section runs to the next heading
    of the same or a higher level, so '### Icon version' sub-headings stay inside. When the section holds
    more tables, `tables` says how many (`show --full` prints them all)."""
    lines = text.splitlines()
    for n, line in enumerate(lines):
        h = _heading(line)
        if not h or name.lower() not in h[1].lower():
            continue
        body = []
        for ln in lines[n + 1:]:
            nxt = _heading(ln)
            if nxt and nxt[0] <= h[0]:
                break
            body.append(ln)
        tables = md_tables(body)
        if not tables:
            return None
        first = tables[0]
        if len(tables) > 1:
            first["tables"] = len(tables)
        return first
    return None


def section_bullets(text: str, name: str) -> list[str] | None:
    """The bullet lines under the first heading whose text contains NAME (case-insensitive), None when absent."""
    lines = text.splitlines()
    for n, line in enumerate(lines):
        h = _heading(line)
        if not h or name.lower() not in h[1].lower():
            continue
        bullets = []
        for ln in lines[n + 1:]:
            nxt = _heading(ln)
            if nxt and nxt[0] <= h[0]:
                break
            if ln.lstrip().startswith(("- ", "* ")):
                bullets.append(ln.strip()[2:].strip())
        return bullets or None
    return None


def recipe_text(e: dict, root: Path) -> str | None:
    ref = str((e.get("impl") or {}).get("ref", ""))
    path = catalog_files.locate(root, ref) if ref else None
    if path is None:
        return None
    return path.read_text(encoding="utf-8-sig")


def cmd_show(cat: dict, ids: list[str], full: bool = False, root: Path = SKILL_ROOT) -> dict:
    idx = index(cat)
    missing = [i for i in ids if i not in idx]
    if missing and not catalog_files.local():
        catalog_files.missing_exit("effects", missing[0])
    if missing:
        hints = {m: [r["id"] for r in cmd_search(cat, m.replace("-", " "), 3)["results"]] for m in missing}
        raise Fail(f"unknown effect id(s): {', '.join(missing)}; closest: {json.dumps(hints)}")
    shown, warnings = [], []
    for i in ids:
        e = idx[i]
        entry = dict(e, skill=skill_for(cat, e["impl"]["engine"]))
        if e.get("family") == "shot":
            text = recipe_text(e, root)
            if text is None:
                warnings.append(f"{i}: recipe file {e['impl'].get('ref')!r} not found; run `fx.py validate`")
                entry["timing"] = entry["tuning"] = None
            else:
                for name in ("timing", "tuning"):
                    entry[name] = section_table(text, name)
                    if entry[name] is None:
                        warnings.append(f"{i}: the recipe has no {name.title()} table")
                entry["traps"] = section_bullets(text, "trap")
                if full:
                    entry["recipe"] = text
        shown.append(entry)
    res = {"ok": True, "effects": shown}
    if warnings:
        res["warnings"] = warnings
    return res


def cmd_add(cat: dict, entry, catalog: Path = CATALOG, dry_run: bool = False) -> dict:
    """Validate ENTRY with the catalog's own rules and append it with verified: false."""
    if not isinstance(entry, dict):
        return {"ok": False, "errors": ["the entry must be one JSON object (one effect)"]}
    root = catalog.parent.parent
    new = dict(entry)
    notes = []
    if entry.get("verified") is not False:
        notes.append("verified set to false: flip it once the recipe is proven in a render")
    new["verified"] = False
    before = validate(cat, root=root)
    trial = dict(cat, effects=list(cat["effects"]) + [new])
    after = validate(trial, root=root)
    errors = [x for x in after["errors"] if x not in before["errors"]]
    warnings = [x for x in after["warnings"] if x not in before["warnings"]]
    if not before["ok"]:
        warnings.append(f"the catalog already has {len(before['errors'])} error(s) of its own; see `fx.py validate`")
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "entry": new}
    if not dry_run:
        cat["effects"].append(new)
        write_atomic(catalog, cat)
    res = {"ok": True, "added": new, "catalog": str(catalog), "count": len(cat["effects"]) + (1 if dry_run else 0),
           "dry_run": dry_run, "warnings": warnings, "notes": notes}
    if new.get("family") == "shot":
        res["recipe"] = str(root / str(new.get("impl", {}).get("ref", "")))
    return res


def cmd_preset(cat: dict, pid: str | None) -> dict:
    presets = {p["id"]: p for p in cat["presets"]}
    if not pid:
        return {"ok": True, "count": len(presets), "presets": [
            {"id": p["id"], "name": p["name"], "intent": p["intent"], "effects": p["effects"], "for": p["for"]}
            for p in cat["presets"]]}
    if pid not in presets and not catalog_files.local():
        catalog_files.missing_exit("presets", pid)
    if pid not in presets:
        raise Fail(f"unknown preset {pid!r}; presets: {', '.join(presets)}")
    p = presets[pid]
    idx = index(cat)
    expanded = [dict(idx[e], skill=skill_for(cat, idx[e]["impl"]["engine"])) for e in p["effects"] if e in idx]
    return {"ok": True, "preset": dict(p, expanded=expanded)}


def _registry_names(path: Path) -> set[str]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    items = data if isinstance(data, list) else data.get("items") or data.get("results") or []
    return {i["name"] for i in items if isinstance(i, dict) and "name" in i}


def _treatment_keys(path: Path) -> dict[str, set[str]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    c = data.get("capabilities", data)
    return {"preset": {p["id"] for p in c.get("presets", [])},
            "effects": {x["key"] for x in c.get("effects", [])},
            "details": {x["key"] for x in c.get("details", [])},
            "adjust": {x["key"] for x in c.get("adjust", [])},
            "top": {k for k in ("wheels", "curves", "hueCurves", "secondaries", "lut") if k in c}}


def _treatment_ok(ref: str, keys: dict[str, set[str]]) -> bool:
    if ref.startswith("preset:"):
        return ref[7:] in keys["preset"]
    head, _, tail = ref.partition(".")
    if head in ("effects", "details"):
        return tail in keys[head]
    if head == "adjust":
        return not tail or tail in keys["adjust"]
    return ref in keys["top"]


def validate(cat: dict, registry: Path | None = None, treatments: Path | None = None,
             root: Path | None = SKILL_ROOT) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    effects = cat.get("effects")
    presets = cat.get("presets")
    if not isinstance(effects, list) or not isinstance(presets, list):
        return {"ok": False, "errors": ["catalog needs 'effects' and 'presets' lists"], "warnings": []}
    for eng in ENGINES:
        if eng not in cat.get("engines", {}):
            errors.append(f"engines map lacks {eng}")

    seen: set[str] = set()
    alias_owner: dict[str, str] = {}
    for n, e in enumerate(effects):
        where = e.get("id", f"effects[{n}]") if isinstance(e, dict) else f"effects[{n}]"
        if not isinstance(e, dict):
            errors.append(f"{where}: not an object")
            continue
        for field, typ in REQUIRED.items():
            if field not in e:
                errors.append(f"{where}: missing {field}")
            elif not isinstance(e[field], typ):
                errors.append(f"{where}: {field} must be {typ.__name__}")
        if not isinstance(e.get("id"), str):
            continue
        if not ID_RE.match(e["id"]):
            errors.append(f"{where}: id must be kebab-case")
        if e["id"] in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(e["id"])
        if e.get("family") not in FAMILIES:
            errors.append(f"{where}: family {e.get('family')!r} not in {FAMILIES}")
        if e.get("cost") not in COSTS:
            errors.append(f"{where}: cost must be one of {COSTS}")
        aliases = e.get("aliases") if isinstance(e.get("aliases"), list) else []
        if not aliases or not all(isinstance(a, str) and a.strip() for a in aliases):
            errors.append(f"{where}: aliases must be a non-empty list of strings")
        for a in aliases:
            if isinstance(a, str):
                key = norm(a)
                if key in alias_owner and alias_owner[key] != e["id"]:
                    warnings.append(f"alias {a!r} shared by {alias_owner[key]} and {e['id']}")
                alias_owner.setdefault(key, e["id"])
        impl = e.get("impl") if isinstance(e.get("impl"), dict) else {}
        if impl.get("engine") not in ENGINES:
            errors.append(f"{where}: impl.engine {impl.get('engine')!r} not in {ENGINES}")
        if not isinstance(impl.get("ref"), str) or not impl.get("ref", "").strip():
            errors.append(f"{where}: impl.ref must be a non-empty string")
        if not isinstance(impl.get("params"), dict):
            errors.append(f"{where}: impl.params must be an object")
        if "prep" in impl and not isinstance(impl["prep"], str):
            errors.append(f"{where}: impl.prep must be a string")
        if impl.get("engine") == "hyperframes-registry" and not ID_RE.match(str(impl.get("ref", ""))):
            errors.append(f"{where}: registry ref must be an item name")
        if impl.get("engine") == "hyperframes-media-treatment":
            if not TREATMENT_REF.match(str(impl.get("ref", ""))):
                errors.append(f"{where}: media-treatment ref {impl.get('ref')!r} must be preset:<id>, "
                              "effects.<key>, details.<key>, adjust[.<key>], wheels, curves, hueCurves, secondaries or lut")
            if not isinstance(impl.get("params", {}).get("grading"), dict):
                errors.append(f"{where}: media-treatment params need a 'grading' patch")
        if e.get("cost") == "fal" and "prep" not in impl:
            errors.append(f"{where}: a fal-cost effect needs impl.prep naming how the asset is made")
        if e["id"] in WARNING_REQUIRED and not str(e.get("warning", "")).strip():
            errors.append(f"{where}: flashing effect needs a photosensitivity 'warning'")
        if e.get("family") == "shot":
            if e.get("category") not in SHOT_CATEGORIES:
                errors.append(f"{where}: shot category {e.get('category')!r} not in {SHOT_CATEGORIES}")
            ref = str(impl.get("ref", ""))
            want = f"references/shots/{e.get('category')}/{e['id']}.md"
            if ref != want:
                errors.append(f"{where}: shot ref must be {want}")
            elif root is not None and catalog_files.locate(root, ref) is None:
                errors.append(f"{where}: recipe file {ref} not found")
        elif "category" in e:
            errors.append(f"{where}: only shot entries carry a category")

    by_id = index(cat)
    for fam in FAMILIES:
        if not any(e.get("family") == fam for e in by_id.values()):
            errors.append(f"family {fam} has no effects")
    for b in BLUR_REQUIRED:
        if b not in by_id:
            errors.append(f"blur family incomplete: {b} missing")
        elif by_id[b].get("family") != "blur":
            errors.append(f"{b} must be in the blur family")

    pids = [p.get("id") for p in presets if isinstance(p, dict)]
    if sorted(pids) != sorted(PRESET_IDS):
        extra = sorted(set(pids) - set(PRESET_IDS))
        lacking = sorted(set(PRESET_IDS) - set(pids))
        errors.append(f"presets must be exactly the 15 agreed ids; extra {extra}, missing {lacking}")
    for p in presets:
        if not isinstance(p, dict):
            errors.append("preset entry is not an object")
            continue
        pid = p.get("id", "?")
        for field in ("name", "intent"):
            if not str(p.get(field, "")).strip():
                errors.append(f"preset {pid}: missing {field}")
        if not isinstance(p.get("for"), list):
            errors.append(f"preset {pid}: 'for' must be a list")
        fx = p.get("effects")
        if not isinstance(fx, list) or not 4 <= len(fx) <= 8:
            errors.append(f"preset {pid}: needs 4-8 effects")
            continue
        if len(set(fx)) != len(fx):
            errors.append(f"preset {pid}: duplicate effects")
        for eid in fx:
            if eid not in by_id:
                errors.append(f"preset {pid}: unknown effect {eid!r}")

    checked = {}
    if registry:
        names = _registry_names(registry)
        refs = [(e["id"], e["impl"]["ref"], e["verified"]) for e in by_id.values()
                if e.get("impl", {}).get("engine") == "hyperframes-registry"]
        for eid, ref, ver in refs:
            if ref not in names:
                (errors if ver else warnings).append(f"{eid}: registry ref {ref!r} not in the catalog")
        checked["registry"] = {"items": len(names), "refs": len(refs)}
    if treatments:
        keys = _treatment_keys(treatments)
        refs = [(e["id"], e["impl"]["ref"], e["verified"]) for e in by_id.values()
                if e.get("impl", {}).get("engine") == "hyperframes-media-treatment"]
        for eid, ref, ver in refs:
            if not _treatment_ok(ref, keys):
                (errors if ver else warnings).append(f"{eid}: media-treatment ref {ref!r} not in the capabilities")
        checked["treatments"] = {"refs": len(refs)}

    counts = {"effects": len(by_id), "presets": len(pids),
              "verified": sum(1 for e in by_id.values() if e.get("verified") is True),
              "unverified": sum(1 for e in by_id.values() if e.get("verified") is False),
              "by_engine": {eng: sum(1 for e in by_id.values() if e.get("impl", {}).get("engine") == eng)
                            for eng in ENGINES}}
    res = {"ok": not errors, "errors": errors, "warnings": warnings, "counts": counts}
    if checked:
        res["checked"] = checked
    return res


# ---------- shared helpers ----------

def read_json(path: Path, what: str):
    if not path.is_file():
        raise Fail(f"{what} not found: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise Fail(f"{what} is not valid JSON: {path}: {exc}")


def json_arg(raw: str, what: str):
    """Inline JSON or @file."""
    if raw.startswith("@"):
        return read_json(Path(raw[1:]), f"{what} file")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Fail(f"{what} is not valid JSON ({exc}); write it to a file and pass {what} @file, "
                   "because PowerShell strips the quotes from inline JSON")


def write_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def r3(x: float) -> float:
    return round(x + 0.0, 3)


def _num(x, what: str) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise Fail(f"{what} must be a number, got {x!r}")
    if not math.isfinite(v):
        raise Fail(f"{what} must be finite")
    return v


# ---------- ramp: source a rate lane consumes ----------

def parse_points(raw: str) -> list[tuple[float, float]]:
    raw = raw.strip()
    if raw.startswith(("@", "[", "{")):
        val = json_arg(raw, "--points")
        if isinstance(val, dict):
            lanes = [ln for ln in val.get("lanes", []) if isinstance(ln, dict) and ln.get("target") == "rate"]
            if not lanes:
                raise Fail("--points object has no lane with target 'rate'")
            val = lanes[0].get("points")
        if not isinstance(val, list):
            raise Fail("--points must be a list of {t, v} points")
        pts = []
        for pt in val:
            if isinstance(pt, dict):
                pts.append((_num(pt.get("t"), "point t"), _num(pt.get("v"), "point v")))
            elif isinstance(pt, (list, tuple)) and len(pt) == 2:
                pts.append((_num(pt[0], "point t"), _num(pt[1], "point v")))
            else:
                raise Fail(f"bad point {pt!r}; use {{\"t\": seconds, \"v\": rate}}")
    else:
        pts = []
        for pair in filter(None, (x.strip() for x in raw.split(","))):
            t, sep, v = pair.partition(":")
            if not sep:
                raise Fail("--points pairs are t:v, comma-separated, e.g. 0:1,2:4")
            pts.append((_num(t, "point t"), _num(v, "point v")))
    return check_points(pts)


def check_points(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not pts:
        raise Fail("a rate lane needs at least one point")
    for t, v in pts:
        if t < 0:
            raise Fail(f"point time {t} is negative; t is clip seconds from data-start")
        if not RATE_MIN <= v <= RATE_MAX:
            raise Fail(f"rate {v} is outside {RATE_MIN}-{RATE_MAX}")
    if any(b[0] <= a[0] for a, b in zip(pts, pts[1:])):
        raise Fail("point times must strictly increase")
    return pts


def shape_points(name: str, duration: float) -> list[tuple[float, float]]:
    if name not in SHAPES:
        raise Fail(f"unknown shape {name!r}; shapes: {', '.join(SHAPES)}")
    return check_points([(r3(f * duration), float(v)) for f, v in SHAPES[name]])


def rate_at(t0: float, v0: float, t1: float, v1: float, t: float) -> float:
    return v0 * (v1 / v0) ** ((t - t0) / (t1 - t0))


def ramp_segments(pts: list[tuple[float, float]], duration: float) -> list[tuple[float, float, float, float]]:
    """(t0, t1, v0, v1) over [0, duration]; the rate holds before the first and after the last point."""
    knots = ([(0.0, pts[0][1])] if pts[0][0] > 0 else []) + list(pts)
    if knots[-1][0] < duration:
        knots.append((duration, knots[-1][1]))
    segs = []
    for (t0, v0), (t1, v1) in zip(knots, knots[1:]):
        if t0 >= duration:
            break
        if t1 > duration:
            v1, t1 = rate_at(t0, v0, t1, v1, duration), duration
        segs.append((t0, t1, v0, v1))
    return segs


def seg_source(t0: float, t1: float, v0: float, v1: float, tau: float | None = None) -> float:
    """Source seconds consumed from t0 to t0 + tau (default the whole segment)."""
    dt = t1 - t0
    tau = dt if tau is None else tau
    if abs(v1 - v0) < EPS:
        return v0 * tau
    lr = math.log(v1 / v0)
    return v0 * dt / lr * ((v1 / v0) ** (tau / dt) - 1)


def seg_inverse(t0: float, t1: float, v0: float, v1: float, s: float) -> float:
    """Clip seconds into the segment at which s source seconds have been consumed."""
    dt = t1 - t0
    if abs(v1 - v0) < EPS:
        return s / v0
    lr = math.log(v1 / v0)
    return dt * math.log(1 + s * lr / (v0 * dt)) / lr


def source_to_clip(segs, s: float) -> float | None:
    """Clip time at which source offset s plays; None when the ramp never reaches it."""
    acc = 0.0
    for t0, t1, v0, v1 in segs:
        used = seg_source(t0, t1, v0, v1)
        if s <= acc + used + EPS:
            return t0 + min(t1 - t0, seg_inverse(t0, t1, v0, v1, max(0.0, s - acc)))
        acc += used
    return None


def load_words(path: Path) -> list[dict]:
    data = read_json(path, "--words")
    if isinstance(data, dict) and isinstance(data.get("words"), list):
        data = data["words"]
    if isinstance(data, dict) and isinstance(data.get("segments"), list):  # transcribe.py transcript
        data = [w for seg in data["segments"] for w in seg.get("words") or []]
    if not isinstance(data, list):
        raise Fail("--words must be a flat [{id, text, start, end}] list or a transcribe.py transcript")
    words = []
    for n, w in enumerate(data):
        if not isinstance(w, dict):
            raise Fail(f"word {n} is not an object")
        text = w.get("text", w.get("word"))
        words.append({"id": str(w.get("id") or f"w{n}"), "text": str(text if text is not None else "").strip(),
                      "start": _num(w.get("start"), f"word {n} start"), "end": _num(w.get("end"), f"word {n} end")})
    return words


def retime_words(words: list[dict], segs, clip_start: float, old_duration: float, new_duration: float,
                 base_rate: float) -> dict:
    """Words inside the clip go through the ramp; words after it shift by the change in length."""
    total = sum(seg_source(*sg) for sg in segs)
    old_end = clip_start + old_duration
    delta = new_duration - old_duration
    out_words, clip_words, dropped, shifted = [], [], [], 0
    for w in words:
        if w["start"] < clip_start - EPS:
            out_words.append(w)
        elif w["start"] >= old_end - EPS:
            out_words.append(dict(w, start=r3(w["start"] + delta), end=r3(w["end"] + delta)))
            shifted += 1
        else:
            s0 = (w["start"] - clip_start) * base_rate
            s1 = (min(w["end"], old_end) - clip_start) * base_rate
            a = source_to_clip(segs, s0)
            if a is None or s0 >= total - EPS:
                dropped.append(w["id"])
                continue
            b = source_to_clip(segs, min(s1, total))
            nw = dict(w, start=r3(clip_start + a), end=r3(clip_start + (b if b is not None else new_duration)))
            out_words.append(nw)
            clip_words.append(nw)
    return {"words": out_words, "clip_words": clip_words, "dropped": dropped, "shifted": shifted,
            "shift_after_s": r3(delta)}


def cmd_ramp(a) -> dict:
    duration = _num(a.duration, "--duration")
    if duration <= 0:
        raise Fail("--duration (the clip's data-duration) must be positive")
    media_start = _num(a.media_start, "--media-start")
    source_duration = _num(a.source_duration, "--source-duration")
    if media_start < 0 or source_duration <= 0:
        raise Fail("--media-start must be >= 0 and --source-duration positive")
    pts = shape_points(a.shape, duration) if a.shape else parse_points(a.points)
    segs = ramp_segments(pts, duration)
    used = [seg_source(*sg) for sg in segs]
    total = sum(used)
    available = source_duration - media_start
    lane = {"version": 1, "lanes": [{"target": "rate", "points": [{"t": r3(t), "v": r3(v)} for t, v in pts]}]}
    res = {"ok": True, "duration": duration, "media_start": media_start, "source_duration": source_duration,
           "points": lane["lanes"][0]["points"],
           "segments": [{"t0": r3(t0), "t1": r3(t1), "v0": r3(v0), "v1": r3(v1), "source_s": r3(u)}
                        for (t0, t1, v0, v1), u in zip(segs, used)],
           "consumed_s": r3(total), "source_end_s": r3(media_start + total), "available_s": r3(available),
           "fits": total <= available + 1e-6,
           "automation": json.dumps(lane, separators=(",", ":"))}
    warnings = []
    if pts[-1][0] > duration + EPS:
        warnings.append("points after data-duration never play")
    if not res["fits"]:
        stop = source_to_clip(segs, max(available, 0.0))
        res["overflow_s"] = r3(total - available)
        res["source_runs_out_at_t"] = r3(stop) if stop is not None else 0.0
        warnings.append("the ramp runs out of source: the clip freezes on its last frame from "
                        "source_runs_out_at_t; lower the rates, shorten data-duration or start the media earlier")
    if a.words:
        if a.clip_start is None:
            raise Fail("--words needs --clip-start (the clip's data-start)")
        old = _num(a.old_duration, "--old-duration") if a.old_duration is not None else duration
        rate = _num(a.base_rate, "--base-rate")
        if old <= 0 or not RATE_MIN <= rate <= RATE_MAX:
            raise Fail("--old-duration must be positive and --base-rate within 0.1-10")
        rt = retime_words(load_words(Path(a.words)), segs, _num(a.clip_start, "--clip-start"), old, duration, rate)
        res["words"] = {"clip_words": rt["clip_words"], "dropped": rt["dropped"], "shifted": rt["shifted"],
                        "shift_after_s": rt["shift_after_s"]}
        if a.dest:
            write_atomic(Path(a.dest), rt["words"])
            res["words"]["dest"] = str(a.dest)
    elif a.dest:
        raise Fail("--dest writes retimed words; pass --words too")
    if warnings:
        res["warnings"] = warnings
    return res


# ---------- beats: clip-relative beat times ----------

def beat_times(data) -> list[float]:
    """Music-file beat times from any of the beat outputs this suite meets."""
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):  # npx hyperframes audio --only beats --json
            return [t for it in data["items"] if isinstance(it, dict) for t in beat_times(it.get("beats") or [])]
        for key in ("beats", "times"):
            if key in data:
                return beat_times(data[key])
        raise Fail("beat file has no 'beats', 'times' or 'items'")
    if not isinstance(data, list):
        raise Fail("beat file must hold a list of beats")
    return [_num(b.get("time") if isinstance(b, dict) else b, "beat time") for b in data]


def cmd_beats(a) -> dict:
    clip_start, clip_dur = _num(a.clip_start, "--clip-start"), _num(a.clip_duration, "--clip-duration")
    m_start = _num(a.music_start, "--music-start")
    m_media = _num(a.music_media_start, "--music-media-start")
    m_rate = _num(a.music_rate, "--music-rate")
    if clip_dur <= 0 or m_rate <= 0 or a.every < 1:
        raise Fail("--clip-duration and --music-rate must be positive, --every at least 1")
    lo, hi = clip_start, clip_start + clip_dur

    def timeline(b: float) -> float:
        return m_start + (b - m_media) / m_rate

    if a.bpm is not None:
        bpm, offset = _num(a.bpm, "--bpm"), _num(a.offset, "--offset")
        if bpm <= 0:
            raise Fail("--bpm must be positive")
        period = 60.0 / bpm
        # first and last beat index whose timeline time lands in [lo, hi]
        i0 = max(0, math.ceil(((lo - m_start) * m_rate + m_media - offset) / period - 1e-9))
        i1 = math.floor(((hi - m_start) * m_rate + m_media - offset) / period + 1e-9)
        indexed = [(i, offset + i * period) for i in range(i0, i1 + 1)]
        source = "grid"
    else:
        times = sorted(beat_times(read_json(Path(a.beats), "--beats")))
        indexed = list(enumerate(times))
        diffs = sorted(y - x for x, y in zip(times, times[1:]))
        mid = diffs[len(diffs) // 2] if diffs else 0
        bpm = 60.0 / mid if mid > 0 else None
        source = "tracked"
    beats = []
    for i, b in indexed:
        t = timeline(b)
        if lo - EPS <= t <= hi + EPS and i % a.every == 0:
            beats.append({"index": i, "time": r3(t), "t": r3(t - clip_start),
                          "fraction": round((t - clip_start) / clip_dur, 4)})
    return {"ok": True, "source": source, "bpm": round(bpm, 2) if bpm else None, "clip_start": clip_start,
            "clip_duration": clip_dur, "count": len(beats), "beats": beats}


# ---------- log: edit/fx.json ----------

def log_path(a) -> Path:
    if a.project:
        root = Path(a.project)
        if not root.is_dir():
            raise Fail(f"project folder not found: {root}")
        return root / "edit" / "fx.json"
    root = Path(a.dir)
    if not root.is_dir():
        raise Fail(f"folder not found: {root}")
    return root / "fx.json"


def load_log(path: Path) -> dict:
    if not path.exists():
        return {"applied": []}
    data = read_json(path, "fx log")
    if not isinstance(data, dict) or not isinstance(data.get("applied"), list):
        raise Fail(f"{path} must be {{\"applied\": [...]}}")
    return data


def next_elements(log: dict, eid: str, count: int) -> list[str]:
    pat = re.compile(rf"^fx-{re.escape(eid)}-(\d+)$")
    used = [int(m.group(1)) for e in log["applied"] for el in e.get("elements", []) if (m := pat.match(str(el)))]
    first = max(used, default=0) + 1
    return [f"fx-{eid}-{n}" for n in range(first, first + count)]


def cmd_log(a, cat: dict) -> dict:
    path = log_path(a)
    log = load_log(path)
    if a.action == "list":
        entries = [e for e in log["applied"] if not a.id or e.get("id") == a.id]
        return {"ok": True, "log": str(path), "count": len(entries), "applied": entries}
    if a.action == "remove":
        gone = [e for e in log["applied"] if a.element in e.get("elements", [])]
        if not gone:
            raise Fail(f"no logged application owns element {a.element!r}; see `fx.py log list`")
        log["applied"] = [e for e in log["applied"] if a.element not in e.get("elements", [])]
        write_atomic(path, log)
        return {"ok": True, "log": str(path), "removed": gone, "count": len(log["applied"])}
    warnings = []
    if not ID_RE.match(a.id):
        raise Fail("--id must be kebab-case")
    idx = index(cat)
    if a.id not in idx and not a.custom:
        hints = [r["id"] for r in cmd_search(cat, a.id.replace("-", " "), 3)["results"]]
        raise Fail(f"unknown effect id {a.id!r}; closest: {hints}. Pass --custom for an effect composed "
                   "outside the catalog")
    start, end = _num(a.start, "--start"), _num(a.end, "--end")
    if start < 0 or end <= start:
        raise Fail("--start must be >= 0 and --end after it (timeline seconds)")
    if a.elements < 1:
        raise Fail("--elements must be at least 1")
    params = json_arg(a.params, "--params") if a.params else {}
    if not isinstance(params, dict):
        raise Fail("--params must be a JSON object")
    if a.preset:
        presets = {p["id"]: p for p in cat["presets"]}
        if a.preset not in presets:
            raise Fail(f"unknown preset {a.preset!r}; presets: {', '.join(presets)}")
        if a.id not in presets[a.preset]["effects"]:
            warnings.append(f"{a.id} is not one of {a.preset}'s effects")
    elements = next_elements(log, a.id, a.elements)
    entry = {"id": a.id, "elements": elements, "target": a.target, "start": r3(start), "end": r3(end),
             "params": params}
    if a.preset:
        entry["preset"] = a.preset
    if a.id not in idx:
        entry["custom"] = True
    log["applied"].append(entry)
    write_atomic(path, log)
    res = {"ok": True, "log": str(path), "elements": elements, "entry": entry, "count": len(log["applied"])}
    if warnings:
        res["warnings"] = warnings
    return res


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", dest="store", help="the project whose stored catalog items (catalog.py put) to read")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list", help="families and shot categories with counts; --family/--category/--all expand")
    s.add_argument("--family", choices=FAMILIES, help="every entry of one family")
    s.add_argument("--category", choices=SHOT_CATEGORIES, help="shot recipes in one category")
    s.add_argument("--all", action="store_true", help="every entry of every family")
    s = sub.add_parser("search", help="search by name, alias or CapCut term")
    s.add_argument("query", nargs="+")
    s.add_argument("--limit", type=int, default=10)
    s = sub.add_parser("show", help="full entries; a shot's Timing and Tuning tables")
    s.add_argument("ids", nargs="+")
    s.add_argument("--full", action="store_true", help="also print a shot's whole recipe Markdown")
    s = sub.add_parser("add", help="validate a new entry and append it to effects.json (verified: false)")
    s.add_argument("--entry", required=True, type=Path, help="JSON file holding one effect object")
    s.add_argument("--catalog", type=Path, default=CATALOG, help=f"catalog to extend (default {CATALOG})")
    s.add_argument("--dry-run", action="store_true", help="validate only; write nothing")
    s = sub.add_parser("preset", help="a preset with its effects expanded, or all presets")
    s.add_argument("id", nargs="?")
    s = sub.add_parser("validate", help="check the catalog")
    s.add_argument("--registry", type=Path, help="output of `npx hyperframes catalog --json`")
    s.add_argument("--treatments", type=Path, help="output of `npx hyperframes media-treatment --all --json`")

    s = sub.add_parser("ramp", help="source a rate lane consumes; retime words through it")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--points", help="t:v pairs (0:1,2:4), a JSON list or lane object, or @file")
    g.add_argument("--shape", choices=list(SHAPES), help="a velocity curve scaled to --duration")
    s.add_argument("--duration", required=True, help="the clip's data-duration (timeline seconds)")
    s.add_argument("--media-start", default="0", help="the clip's data-media-start (source seconds)")
    s.add_argument("--source-duration", required=True, help="length of the source file in seconds (ffprobe)")
    s.add_argument("--words", help="caption words in timeline time (edit/captions.words.json)")
    s.add_argument("--clip-start", help="the clip's data-start, needed with --words")
    s.add_argument("--old-duration", help="the clip's data-duration before this ramp (default --duration)")
    s.add_argument("--base-rate", default="1", help="the constant rate the words were spoken at (default 1)")
    s.add_argument("--dest", help="write the whole retimed word list here (atomic)")

    s = sub.add_parser("beats", help="beats inside one clip, clip-relative")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--beats", help="a beat file (hyperframes beats/audio output, footage.py beats)")
    g.add_argument("--bpm", help="build the grid from a tempo instead")
    s.add_argument("--offset", default="0", help="--bpm: music-file time of beat 0")
    s.add_argument("--clip-start", required=True, help="the clip's data-start")
    s.add_argument("--clip-duration", required=True, help="the clip's data-duration")
    s.add_argument("--music-start", default="0", help="the music clip's data-start (default 0)")
    s.add_argument("--music-media-start", default="0", help="the music clip's data-media-start (default 0)")
    s.add_argument("--music-rate", default="1", help="the music clip's playback rate (default 1)")
    s.add_argument("--every", type=int, default=1, help="keep every Nth beat by index (4 for bar starts in 4/4)")

    s = sub.add_parser("log", help="the applied-effects log, edit/fx.json")
    lsub = s.add_subparsers(dest="action", required=True)
    for name in ("add", "remove", "list"):
        ls = lsub.add_parser(name)
        g = ls.add_mutually_exclusive_group(required=True)
        g.add_argument("--project", help="project folder: the log is DIR/edit/fx.json")
        g.add_argument("--dir", help="standalone HyperFrames project: the log is DIR/fx.json")
        if name == "add":
            ls.add_argument("--id", required=True, help="catalog effect id")
            ls.add_argument("--target", required=True, help="selector of the clip or element it sits on")
            ls.add_argument("--start", required=True, help="timeline seconds")
            ls.add_argument("--end", required=True, help="timeline seconds")
            ls.add_argument("--params", help="JSON object or @file")
            ls.add_argument("--preset", help="the preset this came from")
            ls.add_argument("--elements", type=int, default=1, help="how many element ids to allocate")
            ls.add_argument("--custom", action="store_true", help="the effect is composed, not in the catalog")
        elif name == "remove":
            ls.add_argument("element", help="any element id of the application to drop")
        else:
            ls.add_argument("--id", help="only this effect id")

    a = p.parse_args(argv)
    catalog_files.use_project(a.store or getattr(a, "project", None))
    try:
        if a.cmd == "ramp":
            out(cmd_ramp(a))
        if a.cmd == "beats":
            out(cmd_beats(a))
        if a.cmd == "add":
            cat = load(a.catalog)
            res = cmd_add(cat, read_json(a.entry, "--entry"), a.catalog, a.dry_run)
            out(res, 0 if res["ok"] else 1)
        cat = load()
        if a.cmd == "validate":
            for f in (a.registry, a.treatments):
                if f and not f.is_file():
                    raise Fail(f"file not found: {f}")
            res = validate(cat, a.registry, a.treatments)
            out(res, 0 if res["ok"] else 1)
        if a.cmd == "list":
            out(cmd_list(cat, a.family, a.category, a.all))
        if a.cmd == "search":
            out(cmd_search(cat, " ".join(a.query), a.limit))
        if a.cmd == "show":
            out(cmd_show(cat, a.ids, a.full))
        if a.cmd == "preset":
            out(cmd_preset(cat, a.id))
        if a.cmd == "log":
            out(cmd_log(a, cat))
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "catalog invalid"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
