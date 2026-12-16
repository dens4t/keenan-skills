#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""The recipe catalog a bikinmotion skill reads: only the items the user picked, stored in the project.

The catalog lives on bikinmotion.id and is read through its MCP tools, one item at a time; nothing is synced.
The agent fetches each picked item with get_recipe (detailed) and stores it here with `put`:

    {project}/catalog/<section>/<id>.json   the get_recipe item: {id, name, gist, use_when, detail, reference?}

Every catalog read in the suite goes through `asset(skill_dir, rel)`. For a paid catalog file (visual-styles.json,
effects.json, a shot recipe, ...) it answers with a view of that file built from the project's stored items only,
written under {project}/catalog/.view/; any other file comes from the skill folder. The project is the one a
script was given (use_project), else PAW_VID_PROJECT, else the nearest folder above the working directory that
holds production.json. PAW_VID_CATALOG=local reads the suite repo's own full files instead, for maintainers.

Subcommands:
  put --project P --section S --id ID [--file F]
               store one get_recipe result (stdin, or F): the whole tool result or its `item`
  picked --project P
               the items brief.md's `## Selections` picks, which of them are stored, and the exact calls for the rest
  recipes --project P [--stage S]
               the stored items a stage builds from (every stored item without --stage): per item its
               `recipe` (section/id), name, gist, the reference's kind and beats (how it moves, in words),
               its file under {project}/catalog/, and `applied`: where the project uses it (a shot's `recipes`
               or `fx`, an edit/fx.json entry, the style lock), an empty list when nothing does
  status       skills_version (the release of the installed skill files; null in the suite repo) and, with
               --project, the stored items
  update [--dest D] [--file F] [--force]
               install the skill files the bikinmotion get_skills_update tool lists (its JSON on stdin, or F)
               into D, by default the folder that holds this skill: downloads each file from bikinmotion.id,
               checks its size and sha256, unpacks it, then swaps the skill folders and keeps the replaced
               ones in <D>/../bikin-previous (local edits included). Skills not in the list are left alone,
               except a skill under its name from before 2026-11-14 (paw-vid-*), which is replaced too.
  rollback [--dest D]
               swap the folders in bikin-previous back in; run it again to undo the rollback

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.
A catalog read the project store cannot answer exits 3 with `next`: the get_recipe and put calls to make.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECTIONS = ("profiles", "visual", "edit", "hooks", "frameworks", "structures", "presets", "effects", "captions", "shots")
SHOTS_DIR = "bikin-fx/references/shots"
REFERENCES = "bikin-fx/assets/references.json"
# skills-root path of each paid JSON file -> {pointer: section}; mirrors _shared/bundle.py SOURCE_FILES
FILES = {
    "bikin-style/assets/visual-styles.json": {"/styles": "visual"},
    "bikin-style/assets/edit-styles.json": {"/styles": "edit"},
    "bikin-fx/assets/effects.json": {"/effects": "effects", "/presets": "presets"},
    "bikin-story/assets/hooks.json": {"/hooks": "hooks"},
    "bikin-story/assets/viral-frameworks.json": {"/frameworks": "frameworks"},
    "bikin-story/assets/story-structures.json": {"/structures": "structures"},
    REFERENCES: {f"/items/{s}": s for s in SECTIONS if s != "shots"},
}
# The sections each stage builds from: `production.py start <stage>` hands these recipes to the stage.
STAGE_SECTIONS = {
    "treatment": ("profiles", "hooks", "frameworks", "structures"),
    "script": ("profiles", "hooks", "frameworks", "structures"),
    "style": ("visual", "edit", "captions", "presets"),
    "bible": ("visual",),
    "board": ("visual", "edit", "effects", "shots", "presets"),
    "previz": ("edit",),
    "generate": ("visual",),
    "edit": ("edit", "effects", "shots", "captions", "presets"),
    "deliver": ("captions",),
}
NO_RECIPE = "none"
TEMPLATES_REL = "assets/catalog-templates.json"
STORE, VIEW = "catalog", ".view"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*$")
UPGRADE_URL = "https://bikinmotion.id/app"

