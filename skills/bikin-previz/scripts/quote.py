#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Generation quote for a bikinmotion project.

Reads {project}/board/shotlist.json, prices each generated shot's endpoint
with `fal.py price` (run beside this script; needs FAL_KEY, costs nothing)
or a --prices file, and writes {project}/previz/quote.json. It records the
quote only with --record (or a later `production.py quote --project DIR`,
which reads record_usd from quote.json; there is no typed amount).

Endpoint per shot, first match wins: --map SHOT=..., --map SCENE=...,
the shot's generate.endpoint_hint when it is an endpoint id (has a "/"),
--default-endpoint. A map value may end in :TAKES (s01-sh04=ENDPOINT:1) and
may be `still`, a held board frame with a camera move, `rig`, the plate and
cutouts animated in the edit, or `coded`, an HTML/SVG fragment the edit places:
no generation, $0. A shot whose generate.mode is still, rig or coded is priced
the same unless a --map for its shot id names an endpoint (it is then planned
as image-to-video). Shots with "generate": null (footage) cost nothing.

The project's providers.video and source decide how shots are priced, and
quote.json carries both (`video`, `source`), so the recorded quote is tied to
them:
  coded  every shot is coded (still and rig stay as they are): $0, no polish.
  host   the agent's own video tool: $0 to the budget, each row `billed_to: user`,
         no polish (polish runs on fal; quote again with a paid provider for it).
  fal    `fal.py price` or --prices, as below.
  kie    shot prices come from assets/kie-prices.json under --prices, never from
         fal; a model in neither exits 1 with `stub`, the exact entries to fill in
         from the kie.ai model pages (credits × $0.005 per take, unit video).

Generated length per shot: --seconds SHOT|SCENE=N, else generate.seconds,
else the screen duration rounded up. Use --seconds when the chosen model
cannot make the board's length (its shortest clip is longer, or it takes
only fixed values); generate passes the same value as the duration.

Units per take: a per-second price bills that generated length, which
exceeds screen time when the edit cuts inside a model's minimum clip; a
per-video/clip/request price bills 1. Any other unit (megapixels, tokens,
compute seconds...) the quote cannot convert: the row is listed in
`blocking`, nothing is written, the exit is 1 and --record is refused,
because a guessed figure is what the gate would compare with the budget.
--units ENDPOINT=N says how many of that unit one take (or one polish
pass) costs, from the model page, and resolves it.

--extra adds spend still to come after generation (final VO, music, sfx,
end-frame images): LABEL=ENDPOINT=UNITS in the endpoint's billing unit,
LABEL=ENDPOINT=chars:N for a character-billed endpoint (N characters are
converted through the unit, e.g. '1000 characters' bills N/1000), or
LABEL=USD. An extra whose unit is not seconds, videos, images or requests,
or a character-billed extra given plain UNITS, is listed in `warnings`.

Polish (lines in `polish`, total `polish_usd`): from style/style-lock.json
visual.animation (a lock without it gets defaults by visual family or frame
step, as generate's polish.py does), one select per generated shot is
polished: `lipsync` when lip_sync is "model" and the shot has dialogue and a
character, `interpolate` when interpolate is true, `upscale` when upscale is
true, each billed on the shot's generated seconds (1 per take for a
per-video price). Take size and fps are unknown before generation, so
upscale and interpolate are an upper bound. Endpoints default to
fal-ai/sync-lipsync/v3, fal-ai/film/video and fal-ai/seedvr/upscale/video
(hints as of 2026-10-29); --polish-endpoint STEP=ENDPOINT changes one.
--no-polish leaves polish out. No style lock: no polish lines, and
`polish_rules` says so.

record_usd is the projected project total: spent so far + generation +
polish + extras. The budget covers all paid spend, so this is the figure the gate
must compare with the budget. `build --record` also records it, running the
bundled `production.py quote`, which binds the record to quote.json's and the
shot list's sha256: the hard gate refuses once either changes.

--prices FILE: JSON as printed by `fal.py price` ({"prices": [{"endpoint_id",
"unit_price", "unit"}]}) or {ENDPOINT: {"unit_price", "unit"}}. Use it when
FAL_KEY is unset and prices come from the fal.ai model pages.

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2. Exit 1
with `ok: false` and `blocking` when a billing unit is unknown.

