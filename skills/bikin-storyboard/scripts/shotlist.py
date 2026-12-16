#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10"]
# ///
"""Validate, summarise and render the shot list of a bikinmotion project.

Reads {project}/board/shotlist.json, plus production.json (aspect,
target_seconds, bible stage), style/style-lock.json (edit.avg_shot_seconds)
and bible/refs.json when present. Pillow is needed by `contact` only.

Subcommands:
  validate     --project DIR [--max-clip 10] [--no-frames]
  summary      --project DIR
  render-board --project DIR      writes board/board.md
  from-composition --project DIR [--composition edit/hyperframes] [--grid board/beats.json]
               [--dest board/shotlist.json] [--no-timeline]
                                  the shot list of a coded project read back from its
                                  composition: `npx hyperframes timeline --json` gives each
                                  lane-0 clip's start and duration (fallback, or --no-timeline:
                                  the clip's data-start/data-duration in index.html); the clip's
                                  data-shot and data-scene name the shot (else its id, "v-"
                                  stripped, and the id's part before "-shNN"). Shots come out in
                                  time order as {id, scene, start, duration, frame:
                                  board/frames/<id>.png, source: "composition", notes}; fields
                                  an existing shot list already has for that id (action, type,
                                  camera, dialogue, ...) are kept, and a clip's data-recipes
                                  ("shots/camera/x effects/y") becomes the shot's recipes. With --grid, notes start with
                                  the cut's beat and bar.beat: give `footage.py grid build` output
                                  for a track played whole, or `footage.py grid join` output (its
                                  video-beat map) for a track joined from blocks
  contact      --project DIR [--frames board/frames] [--cols 6] [--width 320] [--dest board/contact.jpg]
                                  one contact sheet of the frames in shot order, each tile
                                  labelled with the shot id and its seconds; missing frames are
                                  grey tiles and listed in `missing`

Composition shots ("source": "composition"): several shots share one coded
composition (edit/hyperframes/index.html), so they need no generate block,
type or camera; validate accepts them on a coded project only (production.json
"source": "coded", providers.video "coded", or the shot list's own
"source": "coded"/"composition") and checks the composition exists, the frame
exists (coded.py frames) and the shots do not overlap.

validate errors (exit 1, listed on stdout):
  - schema: aspect, fps, shots; per shot id (lowercase, digits, hyphens; unique),
    scene, duration > 0, action; generated shots also need type, camera, frame
    and generate.mode; paid modes (image-to-video, reference-to-video,
    text-to-video) also need motion_prompt and generate.seconds
  - generate.mode one of image-to-video, text-to-video, reference-to-video,
    still (held frame, no generation), rig (plate and cutouts animated in the
    edit, no generation) or coded (an HTML/SVG/three.js fragment at "code",
    board/code/<id>.html, placed in the clip by the edit; its frame is a
    coded.py snapshot; no generation)
  - frame_mode one of composite, edit, generate; image_prompt needed for edit
    and generate frames
  - composite and edit frames: plate, view and layers as layers.py compose reads
    them, with the plate and every cutout on disk (layers.check_shot); a rig
    shot must be composite
  - a paid shot or its generate.seconds over --max-clip; generate.seconds under
    the shot's duration (the clip would not fill its slot)
  - "generate": null without a "source"; a source file that does not exist;
    "generate": null on a composite shot (its motion mode is rig or still)
  - durations summing outside target_seconds +/-10%
  - shot list aspect differing from the project aspect
  - characters, location, props or wardrobe variants missing from
    bible/refs.json while the bible stage is on (warnings when it is off)
  - a wardrobe key that is not on screen in the shot
  - frames missing on disk for generated shots (skip with --no-frames)
  - coded and composition shots: no "recipes" (the catalog items the shot is built
    from, "section/id", one or a list; or "none" with a "recipe_reason"); a recipe
    the project has not stored (get_recipe, then catalog.py put); one fragment
    structure under 4 or more shots and over a third of the coded shots (the
    slide-deck film)
  - rig and coded shots with characters on screen 1.5 s or longer: no "acting" (beats
    {who, do, at}; `do` one of enter, exit, walk, hop, bounce, take, nod, shake, lean,
    gesture, turn, slump, shiver, laugh, pose, rest; or "none" with an "acting_reason");
    a beat naming someone off screen or a second outside the shot
  - rig shots of 3 s or longer: no "ambient" ({do, what?, at?}; `do` one of drift,
    flicker, motes, rays, steam, sway, float, scroll, pulse; or "none" with an
    "ambient_reason")
validate warnings: mean shot length far from edit.avg_shot_seconds, a frame
path other than board/frames/<id>.png, no endpoint_hint on a paid shot, a
footage range whose length differs from the shot duration, a fresh-generated
frame showing a character in a location that has plates in refs.json, plate
or layers on a shot whose frame_mode is not composite or edit, a plate from
another location than the shot's, a layer whose entity is not on screen. For
coded shots also: a shot recipe leading more than one shot, more than half the
coded shots hand-built, three or more shots on one fragment structure, a shot
under half the length its recipe was tuned for.

Composite fields (see layers.py --help): "frame_mode", "plate": "LOC/NAME",
"view": {cx, cy, zoom >= 1, blur}, "grade", "layers": [{asset, x, y, h, flip,
shadow, contact}], coordinates as fractions of the frame.

Recipes: a coded shot's "recipes" names catalog items as the project stores them,
{project}/catalog/<section>/<id>.json ("effects/kinetic-slam",
"shots/camera/cursor-guided-tour", "visual/kinetic-typography"); under
PAW_VID_CATALOG=local the suite repo's own catalog answers instead.

Optional shot fields beyond the plan schema: "wardrobe": {entity: variant},
where entity is any on-screen character, location or prop id and variant one
of its refs.json `variants` ({"mira": "raincoat", "attic": "night"}).
Draft frames live at board/drafts/<id>.png; they count for the board, not
for validate.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

PAID_MODES = {"image-to-video", "text-to-video", "reference-to-video"}
FREE_MODES = {"still", "rig", "coded"}
MODES = PAID_MODES | FREE_MODES
FRAME_MODES = {"composite", "edit", "generate"}
HERE = Path(__file__).resolve().parent
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
TOLERANCE = 0.10
COMPOSITION = "composition"
COMPOSITION_DIR = Path("edit") / "hyperframes"
TIMELINE_TIMEOUT = 120
NO_RECIPE = "none"
SAME_STRUCTURE = 0.85  # two fragments whose element skeletons match this closely are one layout
REPEAT_WARN, REPEAT_FAIL, REPEAT_FAIL_SHARE = 3, 4, 1 / 3
RECIPE_ROOM = 0.5  # a shot under this share of its recipe's tuned duration cannot hold the recipe

sys.path.insert(0, str(HERE))
import catalog  # noqa: E402


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def read_json(path: Path, required: bool = False):
    if not path.is_file():
        if required:
            raise Fail(f"missing {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


class Project:
    def __init__(self, root: str):
        self.root = Path(root)
        self.board = read_json(self.root / "board" / "shotlist.json", required=True)
        if not isinstance(self.board, dict):
            raise Fail("shotlist.json must be a JSON object")
        self.manifest = read_json(self.root / "production.json") or {}
        self.style = read_json(self.root / "style" / "style-lock.json") or {}
        self.refs = read_json(self.root / "bible" / "refs.json")
        shots = self.board.get("shots")
        self.shots = [s for s in shots if isinstance(s, dict)] if isinstance(shots, list) else []

    @property
    def bible_on(self) -> bool:
        status = self.manifest.get("stages", {}).get("bible", {}).get("status")
        return status not in (None, "off", "skipped")

    @property
    def coded(self) -> bool:
        """A coded project: its shots are drawn in one composition, nothing is generated."""
        providers = self.manifest.get("providers") if isinstance(self.manifest.get("providers"), dict) else {}
        return (self.manifest.get("source") == "coded" or providers.get("video") == "coded"
                or self.board.get("source") in ("coded", COMPOSITION))

    def path(self, rel: str) -> Path:
        return self.root / rel


def is_generated(shot: dict) -> bool:
    return shot.get("generate") is not None


def is_composition(shot: dict) -> bool:
    return shot.get("source") == COMPOSITION


def num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def text(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def listed(v) -> list:
    return v if isinstance(v, list) else []


def write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=path.suffix)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    os.replace(tmp, path)


def layer_problems(root: Path, shot: dict) -> list[str]:
    """Plate and cutout problems as `layers.py compose --check` reports them."""
    layers = shot.get("layers")
    if layers is not None and not (isinstance(layers, list) and all(isinstance(x, dict) for x in layers)):
        return ["layers must be a list of objects"]
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    from layers import check_shot  # stdlib-only at import; Pillow loads only to draw
    try:
        return check_shot(root, shot)
    except Exception as exc:  # layers.Fail on a malformed reference
        return [str(exc)]


def view_problems(view) -> list[str]:
    if view is None:
        return []
    if not isinstance(view, dict):
        return ["view must be an object {cx, cy, zoom, blur}"]
    problems = []
    for f in ("cx", "cy"):
        if f in view and not (num(view[f]) and 0 <= view[f] <= 1):
            problems.append(f"view.{f} is a fraction of the plate, 0..1")
    if "zoom" in view and not (num(view["zoom"]) and view["zoom"] >= 1):
        problems.append("view.zoom must be >= 1 (a plate cannot be widened)")
    if "blur" in view and not (num(view["blur"]) and view["blur"] >= 0):
        problems.append("view.blur must be a number >= 0")
    return problems


def parse_source(src: str) -> tuple[str, float | None, float | None, bool]:
    """Split 'footage/source/clip.mp4#t=12.0,18.5' into path, start, end, parse_ok."""
    path, _, frag = src.partition("#")
    if not frag:
        return path, None, None, True
    m = re.fullmatch(r"t=([\d.]+)(?:,([\d.]+))?", frag)
    if not m:
        return path, None, None, False
    try:
        start = float(m.group(1))
        end = float(m.group(2)) if m.group(2) else None
    except ValueError:
        return path, None, None, False
    return path, start, end, True


def is_coded(shot: dict) -> bool:
    g = shot.get("generate")
    return is_composition(shot) or (isinstance(g, dict) and g.get("mode") == "coded")


def _local_catalog(section: str) -> list[dict]:
    """The suite repo's own items of one section, read only under PAW_VID_CATALOG=local."""
    skills = HERE.parent.parent
    if section == "effects":
        doc = catalog._json(skills / "bikin-fx" / "assets" / "effects.json")
    else:
        doc = catalog._json(skills / "bikin-style" / "assets" / "composer-catalog.json")
    return [i for i in doc.get(section) or [] if isinstance(i, dict)]


