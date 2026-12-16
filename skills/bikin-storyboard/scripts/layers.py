#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10", "numpy>=1.26"]
# ///
"""Plates and layers: build board frames by compositing cut-out stickers onto a location's
master plate, so the location, screen positions and look cannot drift between shots.

A fresh generation per shot re-imagines the whole scene every time; references alone do not
hold layout. Here the plate is generated once, stickers once per pose, and every frame is
placed by numbers in board/shotlist.json.

Subcommands:
  cut RAW... --dest DIR [--key 00FF00] [--group] [--project DIR]
      chroma-key stickers generated on flat green: alpha, despill, crop to content -> DIR/<name>.png
      --group crops a pose and its state variants (<pose>.mouth-open, <pose>.eyes-closed) with one
      shared box so they stack pixel for pixel when edit swaps them
  derive --project DIR --plate LOC/NAME --name NEW [--cx 0.5 --cy 0.5 --zoom 2.2 --blur 7] [--grade warm]
      a framed plate (close-up, medium) cut from a master plate at the project aspect
      -> bible/locations/LOC/plates/NEW.png
  compose --project DIR [SHOT ...] [--check] [--no-snapshot] [--timeout 180]
      every shot with "frame_mode": "composite" -> board/frames/<shot>.png; a shot with
      "frame_mode": "edit" and a plate -> board/composites/<shot>.png, the base its image-edit
      call starts from; --check validates only. Coded assets (a .svg plate or cutout, from a
      project whose image provider is coded) compose as board/frames/<shot>.html, placed
      <img>s with the same geometry, and the .png beside it is a HyperFrames snapshot: every
      coded frame goes into ONE `coded.py frames --files` launch (one Chrome, one scratch
      composition), reported as `launches`; --no-snapshot writes the HTML only.

Shot fields read by compose (coordinates are fractions of the output frame, so they survive
any aspect):
  "frame_mode": "composite",
  "plate": "jalan-setapak-kolam/mid",          bible/locations/<loc>/plates/<name>.png (or .svg)
  "view": {"cx": 0.5, "cy": 0.57, "zoom": 1.35, "blur": 0},   crop of the plate (optional)
  "grade": "warm",                              optional: warm | cool | dim
  "layers": [{"asset": "kuni/k-jalan",          bible/{characters,props}/<id>/cutouts/<name>.png
              "x": 0.65, "y": 0.77,             x = sticker centre, y = where its bottom (feet) sits
              "h": 0.17,                        height as a fraction of the frame height
              "flip": false, "shadow": true, "contact": true}]   later layers paint on top

Output size: the long side is 1920 px at the project aspect (9:16 -> 1080x1920).
Exit codes: 0 ok; 1 shots skipped for missing assets or invalid fields; 2 error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coded  # noqa: E402  (bundled beside this script: SVG sizes and snapshots)

SHADOW = (30, 42, 68)
CSS_GRADES = {"warm": "sepia(.22) saturate(1.1)", "cool": "hue-rotate(12deg) saturate(.92) brightness(.98)",
              "dim": "brightness(.72) saturate(.9)"}
GRADES = {"warm": ((255, 196, 120), 0.10, 1.08), "cool": ((120, 160, 255), 0.10, 0.95),
          "dim": ((20, 24, 40), 0.25, 0.9)}


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False), flush=True)
    sys.exit(code)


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


def _manifest(project: Path) -> dict:
    path = project / "production.json"
    if not path.is_file():
        raise Fail(f"no production.json in {project}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _save(img, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.stem}.tmp{dest.suffix}")
    img.save(tmp)
    os.replace(tmp, dest)


def _png_or_svg(png: Path) -> Path:
    """A coded project's asset is the .svg beside where the .png would be."""
    svg = png.with_suffix(".svg")
    return svg if svg.is_file() and not png.is_file() else png


def plate_path(project: Path, ref: str) -> Path:
    if "/" not in ref:
        raise Fail(f"plate '{ref}' must be <location>/<plate>")
    loc, name = ref.split("/", 1)
    return _png_or_svg(project / "bible" / "locations" / loc / "plates" / f"{name}.png")