Subcommands:
  build --project DIR [--takes 2] [--map KEY=ENDPOINT[:TAKES] ...]
        [--seconds KEY=N ...] [--default-endpoint E] [--units ENDPOINT=N ...]
        [--extra LABEL=ENDPOINT=UNITS|LABEL=ENDPOINT=chars:N|LABEL=USD ...]
        [--polish-endpoint STEP=ENDPOINT ...] [--no-polish] [--prices FILE] [--record]
  show  --project DIR      quote.json plus whether it is stale or unrecorded (production.py's binding)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import catalog  # noqa: E402
import production  # noqa: E402

FAL = HERE / "fal.py"
PRODUCTION = HERE / "production.py"
QUOTE = Path("previz") / "quote.json"
SHOTLIST = Path("board") / "shotlist.json"
STILL = "still"
RIG = "rig"
CODED = "coded"
FREE = {STILL, RIG, CODED}
LOCK = Path("style") / "style-lock.json"
STYLE_SKILL = HERE.parent.parent / "bikin-style"
STYLE_REL = "assets/visual-styles.json"
KIE_PRICES = HERE.parent / "assets" / "kie-prices.json"
POLISH_ENDPOINT = {"lipsync": "fal-ai/sync-lipsync/v3", "interpolate": "fal-ai/film/video",
                   "upscale": "fal-ai/seedvr/upscale/video"}


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: Path, what: str) -> dict:
    if not path.is_file():
        raise Fail(f"no {what} at {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise Fail(f"{path} is not valid JSON: {exc}")


def billing(unit: str | None) -> str:
    """'second', 'take' or 'unknown' for a fal price unit string."""
    u = (unit or "").lower()
    if "second" in u:
        return "second"
    if any(w in u for w in ("video", "clip", "request", "generation")):
        return "take"
    return "unknown"


SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}
CHAR_UNIT_RE = re.compile(r"(?:(\d[\d,]*(?:\.\d+)?)\s*)?(k|thousand|m|million)?\s*(?:characters?|chars?)\b")


def chars_per_unit(unit: str | None) -> float | None:
    """Characters one billing unit covers ('1000 characters' -> 1000), or None if not character-billed."""
    m = CHAR_UNIT_RE.search((unit or "").lower())
    if not m:
        return None
    n = float(m.group(1).replace(",", "")) if m.group(1) else 1.0
    return n * SCALE.get(m.group(2) or "", 1.0)


def extra_kind(unit: str | None) -> str:
    """'second', 'take', 'image', 'character' or 'unknown' for an extra's billing unit."""
    if chars_per_unit(unit) is not None:
        return "character"
    kind = billing(unit)
    if kind == "unknown" and "image" in (unit or "").lower():
        return "image"
    return kind


def shot_seconds(shot: dict, override: dict[str, float]) -> float:
    for key in (shot.get("id"), shot.get("scene")):
        if key in override:
            return override[key]
    gen = shot.get("generate") or {}
    if gen.get("seconds"):
        return float(gen["seconds"])
    return float(math.ceil(float(shot.get("duration") or 0)))


def parse_map(items: list[str]) -> dict[str, tuple[str, int | None]]:
    mapping = {}
    for item in items or []:
        if "=" not in item:
            raise Fail(f"--map expects KEY=ENDPOINT[:TAKES], got '{item}'")
        key, value = item.split("=", 1)
        takes = None
        if ":" in value:
            value, t = value.rsplit(":", 1)
            try:
                takes = int(t)
            except ValueError:
                raise Fail(f"--map takes must be an integer, got '{t}' in '{item}'")
            if takes < 1:
                raise Fail(f"--map takes must be at least 1 in '{item}'")
        mapping[key.strip()] = (value.strip(), takes)
    return mapping


def parse_seconds(items: list[str]) -> dict[str, float]:
    result = {}
    for item in items or []:
        key, _, value = item.partition("=")
        try:
            result[key.strip()] = float(value)
        except ValueError:
            raise Fail(f"--seconds expects KEY=N, got '{item}'")
        if result[key.strip()] <= 0:
            raise Fail(f"--seconds must be positive in '{item}'")
    return result


