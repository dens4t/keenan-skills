#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.45"]
# ///
"""Capture a product's pages for a coded shot: the page as a texture, its hero elements as crops, their coordinates.

A shot built on a real page needs three things per UI state: the whole page at 2x (the texture a camera moves
over), each element the shot features at 4x (so a push-in stays sharp), and where those elements sit (so a cursor,
a highlight or a state swap lands on them). One run captures one state, or with --steps a sequence of them: the
states a shot animates between (a panel opening, an item added, a button pressed).

  capture.py URL --out DIR [--name home] [--select CSS ...] [--hide CSS ...] [--steps FILE]
             [--width 1440] [--height 900] [--scale 2] [--crop-scale 4] [--wait 500]
             [--color-scheme dark|light] [--storage-state FILE] [--chrome PATH]

--select   an element to measure and crop; repeat it. Playwright selectors work (`text=Copy`, `.card >> nth=0`).
--hide     elements made invisible before every capture (a cookie bar, a live chat, personal data); repeat it.
--steps    JSON list of states captured in order on one page, each {"name", "do": [...], "select": [...]};
           `do` runs before the capture: "click:CSS", "hover:CSS", "fill:CSS=text", "press:Key", "scroll:CSS"
           (into view), "wait:MS", "goto:URL". Without --steps the page as loaded is the one state, --name.
--storage-state  a Playwright storage state (cookies, localStorage) for a signed-in page.
--chrome   the browser to drive; default $PAW_VID_CHROME, else HyperFrames' own (`npx hyperframes browser path`).

Writes per state, under --out: <state>.png (the full page at --scale), <state>--<n>-<slug>.png (each selected
element at --crop-scale) and <state>.json: {state, url, viewport, scale, crop_scale, page: {width, height},
elements: [{selector, x, y, width, height, crop}]}, coordinates in CSS pixels from the page's top-left.
A selector that matches nothing is listed in `missing`, not fatal: the state is still captured.

A capture keeps everything on the page, so point it at demo data and --hide what must not ship.

Output: one JSON object on stdout {ok, out, states: [{state, page, texture, elements, missing}]}.
Errors: JSON on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ACTIONS = ("click", "hover", "fill", "press", "scroll", "wait", "goto")
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


class Fail(Exception):
    pass


def slug(selector: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", selector.lower()).strip("-")[:40] or "element"


def parse_action(raw: str) -> tuple[str, str, str | None]:
    """'click:.card' -> (click, .card, None); 'fill:#q=kinetic' -> (fill, #q, kinetic)."""
    verb, sep, rest = str(raw).partition(":")
    if not sep or verb not in ACTIONS or not rest.strip():
        raise Fail(f"not an action: {raw!r}; one of {', '.join(a + ':…' for a in ACTIONS)}")
    if verb == "fill":
        target, eq, value = rest.rpartition("=")
        if not eq or not target.strip():
            raise Fail(f"fill needs CSS=text: {raw!r}")
        return verb, target.strip(), value
    if verb == "wait" and not rest.strip().isdigit():
        raise Fail(f"wait takes milliseconds: {raw!r}")
    return verb, rest.strip(), None


def read_states(steps: str | None, name: str, selects: list[str]) -> list[dict]:
    if not steps:
        raw = [{"name": name, "do": [], "select": selects}]
    else:
        try:
            raw = json.loads(Path(steps).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise Fail(f"--steps {steps}: {exc}")
        if not isinstance(raw, list) or not raw:
            raise Fail("--steps holds a JSON list of states: [{\"name\", \"do\": [...], \"select\": [...]}]")
    states, seen = [], set()
    for i, st in enumerate(raw):
        if not isinstance(st, dict) or not NAME_RE.fullmatch(str(st.get("name") or "")):
            raise Fail(f"state {i + 1} needs a kebab-case \"name\" (it names the files)")
        if st["name"] in seen:
            raise Fail(f"two states are named {st['name']}")
        seen.add(st["name"])
        states.append({"name": st["name"], "do": [parse_action(a) for a in st.get("do") or []],
                       "select": [s for s in [*(st.get("select") or []), *(selects if steps else [])] if str(s).strip()]})
    return states


def chrome_path(given: str | None) -> str | None:
    for candidate in (given, os.environ.get("PAW_VID_CHROME")):
        if candidate:
            if not Path(candidate).is_file():
                raise Fail(f"no browser at {candidate}")
            return candidate
    npx = shutil.which("npx")
    if npx:
        try:
            out = subprocess.run([npx, "hyperframes", "browser", "path"], capture_output=True, text=True, timeout=120)
            found = next((ln.strip() for ln in reversed(out.stdout.splitlines()) if ln.strip()), "")
            if out.returncode == 0 and Path(found).is_file():
                return found
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None  # Playwright's own browser, when one is installed


def perform(page, action: tuple[str, str, str | None]) -> None:
    verb, target, value = action
    if verb == "click":
        page.locator(target).first.click()
    elif verb == "hover":
        page.locator(target).first.hover()
    elif verb == "fill":
        page.locator(target).first.fill(value or "")
    elif verb == "press":
        page.keyboard.press(target)
    elif verb == "scroll":
        page.locator(target).first.scroll_into_view_if_needed()
    elif verb == "wait":
        page.wait_for_timeout(int(target))
    elif verb == "goto":
        page.goto(target, wait_until="networkidle")


def run_pass(browser, a, states: list[dict], scale: float, crops: bool, out: Path) -> list[dict]:
    """One walk through the states at one device scale: textures on the --scale pass, element crops on the other."""
    context = browser.new_context(viewport={"width": a.width, "height": a.height}, device_scale_factor=scale,
                                  color_scheme=a.color_scheme, storage_state=a.storage_state or None)
    page = context.new_page()
    page.goto(a.url, wait_until="networkidle", timeout=a.timeout)
    hide = ",".join(a.hide)
    results = []
    for st in states:
        for action in st["do"]:
            perform(page, action)
        page.wait_for_timeout(a.wait)
        if hide:
            page.add_style_tag(content=f"{hide}{{visibility:hidden!important}}")
        row = {"state": st["name"], "elements": [], "missing": []}
        if not crops:
            size = page.evaluate("({width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight})")
            page.screenshot(path=str(out / f"{st['name']}.png"), full_page=True, animations="disabled")
            row.update(page=size, texture=f"{st['name']}.png", url=page.url)
        for n, selector in enumerate(st["select"], 1):
            target = page.locator(selector).first
            if target.count() == 0:
                row["missing"].append(selector)
                continue
            box = target.evaluate("e => { const r = e.getBoundingClientRect(); return {x: r.x + scrollX, y: r.y + scrollY, "
                                  "width: r.width, height: r.height}; }")
            crop = f"{st['name']}--{n}-{slug(selector)}.png"
            if crops:
                target.screenshot(path=str(out / crop), animations="disabled")
            row["elements"].append({"selector": selector, **{k: round(v, 2) for k, v in box.items()}, "crop": crop})
        results.append(row)
    context.close()
    return results


def capture(a) -> dict:
    states = read_states(a.steps, a.name, a.select)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import Error as PlaywrightError, sync_playwright
    except ImportError as exc:
        raise Fail(f"playwright is not importable ({exc}); run this script with `uv run`")
    exe = chrome_path(a.chrome)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=exe, headless=True) if exe else pw.chromium.launch(headless=True)
            textures = run_pass(browser, a, states, a.scale, False, out)
            if any(st["select"] for st in states):
                run_pass(browser, a, states, a.crop_scale, True, out)
            browser.close()
    except PlaywrightError as exc:
        hint = "" if exe else " (no browser found: install HyperFrames' with `npx hyperframes browser ensure`, or pass --chrome)"
        raise Fail(f"capture failed: {str(exc).splitlines()[0]}{hint}")
    for row in textures:
        doc = {"state": row["state"], "url": row["url"], "viewport": {"width": a.width, "height": a.height},
               "scale": a.scale, "crop_scale": a.crop_scale, "page": row["page"], "elements": row["elements"]}
        (out / f"{row['state']}.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return {"ok": True, "out": str(out), "states": [{k: r[k] for k in ("state", "page", "texture", "elements", "missing")}
                                                    for r in textures]}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("url")
    p.add_argument("--out", required=True)
    p.add_argument("--name", default="page")
    p.add_argument("--select", action="append", default=[])
    p.add_argument("--hide", action="append", default=[])
    p.add_argument("--steps")
    p.add_argument("--width", type=int, default=1440)
    p.add_argument("--height", type=int, default=900)
    p.add_argument("--scale", type=float, default=2)
    p.add_argument("--crop-scale", type=float, default=4)
    p.add_argument("--wait", type=int, default=500, help="ms to settle before each capture")
    p.add_argument("--timeout", type=int, default=60000, help="page load timeout in ms")
    p.add_argument("--color-scheme", choices=("dark", "light"), default=None)
    p.add_argument("--storage-state")
    p.add_argument("--chrome")
    a = p.parse_args(argv)
    try:
        res = capture(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
