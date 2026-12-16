#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["rembg[cpu]>=2.0.60", "pillow>=10"]
# ///
"""Subject mattes for bikin-fx: portrait blur, cutouts, background replace.

Subcommands:
  matte   IN --dest PATH           alpha matte of the subject: PATH.mp4 (grayscale luma = alpha, the
                                   clip's fps) or a directory for a PNG sequence. Stills: PATH.png.
  cutout  IN --dest PATH           transparent subject: VP9 WebM with alpha for video, RGBA PNG for stills.
                                   Uses --matte M when given, else makes one.
  blur-bg IN --strength N --dest PATH.mp4
                                   one clip outside a composition: matte + gaussian-blurred background
                                   composited with ffmpeg, audio copied. N is the blur sigma in pixels at
                                   the clip's resolution (20 soft at 1080p, 40 heavy).

Engines (--engine; pass config vid.matte_engine, where `local` means rembg):
  rembg        default (also `local`). Frames are extracted with ffmpeg at the clip's fps and matted one by one.
               The first run downloads the model to ~/.u2net (u2net_human_seg is about 170 MB); say so
               before running. CPU speed is roughly 1-3 frames/s at 1080p. --smooth 3 averages the
               matte over 3 frames when edges flicker (costs a slight lag on fast motion).
  hyperframes  local. `npx hyperframes remove-background` (its first run downloads its own model).
  fal          paid fallback through fal.py run (bundled beside this script), so FAL_KEY, the project
               gate and budget apply; pass --project to log the cost against the edit stage.
               Endpoint hint, found 2026-10-28 with `fal.py models --q "video background removal"`:
               bria/video/background-removal/v3 (default here, transparent VP9 WebM), also
               veed/video-background-removal and fal-ai/birefnet/v2/video. Endpoints change: check
               `fal.py schema <endpoint>` and override with --endpoint and --fal-args @file (a JSON
               object merged over the defaults; @file because PowerShell strips quotes from inline
               JSON). The fal record and alpha video are kept beside --dest.

Output: one JSON object on stdout; progress on stderr; errors as JSON on stderr with exit 2.
A fal call blocked by the gate or budget exits 1 with fal.py's reasons.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_OUT_EXTS = {".mp4", ".mov", ".mkv"}
DEFAULT_ENDPOINT = "bria/video/background-removal/v3"
DEFAULT_MODEL = "u2net_human_seg"
FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]


class Fail(Exception):
    pass


class Blocked(Exception):
    def __init__(self, payload: dict):
        self.payload = payload


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))
    sys.exit(code)


def progress(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ---------- pure command builders (tested) ----------

def probe_cmd(src: Path) -> list[str]:
    return ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(src)]


def parse_probe(data: dict) -> dict:
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not video:
        raise Fail("no video stream")
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
    if rate in ("0/0", "0/1"):
        rate = video.get("r_frame_rate") or "30/1"
    duration = float(video.get("duration") or data.get("format", {}).get("duration") or 0)
    return {"width": int(video["width"]), "height": int(video["height"]), "fps": fps_str(rate),
            "duration": round(duration, 3),
            "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", []))}


def fps_str(rate: str) -> str:
    """'30000/1001' -> '30000/1001', '25/1' -> '25'; rejects zero and garbage."""
    try:
        f = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        raise Fail(f"unreadable frame rate {rate!r}")
    if f <= 0:
        raise Fail(f"unreadable frame rate {rate!r}")
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def extract_frames_cmd(src: Path, frames_dir: Path, fps: str) -> list[str]:
    return FF + ["-i", str(src), "-vf", f"fps={fps}", "-q:v", "2", str(frames_dir / "%06d.jpg")]


def encode_matte_cmd(masks_dir: Path, fps: str, dest: Path, smooth: int = 1) -> list[str]:
    vf = "format=gray" + (f",tmix=frames={smooth}" if smooth > 1 else "") + ",format=yuv420p"
    return FF + ["-framerate", fps, "-i", str(masks_dir / "%06d.png"), "-vf", vf,
                 "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(dest)]


def alpha_extract_cmd(alpha_video: Path, dest: Path) -> list[str]:
    # ffmpeg's native VP9 decoder drops alpha; libvpx-vp9 keeps it.
    dec = ["-c:v", "libvpx-vp9"] if alpha_video.suffix.lower() == ".webm" else []
    if dest.suffix:
        tail = ["-vf", "alphaextract,format=yuv420p", "-c:v", "libx264", "-crf", "12", str(dest)]
    else:
        tail = ["-vf", "alphaextract,format=gray", str(dest / "%06d.png")]
    return FF + dec + ["-i", str(alpha_video)] + tail


def cutout_cmd(src: Path, matte: Path, dest: Path, width: int, height: int) -> list[str]:
    graph = f"[1:v]scale={width}:{height},format=gray[m];[0:v][m]alphamerge,format=yuva420p[v]"
    return FF + ["-i", str(src), "-i", str(matte), "-filter_complex", graph, "-map", "[v]",
                 "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30",
                 "-auto-alt-ref", "0", "-an", str(dest)]


def blur_bg_cmd(src: Path, matte: Path, strength: float, dest: Path, width: int, height: int,
                has_audio: bool) -> list[str]:
    graph = (f"[0:v]split=2[fg][bgsrc];[bgsrc]gblur=sigma={strength:g}[bg];"
             f"[1:v]scale={width}:{height},format=gray[m];[fg][m]alphamerge[cut];"
             f"[bg][cut]overlay=format=auto,format=yuv420p[v]")
    cmd = FF + ["-i", str(src), "-i", str(matte), "-filter_complex", graph, "-map", "[v]"]
    if has_audio:
        cmd += ["-map", "0:a:0", "-c:a", "copy"]
    return cmd + ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-movflags", "+faststart",
                  "-shortest", str(dest)]


def hyperframes_cmd(npx: str, src: Path, dest: Path) -> list[str]:
    return [npx, "--yes", "hyperframes", "remove-background", str(src), "-o", str(dest), "--json"]


def fal_args(endpoint: str, src: Path, extra: dict | None = None) -> dict:
    args: dict = {"video_url": str(src)}
    if endpoint == DEFAULT_ENDPOINT:
        args.update({"background_color": "Transparent", "output_container_and_codec": "webm_vp9"})
    args.update(extra or {})
    return args


def fal_cmd(uv: str, endpoint: str, args_file: Path, units: float, out_dir: Path, name: str,
            project: Path | None) -> list[str]:
    cmd = [uv, "run", str(HERE / "fal.py"), "run", endpoint, "--args", f"@{args_file}",
           "--units", f"{units:g}", "--out", str(out_dir), "--name", name]
    if project:
        cmd += ["--project", str(project), "--stage", "edit"]
    return cmd


def read_fal_args(raw: str | None) -> dict | None:
    """--fal-args: @file (preferred) or inline JSON object."""
    if not raw:
        return None
    if raw.startswith("@"):
        src = Path(raw[1:])
        if not src.is_file():
            raise Fail(f"--fal-args file not found: {src}")
        raw = src.read_text(encoding="utf-8-sig")
    try:
        val = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Fail(f"--fal-args is not valid JSON ({exc}); write it to a file and pass --fal-args @file, "
                   "because PowerShell strips the quotes from inline JSON")
    if not isinstance(val, dict):
        raise Fail("--fal-args must be a JSON object")
    return val


def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ---------- runners ----------

def run(cmd: list[str], what: str) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise Fail(f"{cmd[0]} not found; install it (bikin-setup checks dependencies)")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-8:]
        raise Fail(f"{what} failed: {' | '.join(tail)}")
    return proc


def probe(src: Path) -> dict:
    proc = run(probe_cmd(src), "ffprobe")
    return parse_probe(json.loads(proc.stdout or "{}"))


def rembg_session(model: str):
    try:
        from rembg import new_session
    except ImportError:
        raise Fail("rembg is not installed; run this script with `uv run scripts/matte.py` "
                   "so its inline dependencies install")
    progress(f"loading rembg model {model} (first use downloads it to ~/.u2net)")
    return new_session(model)


def rembg_masks(frames_dir: Path, masks_dir: Path, model: str) -> int:
    from PIL import Image
    from rembg import remove
    session = rembg_session(model)
    frames = sorted(frames_dir.glob("*.jpg"))
    if not frames:
        raise Fail("ffmpeg extracted no frames")
    masks_dir.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(frames, 1):
        with Image.open(f) as im:
            remove(im, session=session, only_mask=True).convert("L").save(masks_dir / f"{f.stem}.png")
        if i == 1 or i % 25 == 0 or i == len(frames):
            progress(f"matte {i}/{len(frames)}")
    return len(frames)


def tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise Fail(f"{name} not found on PATH")
    return found


def alpha_video(a, src: Path, info: dict, work: Path) -> Path:
    """Video with an alpha channel from the hyperframes or fal engine."""
    if a.engine == "hyperframes":
        dest = work / "cutout.webm"
        progress("running npx hyperframes remove-background (first run downloads its model)")
        run(hyperframes_cmd(tool("npx"), src, dest), "hyperframes remove-background")
        return dest
    # Absolute paths: fal.py resolves relative ones under --project. The record and the paid
    # alpha video go beside --dest, so a failed download can be resumed and nothing is lost.
    out_dir = Path(a.dest).resolve().parent
    name = f"{src.stem}-bgremoval"
    args_file = out_dir / f"{name}.in.json"
    write_json_atomic(args_file, fal_args(a.endpoint, src.resolve(), read_fal_args(a.fal_args)))
    cmd = fal_cmd(tool("uv"), a.endpoint, args_file, max(info["duration"], 1), out_dir, name,
                  Path(a.project).resolve() if a.project else None)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.stderr:
        progress(proc.stderr.strip())
    try:
        res = json.loads(proc.stdout) if proc.stdout.strip() else {}
    except json.JSONDecodeError:
        res = {}
    if proc.returncode == 1 and res.get("blocked"):
        raise Blocked(res)
    if proc.returncode != 0 or not res.get("ok"):
        raise Fail(f"fal.py run failed: {res or proc.stderr.strip()[-400:]}")
    files = [Path(f) for f in res.get("files", []) if Path(f).suffix.lower() in {".webm", ".mov", ".mkv", ".mp4"}]
    if not files:
        raise Fail(f"fal result has no video file: {res.get('files')}")
    return files[0]


def make_matte(a, src: Path, info: dict, dest: Path, work: Path) -> dict:
    if a.engine == "rembg":
        frames, masks = work / "frames", work / "masks"
        frames.mkdir(parents=True, exist_ok=True)
        progress(f"extracting frames at {info['fps']} fps")
        run(extract_frames_cmd(src, frames, info["fps"]), "frame extraction")
        n = rembg_masks(frames, masks, a.model)
        if dest.suffix:
            run(encode_matte_cmd(masks, info["fps"], dest, a.smooth), "matte encode")
        else:
            dest.mkdir(parents=True, exist_ok=True)
            for m in sorted(masks.glob("*.png")):
                shutil.move(str(m), dest / m.name)
        return {"frames": n}
    alpha = alpha_video(a, src, info, work)
    if not dest.suffix:
        dest.mkdir(parents=True, exist_ok=True)
    run(alpha_extract_cmd(alpha, dest), "alpha extraction")
    return {"alpha_source": str(alpha)}


def still_matte(a, src: Path, dest: Path, cutout: bool) -> dict:
    if a.engine == "fal":
        raise Fail("the fal engine here is for video; use --engine rembg or hyperframes on stills")
    if dest.suffix.lower() != ".png":
        raise Fail("stills write a .png --dest")
    if a.engine == "hyperframes":
        tmp = dest if cutout else dest.with_name(dest.stem + ".cutout.png")
        run(hyperframes_cmd(tool("npx"), src, tmp), "hyperframes remove-background")
        if not cutout:
            from PIL import Image
            with Image.open(tmp) as im:
                im.getchannel("A").save(dest)
            tmp.unlink(missing_ok=True)
        return {}
    from PIL import Image
    from rembg import remove
    session = rembg_session(a.model)
    with Image.open(src) as im:
        res = remove(im, session=session, only_mask=not cutout)
        (res if cutout else res.convert("L")).save(dest)
    return {}


def prepare(a) -> tuple[Path, Path]:
    src, dest = Path(a.input), Path(a.dest)
    if not src.is_file():
        raise Fail(f"input not found: {src}")
    if dest.resolve() == src.resolve():
        raise Fail("--dest must differ from the input; footage/source is never modified")
    dest.parent.mkdir(parents=True, exist_ok=True)
    return src, dest


def cmd_matte(a) -> dict:
    src, dest = prepare(a)
    if src.suffix.lower() in IMAGE_EXTS:
        still_matte(a, src, dest, cutout=False)
        return {"ok": True, "engine": a.engine, "matte": str(dest), "kind": "still"}
    if dest.suffix and dest.suffix.lower() not in VIDEO_OUT_EXTS:
        raise Fail("video mattes write .mp4/.mov/.mkv, or a directory for a PNG sequence")
    info = probe(src)
    with tempfile.TemporaryDirectory(prefix="paw-matte-", dir=a.work) as tmp:
        extra = make_matte(a, src, info, dest, Path(tmp))
    return {"ok": True, "engine": a.engine, "matte": str(dest), "kind": "video" if dest.suffix else "png-sequence",
            "fps": info["fps"], "size": [info["width"], info["height"]], **extra}


def cmd_cutout(a) -> dict:
    src, dest = prepare(a)
    if src.suffix.lower() in IMAGE_EXTS:
        still_matte(a, src, dest, cutout=True)
        return {"ok": True, "engine": a.engine, "cutout": str(dest), "kind": "still"}
    if dest.suffix.lower() != ".webm":
        raise Fail("video cutouts write a .webm --dest (VP9 with alpha)")
    info = probe(src)
    with tempfile.TemporaryDirectory(prefix="paw-cutout-", dir=a.work) as tmp:
        work = Path(tmp)
        if a.matte:
            matte = Path(a.matte)
        elif a.engine == "hyperframes":
            shutil.copyfile(alpha_video(a, src, info, work), dest)
            return {"ok": True, "engine": a.engine, "cutout": str(dest), "kind": "video"}
        else:
            matte = work / "matte.mp4"
            make_matte(a, src, info, matte, work)
        run(cutout_cmd(src, matte, dest, info["width"], info["height"]), "cutout encode")
    return {"ok": True, "engine": a.engine, "cutout": str(dest), "kind": "video", "fps": info["fps"]}


def cmd_blur_bg(a) -> dict:
    src, dest = prepare(a)
    if src.suffix.lower() in IMAGE_EXTS:
        raise Fail("blur-bg takes a video clip; for stills use cutout and blur the plate in the composition")
    if dest.suffix.lower() not in {".mp4", ".mov"}:
        raise Fail("blur-bg writes an .mp4 or .mov --dest")
    if a.strength <= 0:
        raise Fail("--strength must be positive (gaussian sigma in pixels)")
    info = probe(src)
    with tempfile.TemporaryDirectory(prefix="paw-blurbg-", dir=a.work) as tmp:
        work = Path(tmp)
        matte = Path(a.matte) if a.matte else work / "matte.mp4"
        if not a.matte:
            make_matte(a, src, info, matte, work)
        run(blur_bg_cmd(src, matte, a.strength, dest, info["width"], info["height"], info["has_audio"]),
            "blur-bg composite")
    return {"ok": True, "engine": a.engine, "output": str(dest), "strength": a.strength,
            "matte": str(a.matte) if a.matte else None}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, helptext in (("matte", "alpha matte of the subject"), ("cutout", "transparent subject layer"),
                           ("blur-bg", "single clip: subject sharp over a blurred background")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("input")
        s.add_argument("--dest", required=True)
        s.add_argument("--engine", choices=["local", "rembg", "hyperframes", "fal"], default="rembg",
                       help="config vid.matte_engine; local = rembg")
        s.add_argument("--model", default=DEFAULT_MODEL,
                       help="rembg model: u2net_human_seg (people), isnet-general-use (objects), birefnet-portrait (slower, finer hair)")
        s.add_argument("--smooth", type=int, default=1, help="rembg: average the matte over N frames (3 when edges flicker)")
        s.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="fal engine endpoint")
        s.add_argument("--fal-args", help="fal engine: @file (or JSON) merged over the default arguments")
        s.add_argument("--project", help="fal engine: project folder, so the edit gate, budget and cost log apply")
        s.add_argument("--work", help="scratch directory for frames (default: system temp)")
        if name != "matte":
            s.add_argument("--matte", help="reuse an existing matte video instead of making one")
        if name == "blur-bg":
            s.add_argument("--strength", type=float, default=20.0, help="gaussian sigma in pixels")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    if a.engine == "local":
        a.engine = "rembg"
    try:
        if a.work:
            Path(a.work).mkdir(parents=True, exist_ok=True)
        out({"matte": cmd_matte, "cutout": cmd_cutout, "blur-bg": cmd_blur_bg}[a.cmd](a))
    except Blocked as b:
        out(b.payload, 1)
    except Fail as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "blocked"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
