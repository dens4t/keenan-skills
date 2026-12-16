#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Coded assets for bikinmotion: SVG and HTML work, seen as pixels, and the coded
composition built from the shot list.

With `providers.image: coded` the style frames, bible images, plates, cutouts and board frames
are SVG or HTML written by hand, not generated, and the edit renders them through HyperFrames.
A reviewer still needs a picture, so `snapshot` renders one file at one instant to PNG through
a scratch HyperFrames composition: the same Chrome that renders the film, so what you review is
what ships. `frames` does the same for a whole board in ONE Chrome launch, and `build` writes the
composition itself from `board/shotlist.json`, so nobody hand-writes a build.py. Needs the
HyperFrames CLI (`npx hyperframes`), Node 22+ and FFmpeg on PATH; without FFmpeg the CLI waits
forever, so the script refuses first.

The coded shot contract (board/code/<shot>.html, placed by the edit inside the shot's clip):
an HTML fragment of <style>, markup and an optional <script>. Ids are prefixed with the shot id
so several shots share one composition. Motion is GSAP tweens on the global `tl` (the
composition's paused timeline) placed at `T0 + seconds`, where `T0` is the clip's start (build
inlines the fragment with `const T0 = <clip start>`); CSS animations and timers are not used
because the renderer seeks, it does not play. The snapshot wraps the fragment with `T0 = 0`, so
`--at 2` shows the shot two seconds in. A `<div data-pv="<section>/<id>"></div>` host mounts
that item's bikinmotion card (the `reference` of a picked item the project stored with `catalog.py put`)
in a shadow root, with the preview kit this skill ships (assets/preview-kit.json).

Subcommands:
  snapshot SRC --out PNG [--aspect 9:16 | --width W --height H] [--at 0] [--fit contain|cover]
           [--background '#000'] [--project DIR] [--timeout 180] [--keep] [--allow-cdn]
      SRC is .svg (drawn to fit the canvas) or .html (a fragment as above, or a whole page,
      which is rendered as it is). --project resolves relative paths under the project and
      takes the aspect from production.json. Writes the PNG and <out-stem>.json
      {provider: coded, source, at, size, gsap}; an existing PNG is replaced. `gsap` records
      where the fragment's GSAP came from: local (the HyperFrames install), cdn, none. A
      fragment that tweens (`tl.` or gsap) with no local copy is refused (exit 1, run
      `npx hyperframes doctor`) unless --allow-cdn, because offline the CDN fails silently
      and every frame renders at t=0.
      A fragment's relative src/href/url() references are copied into the scratch
      composition's assets/, so a board frame can point at ../../bible/... files.
  frames --project DIR [--composition edit/hyperframes] [--shots ID ...] [--at-rule midpoint|start]
         [--out-dir board/frames] [--contact board/contact.jpg] [--cols 6] [--timeout 180]
      every shot's frame from the composition in one `hyperframes snapshot --at t1,t2,...`
      launch: board/shotlist.json gives start (the shot's `start`, else the running sum of
      durations) and duration; midpoint samples start + duration/2, start samples
      start + 0.3 s (capped at the half). Copies at-<t>s.png to board/frames/<id>.png with a
      .json sidecar and tiles a contact sheet (needs Pillow; without it `contact` is null).
  frames --files A.html[@SECONDS] B.svg ... --out-dir DIR [--at 0] [--aspect 16:9] [--timeout 180]
      standalone fragments: one scratch composition with every file on its own 1 s clip,
      snapshotted once -> DIR/<stem>.png + sidecar.
  build --project DIR [--out edit/hyperframes] [--grid board/beats.json] [--music FILE]
        [--segments a-b,c-d,...] [--animatic] [--frames] [--skill bikin-edit] [--force]
      writes <out>/index.html from the same shell snapshot uses: #root, a local gsap copy,
      window.__timelines.main, lanes per the edit contract (0 picture, 2 graphics, 12 music),
      one lane-0 clip per shot in shot-list order (`v-<id>`, data-shot, data-scene). A coded
      shot's `code` fragment is inlined with `const T0 = <clip start>`; any other shot holds
      its `frame` image for `duration` with a tween from `camera` (push-in = slow scale,
      pan = translate, handheld = drift, static = hold); a missing frame gets a placeholder
      card on the preview kit's town plate: bikinmotion mark, shot id, scene, action, camera and
      a duration bar, so a half-built animatic still reads as one storyboard. `data-pv` hosts
      get their previews, and every composition the kit (composer.py kit_styles), from
      composer.py. --music is
      copied to assets/music.<ext>; with --segments its beat ranges (indices into the grid's
      `times`, seconds without --grid) are joined with 8 ms fades into assets/music.mp3.
      --animatic also writes previz/hyperframes/ with a burn-in (shot id, scene, timecode)
      outside the action-safe area; --frames then runs `frames`. Writes AGENTS.md/CLAUDE.md
      (ten lines: the lane contract and the owning skill) and package.json, hyperframes.json
      and meta.json when absent. Refuses to replace an index.html it did not generate unless
      --force.
  scaffold --out DIR [--aspect 16:9] [--fps 30] [--duration 10] [--music FILE --media-start 0]
           [--skill bikin-edit]
      the empty shell plus the ten-line AGENTS.md/CLAUDE.md, for a composition built by hand.
  size SRC            width and height of an SVG (viewBox, else width/height) or a PNG
  check SRC           SVG hygiene for a cutout, plate or canonical: a viewBox, no <script>, no
                      external href (fonts, images, css), one root <svg>; lists the ids of the
                      state groups it finds (mouth-open, eyes-closed, ...). Exit 1 with problems.

Output: one JSON object on stdout. Exit codes: 0 ok; 1 problems found (check), no frame
produced, a refusal with reasons; 2 error.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import catalog  # noqa: E402

PREVIEW_KIT = HERE.parent / "assets" / "preview-kit.json"
# composer section ids a data-pv key may use -> catalog sections
PV_SECTIONS = {"profile": "profiles", "framework": "frameworks", "structure": "structures", "preset": "presets"}
PAW_COLOURS = {"paw": "#ffffff", "paw-ink": "#1b1d26", "paw-accent": "#ff6d52"}
STATE_IDS = ("mouth-open", "mouth-wide", "mouth-o", "eyes-closed", "eyes-half")
EXTERNAL_RE = re.compile(r"""(?:href|src|url\()\s*=?\s*['"(]?\s*(https?:|//)""", re.I)
GSAP_CDN = "https://cdn.jsdelivr.net/npm/gsap@3/dist/gsap.min.js"
GSAP_HINT = "no local GSAP found; run `npx hyperframes doctor` (or pass --allow-cdn to load it from the CDN)"
# the composer's host rule: the host keeps its own inline position and size (an inset here would pin every host top-left)
PV_BASE = (':host{display:block;position:relative;overflow:hidden}'
           '.s{position:absolute;inset:0;overflow:hidden;container-type:size;'
           'font-family:system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}')
MARKER = "<!-- generated by bikinmotion coded.py; rebuild with `coded.py build`, do not hand-patch clip times -->"
DEFAULT_SKILL = "bikin-edit"


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False), flush=True)
    sys.exit(code)


def _resolve(path: str, project: Path | None) -> Path:
    p = Path(path)
    if not p.is_absolute() and project is not None and not p.exists():
        return project / p
    return p


def canvas(aspect: str) -> tuple[int, int]:
    try:
        a, b = (float(x) for x in aspect.split(":"))
    except ValueError:
        raise Fail(f"bad aspect '{aspect}'")
    if a >= b:
        w, h = 1920, round(1920 * b / a)
    else:
        w, h = round(1920 * a / b), 1920
    return w - w % 2, h - h % 2


def _num(value: str | None) -> float | None:
    if not value:
        return None
    m = re.match(r"\s*([0-9.]+)", value)
    return float(m.group(1)) if m else None