def recipe_item(p: Project, name: str) -> dict | None:
    """The catalog item behind a shot's recipe name (section/id): the project's stored one, else the repo's."""
    section, _, item_id = name.partition("/")
    if section not in catalog.SECTIONS or not item_id:
        return None
    try:
        item = catalog.stored(section, item_id, p.root)
    except catalog.Fail:
        return None
    if item is not None or not catalog.local():
        return item
    if section == "shots":
        return {"id": item_id} if (HERE.parent.parent / catalog.SHOTS_DIR / f"{item_id}.md").is_file() else None
    return next(({"id": item_id, "detail": i} for i in _local_catalog(section) if i.get("id") == item_id), None)


def recipe_seconds(p: Project, name: str) -> float | None:
    """The duration a shot recipe or effect was tuned for (its effects entry's impl.params.duration)."""
    section, _, item_id = name.partition("/")
    if section not in ("shots", "effects"):
        return None
    entry = recipe_item(p, f"effects/{item_id.rsplit('/', 1)[-1]}") or {}
    detail = entry.get("detail") if isinstance(entry.get("detail"), dict) else {}
    impl = detail.get("impl") if isinstance(detail.get("impl"), dict) else {}
    seconds = (impl.get("params") or {}).get("duration") if isinstance(impl.get("params"), dict) else None
    return float(seconds) if num(seconds) and seconds > 0 else None