def asset_path(project: Path, ref: str) -> Path:
    if "/" not in ref:
        raise Fail(f"asset '{ref}' must be <entity>/<cutout>")
    ent, name = ref.split("/", 1)
    for kind in ("characters", "props", "locations"):
        for ext in (".png", ".svg"):
            p = project / "bible" / kind / ent / "cutouts" / f"{name}{ext}"
            if p.is_file():
                return p
    return project / "bible" / "characters" / ent / "cutouts" / f"{name}.png"


def is_svg(path: Path) -> bool:
    return path.suffix.lower() == ".svg"


def _pct(v: float) -> str:
    return f"{round(v * 100, 3) + 0.0:g}%"


def compose_html(project: Path, shot: dict, size: tuple[int, int], dest: Path) -> str:
    """The frame as an HTML fragment of absolutely placed <img>s (the same geometry footage.py gives a rig clip),
    with src paths relative to `dest`, so the file is also the edit's starting point."""
    W, H = size
    plate = plate_path(project, shot["plate"])
    psize = coded.image_size(plate) or (W, H)
    view = shot.get("view") or {}
    cx, cy = float(view.get("cx", 0.5)), float(view.get("cy", 0.5))
    zoom = float(view.get("zoom", 1.0))
    if zoom < 1:
        raise Fail("view.zoom must be >= 1 (a plate cannot be widened)")
    scale = max(W / psize[0], H / psize[1])
    bw, bh = psize[0] * scale / W, psize[1] * scale / H
    x0 = min(max(cx * bw - 0.5 / zoom, 0.0), bw - 1 / zoom)
    y0 = min(max(cy * bh - 0.5 / zoom, 0.0), bh - 1 / zoom)
    filters = []
    if view.get("blur"):
        filters.append(f"blur({float(view['blur']):g}px)")
    grade = shot.get("grade")
    if grade:
        if grade not in CSS_GRADES:
            raise Fail(f"unknown grade '{grade}'; grades: {', '.join(CSS_GRADES)}")
        filters.append(CSS_GRADES[grade])
    rel = lambda p: os.path.relpath(p, dest.parent).replace("\\", "/")  # noqa: E731
    lines = [f'<div class="frame" style="position:relative;width:{W}px;height:{H}px;overflow:hidden;background:#000">',
             f'  <img class="plate" src="{rel(plate)}" style="position:absolute;left:{_pct(-x0 * zoom)};'
             f'top:{_pct(-y0 * zoom)};width:{_pct(bw * zoom)};height:{_pct(bh * zoom)};z-index:0'
             + (f";filter:{' '.join(filters)}" if filters else "") + '">']
    for i, layer in enumerate(shot.get("layers") or []):
        ap = asset_path(project, layer["asset"])
        st = coded.image_size(ap)
        x, y, h = float(layer["x"]), float(layer["y"]), float(layer["h"])
        w = h * H * st[0] / st[1] / W if st else h * H * 0.6 / W
        if layer.get("contact", False):
            lines.append(f'  <div class="contact" style="position:absolute;left:{_pct(x - w * 0.42)};'
                         f'top:{_pct(y - 0.011)};width:{_pct(w * 0.84)};height:{_pct(0.02)};border-radius:50%;'
                         f'background:rgba(30,42,68,.28);filter:blur(10px);z-index:{i + 1}"></div>')
        shadow = "filter:drop-shadow(10px 16px 9px rgba(30,42,68,.36));" if layer.get("shadow", True) else ""
        flip = "transform:scaleX(-1);" if layer.get("flip") else ""
        lines.append(f'  <img class="layer" data-asset="{layer["asset"]}" src="{rel(ap)}" style="position:absolute;'
                     f'left:{_pct(x - w / 2)};top:{_pct(y - h)};width:{_pct(w)};height:{_pct(h)};'
                     f'z-index:{i + 1};{shadow}{flip}">')
    lines.append("</div>")
    return "\n".join(lines) + "\n"


