#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Saves a 3D model the user picked into a bikinmotion project.

The bikinmotion MCP opens the 3D model library to the Full plan: `search_models` finds low-poly GLB models and
`get_model` returns one with a download link on bikinmotion.id that works for 15 minutes. `save` takes that
get_model result, downloads the file (or takes one you already downloaded with --glb), checks it is a GLB as
bikinmotion serves it (its `asset` block filled in), and writes it unchanged:

    {project}/assets/3d/<id>.glb   the model, loaded locally at render (never fetched mid-render)

Subcommands:
  save --project P [--file F] [--glb G]
               store one get_model result (stdin, or F): the whole tool result or its structuredContent

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2 (a result that is not `ready`, a link that is
not bikinmotion's, or a file that is not a GLB as bikinmotion serves it).
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MODELS_DIR = "assets/3d"
MAX_BYTES = 25 * 1024 * 1024
GLB_MAGIC, CHUNK_JSON = 0x46546C67, 0x4E4F534A
LINK_PREFIX = "https://bikinmotion.id/app/model/"
LOCAL_HOSTS = ("localhost", "127.0.0.1")


class Fail(Exception):
    pass


def skills_version() -> str:
    try:
        return (HERE.parent / "SKILLS_VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def parse_result(raw: str) -> dict:
    """The get_model result: its model (with a valid id) and its download link."""
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise Fail(f"not get_model JSON: {exc}")
    if isinstance(data, dict) and "structuredContent" in data:
        data = data["structuredContent"]
    if not isinstance(data, dict) or "status" not in data:
        raise Fail("that is not a get_model result (it needs status, model and download_url)")
    if data["status"] != "ready":
        raise Fail(f"get_model answered {data['status']}: {data.get('next', '')}".strip())
    model = data.get("model")
    if not isinstance(model, dict) or not isinstance(model.get("id"), str) or not ID_RE.match(model["id"]) or len(model["id"]) > 80:
        raise Fail("the get_model result has no valid model id")
    return data


def allowed_link(url: object) -> bool:
    if not isinstance(url, str):
        return False
    if url.startswith(LINK_PREFIX):
        return True
    u = urllib.parse.urlparse(url)  # local dev of the app
    return u.scheme == "http" and u.hostname in LOCAL_HOSTS and u.path.startswith("/app/model/")


def download(url: str) -> bytes:
    if not allowed_link(url):
        raise Fail("download_url is not a bikinmotion model link; call get_model again")
    req = urllib.request.Request(url, headers={"User-Agent": f"bikinmotion-skills/{skills_version()}", "Accept": "model/gltf-binary"})
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            body = res.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        hint = "the link expired or the account is not on the Full plan; call get_model again" if exc.code == 404 else "try again in a few seconds"
        raise Fail(f"download failed with HTTP {exc.code}: {hint}")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise Fail(f"download failed: {exc}")
    if len(body) > MAX_BYTES:
        raise Fail("the file is over 25 MB")
    return body


def glb_json(glb: bytes) -> tuple[dict, int]:
    """The JSON chunk of a GLB and where it ends; Fail when the bytes are not a GLB."""
    if len(glb) < 20:
        raise Fail("the file is not a GLB")
    magic, version, length = struct.unpack_from("<III", glb, 0)
    chunk_len, chunk_type = struct.unpack_from("<II", glb, 12)
    if magic != GLB_MAGIC or version != 2 or length != len(glb) or chunk_type != CHUNK_JSON or 20 + chunk_len > len(glb):
        raise Fail("the file is not a GLB")
    try:
        doc = json.loads(glb[20:20 + chunk_len].decode("utf-8").rstrip(" \t\r\n\0"))
    except (UnicodeDecodeError, ValueError):
        raise Fail("the file is not a GLB (its JSON chunk does not parse)")
    if not isinstance(doc, dict):
        raise Fail("the file is not a GLB")
    return doc, 20 + chunk_len


def save(proj: Path, raw: str, glb_file: Path | None = None) -> dict:
    if not proj.is_dir():
        raise Fail(f"project folder {proj} does not exist")
    result = parse_result(raw)
    model = result["model"]
    body = glb_file.read_bytes() if glb_file else download(result.get("download_url"))
    if len(body) > MAX_BYTES:
        raise Fail("the file is over 25 MB")
    doc, _ = glb_json(body)
    asset = doc.get("asset")
    # bikinmotion's route always fills it in, so a file without it did not come from there
    if not isinstance(asset, dict) or not isinstance(asset.get("copyright"), str) or not asset["copyright"].strip():
        raise Fail("the file is not a GLB as bikinmotion serves it; call get_model again and save from its download_url")
    rel = f"{MODELS_DIR}/{model['id']}.glb"
    out = proj / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(body)
    raw_clips = model.get("clips")
    clips = [c["name"] for c in raw_clips if isinstance(c, dict) and isinstance(c.get("name"), str)] if isinstance(raw_clips, list) else []
    return {"ok": True, "id": model["id"], "path": rel, "bytes": len(body), "clips": clips,
            "next": f"load {rel} from the project at render (local three.js, draw in hf-seek, no fetch mid-render)"}


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="models.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save", help="save one get_model result into the project")
    s.add_argument("--project", required=True)
    s.add_argument("--file", help="the get_model JSON (default: stdin)")
    s.add_argument("--glb", help="a GLB already downloaded from the result's download_url, instead of downloading it")
    a = p.parse_args(argv)
    try:
        raw = Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read()
        res = save(Path(a.project).resolve(), raw, Path(a.glb) if a.glb else None)
    except (Fail, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