# The `bikinmotion composer selections` block: its labels per catalog section, as the dashboard writes them.
LABELS = {"Format": "profiles", "Visual style": "visual", "Edit style": "edit", "Hook formulas": "hooks",
          "Viral framework": "frameworks", "Story structure": "structures", "FX preset": "presets",
          "Extra effects": "effects", "Captions": "captions"}
JUNO, NONE = "Juno chooses", "none"

_project: Path | None = None


class Fail(Exception):
    pass


def local() -> bool:
    return os.environ.get("PAW_VID_CATALOG") == "local"


def use_project(path) -> None:
    """The project a script works on; its stored items answer catalog reads."""
    global _project
    _project = Path(path).resolve() if path else _project


def project() -> Path | None:
    if _project:
        return _project
    if os.environ.get("PAW_VID_PROJECT"):
        return Path(os.environ["PAW_VID_PROJECT"]).resolve()
    here = Path.cwd().resolve()
    return next((d for d in (here, *here.parents) if (d / "production.json").is_file()), None)


def _item_path(proj: Path, section: str, item_id: str) -> Path:
    if section not in SECTIONS or not ID_RE.match(item_id) or ".." in item_id:
        raise Fail(f"not a catalog item: {section}/{item_id}")
    return proj / STORE / section / f"{item_id}.json"


def stored(section: str, item_id: str, proj: Path | None = None) -> dict | None:
    """One stored item, or None."""
    proj = proj or project()
    path = _item_path(proj, section, item_id) if proj else None
    return json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else None


def stored_items(section: str, proj: Path | None = None) -> list[dict]:
    proj = proj or project()
    folder = proj / STORE / section if proj else None
    if not folder or not folder.is_dir():
        return []
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(folder.rglob("*.json"))]


def fetch_hint(section: str, item_id: str, proj: Path | None = None) -> str:
    where = proj or project() or "{project}"
    return (f"call the bikinmotion get_recipe tool for {section}/{item_id} (detailed, with your handle) and store it: "
            f"`catalog.py put --project {where} --section {section} --id {item_id}` with the JSON on stdin. "
            f"If get_recipe says it is unavailable, it needs the Full plan ({UPGRADE_URL}); continue without it")