def key_out(src: Path, key=(0, 255, 0), crop: bool = True):
    import numpy as np
    from PIL import Image, ImageFilter
    im = np.asarray(Image.open(src).convert("RGB")).astype(np.float32)
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    ch = int(np.argmax(key))
    others = [c for c in range(3) if c != ch]
    k = im[..., ch] - np.maximum(im[..., others[0]], im[..., others[1]])
    alpha = np.clip(1 - (k - 40.0) / 70.0, 0, 1)
    a = Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    alpha = np.asarray(a.filter(ImageFilter.GaussianBlur(0.8))).astype(np.float32) / 255
    rgb = im.copy()
    rgb[..., ch] = np.minimum(im[..., ch], np.maximum(im[..., others[0]], im[..., others[1]]) + 8)  # despill
    rgba = Image.fromarray(np.dstack([np.clip(rgb, 0, 255), alpha * 255]).astype(np.uint8), "RGBA")
    box = rgba.getbbox()
    if not box:
        raise Fail(f"{src.name}: nothing left after keying; is the background the key colour?")
    return rgba.crop(box) if crop else rgba


def view_of(plate, size, view: dict | None, grade):
    from PIL import Image, ImageEnhance, ImageFilter
    W, H = size
    view = view or {}
    cx, cy = float(view.get("cx", 0.5)), float(view.get("cy", 0.5))
    zoom, blur = float(view.get("zoom", 1.0)), float(view.get("blur", 0))
    if zoom < 1:
        raise Fail("view.zoom must be >= 1 (a plate cannot be widened)")
    pw, ph = plate.size
    scale = max(W / pw, H / ph)  # cover the frame, then crop by the view
    base = plate.resize((round(pw * scale), round(ph * scale)), Image.LANCZOS)
    bw, bh = base.size
    w, h = W / zoom, H / zoom
    x0 = min(max(cx * bw - w / 2, 0), bw - w)
    y0 = min(max(cy * bh - h / 2, 0), bh - h)
    im = base.crop((round(x0), round(y0), round(x0 + w), round(y0 + h))).resize((W, H), Image.LANCZOS)
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    if grade:
        if grade not in GRADES:
            raise Fail(f"unknown grade '{grade}'; grades: {', '.join(GRADES)}")
        tint, amount, colour = GRADES[grade]
        im = ImageEnhance.Color(im).enhance(colour)
        im = Image.blend(im, Image.new("RGB", im.size, tint), amount)
    return im


def place(frame, sticker, layer: dict) -> None:
    from PIL import Image, ImageDraw, ImageFilter
    W, H = frame.size
    hpx = max(1, round(float(layer["h"]) * H))
    st = sticker.transpose(Image.FLIP_LEFT_RIGHT) if layer.get("flip") else sticker
    st = st.resize((max(1, round(st.width * hpx / st.height)), hpx), Image.LANCZOS)
    x, yb = float(layer["x"]) * W, float(layer["y"]) * H
    if layer.get("contact", False):
        c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(c).ellipse((x - st.width * 0.42, yb - H * 0.011, x + st.width * 0.42, yb + H * 0.009),
                                  fill=SHADOW + (70,))
        frame.alpha_composite(c.filter(ImageFilter.GaussianBlur(10)))
    if layer.get("shadow", True):
        pad = 50
        sh = Image.new("RGBA", (st.width + 2 * pad, st.height + 2 * pad), (0, 0, 0, 0))
        sh.paste(Image.new("RGBA", st.size, SHADOW + (255,)), (pad + 10, pad + 16),
                 st.split()[3].point(lambda v: int(v * 0.36)))
        frame.alpha_composite(sh.filter(ImageFilter.GaussianBlur(9)),
                              (round(x - st.width / 2 - pad), round(yb - st.height - pad)))
    frame.alpha_composite(st, (round(x - st.width / 2), round(yb - st.height)))


def check_shot(project: Path, shot: dict) -> list[str]:
    problems = []
    if not shot.get("plate"):
        problems.append("no plate")
    elif not plate_path(project, shot["plate"]).is_file():
        problems.append(f"plate missing: {plate_path(project, shot['plate']).relative_to(project)}")
    for i, layer in enumerate(shot.get("layers") or []):
        for f in ("asset", "x", "y", "h"):
            if f not in layer:
                problems.append(f"layer {i}: no {f}")
        if "asset" in layer and not asset_path(project, layer["asset"]).is_file():
            problems.append(f"layer {i}: cutout missing: {asset_path(project, layer['asset']).relative_to(project)}")
        for f in ("x", "y", "h"):
            v = layer.get(f)
            if isinstance(v, (int, float)) and not (-0.5 <= v <= 1.5):
                problems.append(f"layer {i}: {f}={v} is a frame fraction, expected about 0..1")
    return problems