def parse_units(items: list[str]) -> dict[str, float]:
    units = {}
    for item in items or []:
        endpoint, _, value = item.partition("=")
        try:
            units[endpoint.strip()] = float(value)
        except ValueError:
            raise Fail(f"--units expects ENDPOINT=N (units per take), got '{item}'")
        if units[endpoint.strip()] <= 0 or "/" not in endpoint:
            raise Fail(f"--units expects an endpoint id and a positive number in '{item}'")
    return units


def parse_extras(items: list[str]) -> list[dict]:
    extras = []
    for item in items or []:
        parts = item.split("=")
        if len(parts) == 2:
            try:
                extras.append({"label": parts[0], "usd": round(float(parts[1]), 4)})
            except ValueError:
                raise Fail(f"--extra LABEL=USD needs a number, got '{item}'")
        elif len(parts) == 3:
            label, endpoint, amount = parts
            try:
                if amount.lower().startswith("chars:"):
                    chars = float(amount[6:])
                    if chars <= 0:
                        raise ValueError
                    extras.append({"label": label, "endpoint": endpoint, "chars": chars})
                else:
                    extras.append({"label": label, "endpoint": endpoint, "units": float(amount)})
            except ValueError:
                raise Fail(f"--extra LABEL=ENDPOINT=UNITS needs numeric units or chars:N, got '{item}'")
        else:
            raise Fail(f"--extra expects LABEL=ENDPOINT=UNITS, LABEL=ENDPOINT=chars:N or LABEL=USD, got '{item}'")
    return extras


def normalise_prices(data) -> dict[str, dict]:
    if isinstance(data, dict) and isinstance(data.get("prices"), list):
        return {p["endpoint_id"]: p for p in data["prices"] if "endpoint_id" in p}
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if isinstance(v, dict) and "unit_price" in v}
    raise Fail("prices must be fal.py price output or {ENDPOINT: {unit_price, unit}}")


def kie_prices() -> dict[str, dict]:
    """The bundled kie.ai price table: {model: {unit_price, unit}}."""
    if not KIE_PRICES.is_file():
        return {}
    return normalise_prices(read_json(KIE_PRICES, "kie price table").get("models") or {})


def kie_stub(models: list[str]) -> dict:
    """The exact entries a --prices file (or assets/kie-prices.json) needs for these kie models."""
    return {m: {"unit_price": None, "unit": "video", "credits": None, "source": f"https://kie.ai/{m}",
                "as_of": None} for m in models}