def put(proj: Path, section: str, item_id: str, raw: str) -> dict:
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise Fail(f"not get_recipe JSON: {exc}")
    if isinstance(data, dict) and "structuredContent" in data:
        data = data["structuredContent"]
    if isinstance(data, dict) and "status" in data:
        if data["status"] != "ready":
            raise Fail(f"get_recipe answered {data['status']}: {data.get('next', '')}".strip())
        data = data.get("item")
    if not isinstance(data, dict) or data.get("id") != item_id or "detail" not in data:
        raise Fail(f"that is not the get_recipe item {section}/{item_id} (it needs id {item_id} and detail)")
    path = _item_path(proj, section, item_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    keep = {k: data[k] for k in ("id", "name", "gist", "use_when", "detail", "reference") if k in data}
    path.write_text(json.dumps(keep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"ok": True, "stored": str(path), "section": section, "id": item_id, "reference": "reference" in keep}


def _templates(skill_dir: Path) -> dict:
    for f in (HERE.parent / TEMPLATES_REL, skill_dir / TEMPLATES_REL):
        if f.is_file():
            return json.loads(f.read_text(encoding="utf-8"))
    return {}


def _set(doc: dict, pointer: str, value) -> None:
    *head, last = pointer.strip("/").split("/")
    for k in head:
        doc = doc.setdefault(k, {})
    doc[last] = value


def _view(key: str, skill_dir: Path, proj: Path) -> Path | None:
    """{project}/catalog/.view/<key>: the paid file rebuilt from the stored items alone."""
    dest = proj / STORE / VIEW / key
    if key.startswith(SHOTS_DIR + "/"):
        item = stored("shots", key[len(SHOTS_DIR) + 1:].rsplit(".", 1)[0], proj)
        if not item or not isinstance(item.get("detail"), str):
            return None
        text = item["detail"]
    else:
        doc = json.loads(json.dumps(_templates(skill_dir).get(key, {})))
        for pointer, section in FILES[key].items():
            items = stored_items(section, proj)
            if key == REFERENCES:
                _set(doc, pointer, {i["id"]: i["reference"] for i in items if i.get("reference")})
            else:
                _set(doc, pointer, [i["detail"] for i in items if isinstance(i.get("detail"), dict)])
        text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return dest


def _repo_file(skill_dir: Path, rel: str) -> Path:
    """The suite repo's own file for a skill path; a script in _shared/scripts reads src/<skill>."""
    root = HERE.parent.parent / "src" if HERE.parent.name == "_shared" else skill_dir.parent
    return root / skill_dir.name / rel


def locate(skill_dir: Path, rel: str) -> Path | None:
    """The file to read for <skill>/<rel>, or None when the project store cannot answer it."""
    key = f"{skill_dir.name}/{rel}"
    paid = key in FILES or key.startswith(SHOTS_DIR + "/")
    if not paid:
        disk = skill_dir / rel
        return disk if disk.is_file() else None
    if local():
        disk = _repo_file(skill_dir, rel)
        return disk if disk.is_file() else None
    proj = project()
    return _view(key, skill_dir, proj) if proj else None


def asset(skill_dir: Path, rel: str) -> Path:
    """locate(), or exit 3 with the one instruction that fixes it."""
    found = locate(skill_dir, rel)
    if found is None:
        key = f"{skill_dir.name}/{rel}"
        if project() is None:
            nxt = "pass --project (or set PAW_VID_PROJECT) so the catalog reads come from the project's stored items"
        else:
            nxt = fetch_hint("shots", key[len(SHOTS_DIR) + 1:].rsplit(".", 1)[0]) if key.startswith(SHOTS_DIR) else \
                f"store the picked items first; `catalog.py picked --project {project()}` lists the calls"
        print(json.dumps({"ok": False, "error": f"{key} is not in the project store", "locked": False, "next": nxt}),
              file=sys.stderr)
        sys.exit(3)
    return found


def missing_exit(section: str, item_id: str) -> None:
    """Exit 3 for one picked item the project has not stored."""
    print(json.dumps({"ok": False, "error": f"{section}/{item_id} is not in the project store", "locked": False,
                      "missing": [{"section": section, "id": item_id}], "next": fetch_hint(section, item_id)}),
          file=sys.stderr)
    sys.exit(3)


def selections_block(markdown: str) -> str | None:
    """The body of brief.md's `## Selections` section, or None."""
    lines = markdown.splitlines()
    at = next((i for i, l in enumerate(lines) if l.strip().lower() == "## selections"), None)
    if at is None:
        return None
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[at + 1:end])


def split_picks(value: str) -> list[str]:
    """`a (Name, with comma), b (Name (nested))` -> ids, splitting only on commas outside parentheses."""
    parts, depth, cur = [], 0, ""
    for ch in value:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip().split(" (", 1)[0].replace(" [saved custom style]", "").strip() for p in parts if p.strip()]


def block_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        label, sep, value = line.strip().partition(":")
        if sep and label.strip():
            fields[label.strip()] = value.strip()
    return fields


def picks_of(text: str) -> dict[str, object]:
    """section -> [ids] | 'juno' | 'none', for the sections the block names."""
    out: dict[str, object] = {}
    fields = block_fields(text)
    for label, section in LABELS.items():
        if label in fields:
            v = fields[label]
            out[section] = "juno" if v == JUNO else NONE if v.lower() == NONE else split_picks(v)
    return out


