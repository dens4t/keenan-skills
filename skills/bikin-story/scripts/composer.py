#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""The bikinmotion composer: the option catalog's one presentation, and the reader of the
`bikinmotion composer selections` block the bikinmotion dashboard (bikinmotion.id/app) and its compose_prompt
MCP tool write. The user picks there; nothing here lists or serves catalog items.

Subcommands:
  parse --paste FILE|- [--project P]
        read a pasted block: {profile, aspect, seconds, run_mode, auto_from, providers,
        selections: {section: [ids] | 'juno' | 'none'}, notes, conflicts: [{kind, detail}], init_args}.
        Sections are profile, visual, edit, hooks, framework, structure, preset, effects, captions.
        `auto after script` is run_mode auto from style. init_args are ready `production.py init` flags.
        Conflicts that need item fields (an edit style outside the format, a look code cannot draw with
        coded images, a preset made for other styles) use the items the project has stored (catalog.py put).
  selections --project P [--only a,b]
        the same for the block in the project's brief.md `## Selections`.
  build --suite DIR [--out PATH]
        maintainers: gather the suite catalogs into composer-catalog.json, every item with its canonical
        `gist` and `use_when` (the dashboard and the MCP show these); `_shared/sync.py` runs it.

The block: `bikinmotion composer selections`, then `Format`, `Aspect`, `Length`, `Run mode` (gated, auto after
script, auto), `Visual style`, `Edit style`, `Hook formulas`, `Viral framework`, `Story structure`, `FX preset`,
`Extra effects` and `Captions`, each the picked ids with names in parentheses, `Juno chooses`, or `none`
(Captions and Extra effects only). Optional `Images`, `Video`, `Voice` and `Sound` lines name providers.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import catalog  # noqa: E402

SECTIONS = [
    {"id": "profile", "label": "Format", "title": "Format and profile", "pick": "one"},
    {"id": "providers", "label": "Providers", "title": "Where the media comes from", "pick": "form"},
    {"id": "visual", "label": "Visual style", "title": "Visual style", "pick": "one"},
    {"id": "edit", "label": "Edit style", "title": "Editing style", "pick": "one"},
    {"id": "hooks", "label": "Hook formulas", "title": "Hook formulas", "pick": "many", "max": 5},
    {"id": "framework", "label": "Viral framework", "title": "Viral framework", "pick": "one"},
    {"id": "structure", "label": "Story structure", "title": "Story structure", "pick": "one"},
    {"id": "preset", "label": "FX preset", "title": "Effects preset", "pick": "one"},
    {"id": "effects", "label": "Extra effects", "title": "Extra effects", "pick": "many"},
    {"id": "captions", "label": "Captions", "title": "Caption style", "pick": "one"},
]
SECTION_IDS = [s["id"] for s in SECTIONS]
RUN_MODES = ("gated", "auto after script", "auto")  # the `Run mode:` line of the pasted block
# section -> (catalog key, group field)
LISTING = {
    "profile": ("profiles", None), "providers": ("providers", "capability"),
    "visual": ("visual", "family"), "edit": ("edit", "family"), "hooks": ("hooks", None),
    "framework": ("frameworks", "goal"), "structure": ("structures", "group"),
    "preset": ("presets", None), "effects": ("effects", "family"), "captions": ("captions", None),
}
# The one place an option's presentation is decided: catalog key -> (gist field, use-when field).
# `build` writes them as every item's `gist` and `use_when`; `list`, the dashboard and the MCP all read those.
PRESENTATION = {
    "profiles": ("about", None), "providers": ("what", None), "visual": ("anchors", None),
    "edit": ("rhythm", None), "hooks": ("pattern", "best_for"), "frameworks": ("mechanic", "fits"),
    "structures": ("use_for", None), "presets": ("intent", None), "effects": ("what", "use_when"),
    "captions": ("what", None),
}
GIST_MAX = 120
# Sections where "none" is an answer (no captions, no extra effects), as on the dashboard.
NONE_SECTIONS = ("effects", "captions")
# What each profile is for, in the user's terms (mirrors the director's intake signals).
PROFILE_ABOUT = {
    "short-reel": "Vertical reel, TikTok or Shorts, under ~90 s, made from scratch",
    "long-form": "YouTube video, video essay, documentary or tutorial, several minutes",
    "short-film": "Narrative with characters and dialogue, festival or film feel",
    "animated-story": "A story told in an animation style (paper craft, anime, clay…)",
    "explainer": "Teaching or selling an idea, product or process",
    "music-video": "Visuals for a song",
    "footage-edit": "Your own clips: cut, caption, add effects",
    "hybrid-edit": "Your clips plus generated B-roll or inserts",
    "launch-film": "Launch video for a SaaS or software tool, built from its real UI",
    "feature-drop": "One new feature or changelog item, a short square clip",
    "product-walkthrough": "Your screen recording of the app, with zooms, callouts and voiceover",
}