class _Skeleton(HTMLParser):
    """A fragment's elements as depth:tag.classes, ids, text, style and script left out: its layout, not its copy."""
    VOID = {"img", "br", "hr", "input", "source", "track", "wbr", "meta", "link", "area", "col", "embed"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens: list[str] = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag not in ("style", "script"):
            classes = ".".join(sorted((dict(attrs).get("class") or "").split()))
            self.tokens.append(f"{self.depth}:{tag}.{classes}")
        if tag not in self.VOID:
            self.depth += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.depth -= 1

    def handle_endtag(self, tag):
        if tag not in self.VOID:
            self.depth = max(0, self.depth - 1)


def skeleton(path: Path) -> list[str] | None:
    """None when the fragment is missing or too small to judge (a lone canvas says nothing about its layout)."""
    if not path.is_file():
        return None
    parser = _Skeleton()
    parser.feed(path.read_text(encoding="utf-8-sig", errors="replace"))
    return parser.tokens if len(parser.tokens) >= 3 else None


def same_structure(shots: list[tuple[str, list[str]]]) -> list[list[str]]:
    """Shot ids grouped by fragment structure, groups of two or more, largest first."""
    groups: list[tuple[list[str], list[str]]] = []
    for sid, tokens in shots:
        for lead, ids in groups:
            if difflib.SequenceMatcher(None, lead, tokens, autojunk=False).ratio() >= SAME_STRUCTURE:
                ids.append(sid)
                break
        else:
            groups.append((tokens, [sid]))
    return sorted((ids for _, ids in groups if len(ids) > 1), key=len, reverse=True)


# The acting and ambient vocabulary bikin-edit's motion.py builds from (tests/test_contracts.py keeps them equal).
ACTING_MOVES = ("enter", "exit", "walk", "hop", "bounce", "take", "nod", "shake", "lean", "gesture", "turn",
                "slump", "shiver", "laugh", "pose", "rest")
AMBIENT_MOVES = ("drift", "flicker", "motes", "rays", "steam", "sway", "float", "scroll", "pulse")
ACT_MIN_SHOT, ACT_EVERY, AMBIENT_MIN_SHOT = 1.5, 4.0, 3.0


def is_rig(shot: dict) -> bool:
    g = shot.get("generate")
    return isinstance(g, dict) and g.get("mode") == "rig"


def acting_checks(p: Project, err, warn) -> None:
    """Rig and coded shots with a cast say what the cast does, as data the edit animates from: a shot list
    whose characters only stand in their board pose is the stiff film."""
    acted, waived = 0, 0
    for s in p.shots:
        if not (text(s.get("id")) and (is_rig(s) or is_coded(s))):
            continue
        sid, dur = s["id"], s.get("duration") if num(s.get("duration")) else 0
        cast = [c for c in listed(s.get("characters")) if text(c)]
        for layer in listed(s.get("layers")):
            ent = str(layer.get("asset", "")).split("/", 1)[0] if isinstance(layer, dict) else ""
            if ent and (p.root / "bible" / "characters" / ent).is_dir() and ent not in cast:
                cast.append(ent)
        acting, ambient = s.get("acting"), s.get("ambient")
        if acting == "none":
            waived += 1
            if not text(s.get("acting_reason")):
                err(sid, "acting_reason", "\"acting\": \"none\" needs \"acting_reason\": why nobody moves here")
        elif isinstance(acting, list) and acting:
            acted += 1
            starts = []
            for i, b in enumerate(acting):
                if not isinstance(b, dict):
                    err(sid, "acting", f"acting[{i}] must be an object {{who, do, at}}")
                    continue
                if b.get("do") not in ACTING_MOVES:
                    err(sid, "acting", f"acting[{i}].do '{b.get('do')}' is not a move; one of: "
                                       f"{', '.join(ACTING_MOVES)}")
                who = str(b.get("who") or "").split("#")[0]
                if not who or (cast and who not in cast):
                    err(sid, "acting", f"acting[{i}].who '{who}' is not on screen in this shot "
                                       f"({', '.join(cast) or 'no characters listed'})")
                if not num(b.get("at")) or b["at"] < 0 or (dur and b["at"] >= dur):
                    err(sid, "acting", f"acting[{i}].at must be a second inside the shot (0 to {dur:g})")
                else:
                    starts.append((who, b["at"]))
                if b.get("do") == "pose" and not text(b.get("pose")):
                    err(sid, "acting", f"acting[{i}]: a pose beat names the cutout to swap to in \"pose\"")
                if b.get("do") == "walk" and not (isinstance(b.get("to"), dict) or num(b.get("dx"))):
                    err(sid, "acting", f"acting[{i}]: a walk needs \"to\": {{\"x\": ...}} or \"dx\" (frame fractions)")
            for c in cast:
                if dur >= ACT_MIN_SHOT and not any(w == c for w, _ in starts):
                    warn(sid, "acting", f"'{c}' is on screen {dur:g} s without a beat; even a listener nods, leans "
                                        "or reacts")
                elif dur > ACT_EVERY * 1.5 and sum(1 for w, _ in starts if w == c) < dur // ACT_EVERY:
                    warn(sid, "acting", f"'{c}' has one beat in {dur:g} s; a hold past {ACT_EVERY:g} s reads as a "
                                        "cardboard stand")
        elif cast and dur >= ACT_MIN_SHOT:
            err(sid, "acting", f"{', '.join(cast)} on screen for {dur:g} s with no \"acting\": list what each "
                               "does as beats {who, do, at} (moves: " + ", ".join(ACTING_MOVES) + "), or "
                               "\"acting\": \"none\" with an \"acting_reason\"")
        if is_rig(s):
            if ambient == "none":
                if not text(s.get("ambient_reason")):
                    err(sid, "ambient_reason", "\"ambient\": \"none\" needs \"ambient_reason\"")
            elif isinstance(ambient, list) and ambient:
                for i, b in enumerate(ambient):
                    if not isinstance(b, dict) or b.get("do") not in AMBIENT_MOVES:
                        err(sid, "ambient", f"ambient[{i}].do must be one of: {', '.join(AMBIENT_MOVES)}")
                    elif b["do"] in ("sway", "float", "scroll") and not text(b.get("what")):
                        err(sid, "ambient", f"ambient[{i}]: {b['do']} names what moves in \"what\" (a layer's "
                                            "asset, or #group of an SVG plate)")
                    elif b["do"] in ("flicker", "steam", "pulse") and not (
                            isinstance(b.get("at"), dict) and num(b["at"].get("x")) and num(b["at"].get("y"))):
                        err(sid, "ambient", f"ambient[{i}]: {b['do']} needs \"at\": {{\"x\", \"y\"}} (frame fractions)")
            elif dur >= AMBIENT_MIN_SHOT:
                err(sid, "ambient", f"a {dur:g} s shot on a plate with no \"ambient\": name what moves in the "
                                    "place (" + ", ".join(AMBIENT_MOVES) + "), or \"ambient\": \"none\" with an "
                                    "\"ambient_reason\"")
    if acted + waived >= 4 and waived > acted:
        warn(None, "acting", f"{waived} of {acted + waived} character shots have \"acting\": \"none\"; a cast "
                             "that rarely acts is the stiff film")


def coded_shot_checks(p: Project, err, warn) -> None:
    """Coded shots are built from the catalog's recipes: each names the ones it adapts, and no layout carries the film."""
    coded = [s for s in p.shots if is_coded(s) and text(s.get("id"))]
    if not coded:
        return
    leads: dict[str, list[str]] = {}
    hand_built = []
    for s in coded:
        sid, raw = s["id"], s.get("recipes")
        names = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        names = [n.strip() for n in names if text(n)]
        if not names:
            err(sid, "recipes", "a coded shot names the catalog recipes it is built from: \"recipes\": "
                                "[\"<section>/<id>\", ...] from the project's stored items (`catalog.py recipes "
                                "--stage board`) or the bikinmotion list_recipes tool (effects and shots hold the "
                                "motion), or \"recipes\": \"none\" with a \"recipe_reason\"")
            continue
        if names == [NO_RECIPE]:
            hand_built.append(sid)
            if not text(s.get("recipe_reason")):
                err(sid, "recipe_reason", "\"recipes\": \"none\" needs \"recipe_reason\": what was searched for "
                                          "in the catalog and why nothing fits this shot")
            continue
        for name in names:
            if recipe_item(p, name) is None:
                section, _, item_id = name.partition("/")
                hint = (catalog.fetch_hint(section, item_id, p.root) if section in catalog.SECTIONS and item_id
                        else "write it as <section>/<id>, the item's path under catalog/")
                err(sid, "recipes", f"recipe '{name}' is not in the project: {hint}")
                continue
            if name.startswith("shots/"):
                leads.setdefault(name, []).append(sid)
            tuned = recipe_seconds(p, name)
            if tuned and num(s.get("duration")) and 0 < s["duration"] < tuned * RECIPE_ROOM:
                warn(sid, "duration", f"{s['duration']:g} s for {name}, tuned at {tuned:g} s: its holds and arc do "
                                      "not survive at under half that, so give the shot more time or another recipe; a recipe made of repeated "
                                      "units may keep fewer of them at full length, said in the shot's notes")
    for name, ids in leads.items():
        if len(ids) > 1:
            warn(None, "recipes", f"{name} leads {len(ids)} shots ({', '.join(ids)}); a set-piece leads once per "
                                  "film, so fold them into one shot or give each its own recipe")
    if len(hand_built) > len(coded) / 2:
        warn(None, "recipes", f"{len(hand_built)} of {len(coded)} coded shots are hand-built (recipes none); a recipe "
                              "carries motion tuned in review, which a shot built from scratch lacks")

    fragments = [(s["id"], sk) for s in coded if text(s.get("code"))
                 for sk in [skeleton(p.path(s["code"]))] if sk]
    for ids in same_structure(fragments):
        said = (f"{len(ids)} of {len(coded)} coded shots are built on one fragment structure ({', '.join(ids)}); one "
                "layout repeated across a film reads as a slide deck, so build each from its own recipe or merge "
                "the ones that are one idea into one shot")
        if len(ids) >= REPEAT_FAIL and len(ids) > len(coded) * REPEAT_FAIL_SHARE:
            err(None, "layout", said)
        elif len(ids) >= REPEAT_WARN:
            warn(None, "layout", said)


def validate(p: Project, max_clip: float, check_frames: bool) -> tuple[list, list]:
    errors: list[dict] = []
    warnings: list[dict] = []

    def err(shot, field, msg):
        errors.append({"shot": shot, "field": field, "message": msg})

    def warn(shot, field, msg):
        warnings.append({"shot": shot, "field": field, "message": msg})

    b = p.board
    if not text(b.get("aspect")):
        err(None, "aspect", "shot list needs an aspect such as \"9:16\"")
    elif p.manifest.get("aspect") and b["aspect"] != p.manifest["aspect"]:
        err(None, "aspect", f"shot list aspect {b['aspect']} differs from project aspect {p.manifest['aspect']}; "
                            "frames must compose at the project aspect")
    if not num(b.get("fps")):
        err(None, "fps", "shot list needs fps")
    if not isinstance(b.get("shots"), list) or not p.shots:
        err(None, "shots", "shot list has no shots")

    refs = p.refs if isinstance(p.refs, dict) else None
    ref_issue = err if p.bible_on else warn
    if p.bible_on and refs is None:
        err(None, "refs", "the bible stage is on but bible/refs.json is missing; run the bible's refs.py sync")

    seen: set[str] = set()
    for i, s in enumerate(p.shots):
        sid = s.get("id") if text(s.get("id")) else f"#{i + 1}"
        if not text(s.get("id")):
            err(sid, "id", "shot has no id")
        elif not ID_RE.fullmatch(s["id"]):
            err(sid, "id", "id must be lowercase letters, digits and hyphens (it names files)")
        elif s["id"] in seen:
            err(sid, "id", "duplicate id")
        seen.add(sid)
        if not text(s.get("scene")):
            err(sid, "scene", "shot has no scene")
        dur = s.get("duration")
        if not num(dur) or dur <= 0:
            err(sid, "duration", "duration must be a number of seconds > 0")
            dur = None
        if is_composition(s):
            if not p.coded:
                err(sid, "source", "\"source\": \"composition\" is for coded projects (production.json "
                                   "\"source\": \"coded\"); this project generates or edits footage")
            if not text(s.get("action")):
                warn(sid, "action", "no action; describe what the shot shows for the board")
            if "start" in s and not (num(s.get("start")) and s["start"] >= 0):
                err(sid, "start", "start must be seconds >= 0 on the composition's timeline")
            if is_generated(s):
                err(sid, "generate", "a composition shot is drawn in the composition; it has no generate block")
            comp = s.get("composition") or b.get("composition") or (COMPOSITION_DIR / "index.html").as_posix()
            if not p.path(comp).is_file():
                err(sid, "source", f"composition {comp} does not exist; build it first (coded.py build)")
            frame = s.get("frame")
            if not text(frame):
                err(sid, "frame", f"composition shot needs \"frame\": \"board/frames/{sid}.png\" (coded.py frames)")
            else:
                if frame != f"board/frames/{sid}.png":
                    warn(sid, "frame", f"frame is {frame}; downstream expects board/frames/{sid}.png")
                if check_frames and not p.path(frame).is_file():
                    err(sid, "frame", f"frame {frame} does not exist; run coded.py frames")
            continue
        if not text(s.get("action")):
            err(sid, "action", "shot has no action")
        for field in ("characters", "props", "audio_cues", "fx"):
            if field in s and not (isinstance(s[field], list) and all(isinstance(x, str) for x in s[field])):
                err(sid, field, f"{field} must be a list of strings")

        fmode = s.get("frame_mode")
        layered = any(k in s for k in ("plate", "layers", "view"))
        if fmode is not None and fmode not in FRAME_MODES:
            err(sid, "frame_mode", f"frame_mode must be one of {', '.join(sorted(FRAME_MODES))}")
        if fmode in ("composite", "edit"):
            for problem in layer_problems(p.root, s) + view_problems(s.get("view")):
                err(sid, "layers" if problem.startswith("layer") else "plate", problem)
            plate_loc = str(s.get("plate") or "").split("/", 1)[0]
            if plate_loc and text(s.get("location")) and plate_loc != s["location"]:
                warn(sid, "plate", f"plate is from '{plate_loc}' but the shot's location is '{s['location']}'")
            on_screen = set(listed(s.get("characters"))) | set(listed(s.get("props")))
            for layer in s["layers"] if isinstance(s.get("layers"), list) else []:
                ent = str(layer.get("asset") or "").split("/", 1)[0] if isinstance(layer, dict) else ""
                if ent and ent not in on_screen:
                    warn(sid, "layers", f"layer '{layer['asset']}' is not in the shot's characters or props")
        elif layered:
            warn(sid, "frame_mode", "plate/layers are set but frame_mode is not composite or edit; "
                                    "layers.py compose skips this shot")

        if is_generated(s):
            g = s["generate"]
            mode = g.get("mode") if isinstance(g, dict) else None
            paid = mode in PAID_MODES
            needed = ["type", "camera", "frame"] + (["motion_prompt"] if paid else [])
            if fmode in (None, "generate", "edit") and mode != "coded":
                needed.append("image_prompt")
            for field in needed:
                if not text(s.get(field)):
                    err(sid, field, f"generated shot needs {field}")
            if not isinstance(g, dict):
                err(sid, "generate", "generate must be an object or null")
            else:
                if mode not in MODES:
                    err(sid, "generate.mode", f"mode must be one of {', '.join(sorted(MODES))}")
                if mode == "rig" and fmode != "composite":
                    err(sid, "generate.mode", "a rig shot is animated from its plate and layers; "
                                              "it needs \"frame_mode\": \"composite\"")
                if mode == "coded":
                    code = s.get("code")
                    if not text(code):
                        err(sid, "code", "a coded shot needs \"code\": \"board/code/<id>.html\" (an HTML "
                                         "fragment the edit places in the shot's clip)")
                    elif not p.path(code).is_file():
                        err(sid, "code", f"code {code} does not exist")
                    elif code != f"board/code/{s.get('id')}.html":
                        warn(sid, "code", f"code is {code}; downstream expects board/code/{s.get('id')}.html")
                secs = g.get("seconds")
                if paid and (not num(secs) or secs <= 0):
                    err(sid, "generate.seconds", "generate.seconds must be a number > 0")
                elif paid:
                    if secs > max_clip:
                        err(sid, "generate.seconds", f"{secs} s clip exceeds the {max_clip:g} s clip limit")
                    if dur is not None and secs < dur:
                        err(sid, "generate.seconds", f"{secs} s clip is shorter than the {dur} s shot")
                if paid and not text(g.get("endpoint_hint")):
                    warn(sid, "generate.endpoint_hint", "no endpoint_hint; previz cannot price this shot")
            if paid and dur is not None and dur > max_clip:
                err(sid, "duration", f"{dur} s exceeds the {max_clip:g} s clip limit; split the beat into shots")
            if fmode in (None, "generate") and listed(s.get("characters")) and refs is not None:
                loc = (refs.get("locations") or {}).get(s.get("location")) if text(s.get("location")) else None
                if isinstance(loc, dict) and loc.get("plates"):
                    warn(sid, "frame_mode", f"location '{s['location']}' has plates; a fresh-generated frame "
                                            "drifts in layout, so composite it (generate is for inserts)")
            frame = s.get("frame")
            if text(frame):
                if text(s.get("id")) and frame != f"board/frames/{s['id']}.png":
                    warn(sid, "frame", f"frame is {frame}; downstream expects board/frames/{s['id']}.png")
                if check_frames and not p.path(frame).is_file():
                    hint = ("; run layers.py compose" if fmode == "composite"
                            else "; run coded.py snapshot on its code" if mode == "coded" else "")
                    err(sid, "frame", f"frame {frame} does not exist{hint}")
        elif fmode in ("composite", "edit") and not text(s.get("source")):
            err(sid, "generate", "\"generate\": null is for user footage; a composite shot animated from its "
                                 "layers is {\"mode\": \"rig\"}, a held frame {\"mode\": \"still\"}")
        else:
            src = s.get("source")
            if not text(src):
                err(sid, "source", "\"generate\": null needs a \"source\" pointing at user footage")
            else:
                path, start, end, ok = parse_source(src)
                if not p.path(path).is_file():
                    err(sid, "source", f"footage {path} does not exist")
                if not ok:
                    err(sid, "source", "time range must look like #t=12.0,18.5")
                elif start is not None and end is not None:
                    if end <= start:
                        err(sid, "source", "time range ends before it starts")
                    elif dur is not None and abs((end - start) - dur) > 0.05:
                        warn(sid, "source", f"range is {end - start:.2f} s but the shot is {dur} s")

        if refs is not None or p.bible_on:
            r = refs or {}
            chars = r.get("characters", {})
            for c in s.get("characters", []) if isinstance(s.get("characters"), list) else []:
                if c not in chars:
                    ref_issue(sid, "characters", f"character '{c}' is not in bible/refs.json")
            loc = s.get("location")
            if text(loc) and loc not in r.get("locations", {}):
                ref_issue(sid, "location", f"location '{loc}' is not in bible/refs.json")
            for pr in s.get("props", []) if isinstance(s.get("props"), list) else []:
                if pr not in r.get("props", {}):
                    ref_issue(sid, "props", f"prop '{pr}' is not in bible/refs.json")
        wardrobe = s.get("wardrobe")
        if wardrobe is not None:
            if not isinstance(wardrobe, dict):
                err(sid, "wardrobe", "wardrobe must map an on-screen entity id to its variant id")
            else:
                on_screen = {"characters": listed(s.get("characters")), "props": listed(s.get("props")),
                             "locations": [s["location"]] if text(s.get("location")) else []}
                for e, v in wardrobe.items():
                    kind = next((k for k, ids in on_screen.items() if e in ids), None)
                    if kind is None:
                        err(sid, "wardrobe", f"wardrobe names '{e}', which is not on screen in this shot")
                    elif refs is not None and e in (refs.get(kind) or {}):
                        if v not in ((refs[kind][e] or {}).get("variants") or {}):
                            ref_issue(sid, "wardrobe", f"'{e}' has no variant '{v}' in bible/refs.json")

    placed = sorted(((s["start"], s["start"] + s["duration"], s.get("id")) for s in p.shots
                     if is_composition(s) and num(s.get("start")) and num(s.get("duration"))), key=lambda x: x[0])
    for (s0, e0, a), (s1, _, b_) in zip(placed, placed[1:]):
        if s1 < e0 - 0.002:
            err(b_, "start", f"starts at {s1:g} s, inside {a} ({s0:g}-{e0:g} s); composition shots do not overlap")

    durations = [s["duration"] for s in p.shots if num(s.get("duration")) and s["duration"] > 0]
    total = sum(durations)
    target = p.manifest.get("target_seconds")
    if num(target) and target > 0 and p.shots:
        if abs(total - target) > TOLERANCE * target:
            err(None, "duration", f"shots sum to {total:g} s; target is {target:g} s (+/-{TOLERANCE:.0%}, "
                                  f"{target * (1 - TOLERANCE):g}-{target * (1 + TOLERANCE):g} s)")
    avg = (p.style.get("edit") or {}).get("avg_shot_seconds") if isinstance(p.style, dict) else None
    if num(avg) and avg > 0 and durations:
        mean = total / len(durations)
        if mean > 2 * avg or mean < avg / 2:
            warn(None, "duration", f"mean shot is {mean:.1f} s; the edit style averages {avg:g} s. "
                                   "Fine when the edit cuts inside generated shots; say so in their notes")
    coded_shot_checks(p, err, warn)
    acting_checks(p, err, warn)
    return errors, warnings


def frame_state(p: Project, s: dict) -> tuple[str | None, str]:
    """(image path relative to project, state) with state final|draft|footage|missing."""
    if text(s.get("frame")) and p.path(s["frame"]).is_file():
        return s["frame"], "final"
    if text(s.get("id")):
        draft = f"board/drafts/{s['id']}.png"
        if p.path(draft).is_file():
            return draft, "draft"
    if not is_generated(s) and not is_composition(s):
        return None, "footage"
    return None, "missing"


def cmd_validate(a) -> None:
    p = Project(a.project)
    errors, warnings = validate(p, a.max_clip, not a.no_frames)
    total = sum(s["duration"] for s in p.shots if num(s.get("duration")))
    out({"ok": not errors, "shots": len(p.shots), "total_seconds": round(total, 3),
         "target_seconds": p.manifest.get("target_seconds"), "bible_on": p.bible_on,
         "errors": errors, "warnings": warnings}, 0 if not errors else 1)


def cmd_summary(a) -> None:
    p = Project(a.project)
    scenes: dict[str, dict] = {}
    modes: dict[str, int] = {}
    frame_modes: dict[str, int] = {}
    by_endpoint: dict[str, float] = {}
    missing, drafts = [], []
    gen_secs = 0.0
    for s in p.shots:
        sc = scenes.setdefault(str(s.get("scene")), {"scene": str(s.get("scene")), "shots": 0, "seconds": 0.0,
                                                    "characters": [], "locations": []})
        sc["shots"] += 1
        if num(s.get("duration")):
            sc["seconds"] = round(sc["seconds"] + s["duration"], 3)
        for c in s.get("characters") or []:
            if c not in sc["characters"]:
                sc["characters"].append(c)
        if text(s.get("location")) and s["location"] not in sc["locations"]:
            sc["locations"].append(s["location"])
        g = s.get("generate")
        if isinstance(g, dict):
            modes[str(g.get("mode"))] = modes.get(str(g.get("mode")), 0) + 1
            fm = str(s.get("frame_mode") or ("coded" if g.get("mode") == "coded" else "generate"))
            frame_modes[fm] = frame_modes.get(fm, 0) + 1
            if num(g.get("seconds")) and g.get("mode") not in FREE_MODES:
                gen_secs += g["seconds"]
                hint = g.get("endpoint_hint") or "unspecified"
                by_endpoint[hint] = round(by_endpoint.get(hint, 0) + g["seconds"], 3)
        _, state = frame_state(p, s)
        if state == "missing":
            missing.append(s.get("id"))
        elif state == "draft":
            drafts.append(s.get("id"))
    total = sum(s["duration"] for s in p.shots if num(s.get("duration")))
    target = p.manifest.get("target_seconds")
    generated = sum(1 for s in p.shots if is_generated(s))
    composition = sum(1 for s in p.shots if is_composition(s))
    out({"ok": True, "shots": len(p.shots), "scenes": len(scenes), "generated": generated,
         "footage": len(p.shots) - generated - composition, "composition": composition, "modes": modes,
         "frame_modes": frame_modes, "total_seconds": round(total, 3),
         "target_seconds": target,
         "delta_pct": round(100 * (total - target) / target, 1) if num(target) and target else None,
         "generate_seconds": round(gen_secs, 3), "generate_seconds_by_endpoint": by_endpoint,
         "per_scene": list(scenes.values()), "missing_frames": missing, "draft_frames_only": drafts})


def cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        v = ", ".join(str(x) for x in v)
    return str(v).replace("|", "\\|").replace("\r", "").replace("\n", "<br>").strip()


def cmd_render(a) -> None:
    p = Project(a.project)
    board_dir = p.root / "board"
    title = p.manifest.get("title") or p.root.name
    total = sum(s["duration"] for s in p.shots if num(s.get("duration")))
    target = p.manifest.get("target_seconds")
    generated = sum(1 for s in p.shots if is_generated(s))
    composition = sum(1 for s in p.shots if is_composition(s))
    head = [f"{p.board.get('aspect', '?')}", f"{p.board.get('fps', '?')} fps", f"{len(p.shots)} shots",
            f"{total:g} s" + (f" of {target:g} s target" if num(target) else "")]
    if composition == len(p.shots):
        head.append("coded composition")
    elif generated != len(p.shots):
        head.append(f"{generated} generated, {len(p.shots) - generated - composition} footage"
                    + (f", {composition} composition" if composition else ""))
    lines = [f"# Storyboard: {title}", "", " · ".join(head), "",
             "Generated from board/shotlist.json by shotlist.py render-board; edit the shot list, not this file.",
             ""]
    current = object()
    for i, s in enumerate(p.shots):
        if s.get("scene") != current:
            current = s.get("scene")
            lines += [f"## {current}", "", "| Frame | Shot | Sec | Type · camera | Action | Dialogue / VO | Audio · FX |",
                      "|---|---|---|---|---|---|---|"]
        img, state = frame_state(p, s)
        if img:
            src = os.path.relpath(p.path(img), board_dir).replace(os.sep, "/")
            frame = f'<img src="{src}" width="160">' + (" draft" if state == "draft" else "")
        elif state == "footage":
            frame = f"footage: {cell(s.get('source'))}"
        else:
            frame = "no frame"
        if is_composition(s) and num(s.get("start")):
            frame += f"<br>at {s['start']:g} s"
        who = [*(s.get("characters") or []), *([s["location"]] if text(s.get("location")) else [])]
        shot = cell(s.get("id")) + (f"<br>{cell(who)}" if who else "")
        tc = " · ".join(x for x in (cell(s.get("type")), cell(s.get("camera"))) if x)
        spoken = []
        if text(s.get("dialogue")):
            spoken.append(cell(s["dialogue"]))
        if text(s.get("vo")):
            spoken.append("VO: " + cell(s["vo"]))
        audio = " · ".join(x for x in (cell(s.get("audio_cues")), cell(s.get("fx"))) if x)
        dur = f"{s['duration']:g}" if num(s.get("duration")) else "?"
        lines.append(f"| {frame} | {shot} | {dur} | {tc} | {cell(s.get('action'))} | {'<br>'.join(spoken)} | {audio} |")
        if i == len(p.shots) - 1 or p.shots[i + 1].get("scene") != current:
            lines.append("")
    path = board_dir / "board.md"
    write_atomic(path, "\n".join(lines).rstrip() + "\n")
    out({"ok": True, "board": str(path), "shots": len(p.shots)})


# ---------------------------------------------------------------- from-composition

class Clips(HTMLParser):
    """Lane-0 clips of a HyperFrames index.html: id, data-shot, data-scene, data-start, data-duration."""

    def __init__(self):
        super().__init__()
        self.root: dict | None = None
        self.clips: list[dict] = []

    def handle_starttag(self, tag, attrs):
        d = {k: v for k, v in attrs}
        if self.root is None and "data-composition-id" in d:
            self.root = d
            return
        if "data-track-index" in d or "data-shot" in d:
            self.clips.append({"tag": tag, **d})

    handle_startendtag = handle_starttag


def number(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def timeline_rows(comp_dir: Path) -> tuple[list[dict] | None, str]:
    """Lane-0, top-level rows from `npx hyperframes timeline --json`, or (None, why) when it cannot run."""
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
    rows = []
    for track in tracks:
        if not isinstance(track, dict) or track.get("kind") == "audio":
            continue  # audio tracks number their own lanes: the music on lane 12 reports trackIndex 0 there
        for row in track.get("rows") or []:
            if not isinstance(row, dict) or row.get("nested") or row.get("host"):
                continue
            if number(row.get("trackIndex")) != 0 or row.get("trackKind") == "audio":
                continue
            s0 = number(row.get("absStart"))
            s1 = number(row.get("absEnd"))
            if s0 is None:
                s0 = number(row.get("start"))
            if s1 is None and s0 is not None and number(row.get("duration")) is not None:
                s1 = s0 + number(row.get("duration"))
            if s0 is None or s1 is None:
                continue
            rows.append({"id": row.get("id"), "start": s0, "end": s1})
    return rows, "npx hyperframes timeline --json"


def shot_names(clip: dict) -> tuple[str | None, str | None]:
    """(shot id, scene) of a lane-0 clip from data-shot/data-scene, else its id and the id's -shNN prefix."""
    cid = clip.get("id") or ""
    sid = (clip.get("data-shot") or "").strip() or (cid[2:] if cid.startswith("v-") else cid) or None
    scene = (clip.get("data-scene") or "").strip() or None
    if not scene and sid:
        m = re.match(r"^(.*?)-sh\d+", sid)
        scene = m.group(1) if m else sid
    return sid, scene


def grid_note(grid: dict | None, start: float) -> str | None:
    """'beat K (bar B.b, +0.012 s off the beat)' for a cut, from `footage.py grid build` output (beats of the
    track as it plays) or `footage.py grid join` output (its map of video beats on the joined track)."""
    if not isinstance(grid, dict):
        return None
    labels = None
    if isinstance(grid.get("map"), list) and grid["map"]:
        rows = [m for m in grid["map"] if isinstance(m, dict) and num(m.get("video_seconds"))]
        times = [m["video_seconds"] for m in rows]
        labels = [m.get("label") for m in rows]
    else:
        times = grid.get("times")
    if not isinstance(times, list) or len(times) < 2:
        return None
    beat = float(grid.get("beat") or (times[-1] - times[0]) / (len(times) - 1))
    bar = int(grid.get("bar") or 4)
    if start <= times[0]:
        k = int(round((start - times[0]) / beat))
    elif start >= times[-1]:
        k = len(times) - 1 + int(round((start - times[-1]) / beat))
    else:
        k = min(range(len(times)), key=lambda i: abs(times[i] - start))
    at = times[k] if 0 <= k < len(times) else (times[0] + k * beat if k < 0 else times[-1] + (k - len(times) + 1) * beat)
    b, bt = divmod(k, bar)
    label = labels[k] if labels and 0 <= k < len(labels) and labels[k] else f"{b + 1}.{bt + 1}"
    delta = start - at
    off = f", {delta:+.3f} s off the beat" if abs(delta) > 0.02 else ""
    return f"beat {k} (bar {label}{off})"


def cmd_from_composition(a) -> None:
    project = Path(a.project)
    comp = Path(a.composition)
    comp_dir = comp if comp.is_absolute() else project / comp
    index = comp_dir / "index.html" if comp_dir.is_dir() else comp_dir
    if not index.is_file():
        raise Fail(f"no index.html at {comp_dir}; build the composition first (coded.py build)")
    parser = Clips()
    parser.feed(index.read_text(encoding="utf-8-sig"))
    if not parser.root:
        raise Fail(f"{index} has no root element with data-composition-id")
    lane0 = [c for c in parser.clips if number(c.get("data-track-index")) in (0, None)]
    by_id = {c.get("id"): c for c in lane0 if c.get("id")}
    rows, how = (None, "--no-timeline") if a.no_timeline else timeline_rows(comp_dir)
    fallback = rows is None
    if rows and by_id:  # index.html says which lane-0 elements are shots; the timeline says when they play
        rows = [r for r in rows if r.get("id") in by_id]
    if fallback:
        rows = []
        unresolved = []
        for c in lane0:
            s0, d = number(c.get("data-start")), number(c.get("data-duration"))
            if s0 is None or d is None:
                unresolved.append(c.get("id") or c.get("data-shot") or "?")
                continue
            rows.append({"id": c.get("id"), "start": s0, "end": s0 + d, "_clip": c})
        if unresolved:
            raise Fail(f"{how}; and these lane-0 clips have no numeric data-start/data-duration in index.html: "
                       + ", ".join(unresolved))
    rows.sort(key=lambda r: (r["start"], r["end"]))
    manifest = read_json(project / "production.json") or {}
    existing = read_json(project / Path(a.dest)) if (project / Path(a.dest)).is_file() else None
    known = {s.get("id"): s for s in (existing or {}).get("shots") or [] if isinstance(s, dict)} \
        if isinstance(existing, dict) else {}
    grid = read_json(project / a.grid) if a.grid else None
    if a.grid and grid is None:
        raise Fail(f"no grid at {project / a.grid}; run footage.py grid build")
    shots, seen, unnamed = [], {}, []
    rel_index = index.relative_to(project).as_posix() if index.is_relative_to(project) else str(index)
    for r in rows:
        clip = r.get("_clip") or by_id.get(r.get("id")) or {"id": r.get("id")}
        sid, scene = shot_names(clip)
        if not sid:
            unnamed.append(f"clip at {r['start']:g} s")
            continue
        if sid in seen:
            raise Fail(f"two lane-0 clips name shot '{sid}' (at {seen[sid]:g} s and {r['start']:g} s); "
                       "give each clip its own data-shot")
        seen[sid] = r["start"]
        start, duration = round(r["start"], 3), round(r["end"] - r["start"], 3)
        if duration <= 0:
            raise Fail(f"shot '{sid}' has no length ({r['start']:g}-{r['end']:g} s)")
        old = dict(known.get(sid) or {})
        notes = [grid_note(grid, start)] if grid else []
        old_notes = str(old.get("notes") or "").strip()
        if old_notes:
            notes.append(re.sub(r"^beat [-\d.]+ \(bar [^)]*\);?\s*", "", old_notes))
        shot = {**old, "id": sid, "scene": scene, "start": start, "duration": duration,
                "frame": f"board/frames/{sid}.png", "source": COMPOSITION,
                "notes": "; ".join(n for n in notes if n)}
        named = [n for n in re.split(r"[\s,]+", str(clip.get("data-recipes") or "")) if n]
        if named:
            shot["recipes"] = named
        shot.pop("generate", None)
        shots.append(shot)
    if unnamed:
        raise Fail("lane-0 clips without an id or data-shot: " + ", ".join(unnamed))
    if not shots:
        raise Fail(f"{index} has no lane-0 clips (data-track-index=\"0\")")
    width, height = number(parser.root.get("data-width")), number(parser.root.get("data-height"))
    aspect = manifest.get("aspect") or (existing or {}).get("aspect") if isinstance(existing, dict) else None
    if not aspect and width and height:
        g = math.gcd(int(width), int(height))
        aspect = f"{int(width) // g}:{int(height) // g}"
    board = {k: v for k, v in (existing or {}).items() if k != "shots"} if isinstance(existing, dict) else {}
    board.update({"aspect": aspect or "16:9", "fps": board.get("fps") or manifest.get("fps") or 30,
                  "source": "coded", "composition": rel_index, "shots": shots})
    dest = project / Path(a.dest)
    write_atomic(dest, json.dumps(board, indent=2, ensure_ascii=False) + "\n")
    total = round(sum(s["duration"] for s in shots), 3)
    out({"ok": True, "dest": str(dest), "composition": rel_index, "shots": len(shots),
         "scenes": len({s["scene"] for s in shots}), "total_seconds": total,
         "runtime": number(parser.root.get("data-duration")), "times_from": how,
         "kept_fields": sorted({k for s in shots for k in s if k in known.get(s["id"], {})}),
         "grid": a.grid, "ids": [s["id"] for s in shots]})


# ---------------------------------------------------------------- contact

def cmd_contact(a) -> None:
    p = Project(a.project)
    if a.cols < 1 or a.width < 64:
        raise Fail("--cols must be >= 1 and --width >= 64")
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        raise Fail("Pillow is needed for the contact sheet: run with `uv run` (the header lists pillow) "
                   "or `pip install pillow`")
    if not p.shots:
        raise Fail("the shot list has no shots")
    frames_dir = p.root / a.frames
    tiles, missing, cursor = [], [], 0.0
    for s in p.shots:
        sid = s.get("id") or "?"
        candidates = [p.path(s["frame"])] if text(s.get("frame")) else []
        candidates.append(frames_dir / f"{sid}.png")
        file = next((c for c in candidates if c.is_file()), None)
        start = s["start"] if num(s.get("start")) else cursor
        dur = s["duration"] if num(s.get("duration")) else 0.0
        tiles.append({"shot": sid, "file": os.path.relpath(file, p.root).replace(os.sep, "/") if file else None,
                      "start": round(start, 3), "duration": round(dur, 3)})
        if not file:
            missing.append(sid)
        cursor = start + dur
    cols = min(a.cols, len(tiles))
    rows = math.ceil(len(tiles) / cols)
    aspect = p.board.get("aspect") or p.manifest.get("aspect") or "16:9"
    m = re.fullmatch(r"\s*([\d.]+)\s*[:x/]\s*([\d.]+)\s*", str(aspect))
    ratio = float(m.group(2)) / float(m.group(1)) if m and float(m.group(1)) else 9 / 16
    tw, th, label_h, gap = a.width, max(16, int(round(a.width * ratio))), 18, 6
    sheet = Image.new("RGB", (cols * (tw + gap) + gap, rows * (th + label_h + gap) + gap), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    for i, t in enumerate(tiles):
        x = gap + (i % cols) * (tw + gap)
        y = gap + (i // cols) * (th + label_h + gap)
        t["row"], t["col"] = i // cols, i % cols
        if t["file"]:
            try:
                with Image.open(p.root / t["file"]) as im:
                    im = im.convert("RGB")
                    im.thumbnail((tw, th))
                    sheet.paste(im, (x + (tw - im.width) // 2, y + (th - im.height) // 2))
            except OSError:
                t["file"] = None
                missing.append(t["shot"])
                draw.rectangle([x, y, x + tw, y + th], fill=(70, 40, 40))
        else:
            draw.rectangle([x, y, x + tw, y + th], fill=(60, 60, 60))
            draw.text((x + 6, y + th // 2 - 6), "missing", fill=(220, 180, 180))
        label = f"{t['shot']}  {t['start']:.2f}s +{t['duration']:.2f}s"
        draw.text((x + 2, y + th + 3), label, fill=(235, 235, 235))
    dest = p.root / a.dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, quality=88) if dest.suffix.lower() in (".jpg", ".jpeg") else sheet.save(dest)
    out({"ok": True, "dest": str(dest), "cols": cols, "rows": rows, "tile_width": tw, "tile_height": th,
         "tiles": tiles, "missing": sorted(set(missing), key=missing.index)})


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("validate", help="check the shot list against schema, target, refs and frames")
    s.add_argument("--project", required=True)
    s.add_argument("--max-clip", type=float, default=10.0, help="longest clip the video model takes, seconds")
    s.add_argument("--no-frames", action="store_true", help="skip the frame-exists check (before frames exist)")
    s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("summary", help="counts, seconds, per-scene table, shots missing frames")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_summary)
    s = sub.add_parser("render-board", help="write board/board.md from the shot list")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_render)
    s = sub.add_parser("from-composition", help="read a coded project's shot list back from its composition")
    s.add_argument("--project", required=True)
    s.add_argument("--composition", default=COMPOSITION_DIR.as_posix(),
                   help="composition folder or index.html, relative to the project (default edit/hyperframes)")
    s.add_argument("--grid", help="footage.py grid build output (or grid join output for a joined track): "
                                  "notes get beat and bar.beat")
    s.add_argument("--dest", default="board/shotlist.json", help="relative to the project")
    s.add_argument("--no-timeline", action="store_true",
                   help="read data-start/data-duration from index.html instead of npx hyperframes timeline")
    s.set_defaults(fn=cmd_from_composition)
    s = sub.add_parser("contact", help="contact sheet of the board frames in shot order (Pillow)")
    s.add_argument("--project", required=True)
    s.add_argument("--frames", default="board/frames", help="where <id>.png frames live (default board/frames)")
    s.add_argument("--cols", type=int, default=6)
    s.add_argument("--width", type=int, default=320, help="tile width in pixels")
    s.add_argument("--dest", default="board/contact.jpg", help="relative to the project")
    s.set_defaults(fn=cmd_contact)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "validation failed"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