def picked(proj: Path) -> dict:
    brief = proj / "brief.md"
    block = selections_block(brief.read_text(encoding="utf-8")) if brief.is_file() else None
    want = [{"section": s, "id": i} for s, ids in picks_of(block or "").items() if isinstance(ids, list) for i in ids]
    have = [{"section": s, "id": i["id"]} for s in SECTIONS for i in stored_items(s, proj)]
    seen, items = set(), []
    for x in want + have:
        if (x["section"], x["id"]) not in seen:
            seen.add((x["section"], x["id"]))
            items.append(x)
    missing = [x for x in items if stored(x["section"], x["id"], proj) is None]
    if block is None:
        nxt = "brief.md has no `## Selections` block yet; record the user's picks there first"
    elif missing:
        nxt = "fetch the picked items the project has not stored, one get_recipe (detailed) call each, then put: " + \
            "; ".join(f"get_recipe {m['section']}/{m['id']} then `catalog.py put --project {proj} --section {m['section']} "
                      f"--id {m['id']}`" for m in missing)
    else:
        nxt = "every picked item is stored; the scripts read them from the project"
    return {"picked": items, "missing": missing, "next": nxt}


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def named_recipes(shot: dict) -> list[str]:
    """The catalog items a shot says it is built from: `recipes` (section/id, one or a list) and its `fx` ids."""
    raw = shot.get("recipes")
    names = [raw] if isinstance(raw, str) else [r for r in raw if isinstance(r, str)] if isinstance(raw, list) else []
    fx = shot.get("fx") if isinstance(shot.get("fx"), list) else []
    return [n.strip() for n in names if n.strip() and n.strip() != NO_RECIPE] + \
        [f"effects/{x}" for x in fx if isinstance(x, str) and x.strip()]


def applied(proj: Path) -> dict[str, list[str]]:
    """recipe (section/id) -> where the project applies it: shots, edit/fx.json entries, the style lock."""
    where: dict[str, list[str]] = {}

    def add(recipe: str, place: str) -> None:
        if place not in where.setdefault(recipe, []):
            where[recipe].append(place)

    for shot in _json(proj / "board" / "shotlist.json").get("shots") or []:
        if isinstance(shot, dict):
            for name in named_recipes(shot):
                add(name, f"shot {shot.get('id')}")
    for entry in _json(proj / "edit" / "fx.json").get("applied") or []:
        if isinstance(entry, dict):
            place = f"edit/fx.json {', '.join(entry.get('elements') or []) or entry.get('target') or ''}".strip()
            if isinstance(entry.get("id"), str):
                add(f"effects/{entry['id']}", place)
            if isinstance(entry.get("preset"), str):
                add(f"presets/{entry['preset']}", place)
    lock = _json(proj / "style" / "style-lock.json")
    visual = lock.get("visual") if isinstance(lock.get("visual"), dict) else {}
    edit = lock.get("edit") if isinstance(lock.get("edit"), dict) else {}
    captions = edit.get("captions") if isinstance(edit.get("captions"), dict) else {}
    component = captions.get("component") if isinstance(captions.get("component"), dict) else {}
    for recipe in (f"visual/{visual.get('id')}", f"edit/{edit.get('id')}", f"presets/{edit.get('fx_preset')}",
                   f"captions/{captions.get('style')}", f"effects/{component.get('effect')}",
                   f"effects/{edit.get('blur_default')}"):
        if not recipe.endswith("/None"):
            add(recipe, "style/style-lock.json")
    # a shot recipe is one effects entry plus its build file: naming either applies both
    for recipe, places in list(where.items()):
        section, _, item_id = recipe.partition("/")
        twin = f"effects/{item_id.rsplit('/', 1)[-1]}" if section == "shots" else None
        if section == "effects":
            twin = next((f"shots/{i['id']}" for i in stored_items("shots", proj)
                         if str(i.get("id", "")).rsplit("/", 1)[-1] == item_id), None)
        for place in places if twin else []:
            add(twin, place)
    return where