# Where each capability's media comes from. The free value is first and is the default; the block's
# lines are `Images:`, `Video:`, `Voice:` and `Sound:`, which Juno passes to `production.py init --providers`.
CAPABILITIES = [("image", "Images"), ("video", "Video"), ("voice", "Voice"), ("sfx", "Sound")]
PROVIDER_OPTIONS = [
    {"id": "image:coded", "capability": "image", "value": "coded", "name": "Coded (SVG, HTML, CSS)",
     "what": "Characters, places and frames drawn as SVG and HTML by the assistant; free, no key. "
             "Graphic, line, paper, flat and low-poly looks; not photoreal or painted ones.",
     "needs": "nothing", "cost": "free"},
    {"id": "image:host", "capability": "image", "value": "host", "name": "The assistant's own image tool",
     "what": "Whatever image generation the AI assistant running this has built in (Codex, Gemini CLI, an image "
             "MCP). When it has none, the stage says so and works coded.", "needs": "an assistant that can "
             "generate images", "cost": "your assistant's plan"},
    {"id": "image:fal", "capability": "image", "value": "fal", "name": "fal.ai",
     "what": "Any image model on fal.ai, priced per image inside the project budget.", "needs": "FAL_KEY",
     "cost": "paid"},
    {"id": "image:kie", "capability": "image", "value": "kie", "name": "kie.ai",
     "what": "Market image models on kie.ai (nano-banana, imagen...), credits per image inside the budget.",
     "needs": "KIE_API_KEY", "cost": "paid"},
    {"id": "image:codex-cli", "capability": "image", "value": "codex-cli", "name": "Codex CLI",
     "what": "OpenAI Codex's image tool through your own Codex account; no per-image cost.",
     "needs": "the codex CLI, signed in", "cost": "your Codex plan"},
    {"id": "image:bikinmotion", "capability": "image", "value": "bikinmotion", "name": "bikinmotion credits",
     "what": "Images made through your bikinmotion account's image credits, no API key and no project "
             "budget.", "needs": "the bikinmotion connector, signed in, with image credits",
     "cost": "image credits"},
    {"id": "video:coded", "capability": "video", "value": "coded", "name": "Coded motion (HyperFrames)",
     "what": "Shots built as SVG, HTML, CSS and three.js animated on the timeline; free, no key. Every shot is "
             "a rig, a still or a coded piece, so nothing is generated.", "needs": "nothing", "cost": "free"},
    {"id": "video:host", "capability": "video", "value": "host", "name": "The assistant's own video tool",
     "what": "Whatever video generation the assistant has built in. When it has none, the stage says so and "
             "works coded.", "needs": "an assistant that can generate video", "cost": "your assistant's plan"},
    {"id": "video:fal", "capability": "video", "value": "fal", "name": "fal.ai",
     "what": "Image-to-video and reference-to-video models on fal.ai, priced per second or per clip; the previz "
             "quote prices every shot before anything runs.", "needs": "FAL_KEY", "cost": "paid"},
    {"id": "video:kie", "capability": "video", "value": "kie", "name": "kie.ai",
     "what": "Market video models on kie.ai (veo, kling, seedance...), credits per clip from the model page.",
     "needs": "KIE_API_KEY", "cost": "paid"},
    {"id": "voice:local", "capability": "voice", "value": "local", "name": "On-device voice",
     "what": "`npx hyperframes tts` on this machine; free, no key.", "needs": "nothing", "cost": "free"},
    {"id": "voice:host", "capability": "voice", "value": "host", "name": "The assistant's own speech tool",
     "what": "Speech generation the assistant has built in; works local when it has none.",
     "needs": "an assistant that can generate speech", "cost": "your assistant's plan"},
    {"id": "voice:fal", "capability": "voice", "value": "fal", "name": "fal.ai",
     "what": "Text-to-speech and voice-design models on fal.ai, billed per character.", "needs": "FAL_KEY",
     "cost": "paid"},
    {"id": "voice:elevenlabs", "capability": "voice", "value": "elevenlabs", "name": "ElevenLabs",
     "what": "ElevenLabs directly, with your own voices; bills your ElevenLabs plan outside the budget.",
     "needs": "ELEVENLABS_API_KEY", "cost": "your ElevenLabs plan"},
    {"id": "sfx:local", "capability": "sfx", "value": "local", "name": "Free sound library",
     "what": "media-use's bundled and Openverse sound effects; free, CC credits noted in the delivery.",
     "needs": "nothing", "cost": "free"},
    {"id": "sfx:fal", "capability": "sfx", "value": "fal", "name": "fal.ai",
     "what": "ElevenLabs sound effects through fal.ai, per generation.", "needs": "FAL_KEY", "cost": "paid"},
    {"id": "sfx:elevenlabs", "capability": "sfx", "value": "elevenlabs", "name": "ElevenLabs",
     "what": "ElevenLabs sound generation directly; bills your ElevenLabs plan outside the budget.",
     "needs": "ELEVENLABS_API_KEY", "cost": "your ElevenLabs plan"},
]
DEFAULT_PROVIDERS = {cap: next(o["value"] for o in PROVIDER_OPTIONS if o["capability"] == cap)
                     for cap, _ in CAPABILITIES}


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    stream = sys.stdout if code == 0 else sys.stderr
    stream.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.exit(code)


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Fail(f"not found: {path}")
    except json.JSONDecodeError as e:
        raise Fail(f"{path}: invalid JSON ({e})")


