#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow"]
# ///
"""Style catalogs and style locks for bikinmotion projects.

Searches the visual-style and edit-style catalogs in ../assets/, shows full
entries, and writes {project}/style/style-lock.json: the one file every later
stage reads for prompts, frame treatment, animation rules, grade, pacing,
captions and fx. Visual entries carry `animation` (timing, easing, `motion` numbers, secondary,
idle, blink, lip_sync, interpolate, upscale, stabilize, notes), which the
animation pass and generate's polish obey; edit entries may carry
`animation_energy` (calm|lively|punchy) for the pass's easing. A stepped
frame treatment (step >= 2 or fps <= 12) may not interpolate or time as smooth.

An ID argument may also be a path to a custom entry JSON file (one catalog
entry plus "kind": "visual" or "edit"). With --styles-dir, saved custom
entries in that folder ({projects-folder}/_styles/*.json) are searched,
shown and locked alongside the catalogs; a custom id shadows a catalog id.

With --project, lock refuses (exit 1, reasons on stdout) while `production.py
gate style` is blocked or style is already approved (change it through
`reopen style`), and warns when the project's profile is not in the edit
style's fits_profiles. The lock file is replaced atomically.

palette reads images, or every image in a folder, and prints the dominant
#RRGGBB colours for --palette (median cut over sampled pixels). It decodes
with Pillow, which `uv run` installs; without Pillow only 8-bit PNGs are read.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.
`validate` exits 1 (with problems on stdout) when the file fails the check.

Subcommands:
  list      [--kind visual|edit] [--family F]     id, name, family only
  search    QUERY [--kind visual|edit]            matches id, name, aliases, family
  show      ID [ID ...]                           full entries
  lock      --visual ID|FILE --edit ID|FILE [--project DIR] [--notes TEXT]
            [--hook H] [--fx-preset P] [--captions STYLE] [--caption-position POS]
            [--caption-component JSON] [--palette '#hex,#hex'] [--ref PATH ...]
            without --project the lock is printed, not written; a --hook that
            is not one of the four techniques or 'none' is kept as a custom
            hook, with a warning; a --captions style no edit style uses is kept
            with a warning; --caption-component is the caption style's fx effect
            {"effect", "engine", "ref"}, the one captions host edit builds
  validate  FILE [--image-provider P]              catalog, custom entry or lock; with --image-provider coded
                                                a lock whose look code cannot draw is a problem (a visual
                                                with a coded card or module draws; footage-only, live-action and
                                                ai-native looks need an image provider)
  palette   IMG|DIR [IMG|DIR ...] [--n 5]         dominant colours, ready for --palette
Global: --styles-dir DIR (before the subcommand)
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import struct
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import catalog  # noqa: E402

SKILL_ROOT = HERE.parent
CATALOG_RELS = {"visual": "assets/visual-styles.json", "edit": "assets/edit-styles.json"}
# The maintainer's copies in this skill; reads go through catalog.asset, which answers with the project's stored items.
CATALOG_FILES = {kind: SKILL_ROOT / rel for kind, rel in CATALOG_RELS.items()}

FX_PRESETS = [
    "velocity-pack", "talking-head-pack", "vlog-pack", "cinematic-pack", "trailer-pack", "anime-opener",
    "retro-vhs-pack", "glitch-pack", "brainrot-pack", "explainer-pack", "documentary-pack", "music-video-pack",
    "kids-story-pack", "handmade-pack", "minimal-pack",
]
HOOKS = ["half-second pre-hook", "cold open", "question hook", "pattern interrupt", "none"]
BLURS = ["canvas-blur", "portrait-blur", "none"]
PROFILES = ["short-reel", "long-form", "short-film", "animated-story", "explainer", "music-video",
            "footage-edit", "hybrid-edit", "launch-film", "feature-drop", "product-walkthrough"]
FAMILIES = {
    "visual": ["live-action", "2d-animation", "3d", "handmade", "graphic-design", "ai-native"],
    "edit": ["social-short", "long-form", "film", "commercial", "music-art", "kids"],
}
TIMELINE_FPS = {24, 25, 30, 60}
ANIMATION_ENUMS = {"timing": ["ones", "twos", "threes", "smooth"], "idle": ["breath", "sway", "none"],
                   "blink": ["swap", "model", "none"], "lip_sync": ["swap", "model", "none"]}
ANIMATION_BOOLS = ["interpolate", "upscale", "stabilize"]
# animation.motion: the numbers bikin-edit's acting moves are built from (tests/test_contracts.py keeps the
# ranges equal to motion.py's). squash and overshoot are fractions, anticipation, settle and hold seconds,
# drag (follow-through) and ambient 0-1, exaggeration a multiplier.
MOTION_RANGES = {"squash": (0.0, 0.35), "anticipation": (0.0, 0.5), "overshoot": (0.0, 0.3),
                 "settle": (0.05, 0.8), "drag": (0.0, 1.0), "exaggeration": (0.4, 2.0), "hold": (0.05, 1.0),
                 "ambient": (0.0, 1.0)}
ENERGIES = ["calm", "lively", "punchy"]

STR, LIST, DICT, NUM = "string", "list of strings", "object", "number"
FIELDS = {
    "visual": {
        "id": STR, "name": STR, "family": STR, "aliases": LIST, "prompt_anchors": LIST,
        "negative_anchors": LIST, "palette_hint": LIST, "camera": STR, "frame_treatment": DICT,
        "animation": DICT, "model_hints": DICT, "grade": STR, "textures": LIST, "default_edit_styles": LIST,
        "default_fx_preset": STR, "pitfalls": LIST,
    },
    "edit": {
        "id": STR, "name": STR, "family": STR, "aliases": LIST, "avg_shot_seconds": NUM, "cut_rhythm": STR,
        "transitions": LIST, "captions": DICT, "music": STR, "sound_design": STR, "hook": STR,
        "pacing_curve": STR, "fx_preset": STR, "blur_default": STR, "fits_profiles": LIST, "pitfalls": LIST,
    },
}
# Lock sections copy these entry fields; palette_hint becomes palette. Optional edit
# field animation_energy and optional visual field variants (the looks one module reference draws,
# index 0 first) are copied when present.
LOCK_FIELDS = {
    "visual": ["id", "name", "family", "prompt_anchors", "negative_anchors", "palette", "camera",
               "frame_treatment", "animation", "model_hints", "grade", "textures", "pitfalls"],
    "edit": ["id", "name", "family", "avg_shot_seconds", "cut_rhythm", "transitions", "captions", "music",
             "sound_design", "hook", "pacing_curve", "fx_preset", "blur_default", "pitfalls"],
}
HEX = re.compile(r"#[0-9A-Fa-f]{6}")
ID = re.compile(r"[a-z0-9][a-z0-9-]*")


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise Fail(f"file not found: {path}")
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


# ---------- schema checks ----------

def _type_ok(value, kind: str) -> bool:
    if kind == STR:
        return isinstance(value, str) and value.strip() != ""
    if kind == LIST:
        return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
    if kind == DICT:
        return isinstance(value, dict)
    if kind == NUM:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def _check_frame_treatment(ft: dict, where: str) -> list[str]:
    p = []
    fps, step = ft.get("fps"), ft.get("step")
    if not isinstance(fps, int) or isinstance(fps, bool) or fps <= 0:
        p.append(f"{where}.frame_treatment.fps must be a positive integer (unique images per second)")
    if not isinstance(step, int) or isinstance(step, bool) or step < 1:
        p.append(f"{where}.frame_treatment.step must be an integer >= 1 (frames each image is held)")
    if not isinstance(ft.get("jitter"), bool):
        p.append(f"{where}.frame_treatment.jitter must be true or false")
    if not _type_ok(ft.get("notes"), STR):
        p.append(f"{where}.frame_treatment.notes must say in words how the motion reads")
    if not p and fps * step not in TIMELINE_FPS:
        p.append(f"{where}.frame_treatment fps x step = {fps * step}; the timeline rate must be one of "
                 f"{sorted(TIMELINE_FPS)}")
    return p


def stepped(ft: dict) -> bool:
    """Held frames: smoothing or interpolating would erase the look."""
    return ft.get("step", 1) >= 2 or ft.get("fps", 24) <= 12


def _check_animation(an: dict, ft: dict, where: str, need_motion: bool = False) -> list[str]:
    p = []
    w = f"{where}.animation"
    mo = an.get("motion")
    if mo is None:
        if need_motion:
            p.append(f"{w}.motion is missing: {', '.join(MOTION_RANGES)}")
    elif not isinstance(mo, dict):
        p.append(f"{w}.motion must be an object")
    else:
        for k, (lo, hi) in MOTION_RANGES.items():
            v = mo.get(k)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
                p.append(f"{w}.motion.{k} must be a number from {lo:g} to {hi:g}")
        for k in mo:
            if k not in MOTION_RANGES:
                p.append(f"{w}.motion.{k} is not a motion number ({', '.join(MOTION_RANGES)})")
    for k, allowed in ANIMATION_ENUMS.items():
        if an.get(k) not in allowed:
            p.append(f"{w}.{k} must be one of {allowed}")
    for k in ANIMATION_BOOLS:
        if not isinstance(an.get(k), bool):
            p.append(f"{w}.{k} must be true or false")
    for k in ("easing", "notes"):
        if not _type_ok(an.get(k), STR):
            p.append(f"{w}.{k} must be a one-line string")
    if not isinstance(an.get("secondary"), list) or not all(isinstance(x, str) and x.strip()
                                                             for x in an.get("secondary", [None])):
        p.append(f"{w}.secondary must be a list of strings (empty is fine)")
    if isinstance(ft, dict) and stepped(ft):
        if an.get("interpolate") is True:
            p.append(f"{w}.interpolate must be false: the frame treatment is stepped and interpolation smooths it away")
        if an.get("timing") == "smooth":
            p.append(f"{w}.timing cannot be smooth on a stepped frame treatment; use ones, twos or threes")
    return p


def _check_model_hints(mh: dict, where: str) -> list[str]:
    p = []
    for k in ("image", "video"):
        if not _type_ok(mh.get(k), LIST) or not mh.get(k):
            p.append(f"{where}.model_hints.{k} must be a non-empty list of capabilities")
    return p


COMPONENT_KEYS = ("effect", "engine", "ref")


def _check_captions(c: dict, where: str) -> list[str]:
    p = [f"{where}.captions.{k} must be a non-empty string" for k in ("style", "position")
         if not _type_ok(c.get(k), STR)]
    comp = c.get("component")
    if comp is not None and not (isinstance(comp, dict) and all(_type_ok(comp.get(k), STR) for k in COMPONENT_KEYS)):
        p.append(f"{where}.captions.component must be an object with non-empty {', '.join(COMPONENT_KEYS)}")
    return p


def check_entry(kind: str, e, where: str = "entry") -> list[str]:
    if not isinstance(e, dict):
        return [f"{where} must be an object"]
    p = []
    for field, ftype in FIELDS[kind].items():
        if field not in e:
            p.append(f"{where} is missing {field}")
        elif not _type_ok(e[field], ftype):
            p.append(f"{where}.{field} must be a {ftype}" + (" (non-empty)" if ftype != NUM else ""))
    if p:
        return p
    where = f"{where} ({e['id']})"
    if not ID.fullmatch(e["id"]):
        p.append(f"{where}.id must be lowercase letters, digits and hyphens")
    if e["family"] not in FAMILIES[kind]:
        p.append(f"{where}.family '{e['family']}' is not one of {FAMILIES[kind]}")
    if kind == "visual":
        if not e["palette_hint"] or not all(HEX.fullmatch(c) for c in e["palette_hint"]):
            p.append(f"{where}.palette_hint must be a non-empty list of #RRGGBB colours")
        p += _check_frame_treatment(e["frame_treatment"], where)
        p += _check_animation(e["animation"], e["frame_treatment"], where, need_motion=True)
        p += _check_model_hints(e["model_hints"], where)
        if e["default_fx_preset"] not in FX_PRESETS:
            p.append(f"{where}.default_fx_preset '{e['default_fx_preset']}' is not a known fx preset")
        if not e["default_edit_styles"]:
            p.append(f"{where}.default_edit_styles must name at least one edit style")
        for field in ("prompt_anchors", "negative_anchors", "pitfalls"):
            if not e[field]:
                p.append(f"{where}.{field} must not be empty")
        if "variants" in e and not (_type_ok(e["variants"], LIST) and len(e["variants"]) >= 2):
            p.append(f"{where}.variants must list two or more variant names (index 0 is the default look)")
    else:
        if "animation_energy" in e and e["animation_energy"] not in ENERGIES:
            p.append(f"{where}.animation_energy must be one of {ENERGIES}")
        if e["avg_shot_seconds"] <= 0:
            p.append(f"{where}.avg_shot_seconds must be positive")
        p += _check_captions(e["captions"], where)
        if e["hook"] not in HOOKS:
            p.append(f"{where}.hook '{e['hook']}' is not one of {HOOKS}")
        if e["fx_preset"] not in FX_PRESETS:
            p.append(f"{where}.fx_preset '{e['fx_preset']}' is not a known fx preset")
        if e["blur_default"] not in BLURS:
            p.append(f"{where}.blur_default '{e['blur_default']}' is not one of {BLURS}")
        bad = [x for x in e["fits_profiles"] if x not in PROFILES]
        if not e["fits_profiles"] or bad:
            p.append(f"{where}.fits_profiles must be a non-empty subset of {PROFILES}" +
                     (f"; unknown: {bad}" if bad else ""))
        if not e["transitions"] or not e["pitfalls"]:
            p.append(f"{where}.transitions and pitfalls must not be empty")
    return p


def check_lock(lock) -> list[str]:
    if not isinstance(lock, dict):
        return ["lock must be an object"]
    p = []
    for kind in ("visual", "edit"):
        sec = lock.get(kind)
        if not isinstance(sec, dict):
            p.append(f"lock is missing the {kind} section")
            continue
        missing = [f"lock.{kind} is missing {f}" for f in LOCK_FIELDS[kind] if f not in sec]
        if missing:
            p += missing
            continue
        if not _type_ok(sec["pitfalls"], LIST):
            p.append(f"lock.{kind}.pitfalls must be a list of strings (storyboard and generate read it)")
        if kind == "visual":
            if not sec["palette"] or not all(isinstance(c, str) and HEX.fullmatch(c) for c in sec["palette"]):
                p.append("lock.visual.palette must be a non-empty list of #RRGGBB colours")
            p += _check_frame_treatment(sec["frame_treatment"], "lock.visual")
            if isinstance(sec["animation"], dict):
                p += _check_animation(sec["animation"], sec["frame_treatment"], "lock.visual")
            else:
                p.append("lock.visual.animation must be an object (the animation pass and polish read it)")
            p += _check_model_hints(sec["model_hints"], "lock.visual")
        else:
            p += _check_captions(sec["captions"], "lock.edit")
            if "animation_energy" in sec and sec["animation_energy"] not in ENERGIES:
                p.append(f"lock.edit.animation_energy must be one of {ENERGIES}")
            if not isinstance(sec["hook"], str) or not sec["hook"].strip():
                p.append("lock.edit.hook must be a non-empty string (one of the techniques, a custom hook, or 'none')")
            if sec["fx_preset"] not in FX_PRESETS:
                p.append(f"lock.edit.fx_preset '{sec['fx_preset']}' is not a known fx preset")
            if sec["blur_default"] not in BLURS:
                p.append(f"lock.edit.blur_default '{sec['blur_default']}' is not one of {BLURS}")
    if not isinstance(lock.get("custom_notes"), str):
        p.append("lock.custom_notes must be a string (empty is fine)")
    if not isinstance(lock.get("references"), list):
        p.append("lock.references must be a list (empty is fine)")
    return p


def check_catalog(cat, edit_ids: set[str] | None = None) -> list[str]:
    if not isinstance(cat, dict) or cat.get("kind") not in FIELDS or not isinstance(cat.get("styles"), list):
        return ['catalog must be {"kind": "visual"|"edit", "styles": [...]}']
    kind = cat["kind"]
    p, seen = [], set()
    for i, e in enumerate(cat["styles"]):
        p += check_entry(kind, e, f"styles[{i}]")
        sid = e.get("id") if isinstance(e, dict) else None
        if sid in seen:
            p.append(f"duplicate id {sid}")
        seen.add(sid)
    if kind == "visual" and edit_ids is not None:
        for e in cat["styles"]:
            if isinstance(e, dict):
                for x in e.get("default_edit_styles", []):
                    if x not in edit_ids:
                        p.append(f"{e.get('id')}.default_edit_styles names unknown edit style '{x}'")
    return p


# ---------- loading ----------

def load_catalogs(styles_dir: str | None) -> dict[str, dict[str, dict]]:
    cats: dict[str, dict[str, dict]] = {}
    for kind, rel in CATALOG_RELS.items():
        data = read_json(catalog.asset(SKILL_ROOT, rel))
        cats[kind] = {e["id"]: {**e, "kind": kind, "source": "catalog"} for e in data["styles"]}
    if styles_dir:
        folder = Path(styles_dir)
        if folder.is_dir():
            for f in sorted(folder.glob("*.json")):
                e = read_json(f)
                kind = e.get("kind") if isinstance(e, dict) else None
                if kind not in FIELDS:
                    raise Fail(f"{f}: custom entry needs \"kind\": \"visual\" or \"edit\"")
                problems = check_entry(kind, e, f.name)
                if problems:
                    raise Fail(f"{f} is not a valid custom {kind} style: " + "; ".join(problems))
                cats[kind][e["id"]] = {**e, "source": f"custom:{f}"}
    return cats


def find(cats: dict, sid: str, kind: str | None = None) -> dict:
    kinds = [kind] if kind else list(cats)
    for k in kinds:
        if sid in cats[k]:
            return cats[k][sid]
    pool = [i for k in kinds for i in cats[k]]
    near = difflib.get_close_matches(sid, pool, n=3, cutoff=0.5)
    if not near and not catalog.local():
        catalog.missing_exit(kind or "visual", sid)
    raise Fail(f"no {kind + ' ' if kind else ''}style '{sid}'" + (f"; did you mean {', '.join(near)}?" if near
                                                                     else "; try `search`"))


def resolve(cats: dict, ref: str, kind: str) -> dict:
    path = Path(ref)
    if ref.endswith(".json") or path.is_file():
        e = read_json(path)
        if not isinstance(e, dict):
            raise Fail(f"{ref}: custom entry must be a JSON object")
        if e.get("kind", kind) != kind:
            raise Fail(f"{ref} is a {e.get('kind')} style; --{kind} needs a {kind} style")
        problems = check_entry(kind, e, path.name)
        if problems:
            raise Fail(f"{ref} is not a valid custom {kind} style: " + "; ".join(problems))
        return {**e, "kind": kind, "source": f"custom:{path}"}
    return find(cats, ref, kind)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def brief(e: dict) -> dict:
    b = {"kind": e["kind"], "id": e["id"], "name": e["name"], "family": e["family"]}
    if e["source"] != "catalog":
        b["source"] = e["source"]
    return b


# ---------- commands ----------

def cmd_list(a, cats) -> None:
    kinds = [a.kind] if a.kind else list(cats)
    rows = [brief(e) for k in kinds for e in cats[k].values() if not a.family or e["family"] == a.family]
    out({"ok": True, "count": len(rows), "styles": rows})


def cmd_search(a, cats) -> None:
    q = _norm(a.query)
    if not q:
        raise Fail("empty query")
    tokens = q.split()
    hits = []
    for k in ([a.kind] if a.kind else list(cats)):
        for e in cats[k].values():
            fields = [e["id"], e["name"], e["family"], *e.get("aliases", [])]
            normed = [_norm(f) for f in fields]
            joined = " ".join(normed)
            score = 0
            if any(q == f for f in normed):
                score += 10
            elif any(q in f for f in normed):
                score += 5
            score += sum(1 for t in tokens if t in joined)
            if score:
                hit = brief(e)
                hit["aliases"] = e.get("aliases", [])
                hit["score"] = score
                hits.append(hit)
    hits.sort(key=lambda h: (-h["score"], h["id"]))
    out({"ok": True, "query": a.query, "count": len(hits), "styles": hits[: a.limit]})


def cmd_show(a, cats) -> None:
    out({"ok": True, "styles": [find(cats, i) for i in a.ids]})


def build_lock(visual: dict, edit: dict, notes: str, hook: str | None, palette: list[str] | None,
               refs: list[str], fx_preset: str | None = None,
               captions: dict | None = None) -> tuple[dict, list[str]]:
    warnings = []
    v = {f: visual[f] for f in LOCK_FIELDS["visual"] if f != "palette"}
    v["palette"] = palette or visual["palette_hint"]
    v = {f: v[f] for f in LOCK_FIELDS["visual"]}
    if "variants" in visual:
        v["variants"] = visual["variants"]
    ed = {f: edit[f] for f in LOCK_FIELDS["edit"]}
    if "animation_energy" in edit:
        ed["animation_energy"] = edit["animation_energy"]
    if hook:
        ed["hook"] = hook
        if hook not in HOOKS:
            warnings.append(f"hook '{hook}' is a custom hook, not one of {HOOKS}; edit reads it as written")
    if fx_preset:
        ed["fx_preset"] = fx_preset
    if captions:
        ed["captions"] = {**ed["captions"], **captions}
    if edit["id"] not in visual.get("default_edit_styles", []):
        warnings.append(f"{edit['id']} is not one of {visual['id']}'s default edit styles "
                        f"({', '.join(visual.get('default_edit_styles', []))}); fine if chosen on purpose")
    if not fx_preset and edit["fx_preset"] != visual["default_fx_preset"]:
        warnings.append(f"fx preset follows the edit style ({edit['fx_preset']}); the visual style's default is "
                        f"{visual['default_fx_preset']}; pick one with --fx-preset")
    lock = {"visual": v, "edit": ed, "custom_notes": notes or "", "references": refs}
    return lock, warnings


def cmd_lock(a, cats) -> None:
    visual = resolve(cats, a.visual, "visual")
    edit = resolve(cats, a.edit, "edit")
    palette = None
    if a.palette:
        palette = [c.strip() for c in a.palette.split(",") if c.strip()]
        bad = [c for c in palette if not HEX.fullmatch(c)]
        if bad:
            raise Fail(f"--palette takes #RRGGBB colours; not valid: {bad}")
    if a.hook is not None and not a.hook.strip():
        raise Fail("--hook must not be empty")
    if a.fx_preset and a.fx_preset not in FX_PRESETS:
        raise Fail(f"--fx-preset must be one of {FX_PRESETS}")
    project = Path(a.project) if a.project else None
    refs = []
    for r in a.ref or []:
        rp = Path(r)
        if project:
            try:
                r = rp.resolve().relative_to(project.resolve()).as_posix()
            except ValueError:
                pass
        refs.append(r)
    captions = {}
    for key, val in (("style", a.captions), ("position", a.caption_position)):
        if val is not None:
            if not val.strip():
                raise Fail(f"--{'captions' if key == 'style' else 'caption-position'} must not be empty")
            captions[key] = val.strip()
    if a.caption_component is not None:
        try:
            comp = json.loads(a.caption_component)
        except ValueError as exc:
            raise Fail(f"--caption-component is not JSON: {exc}")
        if not isinstance(comp, dict):
            raise Fail("--caption-component must be a JSON object")
        captions["component"] = {k: comp.get(k) for k in COMPONENT_KEYS}
    lock, warnings = build_lock(visual, edit, a.notes, a.hook, palette, refs, a.fx_preset, captions or None)
    known = {e["captions"]["style"] for e in cats["edit"].values()}
    if a.captions and a.captions.strip() not in known:
        warnings.append(f"caption style '{a.captions.strip()}' is not one the edit catalog uses "
                        f"({', '.join(sorted(known))}); fine if chosen on purpose")
    problems = check_lock(lock)
    if problems:
        raise Fail("built lock failed validation: " + "; ".join(problems))
    sources = {"visual": visual["source"], "edit": edit["source"]}
    if not project:
        out({"ok": True, "written": False, "sources": sources, "warnings": warnings, "lock": lock})
    if not (project / "production.json").exists():
        raise Fail(f"{project} is not a project folder (no production.json)")
    reasons, profile = style_gate(project)
    if reasons:
        out({"ok": False, "written": False, "blocked": True, "reasons": reasons}, 1)
    if profile and profile not in edit.get("fits_profiles", []):
        warnings.append(f"{edit['id']} does not list the project's profile {profile} in fits_profiles "
                        f"({', '.join(edit.get('fits_profiles', []))}); fine if chosen on purpose")
    dest = project / "style" / "style-lock.json"
    replaced = dest.exists()
    write_atomic(dest, lock)
    out({"ok": True, "written": True, "lock": str(dest), "replaced": replaced, "visual": visual["id"],
         "edit": edit["id"], "sources": sources, "warnings": warnings})


def style_gate(project: Path) -> tuple[list[str], str | None]:
    """Reasons the style lock may not be written now, and the project's profile."""
    sys.path.insert(0, str(HERE))
    import production  # bundled beside this script

    try:
        data = production.load(project)
    except production.Fail as exc:
        raise Fail(str(exc))
    if data.get("stages", {}).get("style", {}).get("status") == "approved":
        return ["style is approved; run `production.py reopen style` before changing the lock, so the stages "
                "built on it are marked stale"], data.get("profile")
    return production.gate_reasons(project, data, "style"), data.get("profile")


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


