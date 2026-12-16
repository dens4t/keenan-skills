#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Saves a stock video or photo the user picked into a bikinmotion project.

The bikinmotion MCP opens the stock footage and photo library to the Full plan: `search_stock` finds videos or
photos and `get_stock` returns one with a download link on bikinmotion.id that works for 15 minutes. `save` takes
that get_stock result, downloads the file (or takes one you already downloaded with --media), checks it is the
kind the result names, and writes it unchanged:

    {project}/assets/stock/<kind>-<id>.<mp4|jpg|png>   the file, used locally (never fetched mid-render)
    {project}/assets/stock/stock.json                   one entry per saved item: what it shows and who shot it

Subcommands:
  save --project P [--file F] [--media M]
               store one get_stock result (stdin, or F): the whole tool result or its structuredContent

Output: one JSON object on stdout. Errors: JSON on stderr, exit 2 (a result that is not `ready`, a link that is
not bikinmotion's, or a file that is not the kind the result names).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ID_RE = re.compile(r"^\d{1,20}$")
STOCK_DIR = "assets/stock"
INDEX = f"{STOCK_DIR}/stock.json"
LINK_PREFIX = "https://bikinmotion.id/app/stock/"
LOCAL_HOSTS = ("localhost", "127.0.0.1")
# per kind: the download cap, what the server sends, the extensions the file may be, and where it goes next
KINDS = {
    "video": {"max_bytes": 200 * 1024 * 1024, "accept": "video/mp4", "exts": ("mp4",),
              "next": "copy {path} into the composition's assets/footage/ and place it like footage, as a lane 0 shot "
                      "or lane 1 b-roll; run `footage.py probe` on it first"},
    "photo": {"max_bytes": 25 * 1024 * 1024, "accept": "image/jpeg, image/png", "exts": ("jpg", "png"),
              "next": "copy {path} into the composition's assets/ and place it as a still or a plate"},
}


class Fail(Exception):
    pass


def skills_version() -> str:
    try:
        return (HERE.parent / "SKILLS_VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def parse_result(raw: str) -> dict:
    """The get_stock result: its item (a known kind and a digit id) and its download link."""
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise Fail(f"not get_stock JSON: {exc}")
    if isinstance(data, dict) and "structuredContent" in data:
        data = data["structuredContent"]
    if not isinstance(data, dict) or "status" not in data:
        raise Fail("that is not a get_stock result (it needs status, item and download_url)")
    if data["status"] != "ready":
        raise Fail(f"get_stock answered {data['status']}: {data.get('next', '')}".strip())
    item = data.get("item")
    if not isinstance(item, dict) or item.get("kind") not in KINDS or not isinstance(item.get("id"), str) or not ID_RE.match(item["id"]):
        raise Fail("the get_stock result has no valid item kind and id")
    return data


def allowed_link(url: object) -> bool:
    if not isinstance(url, str):
        return False
    if url.startswith(LINK_PREFIX):
        return True
    u = urllib.parse.urlparse(url)  # local dev of the app
    return u.scheme == "http" and u.hostname in LOCAL_HOSTS and u.path.startswith("/app/stock/")


def download(url: object, kind: str) -> bytes:
    if not allowed_link(url):
        raise Fail("download_url is not a bikinmotion stock link; call get_stock again")
    cap = KINDS[kind]["max_bytes"]
    req = urllib.request.Request(url, headers={"User-Agent": f"bikinmotion-skills/{skills_version()}", "Accept": KINDS[kind]["accept"]})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            body = res.read(cap + 1)
    except urllib.error.HTTPError as exc:
        hint = {404: "the link expired or the account is not on the Full plan; call get_stock again",
                429: "this item was downloaded too often; wait 15 minutes"}.get(exc.code, "try again in a few seconds")
        raise Fail(f"download failed with HTTP {exc.code}: {hint}")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise Fail(f"download failed: {exc}")
    if len(body) > cap:
        raise Fail(f"the file is over {cap // (1024 * 1024)} MB")
    return body


def media_ext(body: bytes) -> str | None:
    """The file type from its first bytes: an MP4 (ISO base media), a JPEG or a PNG."""
    if body[4:8] == b"ftyp":
        return "mp4"
    if body[:3] == b"\xff\xd8\xff":
        return "jpg"
    if body[:4] == b"\x89PNG":
        return "png"
    return None


def upsert(proj: Path, entry: dict) -> None:
    index = proj / INDEX
    try:
        items = json.loads(index.read_text(encoding="utf-8"))
    except FileNotFoundError:
        items = []
    except ValueError as exc:
        raise Fail(f"{INDEX} is not valid JSON: {exc}")
    if not isinstance(items, list):
        raise Fail(f"{INDEX} is not a list")
    items = [i for i in items if not (isinstance(i, dict) and i.get("id") == entry["id"])] + [entry]
    index.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def save(proj: Path, raw: str, media: Path | None = None) -> dict:
    if not proj.is_dir():
        raise Fail(f"project folder {proj} does not exist")
    result = parse_result(raw)
    item = result["item"]
    kind = item["kind"]
    body = media.read_bytes() if media else download(result.get("download_url"), kind)
    if len(body) > KINDS[kind]["max_bytes"]:
        raise Fail(f"the file is over {KINDS[kind]['max_bytes'] // (1024 * 1024)} MB")
    ext = media_ext(body)
    if ext not in KINDS[kind]["exts"]:
        raise Fail(f"the file is not a {kind} as bikinmotion serves it; call get_stock again and save from its download_url")
    key = f"{kind}-{item['id']}"
    rel = f"{STOCK_DIR}/{key}.{ext}"
    out = proj / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(body)
    file = item.get("file") if isinstance(item.get("file"), dict) else {}
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    text = lambda v: v if isinstance(v, str) else ""
    entry = {"id": key, "kind": kind, "path": rel, "description": text(item.get("description")), "by": text(item.get("by")),
             "width": num(file.get("width")) or num(item.get("width")), "height": num(file.get("height")) or num(item.get("height")),
             "seconds": num(item.get("seconds")) if kind == "video" else None}
    upsert(proj, entry)
    credit = f"; credit {entry['by']} when the user publishes credits" if entry["by"] else ""
    return {"ok": True, **entry, "bytes": len(body), "next": KINDS[kind]["next"].format(path=rel) + credit}


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="stock.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save", help="save one get_stock result into the project")
    s.add_argument("--project", required=True)
    s.add_argument("--file", help="the get_stock JSON (default: stdin)")
    s.add_argument("--media", help="a file already downloaded from the result's download_url, instead of downloading it")
    a = p.parse_args(argv)
    try:
        raw = Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read()
        res = save(Path(a.project).resolve(), raw, Path(a.media) if a.media else None)
    except (Fail, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