def svg_size(path: Path) -> tuple[float, float] | None:
    """(width, height) from the viewBox, else width/height attributes; None when neither parses."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise Fail(f"{path.name}: not well-formed SVG ({exc})")
    vb = root.get("viewBox")
    if vb:
        parts = vb.replace(",", " ").split()
        if len(parts) == 4:
            try:
                w, h = float(parts[2]), float(parts[3])
                if w > 0 and h > 0:
                    return w, h
            except ValueError:
                pass
    w, h = _num(root.get("width")), _num(root.get("height"))
    return (w, h) if w and h else None


def png_size(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
    except OSError:
        return None
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return w, h


def image_size(path: Path) -> tuple[float, float] | None:
    return svg_size(path) if path.suffix.lower() == ".svg" else png_size(path)


def check_svg(path: Path) -> dict:
    if not path.is_file():
        raise Fail(f"no such file: {path}")
    text = path.read_text(encoding="utf-8-sig")
    problems, states, ids = [], [], []
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return {"ok": False, "file": str(path), "problems": [f"not well-formed XML: {exc}"], "states": []}
    if root.tag.split("}")[-1] != "svg":
        problems.append("the root element is not <svg>")
    if not root.get("viewBox"):
        problems.append("no viewBox; compose and the edit scale by it")
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "script":
            problems.append("<script> inside the SVG; motion belongs to the composition's timeline")
        eid = el.get("id")
        if eid:
            ids.append(eid)
            if eid in STATE_IDS or any(eid.endswith("-" + s) or eid == s for s in STATE_IDS):
                states.append(eid)
    if EXTERNAL_RE.search(text):
        problems.append("an external URL (href/src/url()); fonts, images and css must be inline or local")
    size = svg_size(path)
    return {"ok": not problems, "file": str(path), "size": list(size) if size else None, "problems": problems,
            "states": states, "ids": len(ids)}


def _ffmpeg_ready() -> None:
    if not shutil.which("ffmpeg"):
        raise Fail("ffmpeg is not on PATH; `hyperframes snapshot` waits forever without it "
                   "(bikin-setup's dependency check prints the install command)")


def _npx() -> str:
    exe = shutil.which("npx")
    if not exe:
        raise Fail("npx not found; install Node 22+ (see bikin-setup)")
    return exe


LOCAL_REF_RE = re.compile(r"""(src|href|xlink:href)=(["'])(?!(?:https?:|data:|#|//))([^"']+)\2""", re.I)
CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(?!(?:https?:|data:|#|//))([^'")]+)\1\s*\)""", re.I)
SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.I | re.S)
T0_DECL_RE = re.compile(r"^[ \t]*(?:const|let|var)\s+T0\s*=\s*[^;\n]*;?[ \t]*\n?", re.M)
PV_RE = re.compile(r"""data-pv=["']([^"']+)["']""")


def localize(text: str, base: Path, assets: Path, prefix: str = "assets/") -> tuple[str, list[str]]:
    """Copy the files a fragment references by relative path into `assets/` and point the fragment there,
    so the fragment renders from any folder (the scratch composition here, the edit's composition later)."""
    copied: list[str] = []

    def bring(ref: str) -> str:
        src = (base / ref).resolve()
        if not src.is_file():
            return ref
        name = f"{src.stem}-{abs(hash(str(src))) % 100000:05d}{src.suffix}" if (assets / src.name).exists() and \
            (assets / src.name).read_bytes() != src.read_bytes() else src.name
        dest = assets / name
        if not dest.exists():
            shutil.copyfile(src, dest)
        copied.append(ref)
        return f"{prefix}{name}"

    text = LOCAL_REF_RE.sub(lambda m: f'{m.group(1)}={m.group(2)}{bring(m.group(3))}{m.group(2)}', text)
    text = CSS_URL_RE.sub(lambda m: f'url({m.group(1)}{bring(m.group(2))}{m.group(1)})', text)
    return text, copied


def split_fragment(text: str) -> tuple[str, str]:
    """A fragment's markup (style and elements) and its JavaScript, which build places after #root inside a
    block that declares the clip's T0. JSON/template scripts (a `type` other than JavaScript) stay in place."""
    scripts: list[str] = []

    def take(m: re.Match) -> str:
        attrs = m.group(1).lower()
        t = re.search(r"""type\s*=\s*["']?([^"'\s>]+)""", attrs)
        if t and t.group(1) not in ("text/javascript", "module", "application/javascript"):
            return m.group(0)
        scripts.append(m.group(2))
        return ""

    markup = SCRIPT_RE.sub(take, text)
    return markup.strip(), "\n".join(T0_DECL_RE.sub("", s) for s in scripts).strip()


def uses_gsap(text: str) -> bool:
    return "gsap" in text or "tl." in text


# The composer page's web fonts and the nearest family the HyperFrames renderer resolves without an @font-face.
RENDER_FONTS = {"'Unbounded'": "'Archivo Black'", "'Plus Jakarta Sans Variable'": "'Open Sans'",
                "'JetBrains Mono Variable'": "'JetBrains Mono'"}


def shell(width: int, height: int, duration: float, body: str, gsap_src: str | None, scripts: str = "",
          pvdata: dict | None = None, background: str = "#000000", fps: int | None = None, css: str = "",
          marker: bool = False, kit: tuple[str, str] | None = None) -> str:
    """The page every coded composition shares: #root, a paused GSAP timeline registered as
    window.__timelines.main, preview hosts mounted from #pvdata, then the clips' scripts, then seek(0).
    `kit` is (root CSS with the --pv-* plate variables, the kit's shared classes), from kit_lookup;
    None looks it up."""
    root_css, kit_css = kit if kit is not None else kit_lookup()
    # the kit's CSS is written for the composer page; a "<style>" inside a comment unbalances the renderer's lint,
    # the renderer cannot resolve SFMono, and the page's web fonts become families the renderer supplies itself
    kit_css = re.sub(r"/\*.*?\*/", "", kit_css, flags=re.S).replace("SFMono-Regular,", "")
    for web, rendered in RENDER_FONTS.items():
        kit_css = kit_css.replace(web, rendered)
    style = (f"html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:{background}}}"
             f"#root{{position:relative;width:100%;height:100%;overflow:hidden}}"
             f".clip{{position:absolute;inset:0;overflow:hidden}}{root_css}{kit_css}{css}")
    gsap = f'<script src="{gsap_src}"></script>' if gsap_src else ""
    pv = ""
    if pvdata is not None:
        pv = ('<script id="pvdata" type="application/json">'
              + json.dumps(pvdata, ensure_ascii=False).replace("</", "<\\/") + "</script>")
    mount = ("var PVD=document.getElementById('pvdata');var PV=PVD?JSON.parse(PVD.textContent):{};"
             "var PVB=" + json.dumps(PV_BASE + kit_css) + ";"
             "document.querySelectorAll('[data-pv]').forEach(function(h){var html=PV[h.dataset.pv];"
             "if(!html||!h.attachShadow)return;h.attachShadow({mode:'open'}).innerHTML='<style>'+PVB+'</style>'+html;});")
    fps_attr = f' data-fps="{fps}"' if fps else ""
    return (f'<!doctype html>{MARKER if marker else ""}<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width={width}, height={height}">{gsap}<style>{style}</style></head>'
            f'<body><script>window.__timelines = window.__timelines || {{}}; '
            f'var tl = window.gsap ? gsap.timeline({{paused: true}}) : null; '
            f'if (tl) window.__timelines["main"] = tl;</script>\n'
            f'<div id="root" data-composition-id="main" data-start="0" data-duration="{duration:g}" '
            f'data-width="{width}" data-height="{height}"{fps_attr}>\n{body}\n</div>\n{pv}'
            f'<script>{mount}</script>\n<script>\n{scripts}\n</script>\n'
            f'<script>if (tl) tl.seek(0);</script></body></html>\n')


def _page(src: Path, kind: str, width: int, height: int, fit: str, background: str, gsap_src: str | None,
          assets: Path | None = None) -> str:
    """One file on one clip (snapshot): an SVG as a fitted <img>, a fragment with T0 = 0."""
    if kind == "svg":
        body = (f'<img id="asset" class="clip" data-start="0" data-duration="10" data-track-index="0" '
                f'src="assets/{src.name}" style="position:absolute;inset:0;width:100%;height:100%;'
                f'object-fit:{fit}">')
        return shell(width, height, 10, body, gsap_src, background=background)
    text = src.read_text(encoding="utf-8-sig")
    if assets is not None:
        text, _ = localize(text, src.parent, assets)
    markup, script = split_fragment(text)
    body = (f'<div id="asset" class="clip coded" data-start="0" data-duration="10" data-track-index="0">'
            f'{markup}</div>')
    return shell(width, height, 10, body, gsap_src, scripts=f"{{ const T0 = 0;\n{script}\n}}", background=background)


def find_gsap() -> Path | None:
    """GSAP from the HyperFrames install (vendored under hyperframes/dist/vendor, or a node_modules copy), so a
    fragment's tweens run offline. PAWVID_GSAP names a file to use first."""
    env = os.environ.get("PAWVID_GSAP")
    if env and Path(env).is_file():
        return Path(env)
    bases = [Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "npm-cache" / "_npx",
             Path.home() / ".npm" / "_npx", HERE]
    patterns = ("*/node_modules/hyperframes/dist/vendor/npm/gsap@*/dist/gsap.min.js",
                "*/node_modules/gsap/dist/gsap.min.js", "node_modules/gsap/dist/gsap.min.js")
    found: list[Path] = []
    for base in bases:
        if base.is_dir():
            for pat in patterns:
                found.extend(p for p in base.glob(pat) if p.is_file())
    if found:
        return max(found, key=lambda p: p.stat().st_mtime)
    try:
        res = subprocess.run([_npx(), "--no", "--", "hyperframes", "--version"], capture_output=True, text=True,
                             timeout=60)
    except (OSError, subprocess.TimeoutExpired, Fail):
        return None
    for line in res.stderr.splitlines() + res.stdout.splitlines():
        m = re.search(r"([A-Za-z]:\\[^\s'\"]+|/[^\s'\"]+)node_modules", line)
        if m:
            for cand in (Path(m.group(0)) / "gsap" / "dist" / "gsap.min.js",
                         *Path(m.group(0)).glob("hyperframes/dist/vendor/npm/gsap@*/dist/gsap.min.js")):
                if cand.is_file():
                    return cand
    return None


def place_gsap(assets: Path, needed: bool, allow_cdn: bool) -> tuple[str | None, str]:
    """(script src, "local"|"cdn"|"none") for a composition; refuses a CDN fallback unless allowed."""
    if not needed:
        return None, "none"
    g = find_gsap()
    if g:
        assets.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(g, assets / "gsap.min.js")
        return "assets/gsap.min.js", "local"
    if allow_cdn:
        return GSAP_CDN, "cdn"
    raise Refuse(GSAP_HINT, {"gsap": "none", "hint": "npx hyperframes doctor"})


class Refuse(Fail):
    """A refusal with reasons: exit 1, the reasons in the JSON."""

    def __init__(self, message: str, extra: dict | None = None):
        super().__init__(message)
        self.extra = extra or {}


def _fmt_t(t: float) -> str:
    return f"{t:.3f}".rstrip("0").rstrip(".") or "0"


def snapshot_many(work: Path, times: list[float], timeout: int, keep: bool = False) -> dict:
    """ONE `hyperframes snapshot --at t1,t2,...` launch over the composition at `work`; returns
    {ok, pngs: {time: path}, missing: [times], launches, log_tail, out}."""
    _ffmpeg_ready()
    outdir = work / ".hyperframes" / "bikin-snaps"
    if outdir.exists():
        shutil.rmtree(outdir, ignore_errors=True)
    outdir.mkdir(parents=True, exist_ok=True)
    wanted = sorted({round(t, 3) for t in times})
    cmd = [_npx(), "--yes", "--", "hyperframes", "snapshot", str(work), "--at", ",".join(_fmt_t(t) for t in wanted),
           "--no-end", "--keep", "-o", str(outdir), "--json", "--timeout", str(min(timeout, 170) * 1000)]
    budget = timeout + 3 * len(wanted)
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=budget)
    except subprocess.TimeoutExpired:
        raise Fail(f"hyperframes snapshot took longer than {budget}s for {len(wanted)} frames; is Chrome "
                   "installed for HyperFrames (`npx hyperframes doctor`)?")
    pngs: dict[float, Path] = {}
    for png in outdir.glob("at-*s.png"):
        m = re.fullmatch(r"at-([0-9.]+)s\.png", png.name)
        if m:
            pngs[round(float(m.group(1)), 3)] = png
    found: dict[float, Path] = {}
    for t in wanted:
        near = [k for k in pngs if abs(k - t) < 0.002]
        if near:
            found[t] = pngs[min(near, key=lambda k: abs(k - t))]
    missing = [t for t in wanted if t not in found]
    tail = "\n".join((res.stderr or res.stdout or "").strip().splitlines()[-6:])
    return {"ok": res.returncode == 0 and not missing, "pngs": found, "missing": missing, "launches": 1,
            "log_tail": tail if (res.returncode != 0 or missing) else "", "out": outdir, "cmd": cmd}


def _sidecar(dest: Path, record: dict) -> Path:
    sidecar = dest.with_suffix(".json")
    sidecar.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return sidecar


def _copy_png(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dest)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def snapshot(src: Path, dest: Path, width: int, height: int, at: float, fit: str, background: str,
             timeout: int, keep: bool, allow_cdn: bool = False) -> dict:
    if not src.is_file():
        raise Fail(f"no such file: {src}")
    kind = "svg" if src.suffix.lower() == ".svg" else "html"
    if kind == "html" and "<html" in src.read_text(encoding="utf-8-sig", errors="replace")[:2000].lower():
        kind = "page"
    _ffmpeg_ready()
    work = Path(tempfile.mkdtemp(prefix="pawvid-coded-", dir=dest.parent if dest.parent.is_dir() else None))
    try:
        gsap_src, gsap = None, "none"
        if kind == "page":
            shutil.copyfile(src, work / "index.html")
        else:
            (work / "assets").mkdir()
            if kind == "svg":
                shutil.copyfile(src, work / "assets" / src.name)
            else:
                gsap_src, gsap = place_gsap(work / "assets", uses_gsap(src.read_text(encoding="utf-8-sig")),
                                            allow_cdn)
            (work / "index.html").write_text(_page(src, kind, width, height, fit, background, gsap_src,
                                                   work / "assets"), encoding="utf-8")
        res = snapshot_many(work, [at], timeout)
        png = res["pngs"].get(round(at, 3))
        if not png:
            return {"ok": False, "error": "no frame produced", "log_tail": res["log_tail"], "gsap": gsap,
                    "work": str(work) if keep else None}
        _copy_png(png, dest)
        record = {"provider": "coded", "source": str(src), "kind": kind, "at": at, "size": [width, height],
                  "gsap": gsap, "file": str(dest), "at_utc": _now()}
        return {"ok": True, **record, "record": str(_sidecar(dest, record))}
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- frames

def shot_times(shots: list[dict], rule: str = "midpoint") -> list[tuple[dict, float, float]]:
    """(shot, clip start, sample time) per shot; start is the shot's `start`, else the running sum."""
    rows, cursor = [], 0.0
    for shot in shots:
        dur = shot.get("duration")
        if not isinstance(dur, (int, float)) or dur <= 0:
            raise Fail(f"shot {shot.get('id')} has no duration")
        start = float(shot["start"]) if isinstance(shot.get("start"), (int, float)) else cursor
        t = start + dur / 2 if rule == "midpoint" else start + min(0.3, dur / 2)
        rows.append((shot, round(start, 3), round(t, 3)))
        cursor = start + dur
    return rows


def contact_sheet(frames: list[tuple[str, Path]], dest: Path, cols: int = 6, width: int = 320) -> dict | None:
    """Tile labelled thumbnails into one image (Pillow); None when Pillow is not installed."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    if not frames:
        return None
    cols = max(1, min(cols, len(frames)))
    rows = math.ceil(len(frames) / cols)
    first = Image.open(frames[0][1])
    th = max(1, round(width * first.height / first.width))
    label = 18
    sheet = Image.new("RGB", (cols * width, rows * (th + label)), (16, 16, 20))
    draw = ImageDraw.Draw(sheet)
    for i, (name, png) in enumerate(frames):
        im = Image.open(png).convert("RGB").resize((width, th))
        x, y = (i % cols) * width, (i // cols) * (th + label)
        sheet.paste(im, (x, y))
        draw.text((x + 4, y + th + 2), name, fill=(230, 230, 240))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, quality=85) if dest.suffix.lower() in (".jpg", ".jpeg") else sheet.save(dest)
    return {"file": str(dest), "cols": cols, "rows": rows, "tile": [width, th]}


def frames_for_project(project: Path, composition: Path, shot_ids: list[str] | None, rule: str, out_dir: Path,
                       contact: Path | None, cols: int, timeout: int) -> dict:
    if not (composition / "index.html").is_file():
        raise Fail(f"no composition at {composition} (run `coded.py build` first)")
    board = json.loads((project / "board" / "shotlist.json").read_text(encoding="utf-8-sig"))
    shots = board.get("shots") or []
    if not shots:
        raise Fail("board/shotlist.json has no shots")
    wanted = set(shot_ids or [])
    unknown = wanted - {s.get("id") for s in shots}
    if unknown:
        raise Fail(f"unknown shot ids: {sorted(unknown)}")
    rows = [(s, start, t) for s, start, t in shot_times(shots, rule) if not wanted or s.get("id") in wanted]
    res = snapshot_many(composition, [t for _, _, t in rows], timeout)
    size = png_size(next(iter(res["pngs"].values()))) if res["pngs"] else None
    frames, missing = [], []
    for shot, start, t in rows:
        png = res["pngs"].get(round(t, 3))
        if not png:
            missing.append({"shot": shot["id"], "at": t})
            continue
        dest = out_dir / f"{shot['id']}.png"
        _copy_png(png, dest)
        rel = dest.relative_to(project).as_posix() if dest.is_relative_to(project) else str(dest)
        _sidecar(dest, {"provider": "coded", "source": composition.relative_to(project).as_posix()
                        if composition.is_relative_to(project) else str(composition), "shot": shot["id"],
                        "scene": shot.get("scene"), "start": start, "at": t, "size": list(size) if size else None,
                        "file": rel, "at_utc": _now()})
        frames.append({"shot": shot["id"], "at": t, "file": rel})
    sheet = None
    if contact and frames:
        sheet = contact_sheet([(f["shot"], project / f["file"] if not Path(f["file"]).is_absolute() else Path(f["file"]))
                               for f in frames], contact, cols)
    result = {"ok": not missing and res["ok"], "frames": frames, "contact": sheet["file"] if sheet else None,
              "launches": res["launches"], "missing": missing}
    if not sheet and contact:
        result["note"] = "no contact sheet: Pillow is not installed (pip install pillow)"
    if res["log_tail"]:
        result["log_tail"] = res["log_tail"]
    return result


def split_at(spec: str, default: float = 0.0) -> tuple[Path, float]:
    """`PATH[@SECONDS]` -> (Path, seconds): the moment of each fragment to snapshot, per file."""
    if "@" in spec:
        path, _, t = spec.rpartition("@")
        try:
            return Path(path), float(t)
        except ValueError:
            raise Fail(f"bad --files entry {spec!r}: expected PATH@SECONDS")
    return Path(spec), default


def frames_for_files(files: list, out_dir: Path, width: int, height: int, at: float = 0.0,
                     fit: str = "contain", background: str = "#000000", timeout: int = 180, keep: bool = False,
                     allow_cdn: bool = False) -> dict:
    """Every file on its own clip of one scratch composition, snapshotted in one launch -> out_dir/<stem>.png.
    FILES holds Paths (snapshotted at AT) or (Path, seconds) pairs, one moment per file."""
    pairs = [(f, at) if isinstance(f, Path) else (Path(f[0]), float(f[1])) for f in files]
    files = [f for f, _ in pairs]
    ats = [t for _, t in pairs]
    for f in files:
        if not f.is_file():
            raise Fail(f"no such file: {f}")
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="pawvid-coded-", dir=out_dir))
    try:
        assets = work / "assets"
        assets.mkdir()
        clip_len = max(1.0, math.floor(max([0.0, *ats])) + 1.0)
        body, scripts, names, times = [], [], [], []
        needs_gsap = False
        for i, f in enumerate(files):
            start = i * clip_len
            stem = f.stem if f.stem not in names else f"{f.stem}-{i}"
            names.append(stem)
            times.append(round(start + ats[i], 3))
            if f.suffix.lower() == ".svg":
                shutil.copyfile(f, assets / f"{stem}.svg")
                body.append(f'<img id="f-{stem}" class="clip" data-start="{start:g}" data-duration="{clip_len:g}" '
                            f'data-track-index="0" src="assets/{stem}.svg" style="width:100%;height:100%;'
                            f'object-fit:{fit}">')
                continue
            text, _ = localize(f.read_text(encoding="utf-8-sig"), f.parent, assets)
            needs_gsap = needs_gsap or uses_gsap(text)
            markup, script = split_fragment(text)
            body.append(f'<div id="f-{stem}" class="clip coded" data-start="{start:g}" data-duration="{clip_len:g}" '
                        f'data-track-index="0">{markup}</div>')
            if script:
                scripts.append(f"{{ const T0 = {start:g};\n{script}\n}}")
        gsap_src, gsap = place_gsap(assets, needs_gsap, allow_cdn)
        duration = len(files) * clip_len
        (work / "index.html").write_text(shell(width, height, duration, "\n".join(body), gsap_src,
                                               "\n".join(scripts), background=background), encoding="utf-8")
        res = snapshot_many(work, times, timeout)
        frames, missing = [], []
        for f, stem, t, f_at in zip(files, names, times, ats):
            png = res["pngs"].get(t)
            if not png:
                missing.append({"shot": stem, "source": str(f), "at": t})
                continue
            dest = out_dir / f"{stem}.png"
            _copy_png(png, dest)
            record = {"provider": "coded", "source": str(f), "kind": "svg" if f.suffix.lower() == ".svg" else "html",
                      "at": f_at, "size": [width, height], "gsap": gsap, "file": str(dest), "at_utc": _now()}
            _sidecar(dest, record)
            frames.append({"shot": stem, "at": f_at, "file": str(dest), "source": str(f)})
        result = {"ok": res["ok"] and not missing, "frames": frames, "contact": None, "launches": res["launches"],
                  "missing": missing, "gsap": gsap}
        if res["log_tail"]:
            result["log_tail"] = res["log_tail"]
        if keep:
            result["work"] = str(work)
        return result
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- build

AGENTS_LINES = (
    "# {name} — a bikinmotion composition (HyperFrames)",
    "Owned by the `{skill}` skill: invoke it before changing anything here; `coded.py build` wrote `index.html` from `board/shotlist.json`, so rebuild rather than hand-patch clip times.",
    "Render contract: one `#root[data-composition-id=\"main\"]` whose `data-duration` is the cut's length; motion is GSAP on the paused `tl` registered as `window.__timelines.main`, placed at absolute seconds (`T0` = the clip's start inside a coded clip); no CSS animations or timers, the renderer seeks.",
    "Lanes (`data-track-index`) are the contract fx and deliver read; ids are stable and carry their role:",
    "0 picture `v-<shot>` (`data-shot`, `data-scene`) · 1 b-roll `b-<name>` · 2 graphics `g-<name>` (`data-track-kind=\"graphics\"`) · 3 captions `#captions` (`data-track-kind=\"captions\"`)",
    "10 dialogue `<clip>-NNN-a` · 11 voiceover `vo-<line>` (both `data-audio-group=\"voice\"`) · 12 music `music-<name>` (`data-audio-group=\"music\"`, `data-timeline-role=\"music\"`) · 13 sfx `sfx-<name>` (`data-audio-group=\"sfx\"`) · 4–9 belong to fx.",
    "Every file the render reads lives under `assets/`; `[data-pv=\"<section>/<id>\"]` hosts mount composer previews from `#pvdata` (composer.py previews).",
    "Look: `coded.py frames --project <project>` (one snapshot launch, contact sheet) or `npx hyperframes snapshot . --at t1,t2 --json`; check: `npx hyperframes check`; render: `npx hyperframes render`.",
    "Shot times come from `board/shotlist.json`; `shotlist.py from-composition` reads them back from the lane-0 clips.",
    "bikinmotion · {skill} · HyperFrames details live in the suite's skills, not here.",
)


def agents_text(name: str, skill: str) -> str:
    return "\n".join(line.format(name=name, skill=skill) for line in AGENTS_LINES) + "\n"


def write_scaffold_files(dest: Path, name: str, skill: str) -> list[str]:
    """AGENTS.md/CLAUDE.md (always: the generated 1.1k-word ones are replaced) and package.json, hyperframes.json,
    meta.json when absent."""
    written = []
    text = agents_text(name, skill)
    for f in ("AGENTS.md", "CLAUDE.md"):
        (dest / f).write_text(text, encoding="utf-8")
        written.append(f)
    files = {
        # named after the composition: a package called "hyperframes" makes `npx hyperframes` look for a local bin
        "package.json": {"name": name, "private": True, "type": "module",
                         "scripts": {"dev": "npx --yes hyperframes preview", "check": "npx --yes hyperframes check",
                                     "render": "npx --yes hyperframes render", "publish": "npx --yes hyperframes publish"}},
        "hyperframes.json": {"$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                             "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
                             "paths": {"blocks": "compositions", "components": "compositions/components",
                                       "assets": "assets"},
                             "media": {"autoProxy": True}, "authoringSkill": skill},
        "meta.json": {"id": name, "name": name},
    }
    for f, data in files.items():
        if not (dest / f).exists():
            (dest / f).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            written.append(f)
    return written


def kit_lookup() -> tuple[str, str]:
    """(root CSS declaring the --pv-* plate variables, kit CSS: the preview kit and the bikinmotion card kit)
    from this skill's assets/preview-kit.json; ("", "") without it."""
    from urllib.parse import quote
    try:
        k = json.loads(PREVIEW_KIT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ""
    decl = [f'--pv-{name}:url("{url}")' for name, url in sorted((k.get("plates") or {}).items())]
    for var, colour in PAW_COLOURS.items() if k.get("paw") else ():
        svg = k["paw"].replace('fill="#fff"', f'fill="{colour}"')
        decl.append(f'--pv-{var}:url("data:image/svg+xml,{quote(svg, safe="/:=")}")')
    return (":root{" + ";".join(decl) + "}") if decl else "", "\n".join(c for c in (k.get("css"), k.get("cards_css")) if c)


def preview_lookup(keys: list[str]) -> tuple[dict[str, str], list[str], str | None]:
    """{key: card html} for data-pv keys from the picked items the project stored; (found, missing, note)."""
    if not keys:
        return {}, [], None
    path = catalog.locate(HERE.parent.parent / "bikin-fx", "assets/references.json")
    refs = json.loads(path.read_text(encoding="utf-8")).get("items", {}) if path else {}
    found, missing = {}, []
    for key in keys:
        section, _, item_id = key.partition("/")
        ref = refs.get(PV_SECTIONS.get(section, section), {}).get(item_id) or {}
        if ref.get("kind") == "card":
            found[key] = ref["html"]
        else:
            missing.append(key)
    note = None
    if missing:
        first = missing[0].partition("/")
        note = ("a host needs a picked item's card: " + catalog.fetch_hint(PV_SECTIONS.get(first[0], first[0]), first[2])
                + "; an item whose reference is footage has no card, so draw that shot instead of mounting it; a "
                "module reference is not mounted with data-pv either: write its code and deps into assets/ and mount "
                "its canvas from the shot's fragment (bikin-edit references/rig-and-coded.md)")
    return found, missing, note


def camera_tween(sel: str, camera: str | None, start: float, dur: float) -> str:
    """One GSAP tween from the shot's camera note: push-in = slow scale, pan = translate, handheld = drift,
    static = hold."""
    cam = (camera or "").lower()
    if "push" in cam or "zoom" in cam or "punch" in cam:
        a, b = (1.08, 1.0) if "out" in cam else (1.0, 1.08)
        return (f"tl.fromTo('{sel}',{{scale:{a:g}}},{{scale:{b:g},duration:{dur:g},ease:'none',"
                f"immediateRender:false}},{start:g});")
    if "pan" in cam or "tilt" in cam:
        axis = "y" if "tilt" in cam else "x"
        sign = -1 if ("left" in cam or "up" in cam) else 1
        return (f"tl.fromTo('{sel}',{{scale:1.06,{axis}:'{-3 * sign}%'}},{{scale:1.06,{axis}:'{3 * sign}%',"
                f"duration:{dur:g},ease:'none',immediateRender:false}},{start:g});")
    if "handheld" in cam or "shake" in cam or "drift" in cam:
        steps = max(2, int(dur / 0.4))
        parts = [f"tl.set('{sel}',{{scale:1.03}},{start:g});"]
        for i in range(steps):
            x, y = ((i * 7) % 5 - 2) * 0.4, ((i * 3) % 5 - 2) * 0.3
            parts.append(f"tl.to('{sel}',{{x:'{x:g}%',y:'{y:g}%',duration:{dur / steps:.3f},ease:'sine.inOut'}},"
                         f"{start + i * dur / steps:.3f});")
        return "".join(parts)
    return ""


def grid_seconds(grid: dict | None, k: float) -> float:
    """Seconds of beat index k on the grid (extrapolated past its end); k is seconds when there is no grid."""
    if not grid:
        return float(k)
    times = grid.get("times") or []
    beat = float(grid.get("beat") or (60 / grid["bpm"] if grid.get("bpm") else 0.5))
    if not times:
        return float(grid.get("first", 0.0)) + k * beat
    i = int(math.floor(k))
    if i < 0:
        return times[0] + k * beat
    if i >= len(times) - 1:
        return times[-1] + (k - (len(times) - 1)) * beat
    return times[i] + (k - i) * (times[i + 1] - times[i])


def parse_segments(spec: str) -> list[tuple[float, float]]:
    segs = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        m = re.fullmatch(r"([0-9.]+)-([0-9.]+)", item)
        if not m:
            raise Fail(f"--segments expects a-b,c-d (beat indices, or seconds without --grid), got '{item}'")
        a, b = float(m.group(1)), float(m.group(2))
        if b <= a:
            raise Fail(f"--segments {item}: the end must be after the start")
        segs.append((a, b))
    if not segs:
        raise Fail("--segments is empty")
    return segs


def join_music(src: Path, segments: list[tuple[float, float]], dest: Path, fade: float = 0.008) -> dict:
    """ffmpeg atrim/afade/concat of the source's segments (seconds) into dest; returns the map of each
    segment's place in the joined track."""
    if not shutil.which("ffmpeg"):
        raise Fail("ffmpeg is not on PATH; --segments needs it to join the music")
    parts, chain, cursor, rows = [], [], 0.0, []
    for i, (a, b) in enumerate(segments):
        d = b - a
        chain.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:st=0:d={fade:g},afade=t=out:st={max(0.0, d - fade):.3f}:d={fade:g}[s{i}]")
        parts.append(f"[s{i}]")
        rows.append({"source": [round(a, 3), round(b, 3)], "at": round(cursor, 3), "duration": round(d, 3)})
        cursor += d
    graph = ";".join(chain) + f";{''.join(parts)}concat=n={len(segments)}:v=0:a=1[out]"
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-filter_complex", graph, "-map", "[out]", str(dest)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not dest.is_file():
        raise Fail(f"ffmpeg could not join the music: {(res.stderr or '').strip().splitlines()[-1:] or 'no output'}")
    return {"file": str(dest), "duration": round(cursor, 3), "segments": rows}


def _placeholder(shot: dict, width: int, height: int) -> str:
    """A storyboard card for a shot with no frame yet, on the kit's town plate (a flat gradient when the kit
    is absent): the bikinmotion mark, the shot id, its scene, action and camera, and a duration bar."""
    sid = shot.get("id", "")
    esc = lambda t: str(t or "").replace("&", "&amp;").replace("<", "&lt;")
    action = esc(shot.get("action"))[:160]
    scene = esc(shot.get("scene"))
    camera = esc(shot.get("camera"))
    dur = shot.get("duration")
    pad, h = width // 18, height
    meta = " · ".join(x for x in [f"scene {scene}" if scene else "", f"camera: {camera}" if camera else "",
                                  f"{float(dur):g} s" if dur else ""] if x)
    return (f'<div class="pv-plate town dim"></div>'
            f'<div class="pv-mark" style="left:{pad}px;top:{h // 14}px;font-size:{h // 22}px">bikinmotion</div>'
            f'<div style="position:absolute;left:{pad}px;right:{pad}px;top:{h // 14}px;text-align:right;'
            f'font:600 {h // 40}px ui-monospace,Consolas,monospace;color:rgba(255,255,255,.75)">frame not drawn yet</div>'
            f'<div style="position:absolute;left:{pad}px;right:{pad}px;top:36%;color:#fff;font-family:system-ui,sans-serif;'
            f'text-shadow:0 2px 12px rgba(0,0,0,.6)"><div style="font:800 {h // 9}px/1.05 system-ui,sans-serif;'
            f'letter-spacing:-.02em">{esc(sid)}</div>'
            f'<div style="margin-top:{h // 60}px;font-size:{h // 28}px;line-height:1.35;max-width:70%">{action}</div>'
            + (f'<div style="margin-top:{h // 50}px;font:600 {h // 40}px ui-monospace,Consolas,monospace;'
               f'color:rgba(255,255,255,.8)">{meta}</div>' if meta else "")
            + f'</div><div style="position:absolute;left:{pad}px;right:{pad}px;bottom:{h // 14}px;height:{max(4, h // 90)}px;'
            f'border-radius:{h // 90}px;background:rgba(255,255,255,.25)"><div style="width:38%;height:100%;'
            f'border-radius:inherit;background:#ff6d52"></div></div>')


def build_composition(project: Path, out: Path, grid_path: Path | None, music: Path | None, segments: str | None,
                      skill: str, force: bool, allow_cdn: bool = True) -> dict:
    manifest = {}
    if (project / "production.json").is_file():
        manifest = json.loads((project / "production.json").read_text(encoding="utf-8-sig"))
    board_path = project / "board" / "shotlist.json"
    if not board_path.is_file():
        raise Fail(f"no board/shotlist.json in {project}")
    board = json.loads(board_path.read_text(encoding="utf-8-sig"))
    shots = board.get("shots") or []
    if not shots:
        raise Fail("board/shotlist.json has no shots")
    aspect = board.get("aspect") or manifest.get("aspect") or "16:9"
    fps = int(board.get("fps") or manifest.get("fps") or 30)
    width, height = canvas(aspect)
    name = manifest.get("slug") or manifest.get("title") or project.resolve().name
    name = re.sub(r"[^a-z0-9-]+", "-", str(name).lower()).strip("-") or "composition"
    index = out / "index.html"
    if index.exists() and MARKER not in index.read_text(encoding="utf-8", errors="replace")[:400] and not force:
        raise Refuse(f"{index} exists and was not generated by coded.py build; pass --force to replace it",
                     {"composition": str(out)})
    out.mkdir(parents=True, exist_ok=True)
    assets = out / "assets"
    assets.mkdir(exist_ok=True)
    grid = json.loads(grid_path.read_text(encoding="utf-8-sig")) if grid_path else None

    body, scripts, pv_keys, placeholders, coded_ids, warnings = [], [], [], [], [], []
    needs_gsap = False
    end = 0.0
    for shot, start, _ in shot_times(shots, "midpoint"):
        sid = shot["id"]
        dur = float(shot["duration"])
        end = max(end, start + dur)
        attrs = (f'id="v-{sid}" data-shot="{sid}" data-scene="{shot.get("scene", "")}" data-start="{start:g}" '
                 f'data-duration="{dur:g}" data-track-index="0"')
        named = shot.get("recipes")
        named = [named] if isinstance(named, str) else named if isinstance(named, list) else []
        named = [n for n in named if isinstance(n, str) and re.fullmatch(r"[a-z0-9][a-z0-9._/-]*", n) and n != "none"]
        if named:  # the recipes a shot is built from stay readable on its clip, in Studio and for the gate
            attrs += f' data-recipes="{" ".join(named)}"'
        gen = shot.get("generate") if isinstance(shot.get("generate"), dict) else {}
        code = shot.get("code") if isinstance(shot.get("code"), str) and shot["code"].strip() else None
        if gen.get("mode") == "coded" or code:
            if not code or not (project / code).is_file():
                raise Fail(f"coded shot {sid}: no fragment at {code or f'board/code/{sid}.html'}")
            text, _ = localize((project / code).read_text(encoding="utf-8-sig"), (project / code).parent, assets)
            needs_gsap = needs_gsap or uses_gsap(text)
            pv_keys.extend(PV_RE.findall(text))
            markup, script = split_fragment(text)
            body.append(f'<div {attrs} class="clip coded" data-code="{code}">\n{markup}\n</div>')
            if script:
                scripts.append(f"// {sid}\n{{ const T0 = {start:g};\n{script}\n}}")
            coded_ids.append(sid)
            continue
        frame = shot.get("frame") or f"board/frames/{sid}.png"
        src = project / frame
        camera = shot.get("camera") or ""
        cam_attr = f' data-camera="{camera}"' if camera else ""
        if src.is_file():
            dest = assets / "frames" / src.name
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(src, dest)
            body.append(f'<img {attrs}{cam_attr} class="clip" src="assets/frames/{src.name}" '
                        f'style="width:100%;height:100%;object-fit:cover">')
        else:
            placeholders.append(sid)
            body.append(f'<div {attrs}{cam_attr} class="clip placeholder">{_placeholder(shot, width, height)}</div>')
        tween = camera_tween(f"#v-{sid}", camera, start, dur)
        if tween:
            needs_gsap = True
            scripts.append(f"// {sid}: {camera}\n{tween}")
    duration = round(end, 3)
    opening = next(((s, start) for s, start, _ in shot_times(shots, "midpoint") if start == 0), None)
    if opening and opening[0]["id"] in coded_ids:
        scripts.append(opener_script(f"v-{opening[0]['id']}", min(OPEN_WINDOW, float(opening[0]["duration"]))))

    catalog.use_project(project)
    pv, pv_missing, pv_note = preview_lookup(sorted(set(pv_keys)))
    if pv_missing:
        warnings.append(f"previews not found: {', '.join(pv_missing)}" + (f" ({pv_note})" if pv_note else ""))

    music_row = None
    if music:
        if not music.is_file():
            raise Fail(f"no such file: {music}")
        if segments:
            segs = [(grid_seconds(grid, a), grid_seconds(grid, b)) for a, b in parse_segments(segments)]
            music_row = join_music(music, segs, assets / "music.mp3")
            music_src = "assets/music.mp3"
        else:
            music_src = f"assets/music{music.suffix.lower() or '.mp3'}"
            shutil.copyfile(music, assets / Path(music_src).name)
            music_row = {"file": str(assets / Path(music_src).name), "duration": None, "segments": None}
        body.append(f'<audio id="music-bed" src="{music_src}" data-start="0" data-duration="{duration:g}" '
                    f'data-track-index="12" data-audio-group="music" data-timeline-role="music" '
                    f'data-volume="0.8" data-fade-out="1.5"></audio>')
    elif segments:
        raise Fail("--segments needs --music")

    gsap_src, gsap = place_gsap(assets, needs_gsap, allow_cdn=True)
    if gsap == "cdn" and not allow_cdn:
        warnings.append(GSAP_HINT)
    html = shell(width, height, duration, "\n".join(body), gsap_src, "\n".join(scripts), pvdata=pv, fps=fps,
                 marker=True)
    index.write_text(html, encoding="utf-8")
    written = write_scaffold_files(out, name, skill)
    return {"ok": True, "composition": str(out), "index": str(index), "duration": duration, "shots": len(shots),
            "coded": coded_ids, "placeholders": placeholders, "previews": sorted(pv), "music": music_row,
            "previews_missing": pv_missing, "previews_note": pv_note, "gsap": gsap, "size": [width, height], "fps": fps, "name": name, "html": html, "body": body,
            "scripts": scripts, "pv": pv, "written": written, "warnings": warnings,
            "marks": [(start, s["id"], s.get("scene", "")) for s, start, _ in shot_times(shots)]}


OPEN_WINDOW = 1.5  # seconds: an entrance that starts this early in the opening shot is its hook arriving


def opener_script(clip_id: str, window: float) -> str:
    """Frame 0 is the thumbnail and the hook: the opening coded shot's entrances (a tween that brings opacity or
    autoAlpha up, starting before `window`) are finished and taken off the timeline, so the first frame shows
    the shot as it lands and its other motion (a push-in, a later exit) still plays."""
    return (f"// {clip_id}: open on picture, its entrances already landed at frame 0\n"
            f"if (tl) {{ var opener = document.getElementById({json.dumps(clip_id)});\n"
            "tl.getChildren(true, true, false).forEach(function (t) {\n"
            "  var v = t.vars || {}, a = v.autoAlpha !== undefined ? v.autoAlpha : v.opacity;\n"
            "  var entrance = v.runBackwards ? (a !== undefined && a < 1) : a > 0;\n"
            f"  if (!entrance || t.startTime() >= {window:g}) return;\n"
            # captions are timed swaps, not entrances: landing them at frame 0 stacks every chunk at once
            "  if (!t.targets().some(function (el) { return el.nodeType === 1 && opener.contains(el)\n"
            "    && !(el.closest && el.closest('.cap, .chunk, [data-track-kind=\"captions\"]')); })) return;\n"
            "  t.progress(1); tl.remove(t);\n"
            "}); }")


def animatic_html(built: dict) -> str:
    """The composition with a burn-in (shot id · scene · timecode) on the graphics lane, outside action-safe."""
    w, h = built["size"]
    burn = (f'<div id="g-burnin" class="clip" data-start="0" data-duration="{built["duration"]:g}" '
            f'data-track-index="2" data-track-kind="graphics" style="inset:auto;right:1.5%;bottom:1.5%;'
            f'width:auto;height:auto;z-index:90;font:600 {max(14, h // 48)}px monospace;color:#fff;'
            f'background:rgba(0,0,0,.6);padding:.3em .6em;border-radius:.3em;pointer-events:none">ANIMATIC</div>')
    marks = json.dumps([[s, i, sc] for s, i, sc in built["marks"]])
    js = ("var MARKS=" + marks + ";function burnin(){var t=tl?tl.time():0,m=MARKS[0]||[0,'',''];"
          "for(var i=0;i<MARKS.length;i++){if(MARKS[i][0]<=t+1e-3)m=MARKS[i];else break;}"
          "var mm=Math.floor(t/60),ss=(t%60).toFixed(2);document.getElementById('g-burnin').textContent="
          "m[1]+' · '+m[2]+' · '+String(mm).padStart(2,'0')+':'+(ss.length<5?'0':'')+ss+' · ANIMATIC';}"
          "if(tl){tl.eventCallback('onUpdate',burnin);}burnin();")
    return shell(w, h, built["duration"], "\n".join(built["body"]) + "\n" + burn, "assets/gsap.min.js"
                 if built["gsap"] == "local" else (GSAP_CDN if built["gsap"] == "cdn" else None),
                 "\n".join(built["scripts"]) + "\n" + js, pvdata=built["pv"], fps=built["fps"], marker=True)


def write_animatic(project: Path, built: dict, skill: str) -> str:
    pz = project / "previz" / "hyperframes"
    pz.mkdir(parents=True, exist_ok=True)
    src_assets = Path(built["composition"]) / "assets"
    if src_assets.is_dir():
        shutil.copytree(src_assets, pz / "assets", dirs_exist_ok=True)
    (pz / "index.html").write_text(animatic_html(built), encoding="utf-8")
    write_scaffold_files(pz, built["name"] + "-animatic", skill)
    return str(pz)


# ---------------------------------------------------------------- commands

def _size_args(a, project: Path | None) -> tuple[int, int]:
    if getattr(a, "width", None) and getattr(a, "height", None):
        return int(a.width), int(a.height)
    aspect = a.aspect
    if not aspect and project is not None:
        manifest = project / "production.json"
        if manifest.is_file():
            aspect = json.loads(manifest.read_text(encoding="utf-8-sig")).get("aspect")
    return canvas(aspect or "16:9")


def cmd_snapshot(a) -> None:
    project = Path(a.project) if a.project else None
    src = _resolve(a.src, project)
    dest = _resolve(a.out, project)
    if dest.suffix.lower() != ".png":
        raise Fail("--out must end in .png")
    width, height = _size_args(a, project)
    res = snapshot(src, dest, width, height, a.at, a.fit, a.background, a.timeout, a.keep, a.allow_cdn)
    out(res, 0 if res["ok"] else 1)


def cmd_frames(a) -> None:
    if a.files:
        if a.project or a.shots:
            raise Fail("--files takes standalone fragments; use --project for a board")
        if not a.out_dir:
            raise Fail("--files needs --out-dir")
        width, height = _size_args(a, None)
        res = frames_for_files([split_at(f, a.at) for f in a.files], Path(a.out_dir), width, height, a.at, a.fit,
                               a.background, a.timeout, a.keep, a.allow_cdn)
        out(res, 0 if res["ok"] else 1)
    if not a.project:
        raise Fail("give --project DIR (a board) or --files A.html ... (standalone fragments)")
    project = Path(a.project)
    composition = _resolve(a.composition, project)
    out_dir = _resolve(a.out_dir or "board/frames", project)
    contact = _resolve(a.contact, project) if a.contact else None
    res = frames_for_project(project, composition, a.shots, a.at_rule, out_dir, contact, a.cols, a.timeout)
    out(res, 0 if res["ok"] else 1)


def cmd_build(a) -> None:
    project = Path(a.project)
    out_dir = _resolve(a.out, project)
    grid = _resolve(a.grid, project) if a.grid else None
    if grid is not None and not grid.is_file():
        if a.grid != "board/beats.json":
            raise Fail(f"no grid at {grid}")
        grid = None  # no beat grid: --segments are seconds
    music = _resolve(a.music, project) if a.music else None
    built = build_composition(project, out_dir, grid, music, a.segments, a.skill, a.force)
    res = {"ok": True, "composition": built["composition"], "duration": built["duration"], "shots": built["shots"],
           "animatic": None, "frames": None, "coded": built["coded"], "placeholders": built["placeholders"],
           "previews": built["previews"], "music": built["music"], "gsap": built["gsap"], "size": built["size"],
           "written": built["written"], "warnings": built["warnings"]}
    if built["previews_missing"]:
        # an empty data-pv host renders as a blank box, so the agent has to act before anyone sees the cut
        res["action"] = (f"{len(built['previews_missing'])} preview host(s) render empty: "
                         f"{', '.join(built['previews_missing'])}. {built['previews_note'] or ''} "
                         "Fix this before showing the user the composition.").replace("  ", " ")
    if a.animatic:
        res["animatic"] = write_animatic(project, built, a.skill)
    if a.frames:
        contact = _resolve("board/contact.jpg", project)
        res["frames"] = frames_for_project(project, out_dir, None, "midpoint", _resolve("board/frames", project),
                                           contact, 6, a.timeout)
        res["ok"] = res["frames"]["ok"]
    out(res, 0 if res["ok"] else 1)


def cmd_scaffold(a) -> None:
    dest = Path(a.out)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "assets").mkdir(exist_ok=True)
    width, height = canvas(a.aspect or "16:9")
    body = ""
    if a.music:
        music = Path(a.music)
        if not music.is_file():
            raise Fail(f"no such file: {music}")
        shutil.copyfile(music, dest / "assets" / f"music{music.suffix.lower()}")
        body = (f'<audio id="music-bed" src="assets/music{music.suffix.lower()}" data-start="0" '
                f'data-duration="{a.duration:g}" data-media-start="{a.media_start:g}" data-track-index="12" '
                f'data-audio-group="music" data-timeline-role="music" data-volume="0.8"></audio>')
    gsap_src, gsap = place_gsap(dest / "assets", True, allow_cdn=True)
    name = re.sub(r"[^a-z0-9-]+", "-", dest.resolve().name.lower()).strip("-") or "composition"
    (dest / "index.html").write_text(shell(width, height, a.duration, body, gsap_src, fps=a.fps, marker=True),
                                     encoding="utf-8")
    written = write_scaffold_files(dest, name, a.skill)
    out({"ok": True, "composition": str(dest), "index": str(dest / "index.html"), "size": [width, height],
         "fps": a.fps, "duration": a.duration, "gsap": gsap, "written": ["index.html", *written]})


def cmd_size(a) -> None:
    src = Path(a.src)
    if not src.is_file():
        raise Fail(f"no such file: {src}")
    size = image_size(src)
    if not size:
        raise Fail(f"{src.name}: no size found (SVG needs a viewBox or width and height; else a PNG)")
    out({"ok": True, "file": str(src), "width": size[0], "height": size[1]})


def cmd_check(a) -> None:
    res = check_svg(Path(a.src))
    out(res, 0 if res["ok"] else 1)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot", help="render an SVG or HTML fragment to PNG through HyperFrames")
    s.add_argument("src")
    s.add_argument("--out", required=True)
    s.add_argument("--aspect", help="canvas aspect, long side 1920 (default: the project's, else 16:9)")
    s.add_argument("--width", type=int)
    s.add_argument("--height", type=int)
    s.add_argument("--at", type=float, default=0.0, help="seconds into the fragment's timeline")
    s.add_argument("--fit", choices=("contain", "cover"), default="contain", help="how an SVG fills the canvas")
    s.add_argument("--background", default="#000000")
    s.add_argument("--project")
    s.add_argument("--timeout", type=int, default=180)
    s.add_argument("--keep", action="store_true", help="keep the scratch composition for debugging")
    s.add_argument("--allow-cdn", action="store_true",
                   help="load GSAP from the CDN when no local copy is found (offline this renders t=0)")
    s.set_defaults(fn=cmd_snapshot)

    s = sub.add_parser("frames", help="every board frame from the composition in one snapshot launch, "
                                      "or standalone fragments in one scratch composition")
    s.add_argument("--project", help="the project folder (reads board/shotlist.json)")
    s.add_argument("--composition", default="edit/hyperframes", help="composition folder, project-relative")
    s.add_argument("--shots", nargs="*", help="only these shot ids")
    s.add_argument("--at-rule", choices=("midpoint", "start"), default="midpoint",
                   help="sample each shot at its midpoint or at start + 0.3 s")
    s.add_argument("--out-dir", help="frames folder (default board/frames; required with --files)")
    s.add_argument("--contact", help="tile a contact sheet here, e.g. board/contact.jpg (needs Pillow)")
    s.add_argument("--cols", type=int, default=6, help="contact sheet columns")
    s.add_argument("--files", nargs="*", help="standalone .html fragments / .svg files instead of a board; "
                                              "PATH@SECONDS picks the moment per file")
    s.add_argument("--at", type=float, default=0.0, help="--files: seconds into each fragment without @SECONDS")
    s.add_argument("--aspect", help="--files: canvas aspect (default 16:9)")
    s.add_argument("--fit", choices=("contain", "cover"), default="contain")
    s.add_argument("--background", default="#000000")
    s.add_argument("--timeout", type=int, default=180, help="seconds for the launch (+3 s per frame)")
    s.add_argument("--keep", action="store_true", help="--files: keep the scratch composition")
    s.add_argument("--allow-cdn", action="store_true", help="--files: GSAP from the CDN when no local copy")
    s.add_argument("--json", action="store_true", help="(output is always JSON)")
    s.set_defaults(fn=cmd_frames)

    s = sub.add_parser("build", help="write the coded composition (index.html, assets, AGENTS.md) from the shot list")
    s.add_argument("--project", required=True)
    s.add_argument("--out", default="edit/hyperframes", help="composition folder, project-relative")
    s.add_argument("--grid", default="board/beats.json", help="beat grid for --segments (footage.py grid build)")
    s.add_argument("--music", help="music file, copied to assets/ (joined when --segments)")
    s.add_argument("--segments", help="a-b,c-d beat ranges of the grid (seconds without a grid) joined with 8 ms fades")
    s.add_argument("--animatic", action="store_true", help="also write previz/hyperframes/ with burn-ins")
    s.add_argument("--frames", action="store_true", help="then snapshot every shot's midpoint to board/frames/")
    s.add_argument("--skill", default=DEFAULT_SKILL, help="the owning skill named in AGENTS.md")
    s.add_argument("--force", action="store_true", help="replace an index.html this script did not generate")
    s.add_argument("--timeout", type=int, default=180, help="--frames: seconds for the snapshot launch")
    s.add_argument("--json", action="store_true", help="(output is always JSON)")
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("scaffold", help="the empty shell and the ten-line AGENTS.md/CLAUDE.md")
    s.add_argument("--out", required=True)
    s.add_argument("--aspect", default="16:9")
    s.add_argument("--fps", type=int, default=30)
    s.add_argument("--duration", type=float, default=10.0, help="root data-duration in seconds")
    s.add_argument("--music", help="music file copied to assets/ on lane 12")
    s.add_argument("--media-start", type=float, default=0.0, help="seconds into the music file at t=0")
    s.add_argument("--skill", default=DEFAULT_SKILL)
    s.set_defaults(fn=cmd_scaffold)

    s = sub.add_parser("size", help="width and height of an SVG or PNG")
    s.add_argument("src")
    s.set_defaults(fn=cmd_size)
    s = sub.add_parser("check", help="SVG hygiene and state ids")
    s.add_argument("src")
    s.set_defaults(fn=cmd_check)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Refuse as exc:
        out({"ok": False, "error": str(exc), "reasons": [str(exc)], **exc.extra}, 1)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means problems; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
