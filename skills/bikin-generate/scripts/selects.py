#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Takes and selects for a bikinmotion project.

Owns {project}/shots/selects.json:
  {"selects": {SHOT: "shots/SHOT/take-NN.mp4" | "board/frames/SHOT.png"},
   "rejected": {SHOT: ["take-NN: reason", ...]},
   "cut": {SHOT: "reason"},
   "notes": {SHOT: "note for the edit, e.g. usable range 1.0-3.5s"},
   "originals": {SHOT: "shots/SHOT/take-NN.mp4"}}
Paths are relative to the project folder, with forward slashes. Takes live
in shots/SHOT/take-NN.<ext> beside fal.py's take-NN.json sidecar; when a
result held several files, fal.py suffixed them take-NN-01, take-NN-02.

Shots that need a select are those in board/shotlist.json whose "generate"
is not null; footage shots are not counted. previz/quote.json is the plan:
a shot it marks `"mode": "still"` gets no generation, counts as done while
its board frame exists, and takes that frame as its select (`pick` accepts
it for a still and for nothing else). A `rig` shot (the quote's mode, else
the shot list's generate.mode) gets no generation either: the edit animates
its plate and cutouts, so it counts as done while `layers.py compose --check`
would pass for it: a plate named, bible/locations/LOC/plates/NAME.png on disk,
and every layer with asset, x, y, h and its cutout under
bible/{characters,props,locations}/ID/cutouts/NAME.png (or .svg). It needs no select.
A `coded` shot (an HTML/SVG fragment at the shot's "code", board/code/ID.html)
counts as done while that file exists, and needs no select either.
A rejected reason starting "alternate:" marks a passing take the edit may
swap in. A polished take (polish.py's shots/SHOT/take-NN.polished.mp4) can be
picked; selects.json then keeps the unpolished take under "originals", which
must exist beside it.

Per shot, status reports planned_takes (from the quote), takes_used (take
numbers with a video or a sidecar), over_plan, and spent_usd (the sum of the
take sidecars' estimate_usd).

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2.

Subcommands:
  status    --project DIR                      per shot: plan, takes, spend, select, rejected, cut; what is missing
  pick      --project DIR SHOT TAKE_PATH [--note TEXT]
                                               make a take (or a still's board frame, or a
                                               take-NN.polished.mp4, recording its original) the select;
                                               clears a cut; a note replaces the shot's note
  reject    --project DIR SHOT TAKE_PATH --reason TEXT
  cut       --project DIR SHOT --reason TEXT   drop the shot from the film
  next-take --project DIR SHOT [--json]        the next unused take-NN name and its folder; with a quote row
                                               for the shot, the ready command too: provider, endpoint,
                                               units and estimate from the quote, planned and used takes,
                                               and --extra-take --reason once the plan is used up
  sheet     --project DIR SHOT TAKE [--fps 1] [--cols 4] [--width 320] [--dest PNG]
                                               contact sheet of a take (TAKE is take-NN or its path)
                                               via ffmpeg; default shots/SHOT/take-NN.sheet.png;
                                               prints the image path and each tile's timestamp
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import production  # noqa: E402  (bundled beside this script)

SELECTS = Path("shots") / "selects.json"
SHOTLIST = Path("board") / "shotlist.json"
QUOTE = Path("previz") / "quote.json"
VIDEO = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp"}
TAKE_RE = re.compile(r"^take-(\d{2,})(?:-\d{2})?$")
POLISHED = ".polished"
STILL = "still"
RIG = "rig"
CODED = "coded"


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def load_selects(project: Path) -> dict:
    data = read_json(project / SELECTS) or {}
    for k in ("selects", "rejected", "cut", "notes", "originals"):
        data.setdefault(k, {})
    return data


def save_selects(project: Path, data: dict) -> None:
    path = project / SELECTS
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".selects.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def shot_list(project: Path) -> list[dict] | None:
    data = read_json(project / SHOTLIST)
    return None if data is None else data.get("shots") or []


def plan(project: Path) -> dict[str, dict]:
    """Quote rows by shot id; empty when previz/quote.json does not exist."""
    quote = read_json(project / QUOTE) or {}
    return {r["id"]: r for r in quote.get("shots") or [] if isinstance(r, dict) and r.get("id")}


def find_shot(project: Path, shot: str) -> dict | None:
    shots = shot_list(project)
    if shots is None:
        return None
    for s in shots:
        if s.get("id") == shot:
            return s
    raise Fail(f"no shot '{shot}' in {SHOTLIST.as_posix()}")


def rig_problems(project: Path, shot: dict) -> list[str]:
    """What keeps a rig shot from composing; mirrors layers.check_shot, which is not bundled here."""
    problems = []
    plate = shot.get("plate")
    if not isinstance(plate, str) or "/" not in plate:
        problems.append("no plate (LOC/NAME)")
    else:
        loc, name = plate.split("/", 1)
        path = Path("bible") / "locations" / loc / "plates" / f"{name}.png"
        if not (project / path).is_file() and not (project / path.with_suffix(".svg")).is_file():
            problems.append(f"plate missing: {path.as_posix()}")
    layers = shot.get("layers")
    if not isinstance(layers, list):
        layers = []
        problems.append("no layers list")
    for i, layer in enumerate(layers):
        if not isinstance(layer, dict):
            problems.append(f"layer {i}: not an object")
            continue
        missing = [f for f in ("asset", "x", "y", "h") if f not in layer]
        if missing:
            problems.append(f"layer {i}: no {', '.join(missing)}")
        asset = layer.get("asset")
        if isinstance(asset, str) and "/" in asset:
            ent, name = asset.split("/", 1)
            if not any((project / "bible" / kind / ent / "cutouts" / f"{name}{ext}").is_file()
                       for kind in ("characters", "props", "locations") for ext in (".png", ".svg")):
                problems.append(f"layer {i}: cutout missing: bible/characters/{ent}/cutouts/{name}.png")
        elif "asset" in layer:
            problems.append(f"layer {i}: asset must be ENTITY/CUTOUT")
    return problems


def shot_mode(shot: dict, planned: dict) -> str | None:
    if planned.get("mode"):
        return planned["mode"]
    gen = shot.get("generate")
    return gen.get("mode") if isinstance(gen, dict) else None


def board_frame(shot_id: str, shot: dict | None) -> str:
    frame = (shot or {}).get("frame")
    return frame if isinstance(frame, str) and frame.strip() else f"board/frames/{shot_id}.png"


def rel(project: Path, raw: str) -> str:
    p = Path(raw)
    candidates = [p] if p.is_absolute() else [project / p, Path.cwd() / p]
    for c in candidates:
        if c.is_file():
            try:
                return c.resolve().relative_to(project.resolve()).as_posix()
            except ValueError:
                raise Fail(f"{raw} is outside the project folder {project}")
    raise Fail(f"no such take: {raw}")


def take_number(name: str) -> int | None:
    m = TAKE_RE.match(name)
    return int(m.group(1)) if m else None


def takes_of(project: Path, shot: str) -> list[dict]:
    folder = project / "shots" / shot
    if not folder.is_dir():
        return []
    takes: dict[int, dict] = {}
    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        suffix = f.suffix.lower()
        n = take_number(f.stem) if suffix in VIDEO or suffix == ".json" else None
        if n is None:
            continue
        t = takes.setdefault(n, {"take": f"take-{n:02d}", "videos": []})
        if suffix in VIDEO:
            t["videos"].append(f.relative_to(project).as_posix())
    for n, t in takes.items():
        side = read_json(folder / f"take-{n:02d}.json") or {}
        t["endpoint"] = side.get("endpoint")
        t["request_id"] = side.get("request_id")
        t["estimate_usd"] = side.get("estimate_usd")
    return [takes[n] for n in sorted(takes)]


def cmd_status(a) -> None:
    project = Path(a.project)
    shots = shot_list(project)
    if shots is None:
        raise Fail(f"no {SHOTLIST.as_posix()} in {project}")
    quote = plan(project)
    data = load_selects(project)
    rows, missing, scenes = [], [], {}
    total_spent = 0.0
    for s in shots:
        if s.get("generate") is None:
            continue
        sid = s.get("id")
        planned = quote.get(sid) or {}
        still = planned.get("mode") == STILL
        rig = shot_mode(s, planned) == RIG
        coded = shot_mode(s, planned) == CODED
        takes = takes_of(project, sid)
        spent = round(sum(float(t["estimate_usd"] or 0) for t in takes), 4)
        total_spent += spent
        select, cut = data["selects"].get(sid), data["cut"].get(sid)
        problem = None
        if select and not (project / select).is_file():
            problem = f"select {select} is missing on disk"
        frame = board_frame(sid, s) if still else None
        if still and not select and not cut and not (project / frame).is_file():
            problem = f"still shot: board frame {frame} is missing on disk"
        rig_issues = rig_problems(project, s) if rig and not select and not cut else []
        if rig_issues:
            problem = "rig shot does not compose: " + "; ".join(rig_issues)
        code = s.get("code") if isinstance(s.get("code"), str) else None
        if coded and not select and not cut:
            if not code:
                problem = "coded shot has no \"code\" (board/code/<id>.html); route to bikin-storyboard"
            elif not (project / code).is_file():
                problem = f"coded shot: {code} is missing on disk"
        done = bool(cut) or (bool(select) and not problem) or ((still or rig or coded) and not problem)
        planned_takes = planned.get("takes") if quote else None
        row = {"shot": sid, "scene": s.get("scene"), "mode": shot_mode(s, planned),
               "planned_takes": planned_takes, "takes_used": len(takes),
               "over_plan": planned_takes is not None and len(takes) > planned_takes,
               "spent_usd": spent, "takes": takes, "select": select,
               "note": data["notes"].get(sid), "original": data["originals"].get(sid),
               "rejected": data["rejected"].get(sid, []), "cut": cut,
               "done": done}
        if still:
            row["frame"] = frame
        if coded:
            row["code"] = code
        if problem:
            row["problem"] = problem
        rows.append(row)
        sc = scenes.setdefault(s.get("scene") or "-", {"shots": 0, "done": 0, "spent_usd": 0.0})
        sc["shots"] += 1
        sc["done"] += 1 if done else 0
        sc["spent_usd"] = round(sc["spent_usd"] + spent, 4)
        if not done:
            missing.append(sid)
    quote_doc = read_json(project / QUOTE) or {}
    out({"ok": True, "shots": rows, "scenes": scenes, "missing": missing, "complete": not missing,
         "quote": QUOTE.as_posix() if quote else None, "spent_usd": round(total_spent, 4),
         "quoted_generation_usd": quote_doc.get("generation_usd"),
         "selects_file": (project / SELECTS).as_posix()})


def polished_original(project: Path, path: str) -> str | None:
    """For shots/SHOT/take-NN.polished.<ext>, the unpolished take beside it; None for any other path."""
    stem = Path(path).stem
    if not stem.endswith(POLISHED):
        return None
    base = stem[: -len(POLISHED)]
    if take_number(base) is None:
        raise Fail(f"{path}: a polished take is named take-NN.polished.<ext>")
    for f in sorted((project / path).parent.iterdir()):
        if f.stem == base and f.suffix.lower() in VIDEO:
            return f.relative_to(project).as_posix()
    raise Fail(f"{path}: its original {base}.* is not beside it, and the edit needs it as the fallback")


def cmd_pick(a) -> None:
    project = Path(a.project)
    shot = find_shot(project, a.shot)
    path = rel(project, a.take)
    suffix = Path(path).suffix.lower()
    if suffix not in VIDEO:
        still = (plan(project).get(a.shot) or {}).get("mode") == STILL
        frame = board_frame(a.shot, shot)
        if not still:
            raise Fail(f"{path} is not a video file; only a shot previz/quote.json marks `still` takes an image")
        if suffix not in IMAGE or path != frame:
            raise Fail(f"{a.shot} is a still; its select is its board frame {frame}, not {path}")
    data = load_selects(project)
    take = Path(path).stem
    original = polished_original(project, path)
    if original:
        take = Path(original).stem
        data["originals"][a.shot] = original
    else:
        data["originals"].pop(a.shot, None)
    data["selects"][a.shot] = path
    data["cut"].pop(a.shot, None)
    if a.note:
        data["notes"][a.shot] = a.note
    elif data["notes"].get(a.shot) is not None:
        data["notes"].pop(a.shot)
    kept = [r for r in data["rejected"].get(a.shot, []) if not r.startswith(f"{take}:")]
    if kept:
        data["rejected"][a.shot] = kept
    else:
        data["rejected"].pop(a.shot, None)
    save_selects(project, data)
    out({"ok": True, "shot": a.shot, "select": path, "original": original})


def cmd_reject(a) -> None:
    project = Path(a.project)
    find_shot(project, a.shot)
    path = rel(project, a.take)
    data = load_selects(project)
    entry = f"{Path(path).stem}: {a.reason}"
    if entry not in data["rejected"].get(a.shot, []):
        data["rejected"].setdefault(a.shot, []).append(entry)
    cleared = data["selects"].get(a.shot) == path
    if cleared:
        data["selects"].pop(a.shot)
        data["originals"].pop(a.shot, None)
    save_selects(project, data)
    out({"ok": True, "shot": a.shot, "rejected": entry, "select_cleared": cleared})


def cmd_cut(a) -> None:
    project = Path(a.project)
    find_shot(project, a.shot)
    data = load_selects(project)
    data["cut"][a.shot] = a.reason
    dropped = data["selects"].pop(a.shot, None)
    data["originals"].pop(a.shot, None)
    save_selects(project, data)
    out({"ok": True, "shot": a.shot, "cut": a.reason, "select_dropped": dropped})


def take_command(project: Path, plan: dict, video: str) -> tuple[str | None, str]:
    """The fal.py or kie.py call for the next take, built from the quote's row; None for an unpaid provider."""
    if video not in ("fal", "kie"):
        return None, f"providers.video is {video}: nothing to call through fal.py or kie.py"
    script = "fal.py" if video == "fal" else "kie.py"
    cmd = (f"uv run {{skill-root}}/scripts/{script} run {plan['endpoint']} --args @{plan['out']}/.args.json "
           f"--project {project.as_posix()} --stage generate --shot {plan['shot']} --out {plan['out']} "
           f"--name {plan['next_take']}")
    if plan["next_is_extra"]:
        cmd += ' --extra-take --reason "<why, as told to the user>"'
        return cmd, (f"take {plan['takes_used'] + 1} is past the {plan['planned_takes']} planned; tell the user why "
                     f"and its ~${plan['estimate_usd']:.2f} before running it")
    return cmd, f"write the model input to {plan['out']}/.args.json first"


def cmd_next_take(a) -> None:
    project = Path(a.project)
    find_shot(project, a.shot)
    folder = project / "shots" / a.shot
    used = [take_number(f.stem) for f in folder.iterdir()] if folder.is_dir() else []
    n = max([u for u in used if u is not None], default=0) + 1
    name = f"take-{n:02d}"
    res = {"ok": True, "shot": a.shot, "name": name, "out": (project / "shots" / a.shot).as_posix()}
    try:
        plan = production.shot_plan(project, a.shot)
    except production.Fail as exc:
        out({**res, "command": None, "note": str(exc)})
    video = production.providers_of(production.load(project))["video"]
    command, note = take_command(project, plan, video)
    out({**res, "name": plan["next_take"], "provider": video, "endpoint": plan["endpoint"], "units": plan["units"], "unit": plan["unit"],
         "estimate_usd": plan["estimate_usd"], "planned_takes": plan["planned_takes"],
         "takes_used": plan["takes_used"], "extra_take": plan["next_is_extra"], "command": command, "note": note})


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise Fail(f"{tool} not found on PATH. Install FFmpeg (Windows: `winget install Gyan.FFmpeg`; "
                   "macOS: `brew install ffmpeg`), or run bikin-setup.")
    return path


def take_video(project: Path, shot: str, take: str) -> Path:
    if take_number(take) is not None:
        for t in takes_of(project, shot):
            for v in t["videos"]:
                if Path(v).stem == take or t["take"] == take:
                    return project / v
        raise Fail(f"no video for {take} in shots/{shot}/")
    path = rel(project, take)
    if Path(path).suffix.lower() not in VIDEO:
        raise Fail(f"{path} is not a video file")
    return project / path


def cmd_sheet(a) -> None:
    project = Path(a.project)
    find_shot(project, a.shot)
    if a.fps <= 0 or a.cols < 1 or a.width < 16:
        raise Fail("--fps must be > 0, --cols >= 1 and --width >= 16")
    video = take_video(project, a.shot, a.take)
    probe = subprocess.run([need("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
                           capture_output=True, encoding="utf-8", errors="replace")
    try:
        duration = float(probe.stdout.strip())
    except ValueError:
        raise Fail(f"ffprobe could not read the duration of {video}: {probe.stderr.strip()[-400:]}")
    count = max(1, math.ceil(duration * a.fps - 1e-6))
    cols = min(a.cols, count)
    rows = math.ceil(count / cols)
    if a.dest:
        dest = Path(a.dest)
        dest = dest if dest.is_absolute() else project / dest
    else:
        dest = video.with_name(f"{video.stem}.sheet.png")
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.stem}.", suffix=".png")
    os.close(fd)
    vf = f"fps={a.fps:g},scale={a.width}:-2,tile={cols}x{rows}"
    res = subprocess.run([need("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
                          "-vf", vf, "-frames:v", "1", "-update", "1", tmp],
                         capture_output=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not Path(tmp).stat().st_size:
        Path(tmp).unlink(missing_ok=True)
        raise Fail(f"ffmpeg failed: {res.stderr.strip()[-800:]}")
    os.replace(tmp, dest)
    stamps = [round(i / a.fps, 3) for i in range(count)]
    try:
        shown = dest.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        shown = str(dest)
    out({"ok": True, "shot": a.shot, "video": video.relative_to(project).as_posix(), "sheet": shown,
         "duration": round(duration, 3), "tiles": count, "cols": cols, "rows": rows,
         "timestamps": stamps, "last_frame_t": round(duration, 3)})


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="plan, takes, spend and selects per shot")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("pick", help="make TAKE_PATH (or a still's board frame) the select for SHOT")
    s.add_argument("--project", required=True)
    s.add_argument("shot")
    s.add_argument("take")
    s.add_argument("--note", help="for the edit, e.g. the usable range")
    s.set_defaults(fn=cmd_pick)

    s = sub.add_parser("reject", help="record why a take was rejected (reason 'alternate: ...' for a passing spare)")
    s.add_argument("--project", required=True)
    s.add_argument("shot")
    s.add_argument("take")
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_reject)

    s = sub.add_parser("cut", help="mark SHOT as cut from the film")
    s.add_argument("--project", required=True)
    s.add_argument("shot")
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_cut)

    s = sub.add_parser("next-take", help="next unused take name for SHOT, with the ready fal.py/kie.py command")
    s.add_argument("--project", required=True)
    s.add_argument("shot")
    s.add_argument("--json", action="store_true", help="accepted for symmetry; output is always JSON")
    s.set_defaults(fn=cmd_next_take)

    s = sub.add_parser("sheet", help="contact sheet of a take for review")
    s.add_argument("--project", required=True)
    s.add_argument("shot")
    s.add_argument("take", help="take-NN or the take's path")
    s.add_argument("--fps", type=float, default=1.0, help="tiles per second of video (default 1)")
    s.add_argument("--cols", type=int, default=4)
    s.add_argument("--width", type=int, default=320, help="tile width in pixels")
    s.add_argument("--dest", help="PNG path, project-relative or absolute")
    s.set_defaults(fn=cmd_sheet)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # an unexpected failure must not look like a result
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