def cmd_cut(a) -> None:
    project = Path(a.project) if a.project else None
    dest = Path(a.dest)
    if project and not dest.is_absolute():
        dest = project / dest
    key = tuple(int(a.key[i:i + 2], 16) for i in (0, 2, 4))
    srcs = []
    for raw in a.raw:
        src = Path(raw)
        if project and not src.is_absolute() and not src.exists():
            src = project / src
        srcs.append(src)
    done = []
    if a.group:
        # state variants of one pose (mouth open, eyes closed) share one crop box so they stack exactly
        keyed = [key_out(src, key, crop=False) for src in srcs]
        if len({im.size for im in keyed}) > 1:
            raise Fail("--group needs raws of the same canvas size; make variants by editing the base raw")
        boxes = [im.getbbox() for im in keyed]
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        imgs = [im.crop(box) for im in keyed]
    else:
        imgs = [key_out(src, key) for src in srcs]
    for src, img in zip(srcs, imgs):
        target = dest / f"{src.stem}.png"
        _save(img, target)
        done.append({"src": str(src), "cutout": str(target), "size": list(img.size)})
    out({"ok": True, "group": bool(a.group), "cut": done})


def cmd_derive(a) -> None:
    from PIL import Image
    project = Path(a.project)
    src = plate_path(project, a.plate)
    if not src.is_file():
        raise Fail(f"plate not found: {src}")
    size = canvas(_manifest(project)["aspect"])
    img = view_of(Image.open(src).convert("RGB"), size,
                  {"cx": a.cx, "cy": a.cy, "zoom": a.zoom, "blur": a.blur}, a.grade)
    dest = src.parent / f"{a.name}.png"
    _save(img, dest)
    record = {"derived_from": a.plate, "cx": a.cx, "cy": a.cy, "zoom": a.zoom, "blur": a.blur, "grade": a.grade}
    dest.with_suffix(".json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    out({"ok": True, "plate": str(dest), "size": list(size), **record})


def cmd_compose(a) -> None:
    project = Path(a.project)
    size = canvas(_manifest(project)["aspect"])
    shots = json.loads((project / "board" / "shotlist.json").read_text(encoding="utf-8-sig")).get("shots", [])
    wanted = set(a.shots or [])
    unknown = wanted - {s.get("id") for s in shots}
    if unknown:
        raise Fail(f"unknown shot ids: {sorted(unknown)}")
    written, skipped, cache = [], [], {}
    coded_rows: list[tuple[dict, Path]] = []  # (row, html) of coded composites, snapshotted together at the end
    for shot in shots:
        if wanted and shot.get("id") not in wanted:
            continue
        mode = shot.get("frame_mode")
        if mode not in ("composite", "edit") or (mode == "edit" and not shot.get("plate")):
            continue
        problems = check_shot(project, shot)
        if problems:
            skipped.append({"shot": shot["id"], "problems": problems})
            continue
        if a.check:
            written.append({"shot": shot["id"], "ok": True})
            continue
        folder = "frames" if mode == "composite" else "composites"
        if is_svg(plate_path(project, shot["plate"])) or any(is_svg(asset_path(project, l["asset"]))
                                                             for l in shot.get("layers") or []):
            # coded assets: the frame is an HTML fragment, and its PNG is a HyperFrames snapshot of it
            dest = project / "board" / folder / f"{shot['id']}.html"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(compose_html(project, shot, size, dest), encoding="utf-8")
            row = {"shot": shot["id"], "html": dest.relative_to(project).as_posix(), "coded": True}
            written.append(row)
            if not a.no_snapshot:
                coded_rows.append((row, dest))
            continue
        from PIL import Image  # raster plates only; a coded (SVG) board composes without Pillow
        plate = Image.open(plate_path(project, shot["plate"])).convert("RGB")
        frame = view_of(plate, size, shot.get("view"), shot.get("grade")).convert("RGBA")
        for layer in shot.get("layers") or []:
            ap = asset_path(project, layer["asset"])
            if ap not in cache:
                cache[ap] = Image.open(ap).convert("RGBA")
            place(frame, cache[ap], layer)
        # an edit shot gets its composite as the base the image-edit model starts from
        dest = project / "board" / folder / f"{shot['id']}.png"
        _save(frame.convert("RGB"), dest)
        written.append({"shot": shot["id"], "frame": str(dest.relative_to(project))})
    launches = 0
    if coded_rows:
        launches = snapshot_coded(coded_rows, size, a.timeout, written, skipped)
    res = {"ok": not skipped, "size": list(size), "written": written, "skipped": skipped}
    if coded_rows:
        res["launches"] = launches
    out(res, 1 if skipped else 0)


def snapshot_coded(rows: list[tuple[dict, Path]], size: tuple[int, int], timeout: int, written: list,
                   skipped: list) -> int:
    """One `coded.frames_for_files` launch per output folder (normally one: board/frames) for every coded
    composite, instead of a Chrome launch per shot; failed shots move from `written` to `skipped`."""
    by_dir: dict[Path, list[tuple[dict, Path]]] = {}
    for row, html in rows:
        by_dir.setdefault(html.parent, []).append((row, html))
    launches = 0
    for folder, group in by_dir.items():
        try:
            res = coded.frames_for_files([html for _, html in group], folder, size[0], size[1], at=0.0,
                                         timeout=timeout)
        except coded.Fail as exc:
            res = {"ok": False, "frames": [], "error": str(exc), "log_tail": getattr(exc, "extra", {}).get("hint", "")}
        launches += res.get("launches", 1)
        got = {Path(f["source"]).resolve(): f["file"] for f in res.get("frames", [])}
        for row, html in group:
            png = got.get(html.resolve())
            if png:
                row["frame"] = Path(png).relative_to(html.parent.parent.parent).as_posix() \
                    if Path(png).is_relative_to(html.parent.parent.parent) else png
            else:
                written.remove(row)
                skipped.append({"shot": row["shot"], "problems": [
                    f"snapshot failed: {res.get('error') or 'no frame produced'}",
                    *(res.get("log_tail") or "").splitlines()[-3:]]})
    return launches


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("cut", help="chroma-key stickers to transparent cutouts")
    s.add_argument("raw", nargs="+")
    s.add_argument("--dest", required=True)
    s.add_argument("--key", default="00FF00", help="key colour as RRGGBB (default pure green)")
    s.add_argument("--group", action="store_true",
                   help="crop all RAWs with one shared box, for state variants of one pose (same canvas size)")
    s.add_argument("--project")
    s.set_defaults(fn=cmd_cut)
    s = sub.add_parser("derive", help="cut a framed plate from a master plate")
    s.add_argument("--project", required=True)
    s.add_argument("--plate", required=True, help="<location>/<plate>, e.g. jalan-setapak-kolam/mid")
    s.add_argument("--name", required=True)
    s.add_argument("--cx", type=float, default=0.5)
    s.add_argument("--cy", type=float, default=0.5)
    s.add_argument("--zoom", type=float, default=1.0)
    s.add_argument("--blur", type=float, default=0.0)
    s.add_argument("--grade", choices=list(GRADES))
    s.set_defaults(fn=cmd_derive)
    s = sub.add_parser("compose", help="composite board frames from plates and cutouts")
    s.add_argument("--project", required=True)
    s.add_argument("shots", nargs="*")
    s.add_argument("--check", action="store_true", help="validate plates, cutouts and fields; write nothing")
    s.add_argument("--no-snapshot", action="store_true",
                   help="coded (SVG) shots: write the HTML frame only, no PNG snapshot through HyperFrames")
    s.add_argument("--timeout", type=int, default=180, help="seconds for the one snapshot launch (+3 s per frame)")
    s.set_defaults(fn=cmd_compose)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
