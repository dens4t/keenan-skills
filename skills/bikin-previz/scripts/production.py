#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Production manifest for bikinmotion projects.

Owns {project}/production.json: stages, format profiles, gates, approvals,
skips, budget and cost log. Every stage skill reads and writes project state
through this script so the gates mean the same thing everywhere.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.
`gate`, `start`, `submit`, `approve`, `resolve`, `gate-check`, `set`, `init` and `cost --check`
exit 1 (reasons on stdout) when something blocks. Changing an approved stage is `reopen`.

Approvals are held in state. `submit` needs an artifact that exists; it stores the artifact's
sha256 and runs `gate-check`, storing the result. `approve STAGE --user-said "<the user's
words>"` records the user's approval: the words go into the note and the history, the
artifact is hashed again (changed since submit → refused) and a failing stored gate-check is
refused unless `--accept-failing "<reason>"` records why the user approves anyway. On auto,
`approve --auto --note` runs a fresh gate-check and never passes a failing one; a check that
could not measure (`measured: false`, the mix) needs `--waive mix`, recorded in the note.
`start story` opens treatment or script, whichever is the story's next open stage; `start` on
an approved stage exits 1 with `next_stage` (reopen only when the user wants a change).

Activation: `start STAGE --root {projects-folder}` (or `resolve` for a skill without a
stage) finds the only active project under the root, or takes `--project`, reads the suite
config (`{project-root}/.bikinmotion/config/config.yaml` + `config.user.yaml`, or the older `.pawbytes/config`, found upward from
the root, the project or the working directory) and returns everything in one JSON:
`status`, `providers`, `paid_providers`, `projects_folder`, `config_missing`, `config`
(`communication_language`, `user_name`, `vid`), and `mcp` (`skills_version`, `picked` and
`missing`: the items brief.md's Selections picks and the ones the project has not stored, and
`next`, the one instruction to follow before stage work: start_production, then a get_recipe and
a `catalog.py put` per missing item; read through catalog.py beside this script or in a sibling skill). `start STAGE` adds
`recipes`, the stored items that stage builds from (`catalog.py recipes --stage`): per item its beats, its file and
where the project applies it, with `recipes_next` saying how to build from them. Several active projects → `ok:false`,
`candidates`, exit 1; none → `ok:false`, `reason: "no-project"`, exit 1.

Run mode: `gated` (default) means the user approves every stage. `auto` means the
director reviews and approves each stage from `auto_from` onward itself, with
`approve --auto --note`, which exits 1 outside auto mode, before `auto_from`, at previz
without a quote inside the budget, or when `gate-check` fails. `status` reports
`auto_gate` for the next stage.

Gate checks: `gate-check STAGE` runs the scripted checks the gate table names, through the
sibling skills installed beside this one (`<skills-root>/bikin-<skill>/scripts/`) and, for
the two HyperFrames stages, the `npx hyperframes` CLI inside the composition folder:
  treatment script.py treatment (the beat budget sums to target_seconds)
  script    script.py check                 bible     refs.py check --script
  style     styles.py validate on style/style-lock.json --image-provider <providers.image>
            (the lock's schema, and a look coded images cannot draw)
  board     shotlist.py validate, layers.py compose --check
  previz    the quote is recorded and bound (quote.json, shot list and video provider unchanged);
            when previz/hyperframes exists: npx hyperframes check --json and
            npx hyperframes snapshot --review --json (check `review`: the sheets go into `looks`)
  generate  selects.py status (+ polish.py plan when the video provider is paid)
  edit      footage.py stats <comp> (no render: duration from the root's data-duration),
            npx hyperframes check --json, npx hyperframes snapshot --review --json (`review`),
            mix.py check (`mix`: the summed mix at −16…−14 LUFS integrated and ≤ −1 dBTP, and no sound
            effect more than 4 LU over its role's level against the music; ffmpeg missing passes with
            `measured: false`), earshot critique --fast when earshot is on PATH (`earshot`, advisory:
            it never fails the gate), animate.py check (`motion`: every rig and coded shot with a cast has
            acting beats and a place its ambient motion, planned and placed in the composition, with no
            move travelling at one speed; its 0.2 s action strips join `looks`), edit/fx.json
  previz and edit keep their HyperFrames checks in {project}/.gate-cache/<stage>.json, keyed by a hash of
  the composition's files (dot folders and renders/ excluded); an unchanged composition reuses them
  (`cached_at` on each), so submit after gate-check costs seconds. --fresh, or PAW_VID_GATE_CACHE=0,
  runs them again. A run where a tool was missing or timed out is not kept.
  deliver   qc.py check per platform; no platforms set fails
  style and edit also run `recipes` when the project stored catalog items the gate owns (style:
  visual, edit, captions, presets; edit: effects, shots, captions, presets): each is applied
  somewhere (a shot's `recipes` or `fx`, an edit/fx.json entry, the style lock) or the check fails.
  With stored recipes, style, board, previz and edit results also carry `recipes` (their files) and
  `bar` (references/recipe-bar.md), the references the reviewer judges the looks against.
Each check reports `name`, `cmd`, `ok`, `exit`, `summary`. A stage with no checks fails ("no checks
defined") unless it was skipped. A missing sibling skill is a failing check with
`skill_not_installed`; the result then lists them and routes to bikin-setup. `looks` lists the artifacts the reviewer opens: for previz and edit
the review sheets (`review-beats.jpg`, `review-phone.jpg`, `review-seam-NN.jpg`, project-relative)
plus `previz/quote.json` / `edit/fx.json`; `previz/animatic.mp4` and `edit/picture-lock.mp4` only
when the file exists. Nothing is rendered to .mp4 before deliver unless the user asks: review
happens in HyperFrames Studio (`npx hyperframes preview --background <dir>`) and on the sheets.

Artifacts: `submit` stores any path that exists, but previz and edit know their own: previz is the
composition's `previz/hyperframes/index.html` (`previz/quote.json` is accepted in coded source,
`previz/animatic.mp4` when the user asked for one); edit is `edit/hyperframes/index.html`
(`edit/picture-lock.mp4` only when that render exists). `profiles` lists them under `artifacts`.

Providers: `providers` in the manifest names, per capability, where generated media
comes from; every stage skill reads it from `status` rather than from config.
  image  coded | host | fal | kie | codex-cli | bikinmotion   style frames, bible images, board frames
  video  coded | host | fal | kie                 the shots
  voice  local | host | fal | elevenlabs          voiceover and dialogue
  sfx    local | fal | elevenlabs                 sound effects
`coded` is HTML, SVG and CSS (three.js for 3D) built in HyperFrames; `local` is on-device
(`npx hyperframes tts`, media-use sound); `host` is the agent's own image or video tool in
the session. All four default to the free value, so a project runs with no API key. `fal`,
`kie` and `elevenlabs` spend money: `status` reports `paid_providers`, and `init` or `set` refuse
a paid provider while no budget is set (`--budget` in the same call). `bikinmotion` (image only)
spends the signed-in account's image credits through the bikinmotion MCP tools instead of the
budget, so it needs no key and no budget; `credits_image.py save` records the credits it reports
in `costs` at usd 0. A provider change stales the
earliest stage it made work for (image: style, bible, board; video: previz, generate; voice and
sfx: edit) and everything after it, clears the quote when that reaches previz, and returns
`staled`, `quote_cleared` and `needs_budget`. A manifest from before providers existed reads as all-fal.

Paid calls: fal.py, kie.py, codex_image.py and credits_image.py refuse to run inside a project
folder without --project; with it they check `call_gate`: the stage gate, the hard gate for any
endpoint that makes video whatever --stage says, and the budget (none set refuses a paid call). A generate take
runs `fal.py|kie.py run --shot ID`, which takes endpoint, units and estimate from the quote and
refuses a take past the planned number without `--extra-take --reason`; `selects.py next-take
--json` prints that command. ElevenLabs, called directly, goes through `cost --check` with the
estimate before the call and `cost` with the billed amount after it.

Quote: `quote` records previz/quote.json as quote.py wrote it (record_usd), bound to the file's
sha256, the shot list's and the video provider; the hard gate re-hashes and refuses a stale quote
or a manifest quote with no binding.
`providers --stage STAGE` prints, per capability, the command template for the project's
own provider (`command: null` with a note for coded and local).

Source: `generated` (shots come from a video model), `coded` (the film is built in
HyperFrames: `generate` is off, `previz` submits the composition or `previz/quote.json` and
approves on a recorded $0 quote from quote.py, an animatic is optional), `footage`, `hybrid`. `init --providers
video=coded` sets `coded` on every profile but footage-edit, hybrid-edit and product-walkthrough (`--source`
overrides); `set providers.video=coded` switches a project to coded and turns generate off,
`set providers.video=<fal|kie|host>` switches back, turns it on and stales previz. Manifests without
`source` read as before.

Subcommands:
  init      --root DIR --slug SLUG --title T --profile P [--aspect 9:16]
            [--seconds 45] [--platforms tiktok,reels] [--budget 25]
            [--run-mode gated|auto] [--auto-from STAGE] [--source generated|coded]
            [--providers image=coded,video=coded,voice=local,sfx=local]
  list      --root DIR
  resolve   [--root DIR] [--project DIR]        project + config in one JSON
  status    --project DIR
  gate      --project DIR STAGE
  start     STAGE|story [--root DIR] [--project DIR]  resolve, then open the stage
  gate-check STAGE --project DIR [--skills-root DIR] [--json]
  submit    --project DIR STAGE --artifact PATH [--note TEXT] [--skills-root DIR]
  approve   --project DIR STAGE --user-said "<words>" [--accept-failing "<reason>"] [--note TEXT]
  approve   --project DIR STAGE --auto --note TEXT [--waive mix] [--skills-root DIR]
  skip      --project DIR STAGE --reason TEXT
  enable    --project DIR STAGE
  reopen    --project DIR STAGE [--note TEXT]
  set       --project DIR [--budget X] KEY=VALUE ...   (budget_usd, aspect, target_seconds, platforms, title,
                                           run_mode, auto_from, providers.image, providers.video,
                                           providers.voice, providers.sfx)
  providers --project DIR --stage STAGE          command template per capability
  quote     --project DIR                  record previz/quote.json (quote.py build --record runs it)
  ack-budget --project DIR --reason TEXT [--cap-usd X]   new cap, default the quote
  cost      --project DIR --stage S --endpoint E --usd X [--units N] [--request-id R] [--note T] [--check]
  profiles
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1
MANIFEST = "production.json"
STAGES = ["treatment", "script", "style", "bible", "board", "previz", "generate", "edit", "deliver"]
HARD_GATE = "generate"
RUN_MODES = ("gated", "auto")
SOURCES = ("generated", "coded", "footage", "hybrid")
FIXED_SOURCE_PROFILES = ("footage-edit", "hybrid-edit", "product-walkthrough")  # their source is the profile's; providers.video never changes it

PROVIDERS: dict[str, tuple[str, ...]] = {
    "image": ("coded", "host", "fal", "kie", "codex-cli", "bikinmotion"),
    "video": ("coded", "host", "fal", "kie"),
    "voice": ("local", "host", "fal", "elevenlabs"),
    "sfx": ("local", "fal", "elevenlabs"),
}
DEFAULT_PROVIDERS = {"image": "coded", "video": "coded", "voice": "local", "sfx": "local"}
LEGACY_PROVIDERS = {"image": "fal", "video": "fal", "voice": "fal", "sfx": "fal"}  # manifests before 0.6
PAID_PROVIDERS = {"fal", "kie", "elevenlabs"}  # spend against the budget; host and codex-cli bill the
# user's own plan, bikinmotion the account's image credits
# The stages whose work a provider makes: changing it stales the earliest of them that has work, and everything after.
PROVIDER_STAGES = {"image": ("style", "bible", "board"), "video": ("previz", "generate"),
                   "voice": ("edit",), "sfx": ("edit",)}
WORK = ("approved", "awaiting_approval", "in_progress")
# A skill that owns several stages: `start story` opens the first of them still open.
SKILL_STAGES = {"story": ("treatment", "script")}
QUOTE_FILE = "previz/quote.json"
SHOTLIST_FILE = "board/shotlist.json"
# Endpoint ids that make video: these meet the hard gate whatever --stage says.
VIDEO_MODEL = re.compile(r"video|veo|kling|hailuo|seedance|sora|lipsync|runway|pika|luma|(^|/)wan[/-]|i2v|t2v", re.I)
TAKE_FILE = re.compile(r"^take-(\d{2,})(?:-\d{2})?$")
TAKE_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".json"}

_ALL = {s: True for s in STAGES}
PROFILES: dict[str, dict] = {
    "short-reel": {"stages": {**_ALL, "bible": False}, "aspect": "9:16", "seconds": 45,
                   "platforms": ["tiktok", "reels", "shorts"], "source": "generated"},
    "long-form": {"stages": dict(_ALL), "aspect": "16:9", "seconds": 480,
                  "platforms": ["youtube"], "source": "generated"},
    "short-film": {"stages": dict(_ALL), "aspect": "2.39:1", "seconds": 300,
                   "platforms": ["youtube", "vimeo"], "source": "generated"},
    "animated-story": {"stages": dict(_ALL), "aspect": "16:9", "seconds": 180,
                       "platforms": ["youtube"], "source": "generated"},
    "explainer": {"stages": {**_ALL, "bible": False}, "aspect": "16:9", "seconds": 120,
                  "platforms": ["youtube", "web"], "source": "generated"},
    "music-video": {"stages": {**_ALL, "script": False}, "aspect": "16:9", "seconds": 210,
                    "platforms": ["youtube"], "source": "generated"},
    "footage-edit": {"stages": {s: s in ("style", "edit", "deliver") for s in STAGES}, "aspect": "9:16",
                     "seconds": 60, "platforms": ["tiktok", "reels", "shorts"], "source": "footage"},
    "hybrid-edit": {"stages": {s: s in ("style", "board", "previz", "generate", "edit", "deliver") for s in STAGES},
                    "aspect": "9:16", "seconds": 60, "platforms": ["tiktok", "reels", "shorts"], "source": "hybrid"},
    # Software launches: built from the product's own captured UI, so the bible stays off.
    "launch-film": {"stages": {**_ALL, "bible": False}, "aspect": "16:9", "seconds": 45,
                    "platforms": ["youtube", "web", "x", "linkedin"], "source": "generated"},
    "feature-drop": {"stages": {**_ALL, "bible": False}, "aspect": "1:1", "seconds": 15,
                     "platforms": ["x", "linkedin", "reels"], "source": "generated"},
    "product-walkthrough": {"stages": {**_ALL, "bible": False}, "aspect": "16:9", "seconds": 90,
                            "platforms": ["youtube", "web"], "source": "hybrid"},
}

PROJECT_DIRS = ["story", "style", "bible", "board", "previz", "shots", "footage/source", "footage/proxies",
                "footage/transcripts", "audio/vo", "audio/music", "audio/sfx", "edit", "deliver", "fal"]

# .bikinmotion is where setup writes; .pawbytes is where installs before the rebrand wrote, still read.
CONFIG_DIRS = (Path(".bikinmotion") / "config", Path(".pawbytes") / "config")
CONFIG_FILES = ("config.yaml", "config.user.yaml")
CORE_CONFIG_KEYS = ("user_name", "communication_language", "document_output_language", "output_folder")
MODULE = "vid"

# Which sibling skill ships each script gate-check runs.
SKILL_SCRIPTS = {"script.py": "bikin-story", "styles.py": "bikin-style", "refs.py": "bikin-bible",
                 "shotlist.py": "bikin-storyboard", "layers.py": "bikin-storyboard", "selects.py": "bikin-generate",
                 "polish.py": "bikin-generate", "footage.py": "bikin-edit", "mix.py": "bikin-edit",
                 "animate.py": "bikin-edit",
                 "qc.py": "bikin-deliver"}
CHECK_TIMEOUT = 900

# The artifacts the HyperFrames stages submit (the composition first); other stages take any path.
STAGE_ARTIFACTS = {
    "previz": {"previz/hyperframes/index.html": "the previz composition (default)",
               "previz/quote.json": "coded source only: the recorded $0 quote",
               "previz/animatic.mp4": "only when the user asked for a rendered animatic"},
    "edit": {"edit/hyperframes/index.html": "the cut's composition (default)",
             "edit/picture-lock.mp4": "only when the user asked for a render and the file exists"},
}
MIX_LUFS = (-16.0, -14.0)  # integrated loudness window for the edit's mix
MIX_PEAK_DBTP = -1.0
# The HyperFrames checks (lint, review sheets, mix) take minutes on a heavy composition; their results are
# kept per stage in {project}/.gate-cache/ and reused while the composition's files are unchanged.
GATE_CACHE = ".gate-cache"
EARSHOT = "earshot"  # https://github.com/Leonxlnx/earshot (not the PyPI package of that name)
COMP_CACHE_DIRS = ("node_modules", "renders")  # plus every dot folder (.hyperframes, .thumbnails, ...)


class Fail(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False), flush=True)
    sys.exit(code)


class manifest_lock:
    """Serialise read-modify-write of production.json across processes (parallel fal.py runs)."""

    def __init__(self, project: Path, timeout: float = 30.0):
        self.path = project / ".production.lock"
        self.timeout = timeout

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:  # a lock older than the timeout belongs to a crashed process
                    if time.time() - self.path.stat().st_mtime > self.timeout:
                        self.path.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.time() > deadline:
                    raise Fail(f"{self.path} is held by another process; retry in a moment")
                time.sleep(0.1)

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)
        return False