def recipes(proj: Path, stage: str | None = None) -> list[dict]:
    """The stored items a stage builds from: what each is, how its reference moves, where the project applies it."""
    if stage is not None and stage not in STAGE_SECTIONS:
        raise Fail(f"unknown stage '{stage}'; one of {', '.join(STAGE_SECTIONS)}")
    where = applied(proj)
    rows = []
    for section in STAGE_SECTIONS[stage] if stage else SECTIONS:
        for item in stored_items(section, proj):
            ref = item.get("reference") if isinstance(item.get("reference"), dict) else {}
            name = f"{section}/{item.get('id')}"
            rows.append({"recipe": name, "name": item.get("name"), "gist": item.get("gist"),
                         "reference": ref.get("kind"), "beats": ref.get("beats") or [],
                         "file": _item_path(proj, section, str(item.get("id"))).relative_to(proj).as_posix(),
                         "applied": where.get(name, [])})
    return rows


def skills_version() -> str | None:
    """The SKILLS_VERSION file sync.py --skills puts in every downloaded skill; the suite repo has none."""
    try:
        return (HERE.parent / "SKILLS_VERSION").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def status(proj: Path | None) -> dict:
    res = {"ok": True, "skills_version": skills_version(), "local": local()}
    if proj:
        res["project"] = str(proj)
        res["stored"] = {s: [i["id"] for i in stored_items(s, proj)] for s in SECTIONS if stored_items(s, proj)}
    return res


# The update links get_skills_update hands out; localhost is the dashboard's own dev server.
UPDATE_HOSTS = {"bikinmotion.id"}
DEV_HOSTS = {"localhost", "127.0.0.1"}
SKILL_FILE_RE = re.compile(r"^((?:bikin|paw-vid)-[a-z0-9-]+)\.(?:zip|skill)$")
# The skills were named paw-vid-* before 2026-11-14. Installing one name of a pair moves the other aside with the
# replaced folders, so a skills folder never holds both, whichever way a release or a rollback goes.
RENAMED = {"paw-vid-agent-director": "bikin-motion", **{f"paw-vid-{s}": f"bikin-{s}" for s in (
    "setup", "story", "style", "bible", "storyboard", "previz", "generate", "edit", "fx", "deliver")}}
OTHER_NAME = {**RENAMED, **{new: old for old, new in RENAMED.items()}}
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_FILE = "SKILLS_VERSION"
PREVIOUS, STAGING = "bikin-previous", ".bikin-staging"
OLD_PREVIOUS = "paw-vid-previous"
INSTALLED = ".installed"  # in PREVIOUS: the folders the last swap put in the skills folder, which rollback takes out


def _installed_version(skill: Path) -> str | None:
    try:
        return (skill / VERSION_FILE).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _skills_root(dest: str | None) -> Path:
    if dest:
        return Path(dest).expanduser().resolve()
    if skills_version() is None:
        # the suite repo, or a copy unpacked outside a skills folder: there is no installed set to replace
        raise Fail("these scripts are not an installed skill; pass --dest <the folder the agent loads skills from>")
    return HERE.parent.parent


def _listed(raw: str) -> tuple[str, list[dict]]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Fail(f"not the get_skills_update JSON: {exc}") from None
    data = data.get("structuredContent", data) if isinstance(data, dict) else data
    if not isinstance(data, dict) or not isinstance(data.get("files"), list) or not data["files"]:
        raise Fail("not the get_skills_update JSON: it has no files")
    version = data.get("skills_version")
    if not isinstance(version, str) or not version:
        raise Fail("the get_skills_update JSON names no skills_version")
    files = []
    for f in data["files"]:
        name, sha, size, url = (f.get(k) if isinstance(f, dict) else None for k in ("name", "sha256", "bytes", "download_url"))
        if not isinstance(name, str) or not SKILL_FILE_RE.match(name):
            raise Fail(f"unexpected file in the list: {name!r}")
        if not isinstance(sha, str) or not SHA_RE.match(sha) or not isinstance(size, int) or not isinstance(url, str):
            raise Fail(f"{name}: the list gives no sha256, size or link")
        u = urllib.parse.urlsplit(url)
        if not ((u.scheme == "https" and u.hostname in UPDATE_HOSTS) or (u.scheme in ("http", "https") and u.hostname in DEV_HOSTS)):
            raise Fail(f"{name}: the link is not on bikinmotion.id")
        files.append({"name": name, "skill": SKILL_FILE_RE.match(name).group(1), "sha256": sha, "bytes": size, "url": url})
    return version, files