def fetch_prices(endpoints: list[str]) -> dict[str, dict]:
    if not endpoints:
        return {}
    # `price` needs only the stdlib (fal-client loads lazily for run/upload), so the
    # current interpreter runs it; utf-8 because a Windows pipe defaults to cp1252.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, str(FAL), "price", *endpoints]
    try:
        res = subprocess.run(cmd, capture_output=True, env=env, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fail(f"could not run fal.py price: {exc}")
    stdout = res.stdout.decode("utf-8", errors="replace")
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise Fail(f"fal.py price failed: {err[-1] if err else stdout.strip()}")
    try:
        return normalise_prices(json.loads(stdout))
    except json.JSONDecodeError:
        raise Fail(f"fal.py price printed no JSON: {stdout[:300]}")


def plan_shots(shots: list[dict], mapping: dict, default: str | None, takes: int,
               seconds: dict[str, float] | None = None, video: str = "fal") -> list[dict]:
    """One row per shot. `video` is the project's providers.video: coded plans every shot free, host plans the
    takes at $0 billed to the user, fal and kie resolve an endpoint per shot."""
    plans, unmapped = [], []
    for shot in shots:
        sid, scene = shot.get("id"), shot.get("scene")
        row = {"id": sid, "scene": scene, "duration": shot.get("duration")}
        gen = shot.get("generate")
        if gen is None:
            plans.append({**row, "mode": "footage", "endpoint": None, "takes": 0})
            continue
        if video == CODED:
            plans.append({**row, "mode": gen.get("mode") if gen.get("mode") in FREE else CODED, "endpoint": None,
                          "takes": 0})
            continue
        if video == "host" and gen.get("mode") not in FREE:
            n = mapping.get(sid, mapping.get(scene, (None, None)))[1]
            plans.append({**row, "mode": "host", "endpoint": None, "billed_to": "user",
                          "seconds": shot_seconds(shot, seconds or {}), "takes": n or takes})
            continue
        endpoint, n = None, None
        if sid in mapping:
            endpoint, n = mapping[sid]
        elif gen.get("mode") in FREE:  # a scene map does not turn a rig or still shot into a paid one
            endpoint = gen["mode"]
        elif scene in mapping:
            endpoint, n = mapping[scene]
        elif "/" in str(gen.get("endpoint_hint") or ""):
            endpoint = gen["endpoint_hint"]
        elif default:
            endpoint = default
        if endpoint in FREE:
            plans.append({**row, "mode": endpoint, "endpoint": None, "takes": 0})
            continue
        if not endpoint:
            unmapped.append(sid)
            continue
        mode = gen.get("mode") if gen.get("mode") not in FREE else None
        plans.append({**row, "mode": mode or "image-to-video", "endpoint": endpoint,
                      "seconds": shot_seconds(shot, seconds or {}), "takes": n or takes})
    if unmapped:
        raise Fail(f"no endpoint for {len(unmapped)} shot(s): {', '.join(unmapped)}; "
                   "give --default-endpoint, --map, or an endpoint id in generate.endpoint_hint")
    return plans


def price_rows(plans: list[dict], extras: list[dict], prices: dict,
               units: dict[str, float] | None = None) -> tuple[list[dict], list[dict], list[str], list[str]]:
    """Price every plan row and extra. Returns (plans, extras, warnings, blocking): a blocking entry is a
    shot whose endpoint bills per a unit the quote cannot convert and no --units names it."""
    units = units or {}
    needed = {p["endpoint"] for p in plans if p["endpoint"]} | {e["endpoint"] for e in extras if "endpoint" in e}
    missing = sorted(e for e in needed if e not in prices)
    if missing:
        raise Fail(f"no price for: {', '.join(missing)}; check the endpoint id with `fal.py models`")
    warnings, blocking = [], []
    for p in plans:
        p["unit"] = p["unit_price"] = None
        p["units_per_take"] = 0
        p["usd"] = 0.0
        if not p["endpoint"]:
            continue
        price = prices[p["endpoint"]]
        p["unit"], p["unit_price"] = price.get("unit"), float(price["unit_price"])
        kind = billing(p["unit"])
        if p["endpoint"] in units:
            p["units_per_take"] = units[p["endpoint"]]
            if kind == "second":
                warnings.append(f"{p['id']}: --units {p['endpoint']}={units[p['endpoint']]:g} overrides the "
                                f"{p['seconds']:g} generated seconds a per-second price would bill")
        elif kind == "unknown":
            p["units_per_take"] = None
            blocking.append(f"{p['id']}: {p['endpoint']} bills per '{p['unit']}', which the quote cannot "
                            f"convert; read the model page and pass --units {p['endpoint']}=N (units per take)")
            continue
        else:
            p["units_per_take"] = p["seconds"] if kind == "second" else 1
        p["usd"] = round(p["units_per_take"] * p["unit_price"] * p["takes"], 4)
    for e in extras:
        if "endpoint" in e:
            price = prices[e["endpoint"]]
            e["unit"], e["unit_price"] = price.get("unit"), float(price["unit_price"])
            kind = extra_kind(e["unit"])
            if "chars" in e:
                per = chars_per_unit(e["unit"])
                if per is None:
                    raise Fail(f"extra {e['label']}: {e['endpoint']} bills per '{e['unit']}', not characters; "
                               "give its units instead of chars:N")
                e["units"] = round(e["chars"] / per, 6)
            elif kind == "character":
                warnings.append(f"extra {e['label']}: {e['endpoint']} bills per '{e['unit']}', so {e['units']:g} "
                                "units means that many of them; give chars:N to convert from a character count")
            elif kind == "unknown":
                warnings.append(f"extra {e['label']}: {e['endpoint']} bills per '{e['unit']}'; check that "
                                f"{e['units']:g} units is right on the model page")
            e["usd"] = round(e["units"] * e["unit_price"], 4)
    return plans, extras, warnings, blocking


def animation_rules(project: Path) -> tuple[dict | None, str]:
    """The lock's visual.animation, or defaults by family / frame step (mirrors generate's polish.py)."""
    path = project / LOCK
    if not path.is_file():
        return None, f"no {LOCK.as_posix()}; polish not quoted"
    visual = read_json(path, "style lock").get("visual") or {}
    anim = visual.get("animation")
    if isinstance(anim, dict) and anim:
        return anim, "style-lock visual.animation"
    step = int((visual.get("frame_treatment") or {}).get("step") or 1)
    family = visual.get("family")
    styles_file = None if family else catalog.locate(STYLE_SKILL, STYLE_REL)
    if styles_file:
        try:
            styles = json.loads(styles_file.read_text(encoding="utf-8-sig"))
            family = next((s.get("family") for s in styles.get("styles") or [] if s.get("id") == visual.get("id")),
                          None)
        except (OSError, json.JSONDecodeError):
            family = None
    if family in ("live-action", "3d", "ai-native"):
        layered = False
    elif family in ("handmade", "2d-animation", "graphic-design"):
        layered = True
    else:
        layered = step >= 2
    anim = {"lip_sync": "swap" if layered else "model", "upscale": True,
            "interpolate": step == 1 and family != "handmade"}
    how = f"family {family}" if family else f"frame_treatment.step {step}"
    return anim, f"fallback by {how} (the lock has no visual.animation)"


def plan_polish(shots: list[dict], plans: list[dict], anim: dict, endpoints: dict[str, str]) -> list[dict]:
    """One polish line per step per generated shot; one select is polished, so takes do not multiply it."""
    by_id = {s.get("id"): s for s in shots}
    lines = []
    for p in plans:
        if not p["endpoint"]:
            continue
        shot = by_id.get(p["id"]) or {}
        speaks = bool(str(shot.get("dialogue") or "").strip()) and bool(shot.get("characters"))
        wanted = [("lipsync", anim.get("lip_sync") == "model" and speaks),
                  ("interpolate", bool(anim.get("interpolate"))),
                  ("upscale", bool(anim.get("upscale", True)))]
        for step, on in wanted:
            if on:
                lines.append({"id": p["id"], "scene": p["scene"], "step": step, "endpoint": endpoints[step],
                              "seconds": p["seconds"]})
    return lines


def price_polish(lines: list[dict], prices: dict, units: dict[str, float] | None = None) -> tuple[list[str], list[str]]:
    """Returns (warnings, blocking); a polish endpoint with an unknown unit blocks unless --units names it."""
    units = units or {}
    warnings, blocking = [], []
    for line in lines:
        price = prices[line["endpoint"]]
        line["unit"], line["unit_price"] = price.get("unit"), float(price["unit_price"])
        kind = billing(line["unit"])
        if line["endpoint"] in units:
            line["units"] = units[line["endpoint"]]
        elif "minute" in (line["unit"] or "").lower():
            line["units"] = round(line["seconds"] / 60, 6)
        elif kind == "unknown":
            line["units"] = None
            line["usd"] = 0.0
            blocking.append(f"polish {line['id']} {line['step']}: {line['endpoint']} bills per '{line['unit']}', "
                            f"which the quote cannot convert; pass --units {line['endpoint']}=N (units per pass)")
            continue
        else:
            line["units"] = line["seconds"] if kind == "second" else 1
        line["usd"] = round(line["units"] * line["unit_price"], 4)
    return warnings, blocking


def parse_polish_endpoints(items: list[str]) -> dict[str, str]:
    endpoints = dict(POLISH_ENDPOINT)
    for item in items or []:
        step, _, ep = item.partition("=")
        if step not in POLISH_ENDPOINT or "/" not in ep:
            raise Fail(f"--polish-endpoint expects lipsync|interpolate|upscale=ENDPOINT, got '{item}'")
        endpoints[step] = ep.strip()
    return endpoints


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".quote.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def cmd_build(a) -> None:
    project = Path(a.project)
    if a.takes < 1:
        raise Fail("--takes must be at least 1")
    shotlist = read_json(project / SHOTLIST, "shot list")
    shots = shotlist.get("shots") or []
    if not shots:
        raise Fail(f"{project / SHOTLIST} has no shots")
    manifest = read_json(project / "production.json", "production.json")
    video = production.providers_of(manifest)["video"]
    pricing = CODED if production.source_of(manifest) == CODED else video
    plans = plan_shots(shots, parse_map(a.map), a.default_endpoint, a.takes, parse_seconds(a.seconds), pricing)
    extras = parse_extras(a.extra)
    polish_endpoints = parse_polish_endpoints(a.polish_endpoint)
    if pricing in (CODED, "host"):
        anim, rules = None, f"excluded ({pricing} video: nothing generated on a paid model to polish)"
    else:
        anim, rules = (None, "excluded (--no-polish)") if a.no_polish else animation_rules(project)
    polish = plan_polish(shots, plans, anim, polish_endpoints) if anim else []
    shot_endpoints = {p["endpoint"] for p in plans if p["endpoint"]}
    other = {e["endpoint"] for e in extras if "endpoint" in e} | {line["endpoint"] for line in polish}
    given = normalise_prices(read_json(Path(a.prices), "prices file")) if a.prices else {}
    prices, source = {}, f"file:{a.prices}" if a.prices else "fal.py price"
    if pricing == "kie":
        prices = {**kie_prices(), **given}
        unpriced = sorted(shot_endpoints - set(prices))
        if unpriced:
            out({"ok": False, "reason": f"no kie.ai price for {', '.join(unpriced)}; nothing written. Fill in this "
                 "stub from the kie.ai model pages (unit_price = credits × $0.005 per take) and pass it as --prices",
                 "stub": kie_stub(unpriced), "quote": str(project / QUOTE), "written": False, "recorded": None}, 1)
        source = "kie-prices.json" + (f" + file:{a.prices}" if a.prices else "")
        shot_endpoints = set()
    needed = sorted((shot_endpoints | other) - set(prices))
    if given:
        prices = {**prices, **given}
    elif needed:
        prices = {**prices, **fetch_prices(needed)}
    missing = sorted({line["endpoint"] for line in polish} - set(prices))
    if missing:
        raise Fail(f"no price for polish endpoint: {', '.join(missing)}; give --polish-endpoint STEP=ENDPOINT, "
                   "add it to --prices, or --no-polish")
    units = parse_units(a.units)
    plans, extras, warnings, blocking = price_rows(plans, extras, prices, units)
    polish_warnings, polish_blocking = price_polish(polish, prices, units)
    warnings += polish_warnings
    blocking += polish_blocking
    unused = sorted(set(units) - {p["endpoint"] for p in plans} - {line["endpoint"] for line in polish})
    if unused:
        warnings.append("--units given for endpoints no shot or polish line uses: " + ", ".join(unused))
    if blocking:
        reason = (f"{len(blocking)} row(s) bill per a unit the quote cannot convert; nothing written. "
                  "Read the model pages and pass --units ENDPOINT=N for each")
        if a.record:
            reason += "; --record refused until the quote is complete"
        out({"ok": False, "reason": reason, "blocking": blocking, "warnings": warnings,
             "quote": str(project / QUOTE), "written": False, "recorded": None,
             "units_needed": sorted({p["endpoint"] for p in plans if p["endpoint"] and p["units_per_take"] is None}
                                    | {line["endpoint"] for line in polish if line["units"] is None})}, 1)

    scenes: dict[str, dict] = {}
    for p in plans:
        sc = scenes.setdefault(p["scene"] or "-", {"shots": 0, "generated": 0, "seconds": 0.0,
                                                   "generated_seconds": 0.0, "usd": 0.0})
        sc["shots"] += 1
        sc["generated"] += 1 if p["endpoint"] else 0
        sc["seconds"] = round(sc["seconds"] + float(p["duration"] or 0), 3)
        sc["generated_seconds"] = round(sc["generated_seconds"] + (p["seconds"] if p["endpoint"] else 0), 3)
        sc["usd"] = round(sc["usd"] + p["usd"], 4)
    for line in polish:
        sc = scenes[line["scene"] or "-"]
        sc["polish_usd"] = round(sc.get("polish_usd", 0.0) + line["usd"], 4)
    generation = round(sum(p["usd"] for p in plans), 4)
    polish_usd = round(sum(line["usd"] for line in polish), 4)
    to_come = round(sum(e["usd"] for e in extras), 4)
    spent = round(float(manifest.get("spent_usd") or 0), 4)
    budget = manifest.get("budget_usd")
    projected = round(spent + generation + polish_usd + to_come, 4)
    runtime = round(sum(float(s.get("duration") or 0) for s in shots), 3)
    generated_seconds = round(sum(p["seconds"] for p in plans if p["endpoint"]), 3)
    quote = {
        "version": 1, "created": now(), "prices_source": source, "video": video,
        "source": production.source_of(manifest),
        "aspect": shotlist.get("aspect") or manifest.get("aspect"),
        "runtime_seconds": runtime, "generated_seconds_per_take": generated_seconds,
        "target_seconds": manifest.get("target_seconds"),
        "shot_count": len(shots), "generated_shots": sum(1 for p in plans if p["endpoint"]),
        "takes_default": a.takes,
        "shots": plans, "scenes": scenes, "polish": polish, "polish_rules": rules, "to_come": extras,
        "generation_usd": generation, "polish_usd": polish_usd, "to_come_usd": to_come, "spent_usd": spent,
        "projected_total_usd": projected, "budget_usd": budget,
        "over_budget": budget is not None and projected > float(budget),
        "record_usd": projected, "warnings": warnings,
    }
    if pricing == "host":
        quote["video_billed_to"] = "user"
    write_atomic(project / QUOTE, quote)
    summary = {"ok": True, "quote": str(project / QUOTE), "video": video, "generation_usd": generation,
               "polish_usd": polish_usd,
               "polish_rules": rules, "polish_steps": {step: sum(1 for x in polish if x["step"] == step)
                                                        for step in POLISH_ENDPOINT}, "to_come_usd": to_come,
               "spent_usd": spent, "record_usd": projected, "runtime_seconds": runtime,
               "generated_seconds_per_take": generated_seconds, "budget_usd": budget,
               "over_budget": quote["over_budget"], "scenes": scenes, "warnings": warnings}
    if a.record:
        summary["recorded"] = record(project)
    out(summary)


def record(project: Path) -> dict:
    """Record the quote through the bundled production.py, as `production.py quote` would."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, str(PRODUCTION), "quote", "--project", str(project)]
    try:
        res = subprocess.run(cmd, capture_output=True, env=env, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Fail(f"quote.json written, but production.py quote could not run: {exc}")
    stdout = res.stdout.decode("utf-8", errors="replace")
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise Fail(f"quote.json written, but recording failed: {err[-1] if err else stdout.strip()}")
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        raise Fail(f"quote.json written, but production.py quote printed no JSON: {stdout[:300]}")


def cmd_show(a) -> None:
    project = Path(a.project)
    quote = read_json(project / QUOTE, "quote (run `quote.py build`)")
    manifest = production.load(project)
    stale = production.quote_reasons(project, manifest)
    out({"ok": True, "stale": bool(stale), "notes": stale, "quote": quote})


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("build", help="price the shot list and write previz/quote.json")
    s.add_argument("--project", required=True)
    s.add_argument("--takes", type=int, default=2, help="takes per generated shot (default 2)")
    s.add_argument("--map", action="append", default=[], help="SHOT|SCENE=ENDPOINT[:TAKES], =still or =rig; repeatable")
    s.add_argument("--seconds", action="append", default=[], help="SHOT|SCENE=N generated seconds; repeatable")
    s.add_argument("--default-endpoint")
    s.add_argument("--units", action="append", default=[],
                   help="ENDPOINT=N units per take (or polish pass) for an endpoint whose billing unit the quote "
                        "cannot convert; repeatable")
    s.add_argument("--extra", action="append", default=[],
                   help="LABEL=ENDPOINT=UNITS, LABEL=ENDPOINT=chars:N or LABEL=USD; repeatable")
    s.add_argument("--polish-endpoint", action="append", default=[],
                   help="lipsync|interpolate|upscale=ENDPOINT for the polish lines; repeatable")
    s.add_argument("--no-polish", action="store_true", help="leave polish out of the quote")
    s.add_argument("--prices", help="price table JSON instead of calling fal.py price")
    s.add_argument("--record", action="store_true",
                   help="also record record_usd with the bundled production.py quote (detail previz/quote.json)")
    s.set_defaults(fn=cmd_build)
    s = sub.add_parser("show", help="print quote.json and whether it is stale or unrecorded")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_show)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    catalog.use_project(getattr(a, "project", None))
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