def load(project: Path) -> dict:
    path = project / MANIFEST
    if not path.is_file():
        raise Fail(f"no {MANIFEST} in {project}; create the project with `production.py init`")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def save(project: Path, data: dict) -> None:
    data["updated"] = now()
    data["spent_usd"] = round(sum(c.get("usd", 0) for c in data.get("costs", [])), 4)
    fd, tmp = tempfile.mkstemp(dir=project, prefix=".production.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    for attempt in range(20):  # Windows refuses the replace while a reader holds the file open
        try:
            os.replace(tmp, project / MANIFEST)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def log(data: dict, event: str, stage: str | None = None, note: str | None = None, **extra) -> None:
    entry = {"at": now(), "event": event}
    if stage:
        entry["stage"] = stage
    if note:
        entry["note"] = note
    entry.update(extra)
    data.setdefault("history", []).append(entry)


def check_stage(stage: str) -> str:
    if stage not in STAGES:
        raise Fail(f"unknown stage '{stage}'; stages are {', '.join(STAGES)}")
    return stage


def provider_pairs(spec: str | None) -> list[tuple[str, str]]:
    """`image=coded,video=fal` as (capability, provider) pairs, unvalidated."""
    pairs = []
    for item in (spec or "").split(","):
        if not item.strip():
            continue
        if "=" not in item:
            raise Fail(f"--providers expects CAPABILITY=PROVIDER, got '{item}'")
        cap, value = (x.strip() for x in item.split("=", 1))
        pairs.append((cap, value))
    return pairs


def parse_providers(spec: str | None, base: dict | None = None) -> dict:
    """`image=coded,video=fal` over `base` (default: the free set); unknown keys or values fail."""
    providers = dict(base or DEFAULT_PROVIDERS)
    for cap, value in provider_pairs(spec):
        set_provider(providers, cap, value)
    return providers


def set_provider(providers: dict, cap: str, value: str) -> None:
    if cap not in PROVIDERS:
        raise Fail(f"unknown capability '{cap}'; capabilities are {', '.join(PROVIDERS)}")
    if value not in PROVIDERS[cap]:
        raise Fail(f"{cap} provider must be one of {', '.join(PROVIDERS[cap])}, got '{value}'")
    providers[cap] = value


def providers_of(data: dict) -> dict:
    return data.get("providers") or dict(LEGACY_PROVIDERS)


def paid_providers(data: dict) -> list[str]:
    """Capabilities whose provider spends against the budget."""
    return [cap for cap, value in providers_of(data).items() if value in PAID_PROVIDERS]


def source_of(data: dict) -> str:
    """The manifest's source; one written before `source` existed reads as its profile's (generated)."""
    return data.get("source") or PROFILES.get(data.get("profile"), {}).get("source") or "generated"


def sync_source(data: dict) -> str | None:
    """After a video provider change: coded ↔ generated, generate off ↔ on. Returns the note to log."""
    if data.get("profile") in FIXED_SOURCE_PROFILES:
        return None
    video = providers_of(data)["video"]
    current = source_of(data)
    generate = data["stages"][HARD_GATE]
    if video == "coded" and current != "coded":
        data["source"] = "coded"
        generate["status"] = "off"
        return "source coded: the film is built in HyperFrames; generate off"
    if video != "coded" and current == "coded":
        data["source"] = "generated"
        if generate["status"] == "off":
            generate["status"] = "pending"
        return f"source generated: shots come from {video}; generate on"
    return None


def stale_from(data: dict, first: str) -> list[str]:
    """Mark `first` and every later stage with work (approved, awaiting, in progress) stale."""
    staled = []
    for stage in STAGES[STAGES.index(first):]:
        if data["stages"][stage]["status"] in WORK:
            data["stages"][stage]["status"] = "stale"
            staled.append(stage)
    return staled


def clear_quote(data: dict) -> bool:
    """Drop the recorded quote and any accepted overage; True when there was one."""
    had = data.get("quoted_usd") is not None
    data["quoted_usd"] = None
    data["quote"] = None
    data["budget_ack"] = None
    return had


def effective_budget(data: dict) -> float | None:
    """The budget, or the cap the user acknowledged going over it to."""
    ack = data.get("budget_ack") or {}
    if ack.get("cap_usd") is not None:
        return ack["cap_usd"]
    return data.get("budget_usd")


def budget_missing(data: dict) -> list[str]:
    """A paid provider with no budget: nothing would cap its spend."""
    paid = paid_providers(data)
    if paid and data.get("budget_usd") is None:
        return [f"paid provider(s) for {', '.join(paid)} and no budget; `production.py set budget_usd=N` "
                "(or pass --budget in the same call)"]
    return []


def file_sha256(path: Path) -> str | None:
    """sha256 of a file, or of a folder's sorted (path, content) pairs; None when it does not exist."""
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if path.is_dir():
        h = hashlib.sha256()
        for f in sorted(x for x in path.rglob("*") if x.is_file()):
            h.update(f.relative_to(path).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
        return h.hexdigest()
    return None


def quote_reasons(project: Path, data: dict) -> list[str]:
    """Why the recorded quote cannot be trusted: none, typed rather than bound to previz/quote.json,
    or the quote, the shot list or the video provider changed since it was recorded."""
    usd = data.get("quoted_usd")
    if usd is None:
        return ["no quote recorded; `quote.py build --record` prices the shot list and records it"]
    bound = data.get("quote") or {}
    if not bound.get("sha256"):
        return [f"the recorded quote ${usd:.2f} is a typed number, not bound to {QUOTE_FILE}; "
                "rebuild and record it with `quote.py build --record`"]
    reasons = []
    if file_sha256(project / QUOTE_FILE) != bound["sha256"]:
        reasons.append(f"{QUOTE_FILE} changed or is gone since it was recorded; rebuild it with `quote.py build --record`")
    if file_sha256(project / SHOTLIST_FILE) != bound.get("shotlist_sha256"):
        reasons.append(f"{SHOTLIST_FILE} changed since the quote; rebuild it with `quote.py build --record`")
    video = providers_of(data)["video"]
    if bound.get("video") != video:
        reasons.append(f"the quote priced video provider {bound.get('video')}, the project now uses {video}; "
                       "rebuild it with `quote.py build --record`")
    return reasons


def hard_gate_reasons(project: Path, data: dict) -> list[str]:
    """What any video generation needs: previz approved, a bound quote, and a budget it fits."""
    reasons = []
    if data["stages"]["previz"]["status"] != "approved":
        reasons.append("hard gate: previz (the animatic) must be approved before any video generation")
    quote = quote_reasons(project, data)
    reasons += [f"hard gate: {r}" for r in quote]
    reasons += [f"hard gate: {r}" for r in budget_missing(data)]
    budget = effective_budget(data)
    if not quote and budget is not None and data["quoted_usd"] > budget:
        reasons.append(f"hard gate: quote ${data['quoted_usd']:.2f} exceeds budget ${budget:.2f}; "
                       "raise the budget or record `ack-budget --reason`")
    return reasons


def gate_reasons(project: Path, data: dict, stage: str) -> list[str]:
    stages = data["stages"]
    reasons: list[str] = []
    if stages[stage]["status"] == "off":
        reasons.append(f"{stage} is off for profile {data['profile']}; turn it on with `enable {stage}`")
    for prior in STAGES[: STAGES.index(stage)]:
        st = stages[prior]["status"]
        if st in ("off", "approved", "skipped"):
            continue
        reasons.append(f"{prior} is {st}; it must be approved or skipped first")
    if stage == HARD_GATE:
        reasons += hard_gate_reasons(project, data)
    return reasons


def is_auto(data: dict, stage: str) -> bool:
    """True when the director, not the user, reviews this stage's gate."""
    if data.get("run_mode", "gated") != "auto":
        return False
    return STAGES.index(stage) >= STAGES.index(data.get("auto_from") or STAGES[0])


def auto_reasons(project: Path, data: dict, stage: str, note: str | None) -> list[str]:
    """Why `approve --auto` must not record this stage."""
    reasons: list[str] = []
    if data.get("run_mode", "gated") != "auto":
        reasons.append("run_mode is gated: the user approves; `set run_mode=auto` to run on auto")
    elif not is_auto(data, stage):
        reasons.append(f"{stage} is before auto_from ({data.get('auto_from')}): the user approves it")
    if not note:
        reasons.append("an auto approval needs --note naming the checks run and what was looked at")
    if stage == "previz":
        quote = quote_reasons(project, data)
        if quote:
            reasons += [f"previz on auto: {r}" for r in quote]
        elif data["quoted_usd"] > 0 or paid_providers(data):
            budget = effective_budget(data)
            if budget is None:
                reasons.append("previz on auto needs a budget to compare the quote with; `set budget_usd=`")
            elif data["quoted_usd"] > budget:
                reasons.append(f"quote ${data['quoted_usd']:.2f} exceeds budget ${budget:.2f}: "
                               "only the user can raise the budget or `ack-budget`")
    return reasons


def next_stage(data: dict) -> str | None:
    for s in STAGES:
        if data["stages"][s]["status"] not in ("off", "approved", "skipped"):
            return s
    return None


def summary(data: dict, project: Path) -> dict:
    nxt = next_stage(data)
    return {
        "project": str(project), "slug": data["slug"], "title": data["title"], "profile": data["profile"],
        "source": source_of(data), "aspect": data.get("aspect"), "target_seconds": data.get("target_seconds"),
        "platforms": data.get("platforms"), "budget_usd": data.get("budget_usd"),
        "quoted_usd": data.get("quoted_usd"), "spent_usd": data.get("spent_usd", 0),
        "run_mode": data.get("run_mode", "gated"), "auto_from": data.get("auto_from", STAGES[0]),
        "providers": providers_of(data), "paid_providers": paid_providers(data),
        "stages": {s: data["stages"][s] for s in STAGES},
        "next_stage": nxt,
        "next_blocked_by": gate_reasons(project, data, nxt) if nxt else [],
        "auto_gate": is_auto(data, nxt) if nxt else False,
        "done": nxt is None,
    }


# ---------------------------------------------------------------- config (.bikinmotion/config)

_KEY = re.compile(r"[A-Za-z_][\w.-]*")
_NUMBER = re.compile(r"-?\d+(\.\d+)?([eE][-+]?\d+)?")


_DQ = re.compile(r'"((?:[^"\\]|\\.)*)"')
_SQ = re.compile(r"'((?:[^']|'')*)'")


def _scalar(raw: str):
    v = raw.strip()
    if v and v[0] in "\"'":
        m = (_DQ if v[0] == '"' else _SQ).match(v)
        if m:  # anything after the closing quote is a comment
            return m.group(1).replace('\\"', '"') if v[0] == '"' else m.group(1).replace("''", "'")
        v = v[1:]  # a quote pyyaml wrapped and this parser could not rejoin: keep the text
    elif " #" in v:
        v = v.split(" #", 1)[0].rstrip()
    low = v.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("", "null", "~"):
        return None
    if _NUMBER.fullmatch(v):
        return float(v) if any(c in v for c in ".eE") else int(v)
    return v


def _unterminated(raw: str) -> bool:
    return bool(raw) and raw[0] in "\"'" and not (len(raw) >= 2 and raw[-1] == raw[0])


def _looks_like_key(stripped: str) -> bool:
    key, colon, value = stripped.partition(":")
    return bool(colon) and bool(_KEY.fullmatch(key.strip().strip("'\""))) and (value == "" or value.startswith(" "))


def parse_yaml_subset(text: str) -> dict:
    """The YAML the suite's config files use: `key: value` at the root and one level of nesting
    under a `section:` line. A value wrapped over several lines (pyyaml's dump of a long string)
    is joined; comments, lists, block scalars and deeper nesting are skipped rather than parsed."""
    root: dict = {}
    section: dict | None = None
    section_indent: int | None = None
    pending: list[tuple[dict, str]] = []  # raw values to convert once their continuation lines are in
    last: list | None = None  # [container, key, indent] of the value a wrapped line continues
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        if last is not None and indent > last[2] and not stripped.startswith("- ") \
                and (_unterminated(last[0][last[1]]) or not _looks_like_key(stripped)):
            last[0][last[1]] += " " + stripped
            continue
        last = None
        if stripped.startswith("- ") or not _looks_like_key(stripped):
            continue
        key, _, value = stripped.partition(":")
        key = key.strip().strip("'\"")
        value = value.strip()
        block = value in ("|", ">", "|-", ">-")
        if indent == 0:
            if value == "":
                section = {}
                section_indent = None
                root[key] = section
                continue
            section = None
            root[key] = "" if block else value
            if not block:
                pending.append((root, key))
                last = [root, key, indent]
            continue
        if section is None:
            continue
        if section_indent is None:
            section_indent = indent
        if indent != section_indent or value == "":
            continue
        if block:
            section[key] = ""
            continue
        section[key] = value
        pending.append((section, key))
        last = [section, key, indent]
    for container, key in pending:
        container[key] = _scalar(container[key])
    return root


def load_yaml(path: Path) -> dict:
    """pyyaml when the environment has it (optional, not a dependency), else the stdlib subset parser."""
    text = path.read_text(encoding="utf-8-sig")
    try:
        import yaml  # type: ignore
    except ImportError:
        return parse_yaml_subset(text)
    try:
        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    except Exception:  # a file pyyaml rejects: the subset parser still reads the keys it can
        return parse_yaml_subset(text)


def find_config_root(starts: list[Path]) -> Path | None:
    """The nearest ancestor of any start that holds .bikinmotion/config/config*.yaml (or the older .pawbytes/config)."""
    for start in starts:
        try:
            here = start.resolve()
        except OSError:
            continue
        for folder in [here, *here.parents]:
            if config_dir(folder) is not None:
                return folder
    return None


def config_dir(root: Path) -> Path | None:
    """The config folder under root that holds a config file, .bikinmotion first."""
    return next((root / d for d in CONFIG_DIRS if any((root / d / name).is_file() for name in CONFIG_FILES)), None)


def read_config(root: Path | None) -> dict:
    """config.yaml (root keys + the `vid` section) overlaid with config.user.yaml (user keys at its root,
    module user settings flat or under `vid`)."""
    merged: dict = {}
    vid: dict = {}
    folder = config_dir(root) if root is not None else None
    if folder is not None:
        for name in CONFIG_FILES:
            path = folder / name
            if not path.is_file():
                continue
            data = load_yaml(path)
            module = data.get(MODULE)
            if isinstance(module, dict):
                vid.update(module)
            for key, value in data.items():
                if key == MODULE or isinstance(value, dict):
                    continue  # another module's section
                if name == "config.user.yaml" and key not in CORE_CONFIG_KEYS:
                    vid[key] = value  # a module user setting (image_provider, codex_path, ...) overrides vid.*
                else:
                    merged[key] = value
    if root is not None:
        def fill(v):
            return v.replace("{project-root}", str(root)) if isinstance(v, str) else v
        vid = {k: fill(v) for k, v in vid.items()}
        merged = {k: fill(v) for k, v in merged.items()}
    return {"communication_language": merged.get("communication_language"),
            "user_name": merged.get("user_name"),
            **{k: v for k, v in merged.items() if k not in ("communication_language", "user_name")},
            MODULE: vid}


def config_payload(a) -> dict:
    """projects_folder, config_missing, config: the fields every activation needs."""
    starts = [Path(x) for x in (getattr(a, "root", None), getattr(a, "project", None)) if x] + [Path.cwd()]
    root = find_config_root(starts)
    config = read_config(root)
    folder = a.root or config[MODULE].get("projects_folder")
    return {"projects_folder": str(folder) if folder else None, "config_missing": root is None,
            "config_root": str(root) if root else None, "config": config}


# ---------------------------------------------------------------- resolve / start

def _catalog_module():
    """catalog.py beside this script, else in a sibling skill; None when neither has it."""
    here = Path(__file__).resolve().parent
    path = next((c for c in [here / "catalog.py", *sorted(here.parent.parent.glob("bikin-*/scripts/catalog.py"))]
                 if c.is_file()), None)
    if path is None:
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("pawvid_catalog", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mcp_state(project: Path | None) -> dict:
    """The bikinmotion MCP step before stage work: the picked items the project has not stored, and the calls."""
    own = Path(__file__).resolve().parent.parent / "SKILLS_VERSION"
    version = own.read_text(encoding="utf-8").strip() if own.is_file() else None
    start = (f"Call the bikinmotion start_production tool once this session with skills_version {version}"
             if version else "Call the bikinmotion start_production tool once this session")
    mod = _catalog_module()
    if mod is None:
        return {"skills_version": version, "picked": [], "missing": [],
                "next": "catalog.py is missing beside this skill; ask the user to reinstall the bikinmotion skills."}
    if project is None:
        return {"skills_version": version, "picked": [], "missing": [], "next": f"{start}, then pick a project."}
    state = mod.picked(project)
    return {"skills_version": version, "picked": state["picked"], "missing": state["missing"],
            "next": f"{start} and keep its handle. Then {state['next']}."}


RECIPE_BAR = "references/recipe-bar.md"
# The sections whose stored items a gate expects on screen: style puts them in the lock, edit in the cut.
GATE_SECTIONS = {"style": ("visual", "edit", "captions", "presets"), "edit": ("effects", "shots", "captions", "presets")}
BAR_STAGES = ("style", "board", "previz", "edit")


def stage_recipes(project: Path, stage: str) -> list[dict]:
    """The stored catalog items this stage builds from; empty without catalog.py or stored items."""
    mod = _catalog_module()
    if mod is None or not hasattr(mod, "recipes") or stage not in getattr(mod, "STAGE_SECTIONS", {}):
        return []
    return mod.recipes(project, stage)


def recipes_next(stage: str, rows: list[dict]) -> str:
    if not rows:
        return (f"No stored recipe covers {stage}. Before building anything a viewer sees, choose from the catalog "
                "(the bikinmotion list_recipes tool), fetch each choice with get_recipe (detailed) and store it "
                "with `catalog.py put`, rather than inventing the look or the motion.")
    return ("These recipes are the build spec: the user chose each by its preview, and `beats` says how it moves. "
            "Read each `file` (its `detail` and `reference`) before building, rebuild the reference on this "
            "project's subject, and name the recipe where you apply it (a shot's `recipes`, `fx.py log add`, the "
            f"style lock). The gate judges the output against them: {RECIPE_BAR}.")


def recipes_check(project: Path, stage: str) -> dict | None:
    """Every stored item this gate owns is applied somewhere; None when the gate owns none."""
    owned = [r for r in stage_recipes(project, stage) if r["recipe"].split("/", 1)[0] in GATE_SECTIONS.get(stage, ())]
    if not owned:
        return None
    unused = [r for r in owned if not r["applied"]]
    if unused:
        summary = (f"{len(unused)} stored recipe(s) never applied: " + ", ".join(r["recipe"] for r in unused)[:400]
                   + ". Build each into the " + ("lock" if stage == "style" else "cut")
                   + " (a shot's `recipes`, `fx.py log add`), or delete its file under catalog/ when the user "
                     "dropped the pick")
    else:
        summary = f"{len(owned)} stored recipe(s) applied: " + ", ".join(r["recipe"] for r in owned)[:400]
    return {"name": "recipes", "cmd": "catalog.py recipes", "ok": not unused, "exit": None, "summary": summary}


def list_projects(root: Path) -> list[dict]:
    projects = []
    if root.is_dir():
        for m in sorted(root.glob(f"*/{MANIFEST}")):
            try:
                data = json.loads(m.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                projects.append({"project": str(m.parent), "error": "unreadable manifest"})
                continue
            projects.append({"project": str(m.parent), "slug": data.get("slug"), "title": data.get("title"),
                             "profile": data.get("profile"), "source": source_of(data),
                             "next_stage": next_stage(data), "updated": data.get("updated")})
    return projects


def resolve_payload(a) -> tuple[dict, Path | None, int]:
    """(payload, project, exit code): the project named by --project, else the only active one under the root."""
    base = config_payload(a)
    if a.project:
        project = Path(a.project)
        data = load(project)
    else:
        folder = base["projects_folder"]
        if not folder:
            return {"ok": False, "reason": "no-project", "candidates": [], **base, "mcp": mcp_state(None),
                    "error": "no --root and no vid.projects_folder in the config; run bikin-setup or pass --root"}, None, 1
        active = [p for p in list_projects(Path(folder)) if p.get("next_stage")]
        if len(active) > 1:
            return {"ok": False, "reason": "several-active", "candidates": active, **base, "mcp": mcp_state(None)}, None, 1
        if not active:
            return {"ok": False, "reason": "no-project", "candidates": [], **base, "mcp": mcp_state(None)}, None, 1
        project = Path(active[0]["project"])
        data = load(project)
    status = summary(data, project)
    return {"ok": True, "project": str(project), "slug": data["slug"], "candidates": [],
            "status": status, "providers": status["providers"], "paid_providers": status["paid_providers"],
            "source": status["source"], **base, "mcp": mcp_state(project)}, project, 0


def cmd_resolve(a) -> None:
    payload, _, code = resolve_payload(a)
    out(payload, code)


def start_stage(name: str, data: dict) -> str | None:
    """The stage `start NAME` opens: NAME itself, or for a skill that owns several stages (`story`) the first
    of them not yet approved, skipped or off; None when that skill has nothing left open."""
    if name in SKILL_STAGES:
        return next((s for s in SKILL_STAGES[name] if data["stages"][s]["status"] not in ("approved", "skipped", "off")),
                    None)
    return check_stage(name)


def cmd_start(a) -> None:
    payload, project, code = resolve_payload(a)
    if not payload["ok"]:
        out(payload, code)
    with manifest_lock(project):
        data = load(project)
        stage = start_stage(a.stage, data)
        nxt = next_stage(data)
        if stage is None:
            out({**payload, "ok": False, "reason": "done", "skill": a.stage, "next_stage": nxt,
                 "hint": f"{' and '.join(SKILL_STAGES[a.stage])} are approved, skipped or off; the next stage is "
                         f"{nxt}; `reopen <stage>` when the user wants to change one"}, 1)
        if data["stages"][stage]["status"] == "approved":
            out({**payload, "ok": False, "reason": "approved", "stage": stage, "next_stage": nxt,
                 "hint": f"{stage} is approved; the next stage is {nxt}. `reopen {stage}` only when the user "
                         "wants to change it (later stages become stale)"}, 1)
        reasons = gate_reasons(project, data, stage)
        if reasons:
            out({**payload, "ok": False, "stage": stage, "reasons": reasons}, 1)
        entry = data["stages"][stage]
        entry["status"] = "in_progress"
        entry["in_progress_at"] = now()
        log(data, "start", stage)
        save(project, data)
    status = summary(data, project)
    rows = stage_recipes(project, stage)
    out({**payload, "stage": stage, "stage_status": "in_progress", "status": status,
         "next_stage": status["next_stage"], "recipes": rows, "recipes_next": recipes_next(stage, rows)})


# ---------------------------------------------------------------- commands

def cmd_init(a) -> None:
    if a.profile not in PROFILES:
        raise Fail(f"unknown profile '{a.profile}'; profiles are {', '.join(PROFILES)}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", a.slug):
        raise Fail("slug must be lowercase letters, digits and hyphens")
    project = Path(a.root) / a.slug
    if (project / MANIFEST).exists():
        raise Fail(f"project already exists: {project}")
    prof = PROFILES[a.profile]
    auto_from = check_stage(a.auto_from) if a.auto_from else STAGES[0]
    providers = parse_providers(a.providers)
    source = prof["source"]
    if a.source:
        if a.profile in FIXED_SOURCE_PROFILES:
            raise Fail(f"profile {a.profile} is always source {source}; --source does not apply")
        source = a.source
    elif a.profile not in FIXED_SOURCE_PROFILES and ("video", "coded") in provider_pairs(a.providers):
        source = "coded"
    if a.budget is not None and a.budget <= 0:
        raise Fail(f"--budget must be positive, got {a.budget:g}")
    missing = budget_missing({"providers": providers, "budget_usd": a.budget})
    if missing:
        out({"ok": False, "needs_budget": True, "reasons": missing}, 1)
    stages = dict(prof["stages"])
    if source == "coded":
        stages[HARD_GATE] = False
    project.mkdir(parents=True, exist_ok=True)
    for d in PROJECT_DIRS:
        (project / d).mkdir(parents=True, exist_ok=True)
    data = {
        "schema": SCHEMA, "slug": a.slug, "title": a.title, "profile": a.profile, "source": source,
        "aspect": a.aspect or prof["aspect"], "target_seconds": a.seconds or prof["seconds"],
        "platforms": a.platforms.split(",") if a.platforms else prof["platforms"],
        "budget_usd": a.budget, "quoted_usd": None, "quote": None, "budget_ack": None, "spent_usd": 0,
        "run_mode": a.run_mode or "gated", "auto_from": auto_from, "providers": providers,
        "created": now(),
        "stages": {s: {"status": "pending" if stages[s] else "off"} for s in STAGES},
        "costs": [], "history": [],
    }
    log(data, "init", note=f"profile {a.profile}, source {source}")
    save(project, data)
    out({"ok": True, **summary(data, project)})


def cmd_list(a) -> None:
    root = Path(a.root)
    out({"ok": True, "root": str(root), "projects": list_projects(root)})


def cmd_status(a) -> None:
    project = Path(a.project)
    out({"ok": True, **summary(load(project), project)})


def cmd_gate(a) -> None:
    project = Path(a.project)
    data = load(project)
    stage = check_stage(a.stage)
    reasons = gate_reasons(project, data, stage)
    out({"ok": not reasons, "stage": stage, "open": not reasons, "reasons": reasons}, 0 if not reasons else 1)


def artifact_path(project: Path, artifact: str) -> Path:
    p = Path(artifact)
    return p if p.is_absolute() else project / p


def artifact_reasons(project: Path, data: dict, stage: str, artifact: str) -> list[str]:
    """Why `submit STAGE --artifact PATH` is refused: the path must exist (project-relative or absolute);
    previz/quote.json is the previz artifact only in coded source."""
    rel = artifact.replace("\\", "/").lstrip("./")
    default = next(iter(STAGE_ARTIFACTS.get(stage, {})), None)
    if rel == "previz/quote.json" and stage == "previz" and source_of(data) != "coded":
        return [f"previz/quote.json is the previz artifact only in coded source ({source_of(data)} here); "
                f"submit {default}"]
    if not artifact_path(project, artifact).exists():
        hint = ""
        if rel == "edit/picture-lock.mp4":
            hint = (f"; submit {default} (the composition is reviewed in HyperFrames Studio and on its review "
                    "sheets) or render the lock first with `npx hyperframes render`")
        return [f"{artifact} does not exist{hint}; submit the file the user reviews"]
    return []


def stored_check(check: dict, artifact_sha: str | None) -> dict:
    """What the manifest keeps of a gate-check: the verdict per check, tied to the artifact it ran on."""
    keep = ("name", "ok", "summary", "measured", "skill_not_installed")
    return {"ok": check["ok"], "at": now(), "artifact_sha256": artifact_sha,
            "checks": [{k: c[k] for k in keep if k in c} for c in check["checks"]]}


def failing(check: dict) -> list[str]:
    return [f"{c['name']}: {c['summary']}" for c in check["checks"] if not c["ok"]]


def cmd_submit(a) -> None:
    """Record the artifact with its hash and the gate-check run on it. The check runs before the manifest lock is
    taken, because HyperFrames checks outlast the lock's timeout."""
    project = Path(a.project)
    stage = check_stage(a.stage)
    data = load(project)
    reasons = gate_reasons(project, data, stage) + artifact_reasons(project, data, stage, a.artifact)
    if reasons:
        out({"ok": False, "stage": stage, "reasons": reasons}, 1)
    status = data["stages"][stage]["status"]
    if status == "approved":
        raise Fail(f"{stage} is approved; use `reopen {stage}` so stages built on it are marked stale")
    if status == "off":
        raise Fail(f"{stage} is off for profile {data['profile']}; turn it on with `enable {stage}` first")
    sha = file_sha256(artifact_path(project, a.artifact))
    check = run_gate_check(project, data, stage, skills_root(a.skills_root), getattr(a, "fresh", False))
    with manifest_lock(project):
        data = load(project)
        entry = data["stages"][stage]
        entry.update(status="awaiting_approval", awaiting_approval_at=now(), artifact=a.artifact,
                     artifact_sha256=sha, gate_check=stored_check(check, sha))
        for key in ("user_said", "accepted_failing", "waived", "approved_by"):
            entry.pop(key, None)
        if a.note:
            entry["note"] = a.note
        log(data, "submit", stage, a.note)
        save(project, data)
    res = {"ok": True, "stage": stage, "status": "awaiting_approval", "artifact_sha256": sha,
           "next_stage": next_stage(data), "gate_check": check}
    if not check["ok"]:
        res["warning"] = ("gate-check failed: " + "; ".join(failing(check)) + ". Fix and submit again, or the user "
                          "approves anyway with `approve --user-said \"<their words>\" --accept-failing \"<reason>\"`")
    out(res)


def approve_flags(a) -> None:
    """The two ways to approve: the user's words, or the director's --auto review. Never both, never neither."""
    said = (a.user_said or "").strip()
    if a.auto and said:
        raise Fail("--auto records the director's review and --user-said the user's: pass one")
    if not a.auto and not said:
        raise Fail('approve needs --user-said "<the user\'s own words approving it>", or --auto with --note on an '
                   "auto run")
    if a.accept_failing is not None and (a.auto or not a.accept_failing.strip()):
        raise Fail("--accept-failing needs a reason and the user's words (--user-said); auto never passes a "
                   "failing check")
    if a.waive and not a.auto:
        raise Fail("--waive applies to --auto; the user's approval already covers what they looked at")


def cmd_approve(a) -> None:
    project = Path(a.project)
    stage = check_stage(a.stage)
    approve_flags(a)
    data = load(project)
    entry = data["stages"][stage]
    if not (entry["status"] == "awaiting_approval" or (entry["status"] == "stale" and entry.get("artifact"))):
        raise Fail(f"{stage} is {entry['status']}; submit an artifact before approving")
    reasons = gate_reasons(project, data, stage)
    sha = file_sha256(artifact_path(project, entry["artifact"]))
    if sha is None:
        reasons.append(f"the submitted artifact {entry['artifact']} is gone; submit it again")
    elif entry.get("artifact_sha256") and sha != entry["artifact_sha256"]:
        reasons.append(f"{entry['artifact']} changed since it was submitted; submit it again so the gate-check "
                       "and the approval cover what the user saw")
    if a.auto:
        reasons += auto_reasons(project, data, stage, a.note)
    if reasons:
        out({"ok": False, "stage": stage, "reasons": reasons}, 1)
    stored = entry.get("gate_check")
    fresh = a.auto or entry["status"] == "stale" or not stored or stored.get("artifact_sha256") != sha
    check = run_gate_check(project, data, stage, skills_root(a.skills_root),
                           getattr(a, "fresh", False)) if fresh else stored
    failed = failing(check)
    if failed and (a.auto or a.accept_failing is None):
        reasons += [f"gate-check failed: {f}" for f in failed]
        if not a.auto:
            reasons.append('the user may approve anyway: add --accept-failing "<their reason>"')
    unmeasured = [c["name"] for c in check["checks"] if c.get("measured") is False]
    if a.auto and set(unmeasured) - set(a.waive or []):
        reasons += [f"{name} not measured: `approve --auto` needs --waive {name}, which the note records"
                    for name in sorted(set(unmeasured) - set(a.waive or []))]
    if reasons:
        out({"ok": False, "stage": stage, "reasons": reasons, "gate_check": check}, 1)
    if a.auto:
        note = a.note + (f" | waived: {', '.join(a.waive)} (not measured)" if a.waive else "")
    else:
        note = f'user said: "{a.user_said.strip()}"' + (f" | {a.note}" if a.note else "")
        if failed:
            names = ", ".join(c["name"] for c in check["checks"] if not c["ok"])
            note += f" | accepted failing {names}: {a.accept_failing.strip()}"
    with manifest_lock(project):
        data = load(project)
        entry = data["stages"][stage]
        if entry.get("artifact_sha256") and entry["artifact_sha256"] != sha:
            raise Fail(f"{stage} was submitted again while approving; approve the new submission")
        entry.update(status="approved", approved_at=now(), approved_by="auto" if a.auto else "user", note=note,
                     gate_check=stored_check(check, sha) if fresh else stored)
        if not a.auto:
            entry["user_said"] = a.user_said.strip()
        if failed:
            entry["accepted_failing"] = {"reason": a.accept_failing.strip(), "checks": failed}
        if a.waive:
            entry["waived"] = list(a.waive)
        extra = {} if a.auto else {"user_said": a.user_said.strip()}
        log(data, "auto-approve" if a.auto else "approve", stage, note, **extra)
        save(project, data)
    out({"ok": True, "stage": stage, "status": "approved", "next_stage": next_stage(data), "gate_check": check})


def cmd_skip(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        data = load(project)
        stage = check_stage(a.stage)
        entry = data["stages"][stage]
        if stage == HARD_GATE or (stage == "previz" and data["stages"][HARD_GATE]["status"] != "off"):
            raise Fail(f"{stage} cannot be skipped: it guards paid video generation")
        if entry["status"] == "off":
            raise Fail(f"{stage} is already off for this profile")
        entry.update(status="skipped", skipped_at=now(), note=a.reason)
        log(data, "skip", stage, a.reason)
        save(project, data)
    out({"ok": True, "stage": stage, "status": "skipped", "next_stage": next_stage(data)})


def cmd_reopen(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        data = load(project)
        stage = check_stage(a.stage)
        if data["stages"][stage]["status"] == "off":
            raise Fail(f"{stage} is off; use `enable {stage}`")
        staled = stale_from(data, STAGES[STAGES.index(stage) + 1]) if stage != STAGES[-1] else []
        data["stages"][stage]["status"] = "in_progress"
        if STAGES.index(stage) <= STAGES.index("previz"):
            clear_quote(data)
        log(data, "reopen", stage, a.note or (f"staled {', '.join(staled)}" if staled else None))
        save(project, data)
    out({"ok": True, "stage": stage, "status": "in_progress", "staled": staled,
         "quote_cleared": data.get("quoted_usd") is None})


def cmd_enable(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        _cmd_enable(a, project)


def _cmd_enable(a, project: Path) -> None:
    data = load(project)
    stage = check_stage(a.stage)
    if data["stages"][stage]["status"] != "off":
        raise Fail(f"{stage} is already {data['stages'][stage]['status']}")
    data["stages"][stage]["status"] = "pending"
    log(data, "enable", stage)
    save(project, data)
    out({"ok": True, "stage": stage, "status": "pending"})


def cmd_set(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        _cmd_set(a, project)


def _cmd_set(a, project: Path) -> None:
    data = load(project)
    before = dict(providers_of(data))
    changed = {}
    source_note = None
    pairs = list(a.pairs) + ([f"budget_usd={a.budget}"] if a.budget is not None else [])
    if not pairs:
        raise Fail("nothing to set; pass KEY=VALUE pairs or --budget")
    for pair in pairs:
        if "=" not in pair:
            raise Fail(f"expected KEY=VALUE, got '{pair}'")
        key, value = pair.split("=", 1)
        if key == "budget_usd":
            data[key] = _number(key, value, allow_empty=True)
        elif key == "target_seconds":
            data[key] = int(_number(key, value))
        elif key == "platforms":
            data[key] = [p for p in value.split(",") if p]
        elif key in ("aspect", "title"):
            data[key] = value
        elif key == "run_mode":
            if value not in RUN_MODES:
                raise Fail(f"run_mode must be one of {', '.join(RUN_MODES)}, got '{value}'")
            data[key] = value
        elif key == "auto_from":
            data[key] = check_stage(value)
        elif key.startswith("providers."):
            providers = providers_of(data)
            cap = key[len("providers."):]
            set_provider(providers, cap, value)
            data["providers"] = providers
            if cap == "video":
                source_note = sync_source(data) or source_note
        else:
            raise Fail(f"cannot set '{key}'; settable keys: budget_usd, target_seconds, platforms, aspect, title, "
                       "run_mode, auto_from, providers.image, providers.video, providers.voice, providers.sfx")
        changed[key] = data["providers"][key[len("providers."):]] if key.startswith("providers.") else data[key]
    missing = budget_missing(data)
    if missing:
        out({"ok": False, "needs_budget": True, "reasons": missing, "changed": {}}, 1)
    moved = [cap for cap, value in providers_of(data).items() if before.get(cap) != value]
    owning = [s for cap in moved for s in PROVIDER_STAGES[cap] if data["stages"][s]["status"] in WORK]
    first = min(owning, key=STAGES.index) if owning else None
    staled = stale_from(data, first) if first else []
    quote_cleared = bool(first) and STAGES.index(first) <= STAGES.index("previz") and clear_quote(data)
    log(data, "set", note=json.dumps(changed))
    if source_note:
        log(data, "source", HARD_GATE, source_note)
    if staled:
        log(data, "provider-change", first, f"{', '.join(moved)} changed: staled {', '.join(staled)}"
            + ("; quote cleared" if quote_cleared else ""))
    save(project, data)
    out({"ok": True, "changed": changed, "source": source_of(data),
         "generate": data["stages"][HARD_GATE]["status"], "source_note": source_note, "staled": staled,
         "quote_cleared": quote_cleared, "needs_budget": bool(paid_providers(data))})


def _number(key: str, value: str, allow_empty: bool = False):
    if value == "" and allow_empty:
        return None
    try:
        num = float(value)
    except ValueError:
        raise Fail(f"{key} must be a number, got '{value}'")
    if num <= 0:
        raise Fail(f"{key} must be positive, got {value}")
    return num


def cmd_quote(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        _cmd_quote(a, project)


def read_doc(path: Path, what: str):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise Fail(f"no {what} at {path}")
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def _cmd_quote(a, project: Path) -> None:
    """The quote is what quote.py wrote: record_usd from previz/quote.json, bound to that file's hash, the shot
    list's hash and the video provider it priced, so neither a typed number nor a stale file opens the gate."""
    data = load(project)
    doc = read_doc(project / QUOTE_FILE, f"quote (`quote.py build --record` writes and records {QUOTE_FILE})")
    usd = doc.get("record_usd") if isinstance(doc, dict) else None
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or usd < 0:
        raise Fail(f"{QUOTE_FILE} has no record_usd of 0 or more; rebuild it with `quote.py build`")
    video = providers_of(data)["video"]
    if doc.get("video") != video:
        raise Fail(f"{QUOTE_FILE} priced video provider {doc.get('video')}, the project uses {video}; "
                   "rebuild it with `quote.py build --record`")
    shotlist = project / SHOTLIST_FILE
    if shotlist.is_file():
        planned = {r.get("id") for r in doc.get("shots") or [] if isinstance(r, dict)}
        board = {s.get("id") for s in read_doc(shotlist, "shot list").get("shots") or [] if isinstance(s, dict)}
        if planned != board:
            raise Fail(f"{QUOTE_FILE} does not plan the shots in {SHOTLIST_FILE}; rebuild it with `quote.py build`")
    data["quoted_usd"] = round(float(usd), 4)
    data["quote"] = {"file": QUOTE_FILE, "sha256": file_sha256(project / QUOTE_FILE),
                     "shotlist_sha256": file_sha256(shotlist), "video": video, "at": now()}
    data["budget_ack"] = None
    data.pop("quote_detail", None)
    log(data, "quote", "previz", f"${data['quoted_usd']:.2f}")
    save(project, data)
    budget = data.get("budget_usd")
    out({"ok": True, "quoted_usd": data["quoted_usd"], "budget_usd": budget, "bound": data["quote"],
         "over_budget": budget is not None and data["quoted_usd"] > budget})


def cmd_ack_budget(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        _cmd_ack_budget(a, project)


def _cmd_ack_budget(a, project: Path) -> None:
    data = load(project)
    cap = a.cap_usd if a.cap_usd is not None else data.get("quoted_usd")
    if cap is None:
        raise Fail("no quote recorded; pass --cap-usd with the amount the user accepted")
    data["budget_ack"] = {"at": now(), "reason": a.reason, "cap_usd": round(float(cap), 4),
                          "quoted_usd": data.get("quoted_usd"), "spent_usd": data.get("spent_usd", 0)}
    log(data, "ack-budget", note=a.reason)
    save(project, data)
    out({"ok": True, "budget_ack": data["budget_ack"]})


def cmd_cost(a) -> None:
    project = Path(a.project)
    with manifest_lock(project):
        _cmd_cost(a, project)


def _cmd_cost(a, project: Path) -> None:
    data = load(project)
    check_stage(a.stage)
    if a.check:
        reasons = call_reasons(project, data, a.stage, a.usd, video=False)
        out({"ok": not reasons, "checked": True, "logged": None, "stage": a.stage, "endpoint": a.endpoint,
             "estimate_usd": a.usd, "reasons": reasons, "budget_usd": data.get("budget_usd"),
             "spent_usd": data.get("spent_usd", 0)}, 0 if not reasons else 1)
    entry = {"at": now(), "stage": a.stage, "endpoint": a.endpoint, "usd": round(float(a.usd), 4)}
    if a.units is not None:
        entry["units"] = a.units
    if a.request_id:
        entry["request_id"] = a.request_id
    if a.note:
        entry["note"] = a.note
    data.setdefault("costs", []).append(entry)
    save(project, data)
    out({"ok": True, "logged": entry, "spent_usd": data["spent_usd"], "budget_usd": data.get("budget_usd")})


# ---------------------------------------------------------------- gate-check

def skills_root(explicit: str | None = None) -> Path:
    """Where the sibling skills live: the parent of this skill's folder (<root>/bikin-<x>/scripts/production.py).
    The canonical copy in the suite repo's _shared/scripts/ finds them under <repo>/src/."""
    if explicit:
        return Path(explicit)
    root = Path(__file__).resolve().parents[2]
    if not any(root.glob("bikin-*")) and (root / "src").is_dir() and any((root / "src").glob("bikin-*")):
        return root / "src"
    return root


def launcher() -> list[str]:
    """How a sibling script is run: `uv run` (PEP 723 header) or this interpreter when uv is absent."""
    return ["uv", "run"] if shutil.which("uv") else [sys.executable]


def _json_of(text: str):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        if start >= 0:
            try:
                return json.loads(text[start:])
            except json.JSONDecodeError:
                return None
        return None


def _items(value) -> list[str]:
    if isinstance(value, dict):
        return [f"{k}: {v}" for k, v in value.items()]
    if isinstance(value, list):
        return [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in value]
    return [str(value)]


def summarise(data, proc_ok: bool, code: int | None, tail: str = "") -> str:
    """One line from a script's JSON: errors, problems, failed, missing, notes, then warnings."""
    if not isinstance(data, dict):
        return "clean" if proc_ok else f"exit {code}: {tail.strip()[-300:] or 'no JSON on stdout'}"
    parts = []
    for key in ("error", "errors", "problems", "blocking", "failed", "missing", "notes"):
        if data.get(key):
            parts.append(f"{key}: " + "; ".join(_items(data[key]))[:600])
    warnings = data.get("warnings")
    if warnings:
        parts.append(f"{len(warnings)} warning(s): " + "; ".join(_items(warnings))[:400])
    if not parts:
        return "clean" if proc_ok else f"exit {code}"
    return " | ".join(parts)


def run_check(name: str, cmd: list[str], cwd: Path | None = None, judge=None) -> dict:
    """Run one command, parse its JSON and judge it. `judge(data, proc)` → (ok, summary) or None."""
    shown = shlex.join(cmd)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              cwd=str(cwd) if cwd else None, timeout=CHECK_TIMEOUT)
    except FileNotFoundError:
        return {"name": name, "cmd": shown, "ok": False, "exit": None, "summary": f"{cmd[0]} not found on PATH"}
    except subprocess.TimeoutExpired:
        return {"name": name, "cmd": shown, "ok": False, "exit": None,
                "summary": f"timed out after {CHECK_TIMEOUT}s"}
    data = _json_of(proc.stdout) or _json_of(proc.stderr)
    proc_ok = proc.returncode == 0 and (data.get("ok", True) is not False if isinstance(data, dict) else True)
    verdict = judge(data, proc) if judge and isinstance(data, dict) else None
    if verdict is None:
        verdict = (proc_ok, summarise(data, proc_ok, proc.returncode, proc.stderr or proc.stdout))
    return {"name": name, "cmd": shown, "ok": bool(verdict[0]), "exit": proc.returncode, "summary": verdict[1]}


def script_check(name: str, script: str, args: list[str], root: Path, judge=None) -> dict:
    skill = SKILL_SCRIPTS[script]
    path = root / skill / "scripts" / script
    if not path.is_file():
        return {"name": name, "cmd": None, "ok": False, "exit": None, "skill_not_installed": skill,
                "summary": f"skill_not_installed: {skill} (no {path}); install it with bikin-setup"}
    return run_check(name, [*launcher(), str(path), *args], judge=judge)


def file_check(name: str, project: Path, rel: str, hint: str) -> dict:
    present = (project / rel).is_file()
    return {"name": name, "cmd": None, "ok": present, "exit": None,
            "summary": f"{rel} present" if present else f"{rel} missing; {hint}"}


def _effects_called_for(project: Path) -> bool:
    """True when the style lock names an fx preset or any shot carries fx ids."""
    try:
        lock = json.loads((project / "style" / "style-lock.json").read_text(encoding="utf-8-sig"))
        if (lock.get("edit") or {}).get("fx_preset") not in (None, "", "none"):
            return True
    except (OSError, ValueError):
        pass
    try:
        shots = json.loads((project / "board" / "shotlist.json").read_text(encoding="utf-8-sig")).get("shots", [])
        return any(s.get("fx") for s in shots)
    except (OSError, ValueError):
        return False


def fx_log_check(project: Path) -> dict:
    if (project / "edit" / "fx.json").is_file() or not _effects_called_for(project):
        present = (project / "edit" / "fx.json").is_file()
        return {"name": "fx_log", "cmd": None, "ok": True, "exit": None,
                "summary": "edit/fx.json present" if present else "no effects called for (no fx preset, no shot fx)"}
    return file_check("fx_log", project, "edit/fx.json", "effects applied before the lock are listed there")


def _judge_selects(data: dict, proc):
    missing = data.get("missing") or []
    if data.get("complete") and data.get("ok", True):
        return True, f"complete: {len(data.get('shots') or [])} shot(s) selected, cut or coded"
    return False, f"{len(missing)} shot(s) without a select: " + ", ".join(_items(missing))[:400]


def _judge_qc(data: dict, proc):
    failed = data.get("failed") or []
    warned = data.get("warnings") or []
    if not failed and data.get("ok", True):
        return True, "passes" + (f" with {len(warned)} warning(s): " + ", ".join(_items(warned)) if warned else "")
    return False, "failed: " + ", ".join(_items(failed))


def _judge_stats(data: dict, proc):
    failing = [c for c in data.get("checks") or [] if not c.get("ok")]
    if not failing and data.get("ok", True):
        return True, f"runtime {data.get('runtime')}s, {data.get('shots')} shots, {data.get('cuts')} cuts"
    return False, "; ".join(f"{c.get('id')}: {c.get('note') or json.dumps({k: v for k, v in c.items() if k not in ('id', 'ok')})}"
                            for c in failing) or summarise(data, False, proc.returncode)


def _rel(project: Path, path: str | Path, base: Path) -> str:
    """A sheet path as the reviewer opens it: project-relative when inside the project, else as given."""
    full = Path(path)
    if not full.is_absolute():
        full = base / full
    try:
        return full.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        return full.as_posix()


def _review_sheets(data: dict | None, comp: Path) -> list[str]:
    """The review-sheet paths in a `snapshot --review --json` envelope (`review.sheets` as a dict of lists or a
    list, `sheets`, `paths`, `contactSheets`), else `review-*.jpg` under its outputDir / the default snapshot dir."""
    found: list[str] = []

    def take(value) -> None:
        if isinstance(value, str):
            if value not in found:
                found.append(value)
        elif isinstance(value, dict):
            for v in value.values():
                take(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                take(v)

    if isinstance(data, dict):
        review = data.get("review") if isinstance(data.get("review"), dict) else {}
        for key in ("sheets", "paths", "contactSheets", "contact_sheets"):
            take(review.get(key))
        if not found:
            for key in ("sheets", "contactSheets", "contact_sheets"):
                take(data.get(key))
        if not found:
            take([p for p in _items(data.get("paths") or []) if re.search(r"review-[\w-]+\.jpe?g$", p)])
        found = [p for p in found if re.search(r"\.(jpe?g|png|webp)$", p, re.I)]
    if not found:
        out_dir = (data or {}).get("outputDir") if isinstance(data, dict) else None
        roots = [Path(out_dir) if Path(out_dir).is_absolute() else comp / out_dir] if out_dir else []
        roots.append(comp / ".hyperframes" / "artifacts" / "snapshots")
        for folder in roots:
            if not folder.is_dir():
                continue
            hits = sorted(folder.glob("review-*.jpg")) or sorted(folder.glob("**/review-*.jpg"))
            if hits:
                newest = max((h.parent for h in hits), key=lambda d: d.stat().st_mtime)
                found = [str(h) for h in hits if h.parent == newest]
                break
    return found


def review_check(project: Path, comp: Path) -> tuple[dict, list[str]]:
    """`npx hyperframes snapshot --review --json` in the composition folder; the sheets it wrote come back
    project-relative so they can go into `looks`. No sheets to look at is a failing check."""
    seen: dict = {}

    def judge(d, _proc):
        seen["data"] = d
        return None

    check = run_check("review", ["npx", "hyperframes", "snapshot", "--review", "--json"], cwd=comp, judge=judge)
    sheets = [_rel(project, s, comp) for s in _review_sheets(seen.get("data"), comp)] if check["exit"] == 0 else []
    if check["ok"] and not sheets:
        check["ok"] = False
        check["summary"] = "no review sheets found (review-beats.jpg, review-phone.jpg, review-seam-NN.jpg)"
    elif check["ok"]:
        kinds = [Path(s).stem for s in sheets]
        seams = sum(1 for k in kinds if k.startswith("review-seam"))
        named = [k for k in kinds if not k.startswith("review-seam")]
        check["summary"] = f"{len(sheets)} review sheet(s): " + ", ".join(named + ([f"{seams} seam(s)"] if seams else []))
        warnings = (seen.get("data") or {}).get("warnings") if isinstance(seen.get("data"), dict) else None
        if warnings:
            check["summary"] += f" | {len(warnings)} warning(s): " + "; ".join(_items(warnings))[:400]
    return check, sheets


def mix_check(comp: Path, root: Path, bounce_to: Path | None = None) -> dict:
    """`mix.py check` (bikin-edit) on the summed mix, as the render sums it: integrated loudness and true
    peak against the delivery bar, and each sound effect against its role's level over the music. ffmpeg
    missing or a failed run passes with "mix not measured: <reason>" so the gate does not hang on tooling."""
    lo, hi = MIX_LUFS
    args = ["check", "--comp", str(comp), f"--lufs={lo:g},{hi:g}", f"--peak={MIX_PEAK_DBTP:g}"]
    if bounce_to:
        bounce_to.parent.mkdir(parents=True, exist_ok=True)
        args += ["--bounce-to", str(bounce_to)]
    seen: dict = {}

    def judge(d, proc):
        if proc.returncode not in (0, 1) or "summary" not in d:
            seen["unmeasured"] = str(d.get("error") or f"exit {proc.returncode}")[:300]
            return True, f"mix not measured: {seen['unmeasured']}"
        parts = [d["summary"], *d.get("problems", []), *[f"sticks out: {m}" for m in d.get("misses", [])[:6]],
                 *[f"note: {w}" for w in d.get("warnings", [])],
                 *[f"buried: {b}" for b in d.get("buried", [])[:3]],
                 *([f"{len(d['by_ear'])} cue(s) over a near-silent bed: listen"] if d.get("by_ear") else []),
                 *([f"not modelled: {'; '.join(d['unmodelled'])[:200]}"] if d.get("unmodelled") else [])]
        return bool(d.get("ok")), " | ".join(parts)[:1200]

    check = script_check("mix", "mix.py", args, root, judge=judge)
    if check.get("skill_not_installed"):
        return check
    if check["exit"] is None:  # the launcher itself is missing or timed out
        check["ok"], check["summary"] = True, f"mix not measured: {check['summary']}"
        seen["unmeasured"] = True
    check["measured"] = "unmeasured" not in seen
    return check


def motion_check(project: Path, root: Path) -> tuple[dict, list[str]]:
    """`animate.py check` (bikin-edit): every rig and coded shot with a cast has acting beats, a place has
    ambient motion, the plan is in the composition, and nothing travels without an ease. Its 0.2 s action
    strips go into `looks`."""
    seen: dict = {}

    def judge(d, proc):
        seen["looks"] = [x for x in d.get("looks") or [] if isinstance(x, str)]
        if proc.returncode not in (0, 1):
            return False, str(d.get("error") or f"exit {proc.returncode}")[:300]
        parts = [str(d.get("summary") or ("ok" if d.get("ok") else "failed")), *d.get("failures", [])[:8],
                 *[f"note: {w}" for w in d.get("warnings", [])[:3]]]
        return bool(d.get("ok")), " | ".join(parts)[:1400]

    check = script_check("motion", "animate.py", ["check", "--project", str(project)], root, judge=judge)
    return check, seen.get("looks", [])


def earshot_check(wav: Path) -> dict | None:
    """Earshot's launch-film critique of the bounced mix, when earshot is installed. Advisory: its verdict
    and first fixes go in the summary; it never fails the gate."""
    exe = shutil.which(EARSHOT)
    if not exe or not wav.is_file():
        return None

    def judge(d, _proc):
        actions = [x.get("action", "") for x in d.get("actions") or [] if isinstance(x, dict)][:3]
        verdict = d.get("verdict") or "no verdict"
        line = f"advisory: {verdict}, {d.get('in_range')}/{d.get('scored')} metrics in range"
        return True, line + ("; fix first: " + " | ".join(actions) if actions else "")

    check = run_check("earshot", [exe, "critique", str(wav), "--json", "--fast"], judge=judge)
    check["ok"] = True
    check["advisory"] = True
    return check


def composition_fingerprint(comp: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(comp.rglob("*")):
        rel = f.relative_to(comp)
        if not f.is_file() or rel.parts[0] in COMP_CACHE_DIRS or any(x.startswith(".") for x in rel.parts):
            continue
        h.update(rel.as_posix().encode() + b"\0")
        h.update(f.read_bytes())
    h.update(json.dumps([MIX_LUFS, MIX_PEAK_DBTP, bool(shutil.which(EARSHOT))]).encode())
    return h.hexdigest()


def composition_checks(project: Path, comp: Path, stage: str, root: Path, fresh: bool) -> tuple[list[dict], list[str]]:
    """HyperFrames lint, the review sheets and (edit) the mix, reused from {project}/.gate-cache while the
    composition is unchanged."""
    use_cache = os.environ.get("PAW_VID_GATE_CACHE", "1") not in ("0", "off", "false")
    cache = project / GATE_CACHE / f"{stage}.json"
    key = composition_fingerprint(comp) if use_cache else None
    if use_cache and not fresh and cache.is_file():
        try:
            kept = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        if kept.get("key") == key and kept.get("checks") and \
                all((project / x).is_file() for x in kept.get("sheets", [])):
            return [{**c, "cached_at": kept["at"]} for c in kept["checks"]], kept.get("sheets", [])
    checks = [run_check("hyperframes", ["npx", "hyperframes", "check", "--json"], cwd=comp)]
    review, sheets = review_check(project, comp)
    checks.append(review)
    if stage == "edit":
        wav = project / GATE_CACHE / "edit-mix.wav"
        checks.append(mix_check(comp, root, wav))
        es = earshot_check(wav)
        if es:
            checks.append(es)
    if use_cache and all(c["exit"] is not None for c in checks if not c.get("skill_not_installed")) and \
            not any(c.get("skill_not_installed") for c in checks):
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"key": key, "at": now(), "checks": checks, "sheets": sheets}, indent=1),
                         encoding="utf-8")
    return checks, sheets

def stage_checks(project: Path, data: dict, stage: str, root: Path,
                 fresh: bool = False) -> tuple[list[dict], list[str]]:
    """The scripted checks and the artifacts to open for one gate (gates.md's table)."""
    p = str(project)
    checks: list[dict] = []
    looks: list[str] = []
    entry = data["stages"].get(stage) or {}
    if stage == "treatment":
        checks.append(script_check("beats", "script.py", ["treatment", "--project", p], root))
        looks = [entry.get("artifact") or "story/treatment.md"]
    elif stage == "script":
        checks.append(script_check("script", "script.py", ["check", "--project", p], root))
        looks = [entry.get("artifact") or "story/script.md"]
    elif stage == "style":
        lock = project / "style" / "style-lock.json"
        if lock.is_file():
            checks.append(script_check("lock", "styles.py", ["--project", p, "validate", str(lock), "--image-provider",
                                                             providers_of(data)["image"]], root))
        else:
            checks.append(file_check("lock", project, "style/style-lock.json", "write it with `styles.py lock`"))
        applied = recipes_check(project, stage)
        if applied:
            checks.append(applied)
        looks = ["style/style-frames", "style/style-lock.json"]
    elif stage == "bible":
        checks.append(script_check("refs", "refs.py", ["check", "--project", p, "--script"], root))
        sheets = sorted(x.relative_to(project).as_posix() for x in project.glob("bible/*/*/sheet.md"))
        looks = ["bible/bible.md", *sheets] if sheets else ["bible/bible.md", "bible"]
    elif stage == "board":
        checks.append(script_check("shotlist", "shotlist.py", ["validate", "--project", p], root))
        checks.append(script_check("layers", "layers.py", ["compose", "--project", p, "--check"], root))
        looks = ["board/board.md"] + (["board/contact.jpg"] if (project / "board/contact.jpg").is_file() else [])
    elif stage == "previz":
        quote = quote_reasons(project, data)
        checks.append({"name": "quote", "cmd": None, "ok": not quote, "exit": None,
                       "summary": "; ".join(quote) if quote else
                       f"quote ${data['quoted_usd']:.2f} recorded, bound to {QUOTE_FILE} and the shot list"})
        comp = project / "previz" / "hyperframes"
        sheets: list[str] = []
        if comp.is_dir():
            done, sheets = composition_checks(project, comp, stage, root, fresh)
            checks += done
        looks = [*sheets, "previz/quote.json"]
        if (project / "previz/animatic.mp4").is_file():
            looks.insert(0, "previz/animatic.mp4")
    elif stage == "generate":
        checks.append(script_check("selects", "selects.py", ["status", "--project", p], root, judge=_judge_selects))
        if providers_of(data)["video"] in PAID_PROVIDERS:
            checks.append(script_check("polish", "polish.py", ["plan", "--project", p], root))
        looks = ["shots/selects.json"]
    elif stage == "edit":
        comp = project / "edit" / "hyperframes"
        render = project / "edit" / "picture-lock.mp4"
        checks.append(script_check("stats", "footage.py", ["stats", str(comp), "--project", p], root, judge=_judge_stats))
        sheets = []
        strips: list[str] = []
        if comp.is_dir():
            done, sheets = composition_checks(project, comp, stage, root, fresh)
            checks += done
            moving, strips = motion_check(project, root)
            checks.append(moving)
        else:
            checks.append({"name": "hyperframes", "cmd": "npx hyperframes check --json", "ok": False, "exit": None,
                           "summary": "no edit/hyperframes composition"})
        checks.append(fx_log_check(project))
        applied = recipes_check(project, stage)
        if applied:
            checks.append(applied)
        looks = ([render.relative_to(project).as_posix()] if render.is_file() else []) + \
            [*sheets, *strips, "edit/fx.json"]
    elif stage == "deliver":
        if not data.get("platforms"):
            checks.append({"name": "platforms", "cmd": None, "ok": False, "exit": None,
                           "summary": "no platforms set; `production.py set platforms=tiktok,reels`"})
        for platform in data.get("platforms") or []:
            final = f"deliver/{platform}/final.mp4"
            if not (project / final).is_file():
                checks.append({"name": f"qc:{platform}", "cmd": None, "ok": False, "exit": None,
                               "summary": f"{final} missing; render it first"})
                continue
            checks.append(script_check(f"qc:{platform}", "qc.py",
                                       ["check", str(project / final), "--platform", platform, "--project", p,
                                        "--out", f"deliver/{platform}/qc.json"], root, judge=_judge_qc))
            looks.append(f"deliver/{platform}/qc.json")
        looks.append("deliver/delivery-note.md")
    return checks, looks


def run_gate_check(project: Path, data: dict, stage: str, root: Path, fresh: bool = False) -> dict:
    entry = data["stages"][stage]
    if entry["status"] == "skipped":
        checks, looks = [{"name": "skipped", "cmd": None, "ok": True, "exit": None,
                          "summary": f"skipped by the user: {entry.get('note') or 'no reason recorded'}"}], []
    else:
        checks, looks = stage_checks(project, data, stage, root, *((fresh,) if fresh else ()))
    if not checks:
        checks = [{"name": "checks", "cmd": None, "ok": False, "exit": None, "summary": f"no checks defined for {stage}"}]
    res = {"ok": all(c["ok"] for c in checks), "stage": stage, "source": source_of(data), "project": str(project),
           "skills_root": str(root), "checks": checks, "looks": looks}
    rows = stage_recipes(project, stage) if stage in BAR_STAGES and entry["status"] != "skipped" else []
    if rows:
        res["recipes"] = [r["file"] for r in rows]
        res["bar"] = (f"{RECIPE_BAR}: judge the looks against these recipes' references, and say in the approval "
                      "note how each line of the bar holds")
    missing = sorted({c["skill_not_installed"] for c in checks if c.get("skill_not_installed")})
    if missing:
        res["skill_not_installed"] = missing
        res["route"] = (f"bikin-setup installs {', '.join(missing)} beside this skill; the gate cannot pass "
                        "until its checks run")
    return res


def cmd_gate_check(a) -> None:
    project = Path(a.project)
    data = load(project)
    stage = check_stage(a.stage)
    res = run_gate_check(project, data, stage, skills_root(a.skills_root), a.fresh)
    out(res, 0 if res["ok"] else 1)


# ---------------------------------------------------------------- providers --stage

STAGE_OUT = {"style": ("style/style-frames", "frame-NN"), "bible": ("bible/<kind>/<id>", "<image>"),
             "board": ("board/frames", "<shot_id>"), "previz": ("previz", "<name>"),
             "generate": ("shots/<shot_id>", "take-NN"), "edit": ("audio/<vo|music|sfx>", "<id>")}


def provider_template(cap: str, value: str, stage: str, project: str, aspect: str | None) -> dict:
    """The command the stage runs for this provider, or null with a note when there is nothing to call."""
    out_dir, name = STAGE_OUT.get(stage, ("<out-dir>", "<name>"))
    fal = (f"uv run {{skill-root}}/scripts/fal.py run <endpoint> --args @<file.json> --project {project} "
           f"--stage {stage} --units <n> --out {project}/{out_dir} --name {name}")
    kie = (f"uv run {{skill-root}}/scripts/kie.py run <model> --args @<file.json> --estimate-usd <usd from the model page> "
           f"--project {project} --stage {stage} --out {out_dir} --name {name}")
    eleven = (f"uv run {{{{skill-root}}}}/scripts/production.py cost --project {project} --stage {stage} "
              "--endpoint elevenlabs:{kind} --usd <estimate> --check")
    templates = {
        ("image", "coded"): (None, "nothing to call: draw the SVG or HTML per references/coded-assets.md and render it "
                                   "with coded.py snapshot"),
        ("image", "host"): (None, f"your own image tool in this session, saved as {out_dir}/{name}.png with a "
                                  f"{name}.json sidecar; no tool in the session → draw it coded"),
        ("image", "fal"): (fal, "read fal.py schema <endpoint> once; ask for png; fal.py price gives the unit"),
        ("image", "kie"): (kie, "the model page on kie.ai gives the input fields and the price"),
        ("image", "codex-cli"): (f"uv run {{skill-root}}/scripts/codex_image.py run --prompt @<file> --ref <img> ... "
                                 f"--out {project}/{out_dir}/{name}.png --aspect {aspect or '<aspect>'} "
                                 f"--project {project} --stage {stage}",
                                 "no cost to log; jobs run one at a time, so batch with codex_image.py batch"),
        ("image", "bikinmotion"): (f"get_credits for the balance and per-image cost, then for each reference image "
                                   f"create_upload plus `uv run {{skill-root}}/scripts/credits_image.py upload <img> "
                                   f"--url <upload_url>`; generate_image (prompt, aspect {aspect or '<aspect>'}, refs, "
                                   f"label {name}), poll get_image until ready, then pipe its reply to "
                                   f"`uv run {{skill-root}}/scripts/credits_image.py save --out "
                                   f"{project}/{out_dir}/{name}.png --project {project} --stage {stage}`",
                                   "spends the account's image credits, not the project budget; save logs them at usd 0"),
        ("video", "coded"): (None, "nothing to call: the shot is an HTML fragment built in HyperFrames per "
                                   "coded.py --help; coded.py build assembles the composition"),
        ("video", "host"): (None, f"your own video tool in this session, saved as {out_dir}/{name}.mp4 with a "
                                  f"{name}.json sidecar; no tool in the session → stop and say so"),
        ("video", "fal"): (f"uv run {{skill-root}}/scripts/selects.py next-take --project {project} <shot_id> --json",
                           "prints the take's fal.py command: endpoint, units and estimate come from the quote"),
        ("video", "kie"): (f"uv run {{skill-root}}/scripts/selects.py next-take --project {project} <shot_id> --json",
                           "prints the take's kie.py command: model and estimate come from the quote"),
        ("voice", "local"): (None, "npx hyperframes tts on this machine; keep voice and rate in audio/vo/voice.json"),
        ("voice", "host"): (None, "your own speech tool in this session; keep the voice in audio/vo/voice.json"),
        ("voice", "fal"): (fal.replace("<endpoint>", "<tts-endpoint>"), "units in the price's billing unit"),
        ("voice", "elevenlabs"): (eleven.format(kind="tts"),
                                  "then POST https://api.elevenlabs.io/v1/text-to-speech/<voice_id> (header xi-api-key: "
                                  "$ELEVENLABS_API_KEY; JSON text, model_id, voice_settings), then the same `cost` "
                                  "without --check and with the billed amount"),
        ("sfx", "local"): (None, "media-use's bundled and Openverse sounds; nothing to call"),
        ("sfx", "fal"): (fal.replace("<endpoint>", "fal-ai/elevenlabs/sound-effects/v2"),
                         "text, duration_seconds (0.5-22) and loop for beds"),
        ("sfx", "elevenlabs"): (eleven.format(kind="sfx"),
                                "then POST https://api.elevenlabs.io/v1/sound-generation (header xi-api-key: "
                                "$ELEVENLABS_API_KEY; JSON text, duration_seconds, prompt_influence), then the same "
                                "`cost` without --check and with the billed amount"),
    }
    command, note = templates.get((cap, value), (None, "no template for this provider"))
    return {"value": value, "paid": value in PAID_PROVIDERS, "command": command, "note": note}


def cmd_providers(a) -> None:
    project = Path(a.project)
    data = load(project)
    stage = check_stage(a.stage)
    providers = providers_of(data)
    res = {"ok": True, "project": str(project), "stage": stage, "source": source_of(data),
           "paid_providers": paid_providers(data), "budget_usd": data.get("budget_usd")}
    for cap in PROVIDERS:
        res[cap] = provider_template(cap, providers[cap], stage, str(project), data.get("aspect"))
    out(res)


# ---------------------------------------------------------------- imported by fal.py / kie.py

def budget_reasons(data: dict, usd: float) -> list[str]:
    """Why a paid call costing `usd` must not run: no budget at all, or it would take spend past the cap."""
    budget = effective_budget(data)
    if budget is None:
        return ["no budget set, so nothing caps this paid call; `production.py set budget_usd=N` first"]
    spent = sum(c.get("usd", 0) for c in data.get("costs", []))
    if spent + usd > budget:
        return [f"this call (~${usd:.2f}) takes spend ${spent:.2f} past budget ${budget:.2f}; "
                "raise the budget or record `ack-budget --reason`"]
    return []


def call_reasons(project: Path, data: dict, stage: str, usd: float | None, video: bool) -> list[str]:
    """Why a paid call at `stage` must not run: the stage gate, the hard gate for anything that makes video
    (whatever stage it is filed under), and the budget."""
    reasons = gate_reasons(project, data, check_stage(stage))
    if video:
        reasons += hard_gate_reasons(project, data)
    if usd is not None:
        reasons += budget_reasons(data, usd)
    return list(dict.fromkeys(reasons))


def call_gate(project: Path, stage: str, usd: float | None, video: bool) -> list[str]:
    """call_reasons for the project on disk. Imported by fal.py and kie.py."""
    return call_reasons(project, load(project), stage, usd, video)


def budget_check(project: Path, usd: float) -> list[str]:
    """Reasons a paid call costing `usd` must not run. Imported by fal.py."""
    return budget_reasons(load(project), usd)


def stage_gate(project: Path, stage: str) -> list[str]:
    """Gate reasons for a stage. Imported by codex_image.py."""
    return gate_reasons(project, load(project), check_stage(stage))


def is_video_endpoint(endpoint: str, category: str | None = None) -> bool:
    """True when the endpoint makes video: a fal category ending in "video", or a video model's id."""
    if category:
        return category.lower().endswith("video")
    return bool(VIDEO_MODEL.search(endpoint))


def enclosing_project(*starts: Path | None) -> Path | None:
    """The nearest folder holding production.json at or above any start (the cwd, an --out folder)."""
    for start in starts:
        if start is None:
            continue
        here = Path(start).resolve()
        for folder in [here, *here.parents]:
            if (folder / MANIFEST).is_file():
                return folder
    return None


def outside_project_reasons(project: Path | None, *starts: Path | None) -> list[str]:
    """A call without --project made from inside a project would skip the gate and the cost log."""
    if project is not None:
        return []
    inside = enclosing_project(*starts)
    if inside is None:
        return []
    return [f"this call runs inside project {inside}; pass --project {inside} --stage <stage> so the gate, the "
            "budget and the cost log apply"]


def shot_plan(project: Path, shot: str) -> dict:
    """The quote's plan for one generated shot: endpoint, billing units and estimate per take, planned takes,
    the takes already in shots/SHOT/ and the next take's name. Read by fal.py, kie.py and selects.py."""
    doc = read_doc(project / QUOTE_FILE, "quote; `quote.py build --record` at previz plans the takes")
    row = next((r for r in doc.get("shots") or [] if isinstance(r, dict) and r.get("id") == shot), None)
    if row is None:
        raise Fail(f"{QUOTE_FILE} has no shot '{shot}'; rebuild the quote from the current shot list")
    if not row.get("endpoint"):
        raise Fail(f"{shot} is planned as {row.get('mode')}: the quote plans no paid generation for it")
    units, price = row.get("units_per_take"), row.get("unit_price")
    folder = project / "shots" / shot
    used = sorted({int(m.group(1)) for f in (folder.iterdir() if folder.is_dir() else [])
                   if f.suffix.lower() in TAKE_SUFFIXES and (m := TAKE_FILE.match(f.stem))})
    planned = int(row.get("takes") or 0)
    return {"shot": shot, "endpoint": row["endpoint"], "units": units, "unit": row.get("unit"), "unit_price": price,
            "estimate_usd": round(units * price, 4) if units is not None and price is not None else None,
            "planned_takes": planned, "takes_used": len(used), "next_is_extra": len(used) >= planned,
            "next_take": f"take-{(max(used) if used else 0) + 1:02d}", "out": f"shots/{shot}"}


def take_reasons(plan: dict, extra_take: bool, reason: str | None) -> list[str]:
    """A take past the planned number needs --extra-take with the reason, which the cost log keeps."""
    if extra_take and not (reason or "").strip():
        raise Fail("--extra-take needs --reason \"<why this shot needs another take>\"")
    if plan["next_is_extra"] and not extra_take:
        return [f"{plan['shot']} has used {plan['takes_used']} of {plan['planned_takes']} planned take(s); another "
                "one needs --extra-take --reason \"<why>\", said to the user with its cost"]
    return []


def log_cost(project: Path, stage: str, endpoint: str, usd: float, units=None, request_id=None, note=None) -> float:
    """Append a cost entry and return spent_usd. Imported by fal.py."""
    with manifest_lock(project):
        return _log_cost(project, stage, endpoint, usd, units, request_id, note)


def _log_cost(project: Path, stage: str, endpoint: str, usd: float, units=None, request_id=None, note=None) -> float:
    data = load(project)
    entry = {"at": now(), "stage": stage, "endpoint": endpoint, "usd": round(float(usd), 4)}
    if units is not None:
        entry["units"] = units
    if request_id:
        entry["request_id"] = request_id
    if note:
        entry["note"] = note
    data.setdefault("costs", []).append(entry)
    save(project, data)
    return data["spent_usd"]


# ---------------------------------------------------------------- main

def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create a project folder and manifest")
    s.add_argument("--root", required=True)
    s.add_argument("--slug", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--profile", required=True, choices=list(PROFILES))
    s.add_argument("--aspect")
    s.add_argument("--seconds", type=int)
    s.add_argument("--platforms")
    s.add_argument("--budget", type=float)
    s.add_argument("--run-mode", choices=RUN_MODES, help="gated (default): the user approves every stage; "
                   "auto: the director approves from --auto-from onward")
    s.add_argument("--auto-from", help="first stage the director approves on auto (default: the first stage)")
    s.add_argument("--providers", help="CAPABILITY=PROVIDER pairs, comma-separated, over the free defaults "
                   "(image=coded, video=coded, voice=local, sfx=local); see the docstring for the values")
    s.add_argument("--source", choices=("generated", "coded"),
                   help="override the source the providers imply (video=coded → coded); not for footage profiles")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("list", help="list projects under a root")
    s.add_argument("--root", required=True)
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("profiles", help="print format profiles")
    s.set_defaults(fn=lambda a: out({"ok": True, "stages": STAGES, "hard_gate": HARD_GATE, "profiles": PROFILES,
                                     "sources": SOURCES, "providers": PROVIDERS,
                                     "default_providers": DEFAULT_PROVIDERS,
                                     "paid_providers": sorted(PAID_PROVIDERS), "artifacts": STAGE_ARTIFACTS}))

    s = sub.add_parser("resolve", help="the project (the only active one under --root, or --project) "
                       "plus status, providers and the suite config in one JSON")
    s.add_argument("--root", help="projects folder (default: vid.projects_folder from the config)")
    s.add_argument("--project", help="a project folder the user or the director named")
    s.set_defaults(fn=cmd_resolve)

    s = sub.add_parser("start", help="resolve the project (as `resolve`) and mark STAGE in progress; "
                       "exit 1 with reasons when earlier stages block")
    s.add_argument("stage")
    s.add_argument("--root", help="projects folder (default: vid.projects_folder from the config)")
    s.add_argument("--project", help="a project folder; default: the only active project under the root")
    s.set_defaults(fn=cmd_start)

    s = sub.add_parser("gate-check", help="run the scripted checks for STAGE's gate through the sibling skills; "
                       "exit 1 when one fails")
    s.add_argument("stage")
    s.add_argument("--project", required=True)
    s.add_argument("--skills-root", help="folder holding the bikin-* skills (default: this skill's parent)")
    s.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")
    s.add_argument("--fresh", action="store_true", help=f"run the HyperFrames checks again even when {GATE_CACHE}/ "
                   "holds a result for this composition")
    s.set_defaults(fn=cmd_gate_check)

    def proj(name, help_, fn, stage=True):
        s = sub.add_parser(name, help=help_)
        s.add_argument("--project", required=True)
        if stage:
            s.add_argument("stage")
        s.set_defaults(fn=fn)
        return s

    proj("status", "project status and next stage", cmd_status, stage=False)
    proj("gate", "exit 0 when STAGE may start, 1 with reasons", cmd_gate)
    s = proj("submit", "mark STAGE awaiting approval with its artifact; runs and stores the gate-check", cmd_submit)
    s.add_argument("--artifact", required=True, help="the file (or folder) the user reviews; must exist")
    s.add_argument("--note")
    s.add_argument("--skills-root", help="for the gate-check submit runs")
    s.add_argument("--fresh", action="store_true", help="ignore the gate-check cache")
    s = proj("approve", "record approval of STAGE: the user's words, or the director's with --auto", cmd_approve)
    s.add_argument("--user-said", help="the user's own words approving it; stored in the note and the history")
    s.add_argument("--accept-failing", help="the user's reason to approve over a failing gate-check; recorded")
    s.add_argument("--note")
    s.add_argument("--auto", action="store_true",
                   help="the director approved after its own gate review; needs run_mode auto, --note and a "
                        "passing gate-check")
    s.add_argument("--waive", action="append", choices=["mix"],
                   help="with --auto: a check that could not measure (mix), recorded in the note")
    s.add_argument("--skills-root", help="for the gate-check approve runs when the stored one does not apply")
    s.add_argument("--fresh", action="store_true", help="ignore the gate-check cache")
    s = proj("skip", "record that the user skipped STAGE", cmd_skip)
    s.add_argument("--reason", required=True)
    proj("enable", "turn on a stage the profile left off", cmd_enable)
    s = proj("reopen", "reopen STAGE; downstream approvals become stale", cmd_reopen)
    s.add_argument("--note")

    s = sub.add_parser("set", help="change project settings")
    s.add_argument("--project", required=True)
    s.add_argument("--budget", type=float, help="set budget_usd in the same call (a paid provider needs one)")
    s.add_argument("pairs", nargs="*")
    s.set_defaults(fn=cmd_set)

    s = sub.add_parser("providers", help="per capability, the project's provider and the command template "
                       "a stage runs for it")
    s.add_argument("--project", required=True)
    s.add_argument("--stage", required=True)
    s.set_defaults(fn=cmd_providers)

    s = sub.add_parser("quote", help=f"record {QUOTE_FILE} (written by quote.py build) as the quote, bound to its "
                       "hash and the shot list's; the hard gate refuses it once either changes")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_quote)

    s = sub.add_parser("ack-budget", help="record the user's acceptance of a new spending cap above budget")
    s.add_argument("--project", required=True)
    s.add_argument("--reason", required=True)
    s.add_argument("--cap-usd", type=float, help="the total the user accepted; default the recorded quote")
    s.set_defaults(fn=cmd_ack_budget)

    s = sub.add_parser("cost", help="log a spend")
    s.add_argument("--project", required=True)
    s.add_argument("--stage", required=True)
    s.add_argument("--endpoint", required=True)
    s.add_argument("--usd", required=True, type=float)
    s.add_argument("--units", type=float)
    s.add_argument("--request-id")
    s.add_argument("--note")
    s.add_argument("--check", action="store_true",
                   help="before a paid call made outside fal.py/kie.py (elevenlabs:<tts|sfx>): exit 1 with reasons "
                        "when the stage gate or the budget refuses --usd; logs nothing")
    s.set_defaults(fn=cmd_cost)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "blocked"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