def _download(f: dict) -> bytes:
    req = urllib.request.Request(f["url"], headers={"User-Agent": "bikin-update/1"})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            body = res.read(f["bytes"] + 1)
    except OSError as exc:
        code = getattr(exc, "code", None)
        hint = "; the links last 30 minutes, call get_skills_update again" if code in (404, 410) else ""
        raise Fail(f"{f['name']}: download failed ({code or exc}){hint}") from None
    if len(body) != f["bytes"] or hashlib.sha256(body).hexdigest() != f["sha256"]:
        raise Fail(f"{f['name']}: the downloaded file does not match its sha256; nothing was changed")
    return body


def _unpack(body: bytes, skill: str, into: Path, version: str) -> None:
    """Unpack one skill zip; every entry must sit inside its own skill folder as a plain file."""
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        for info in z.infolist():
            parts = Path(info.filename).parts
            if not info.filename.startswith(f"{skill}/") or ".." in parts or Path(info.filename).is_absolute():
                raise Fail(f"{skill}.zip holds an unexpected path: {info.filename}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise Fail(f"{skill}.zip holds a symlink: {info.filename}")
        z.extractall(into)
    if not (into / skill / "SKILL.md").is_file() or _installed_version(into / skill) != version:
        raise Fail(f"{skill}.zip is not the release the list names; nothing was changed")


def _swap_in(root: Path, staged: Path, previous: Path, skills: list[str], retire: list[str]) -> None:
    """Move the folders the staged skills replace (and the retired old names) into previous and each staged skill
    into root, undoing all of it on a failure."""
    moved: list[str] = []
    placed: list[str] = []
    try:
        for name in [*retire, *skills]:
            if (root / name).exists():
                (root / name).rename(previous / name)
                moved.append(name)
        for skill in skills:
            (staged / skill).rename(root / skill)
            placed.append(skill)
    except OSError:
        for skill in reversed(placed):
            (root / skill).rename(staged / skill)
        for name in reversed(moved):
            (previous / name).rename(root / name)
        raise
    (previous / INSTALLED).write_text("".join(f"{s}\n" for s in skills), encoding="utf-8")


def update(raw: str, dest: str | None, force: bool = False) -> dict:
    version, files = _listed(raw)
    root = _skills_root(dest)
    root.mkdir(parents=True, exist_ok=True)
    skills = [f["skill"] for f in files]
    retire = [OTHER_NAME[s] for s in skills if OTHER_NAME.get(s) not in (None, *skills) and (root / OTHER_NAME[s]).exists()]
    before = {s: _installed_version(root / s) for s in [*skills, *retire] if (root / s).exists()}
    linked = [s for s in [*skills, *retire] if (root / s).is_symlink()]
    if linked:
        raise Fail(f"{', '.join(linked)} link to another folder (a development checkout?); update that checkout instead")
    if not os.access(root, os.W_OK) or not os.access(root.parent, os.W_OK):
        raise Fail(f"{root} is read-only here; give the user the links to download and upload the skills by hand")
    if not force and not retire and len(before) == len(skills) and all(v == version for v in before.values()):
        return {"ok": True, "updated": False, "skills_version": version, "dest": str(root), "next": f"The bikinmotion skills are already at {version}."}
    staged, previous = root.parent / STAGING, root.parent / PREVIOUS
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir()
    try:
        for f in files:
            _unpack(_download(f), f["skill"], staged, version)
        shutil.rmtree(previous, ignore_errors=True)
        if retire:
            shutil.rmtree(root.parent / OLD_PREVIOUS, ignore_errors=True)  # the backups of the old names' own updater
        previous.mkdir()
        _swap_in(root, staged, previous, skills, retire)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    kept = sorted(p.name for p in root.iterdir() if p.name.startswith(("bikin-", "paw-vid-")) and p.name not in skills)
    old = sorted({v for v in before.values() if v})
    return {
        "ok": True,
        "updated": True,
        "skills_version": version,
        "replaced": old,
        "retired": retire,
        "dest": str(root),
        "installed": skills,
        "previous": str(previous) if before else None,
        "untouched": kept,
        "next": (f"Installed bikinmotion skills {version} in {root}. "
                 + (f"The replaced folders, with any local edits, are in {previous}; `catalog.py rollback` swaps them back. " if before else "")
                 + "Start a new chat if the agent does not pick up the new skills by itself."),
    }


def rollback(dest: str | None) -> dict:
    root = _skills_root(dest)
    previous, staged = root.parent / PREVIOUS, root.parent / STAGING
    skills = sorted(p.name for p in previous.iterdir() if p.is_dir()) if previous.is_dir() else []
    if not skills:
        raise Fail(f"nothing to roll back: {previous} is empty")
    marker = previous / INSTALLED
    current = marker.read_text(encoding="utf-8").split() if marker.is_file() else skills
    shutil.rmtree(staged, ignore_errors=True)
    staged.mkdir()
    try:
        for name in current:
            if (root / name).exists():
                (root / name).rename(staged / name)
        for skill in skills:
            (previous / skill).rename(root / skill)
        for name in current:
            if (staged / name).exists():
                (staged / name).rename(previous / name)
        marker.write_text("".join(f"{s}\n" for s in skills), encoding="utf-8")
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    versions = sorted({v for s in skills if (v := _installed_version(root / s))})
    back = ("Run `catalog.py rollback` again to return to the newer skills." if set(current) == set(skills) else
            "These skills carry their old names, so to return to the newer ones call get_skills_update and run its update again.")
    return {"ok": True, "skills_version": versions[0] if len(versions) == 1 else versions, "dest": str(root), "swapped": skills,
            "next": f"Rolled back. {back}"}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="catalog.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("put", help="store one get_recipe result in the project")
    s.add_argument("--project", required=True)
    s.add_argument("--section", required=True, choices=SECTIONS)
    s.add_argument("--id", required=True)
    s.add_argument("--file", help="the get_recipe JSON (default: stdin)")
    s = sub.add_parser("picked", help="the picked items, which are stored, and the calls for the rest")
    s.add_argument("--project", required=True)
    s = sub.add_parser("recipes", help="the stored items a stage builds from, their beats and where they are applied")
    s.add_argument("--project", required=True)
    s.add_argument("--stage", choices=sorted(STAGE_SECTIONS))
    s = sub.add_parser("status", help="skills_version, and the stored items with --project")
    s.add_argument("--project")
    s = sub.add_parser("update", help="install the skill files get_skills_update lists")
    s.add_argument("--dest", help="the folder the agent loads skills from (default: the one holding this skill)")
    s.add_argument("--file", help="the get_skills_update JSON (default: stdin)")
    s.add_argument("--force", action="store_true", help="reinstall even when every listed skill is at that version")
    s = sub.add_parser("rollback", help="swap the replaced skill folders back in")
    s.add_argument("--dest")
    a = p.parse_args(argv)
    try:
        if a.cmd == "put":
            raw = Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read()
            res = put(Path(a.project), a.section, a.id, raw)
        elif a.cmd == "picked":
            res = {"ok": True, **picked(Path(a.project))}
        elif a.cmd == "recipes":
            res = {"ok": True, "stage": a.stage, "recipes": recipes(Path(a.project), a.stage)}
        elif a.cmd == "update":
            res = update(Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read(), a.dest, a.force)
        elif a.cmd == "rollback":
            res = rollback(a.dest)
        else:
            res = status(Path(a.project) if a.project else project())
    except (Fail, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