def _profiles(suite: Path) -> dict:
    path = suite / "_shared" / "scripts" / "production.py"
    spec = importlib.util.spec_from_file_location("vid_production", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.PROFILES


def one_line(value) -> str:
    """A field as one line of at most GIST_MAX characters; a list gives its first two entries."""
    if isinstance(value, list):
        value = "; ".join(str(v) for v in value[:2])
    text = " ".join(str(value or "").split())
    return text if len(text) <= GIST_MAX else text[:GIST_MAX - 1].rstrip() + "…"


def present(key: str, x: dict) -> dict:
    gist, use_when = PRESENTATION[key]
    return {**x, "gist": one_line(x.get(gist)), "use_when": one_line(x.get(use_when)) or None if use_when else None}


def _visual(e: dict, source: str = "catalog") -> dict:
    return {"id": e["id"], "name": e["name"], "family": e.get("family", "custom"),
            "aliases": e.get("aliases", [])[:4], "anchors": e.get("prompt_anchors", [])[:3],
            "palette": e.get("palette_hint", [])[:5], "camera": e.get("camera", ""),
            "pitfalls": e.get("pitfalls", [])[:2], "pairs": e.get("default_edit_styles", []),
            "fx": e.get("default_fx_preset", ""), "source": source}


def _edit(e: dict, source: str = "catalog") -> dict:
    cap = e.get("captions", {})
    return {"id": e["id"], "name": e["name"], "family": e.get("family", "custom"),
            "aliases": e.get("aliases", [])[:4], "shot": e.get("avg_shot_seconds"),
            "rhythm": e.get("cut_rhythm", ""), "transitions": e.get("transitions", [])[:5],
            "captions": cap.get("style", ""), "hook": e.get("hook", ""),
            "fits": e.get("fits_profiles", []), "fx": e.get("fx_preset", ""),
            "music": e.get("music", ""), "pitfalls": e.get("pitfalls", [])[:2], "source": source}


def build(suite: Path) -> dict:
    vis = read_json(suite / "src" / "bikin-style" / "assets" / "visual-styles.json")["styles"]
    edi = read_json(suite / "src" / "bikin-style" / "assets" / "edit-styles.json")["styles"]
    fx = read_json(suite / "src" / "bikin-fx" / "assets" / "effects.json")
    story = suite / "src" / "bikin-story" / "assets"
    hooks = read_json(story / "hooks.json")["hooks"]
    frameworks = read_json(story / "viral-frameworks.json")["frameworks"]
    structures = read_json(story / "story-structures.json")["structures"]

    by_alias: dict[str, dict] = {}
    for e in fx["effects"]:
        by_alias.setdefault(e["id"].lower(), e)
        for a in e.get("aliases", []):
            by_alias.setdefault(a.lower(), e)
    captions = []
    for style in sorted({e["captions"]["style"] for e in edi} - {"none"}):
        e = by_alias.get(style.lower())
        captions.append({"id": style, "name": e["name"] if e else style, "what": e["what"] if e else "",
                         "effect": e["id"] if e else ""})

    profiles = [{"id": k, "name": k.replace("-", " ").capitalize(), "about": PROFILE_ABOUT.get(k, ""), "aspect": v["aspect"], "seconds": v["seconds"],
                 "platforms": v["platforms"], "source": v["source"],
                 "off": [s for s, on in v["stages"].items() if not on]} for k, v in _profiles(suite).items()]

    cat = {
        "kind": "paw-vid-composer-catalog", "version": 1,
        "profiles": profiles,
        "providers": PROVIDER_OPTIONS,
        "visual": [_visual(e) for e in vis],
        "edit": [_edit(e) for e in edi],
        "hooks": hooks,
        "frameworks": frameworks,
        "structures": structures,
        "presets": [{"id": p["id"], "name": p["name"], "intent": p["intent"], "effects": p["effects"],
                     "for": p["for"]} for p in fx["presets"]],
        # shot recipes group by category, so their 10 groups sit beside the effect families
        "effects": [{"id": e["id"], "name": e["name"],
                     "family": f"shot · {e['category']}" if e["family"] == "shot" else e["family"],
                     "what": e.get("what", ""),
                     "use_when": e.get("use_when", ""), "cost": e.get("cost", "")} for e in fx["effects"]],
        "captions": captions,
    }
    for key in PRESENTATION:
        cat[key] = [present(key, x) for x in cat[key]]
    # a look with a card (web/cards), a module (web/modules) or a coded preview is one code can draw honestly:
    # what a coded project can use
    coded_previews = suite / "_shared" / "assets" / "previews" / "visual"
    drawable = card_homes(suite / "web" / "cards", cat).get("visual", set()) | \
        {f.stem for f in coded_previews.glob("*.html")} | \
        {f.stem for f in (suite / "web" / "modules" / "visual").glob("*.js")}
    for v in cat["visual"]:
        v["coded"] = v["id"] in drawable
    return cat


def card_homes(cards: Path, cat: dict) -> dict[str, set[str]]:
    """Catalog key -> ids that have a card. A card filed under another shelf (lent, like captions/title-card)
    belongs to the one catalog section that has its id."""
    homes: dict[str, set[str]] = {}
    for f in sorted(cards.glob("*/*.html")) if cards.is_dir() else []:
        shelf, cid = f.parent.name, f.stem
        keys = [shelf] if cid in {x["id"] for x in cat.get(shelf, [])} else \
            [k for k in PRESENTATION if cid in {x["id"] for x in cat[k]}]
        if len(keys) == 1:
            homes.setdefault(keys[0], set()).add(cid)
    return homes


def catalog_text(cat: dict) -> str:
    return json.dumps(cat, ensure_ascii=False, indent=1) + "\n"


PROMPT_HEAD, JUNO, NONE = "bikinmotion composer selections", catalog.JUNO, catalog.NONE
LABELS = {s["label"]: s["id"] for s in SECTIONS if s["id"] != "providers"}
CAP_LABELS = {label: cap for cap, label in CAPABILITIES}
MAX_PICKS = {s["id"]: (1 if s["pick"] == "one" else s.get("max")) for s in SECTIONS}


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise Fail(f"not found: {path}")


def parse_block(text: str, proj: Path | None = None) -> dict:
    """A selections block (the dashboard's, compose_prompt's or this page's) as picks, init flags and conflicts."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        label, sep, value = line.strip().partition(":")
        if sep and label.strip() and label.strip() != PROMPT_HEAD:
            fields[label.strip()] = value.strip()
    sel: dict[str, object] = {}
    for label, sec in LABELS.items():
        if label in fields:
            v = fields[label]
            sel[sec] = "juno" if v == JUNO else NONE if v.lower() == NONE else catalog.split_picks(v)
    providers = {CAP_LABELS[l]: v.split(" (", 1)[0].strip() for l, v in fields.items() if l in CAP_LABELS}
    profile = sel["profile"][0] if isinstance(sel.get("profile"), list) and sel["profile"] else None
    aspect = fields.get("Aspect") if fields.get("Aspect") not in (None, JUNO) else None
    length = fields.get("Length", "").removesuffix(" s").strip()
    seconds = int(float(length)) if length.replace(".", "", 1).isdigit() and float(length) > 0 else None
    run = fields.get("Run mode") if fields.get("Run mode") in RUN_MODES else None
    run_mode, auto_from = {"auto after script": ("auto", "style")}.get(run, (run, None))
    init = (["--profile", profile] if profile else []) + (["--aspect", aspect] if aspect else []) \
        + (["--seconds", str(seconds)] if seconds else []) + (["--run-mode", run_mode] if run_mode else []) \
        + (["--auto-from", auto_from] if auto_from else []) \
        + (["--providers", ",".join(f"{k}={v}" for k, v in providers.items())] if providers else [])
    return {"profile": profile, "aspect": aspect, "seconds": seconds, "run_mode": run_mode, "auto_from": auto_from,
            "providers": providers, "selections": sel, "notes": fields.get("Notes"),
            "conflicts": conflicts(sel, providers, proj), "init_args": init}


def conflicts(sel: dict, providers: dict, proj: Path | None) -> list[dict]:
    out = []
    for sec, picks in sel.items():
        if picks == NONE and sec not in NONE_SECTIONS:
            out.append({"kind": "none_not_allowed", "detail": f"{sec} has no 'none'; Juno chooses instead"})
        cap = MAX_PICKS.get(sec)
        if isinstance(picks, list) and cap and len(picks) > cap:
            out.append({"kind": "too_many", "detail": f"{sec} takes at most {cap}; {len(picks)} picked"})
    if proj is None:
        return out
    # the picked items as the project stored them (get_recipe items); a pick not stored yet is skipped
    by = {sec: {i["id"]: i for i in catalog.stored_items(LISTING[sec][0], proj) if isinstance(i.get("detail"), dict)}
          for sec in LABELS.values()}
    one = lambda sec: by[sec].get(sel[sec][0]) if isinstance(sel.get(sec), list) and sel[sec] else None  # noqa: E731
    prof, edit, vis, pre = (sel["profile"][0] if isinstance(sel.get("profile"), list) and sel["profile"] else None,
                            one("edit"), one("visual"), one("preset"))
    fits = (edit or {}).get("detail", {}).get("fits_profiles") or []
    if prof and fits and prof not in fits:
        out.append({"kind": "edit_profile", "detail": f"edit style {edit['id']} is made for {', '.join(fits)}, not {prof}"})
    # code can draw a look honestly when bikinmotion has a coded card or module for it
    if vis and providers.get("image") == "coded" and (vis.get("reference") or {}).get("kind") not in ("card", "module"):
        out.append({"kind": "coded_look", "detail": f"{vis['id']} needs generated images, but Images is coded"})
    if pre and (edit or vis) and not ({x["id"] for x in (edit, vis) if x} & set(pre["detail"].get("for") or [])):
        out.append({"kind": "preset_fit", "detail": f"fx preset {pre['id']} is not made for the picked edit style or look"})
    return out


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("parse", help="read a pasted selections block into init flags, picks and conflicts")
    pa.add_argument("--paste", required=True, help="a file holding the block, or - for stdin")
    pa.add_argument("--project", help="check conflicts against the items this project stored")
    pa.add_argument("--json", action="store_true", help="(output is always JSON)")
    se = sub.add_parser("selections", help="the picks recorded in a project's brief.md `## Selections`")
    se.add_argument("--project", required=True)
    se.add_argument("--only", help=f"comma-separated sections: {','.join(SECTION_IDS)}")
    b = sub.add_parser("build", help="gather the suite catalogs into composer-catalog.json")
    b.add_argument("--suite", required=True, help="the suite root folder")
    b.add_argument("--out", help="default: <suite>/_shared/assets/composer-catalog.json")
    a = p.parse_args(argv)
    try:
        if a.cmd == "parse":
            text = sys.stdin.read() if a.paste == "-" else read_text(Path(a.paste))
            out({"ok": True, **parse_block(text, Path(a.project) if a.project else None)})
        if a.cmd == "selections":
            brief = Path(a.project) / "brief.md"
            block = catalog.selections_block(read_text(brief))
            if block is None:
                raise Fail(f"{brief} has no `## Selections` block")
            res = parse_block(block, Path(a.project))
            if a.only:
                keep = {x.strip() for x in a.only.split(",")}
                res["selections"] = {k: v for k, v in res["selections"].items() if k in keep}
            out({"ok": True, "brief": str(brief), **res})
        suite = Path(a.suite).resolve()
        dest = Path(a.out) if a.out else suite / "_shared" / "assets" / "composer-catalog.json"
        cat = build(suite)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(catalog_text(cat), encoding="utf-8", newline="\n")
        out({"ok": True, "catalog": str(dest), "counts": {k: len(v) for k, v in cat.items() if isinstance(v, list)}})
    except Fail as e:
        out({"ok": False, "error": str(e)}, 2)


if __name__ == "__main__":
    main()