# ---------- palette ----------

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_SAMPLES = 20000
PNG_SIGNATURE = bytes([137, 80, 78, 71, 13, 10, 26, 10])


def png_stdlib(path: Path) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Decode an 8-bit, non-interlaced PNG to RGBA pixels with the standard library."""
    data = path.read_bytes()
    if data[:8] != PNG_SIGNATURE:
        raise Fail(f"{path}: without Pillow only PNG images can be read; run through `uv run` so Pillow is "
                   "installed, or convert the reference to PNG")
    pos, idat, plte, trns, ihdr = 8, [], b"", b"", None
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind, chunk = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"PLTE":
            plte = chunk
        elif kind == b"tRNS":
            trns = chunk
        elif kind == b"IDAT":
            idat.append(chunk)
        elif kind == b"IEND":
            break
    if not ihdr:
        raise Fail(f"{path}: not a readable PNG (no IHDR chunk)")
    w, h, depth, color, _, _, interlace = ihdr
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
    if depth != 8 or interlace or channels is None:
        raise Fail(f"{path}: without Pillow only 8-bit, non-interlaced PNGs can be read")
    raw = zlib.decompress(b"".join(idat))
    stride = w * channels
    prev = bytearray(stride)
    pixels: list[tuple[int, int, int, int]] = []
    i = 0
    for _ in range(h):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if f:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                up = prev[x]
                if f == 1:
                    pred = left
                elif f == 2:
                    pred = up
                elif f == 3:
                    pred = (left + up) >> 1
                else:
                    ul = prev[x - channels] if x >= channels else 0
                    pa, pb, pc = abs(up - ul), abs(left - ul), abs(left + up - 2 * ul)
                    pred = left if pa <= pb and pa <= pc else up if pb <= pc else ul
                line[x] = (line[x] + pred) & 0xFF
        for x in range(0, stride, channels):
            px = line[x:x + channels]
            if color == 6:
                pixels.append((px[0], px[1], px[2], px[3]))
            elif color == 2:
                pixels.append((px[0], px[1], px[2], 255))
            elif color == 0:
                pixels.append((px[0], px[0], px[0], 255))
            elif color == 4:
                pixels.append((px[0], px[0], px[0], px[1]))
            else:
                k = px[0]
                rgb = plte[3 * k:3 * k + 3] or bytes(3)
                pixels.append((rgb[0], rgb[1], rgb[2], trns[k] if k < len(trns) else 255))
        prev = line
    return w, h, pixels


def decode(path: Path) -> tuple[int, int, list[tuple[int, int, int, int]], str]:
    try:
        from PIL import Image
    except ImportError:
        return (*png_stdlib(path), "stdlib")
    with Image.open(path) as im:
        rgba = im.convert("RGBA")
        data = rgba.get_flattened_data() if hasattr(rgba, "get_flattened_data") else rgba.getdata()
        return rgba.width, rgba.height, [tuple(p) for p in data], "pillow"


def sample(w: int, h: int, pixels: list, limit: int = MAX_SAMPLES) -> list[tuple[int, int, int]]:
    step = max(1, int(((w * h) / limit) ** 0.5))
    return [pixels[y * w + x][:3] for y in range(0, h, step) for x in range(0, w, step)
            if pixels[y * w + x][3] >= 128]


def median_cut(pixels: list[tuple[int, int, int]], n: int) -> list[tuple[str, float]]:
    """The n dominant colours as (#RRGGBB, share of pixels), most common first."""
    boxes = [pixels]
    while len(boxes) < n:
        best = None
        for bi, box in enumerate(boxes):
            ranges = [max(p[c] for p in box) - min(p[c] for p in box) for c in range(3)]
            r = max(ranges)
            if r and (best is None or r * len(box) > best[0]):
                best = (r * len(box), bi, ranges.index(r))
        if best is None:
            break
        _, bi, c = best
        box = sorted(boxes.pop(bi), key=lambda p: (p[c], p))
        # split at the value change nearest the median, so one colour is never cut in two
        cuts = [i for i in range(1, len(box)) if box[i][c] != box[i - 1][c]]
        mid = min(cuts, key=lambda i: (abs(i - len(box) / 2), i))
        boxes += [box[:mid], box[mid:]]
    centres = [tuple(sum(p[c] for p in box) / len(box) for c in range(3)) for box in boxes]
    for _ in range(3):  # a few k-means passes refine the median-cut centres
        groups: list[list] = [[] for _ in centres]
        for p in pixels:
            k = min(range(len(centres)), key=lambda j: sum((p[c] - centres[j][c]) ** 2 for c in range(3)))
            groups[k].append(p)
        centres = [tuple(sum(p[c] for p in g) / len(g) for c in range(3)) if g else centres[j]
                   for j, g in enumerate(groups)]
        boxes = groups
    found: dict[str, int] = {}
    for centre, box in zip(centres, boxes):
        if not box:
            continue
        hexc = "#{:02X}{:02X}{:02X}".format(*(round(v) for v in centre))
        found[hexc] = found.get(hexc, 0) + len(box)
    return sorted(((k, round(v / len(pixels), 3)) for k, v in found.items()), key=lambda kv: (-kv[1], kv[0]))


def cmd_palette(a, cats) -> None:
    if not 1 <= a.n <= 16:
        raise Fail("--n must be between 1 and 16")
    files: list[Path] = []
    for item in a.images:
        path = Path(item)
        if path.is_dir():
            files += sorted(f for f in path.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES)
        elif path.is_file():
            files.append(path)
        else:
            raise Fail(f"image not found: {path}")
    if not files:
        raise Fail("no images found")
    pixels, decoders = [], set()
    for f in files:
        w, h, px, decoder = decode(f)
        decoders.add(decoder)
        pixels += sample(w, h, px, max(1, MAX_SAMPLES // len(files)))
    if not pixels:
        raise Fail("the images have no opaque pixels")
    colours = median_cut(pixels, a.n)
    palette = [c for c, _ in colours]
    out({"ok": True, "images": [str(f) for f in files], "decoder": ",".join(sorted(decoders)),
         "palette": palette, "shares": dict(colours), "palette_arg": ",".join(palette)})


UNDRAWABLE_FAMILIES = ("live-action", "ai-native")
CODED_KINDS = ("card", "module")  # reference kinds a coded project rebuilds in code (footage needs stock)


def drawable_problems(lock: dict) -> list[str]:
    """With coded images the look must be one code can draw: the visual's reference is a coded card or a module
    (canvas or three.js code), or, with no reference to read, its family is not photographic or generative."""
    visual = lock.get("visual") if isinstance(lock.get("visual"), dict) else {}
    vid, family = visual.get("id"), visual.get("family")
    path = catalog.locate(SKILL_ROOT.parent / "bikin-fx", "assets/references.json")
    kind = None
    if path:
        try:
            kind = ((json.loads(path.read_text(encoding="utf-8")).get("items") or {}).get("visual") or {}).get(vid, {}).get("kind")
        except (OSError, ValueError):
            kind = None
    if kind in CODED_KINDS or (kind is None and family not in UNDRAWABLE_FAMILIES):
        return []
    why = "its reference is footage, not a coded card or module" if kind else f"its family is {family}"
    return [f"providers.image is coded but the look {vid} cannot be drawn in code ({why}); pick a look with a "
            "coded card or module or ask the director to set an image provider (host, fal, kie, codex-cli or bikinmotion)"]


def cmd_validate(a, cats) -> None:
    path = Path(a.file)
    data = read_json(path)
    if not (isinstance(data, dict) and "visual" in data and "edit" in data):
        cats = load_catalogs(a.styles_dir)
    if isinstance(data, dict) and "styles" in data:
        what = f"{data.get('kind')} catalog"
        problems = check_catalog(data, set(cats["edit"]))
    elif isinstance(data, dict) and "visual" in data and "edit" in data:
        what = "style lock"
        problems = check_lock(data)
        if a.image_provider == "coded":
            problems += drawable_problems(data)
    elif isinstance(data, dict) and data.get("kind") in FIELDS:
        what = f"custom {data['kind']} style"
        problems = check_entry(data["kind"], data, path.name)
        if data["kind"] == "visual" and not problems:
            problems = [f"default_edit_styles names unknown edit style '{x}'"
                        for x in data["default_edit_styles"] if x not in cats["edit"]]
    else:
        what = "unknown"
        problems = ['not a catalog ({"kind", "styles"}), a lock ({"visual", "edit"}) or a custom entry '
                    '(an entry with "kind")']
    out({"ok": not problems, "file": str(path), "type": what, "problems": problems}, 0 if not problems else 1)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="styles.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--styles-dir", help="folder of saved custom entries, usually {projects-folder}/_styles")
    p.add_argument("--project", dest="store", help="the project whose stored catalog items (catalog.py put) to read")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list", help="id, name and family of every style")
    s.add_argument("--kind", choices=list(FIELDS))
    s.add_argument("--family", help=f"visual: {', '.join(FAMILIES['visual'])}; edit: {', '.join(FAMILIES['edit'])}")
    s = sub.add_parser("search", help="match id, name, aliases and family")
    s.add_argument("query")
    s.add_argument("--kind", choices=list(FIELDS))
    s.add_argument("--limit", type=int, default=10)
    s = sub.add_parser("show", help="full entries")
    s.add_argument("ids", nargs="+")
    s = sub.add_parser("lock", help="write {project}/style/style-lock.json (print it without --project)")
    s.add_argument("--visual", required=True, help="visual style id or custom entry JSON path")
    s.add_argument("--edit", required=True, help="edit style id or custom entry JSON path")
    s.add_argument("--project")
    s.add_argument("--notes", default="", help="project-specific direction carried in custom_notes")
    s.add_argument("--hook", help=f"override the edit style's hook: {', '.join(HOOKS)}, or a custom "
                   "hook sentence (kept with a warning)")
    s.add_argument("--fx-preset", help="override the edit style's fx preset")
    s.add_argument("--captions", help="override the edit style's caption style (e.g. karaoke-pop, word-pop, none)")
    s.add_argument("--caption-position", help="override the caption position: center, safe-center, lower-third, "
                   "upper-third, bottom-subtitle or none")
    s.add_argument("--caption-component", help='the caption style\'s fx effect as JSON {"effect", "engine", "ref"}, '
                   "from get_recipe captions/<style> (detail.effect) and effects/<effect> (detail.impl)")
    s.add_argument("--palette", help="override the palette, comma-separated #RRGGBB")
    s.add_argument("--ref", action="append", help="reference image path; repeatable")
    s = sub.add_parser("validate", help="check a catalog, custom entry or lock; exit 1 when it fails")
    s.add_argument("file")
    s.add_argument("--image-provider", help="the project's providers.image; coded checks the look is drawable")
    s = sub.add_parser("palette", help="dominant #RRGGBB colours of reference images, for --palette")
    s.add_argument("images", nargs="+", help="image files or folders of images")
    s.add_argument("--n", type=int, default=5, help="how many colours (default 5)")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    catalog.use_project(a.store or getattr(a, "project", None))
    try:
        cats = load_catalogs(a.styles_dir) if a.cmd not in ("palette", "validate") else {}
        {"list": cmd_list, "search": cmd_search, "show": cmd_show, "lock": cmd_lock,
         "validate": cmd_validate, "palette": cmd_palette}[a.cmd](a, cats)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "blocked" or "invalid"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
