#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Uploads reference images and saves generated ones, for projects whose manifest sets
`providers.image: bikinmotion` (images paid with the account's bikinmotion credits; no API key).

The bikinmotion MCP tools do the account work: `get_credits` shows the balance and the per-image
cost, `create_upload` returns a one-use PUT link, `generate_image` spends the credits and returns a
job, and `get_image` reports the finished image. This script only moves bytes: `upload` PUTs a
reference file to a create_upload link; `save` reads one get_image reply on stdin (the whole tool
result or its structuredContent), downloads `download_url` and writes:

    --out PATH.png          the image
    <stem>.json beside it   provider, job_id, credits_charged, width, height, at, plus prompt and
                            refs when the reply carries them

With --project DIR --stage S the stage gate is checked first and the credits the job reports are
logged to the project's costs (usd 0, request_id the job id, note "N credits"; the same job is not
logged twice). Run inside a project folder (the cwd or --out) without --project, it refuses.
An existing --out moves to candidates/ beside it, never overwritten.

Subcommands:
  upload FILE --url URL [--content-type image/png|image/jpeg|image/webp]
  save --out PATH [--project DIR --stage S]

Exit codes: 0 ok; 1 blocked by the gate or the job is not ready; 2 error.
Output: one JSON object on stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import production  # noqa: E402  (bundled beside this script)

HERE = Path(__file__).resolve().parent
HOST = "https://bikinmotion.id"
LOCAL_HOSTS = ("localhost", "127.0.0.1")
MAX_UPLOAD = 10 * 1024 * 1024  # create_upload refuses more
MAX_IMAGE = 25 * 1024 * 1024
CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
ENDPOINT = "bikinmotion:image"


class Fail(Exception):
    pass


def out(obj: dict, code: int = 0) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False), flush=True)
    sys.exit(code)


def skills_version() -> str:
    try:
        return (HERE.parent / "SKILLS_VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def _resolve(path: str, project: Path | None) -> Path:
    p = Path(path)
    if not p.is_absolute() and project is not None:
        return project / p
    return p


def allowed_link(url: object, kind: str) -> bool:
    """A bikinmotion signed link of `kind` (upload or image), or the same path on a local dev app."""
    if not isinstance(url, str):
        return False
    if url.startswith(f"{HOST}/app/{kind}/"):
        return True
    u = urllib.parse.urlparse(url)
    return u.scheme == "http" and u.hostname in LOCAL_HOSTS and u.path.startswith(f"/app/{kind}/")


def parse_result(raw: str) -> dict:
    """The get_image result, unwrapped from a tool-result envelope: status, and a link when ready."""
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise Fail(f"not get_image JSON: {exc}")
    if isinstance(data, dict) and "structuredContent" in data:
        data = data["structuredContent"]
    if not isinstance(data, dict) or "status" not in data:
        raise Fail("that is not a get_image result (it needs status and, when ready, download_url)")
    return data


def download(url: object) -> bytes:
    if not allowed_link(url, "image"):
        raise Fail("download_url is not a bikinmotion image link; call get_image again")
    req = urllib.request.Request(url, headers={"User-Agent": f"bikinmotion-skills/{skills_version()}",
                                             "Accept": "image/png"})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            body = res.read(MAX_IMAGE + 1)
    except urllib.error.HTTPError as exc:
        hint = {404: "the link expired; call get_image again for a fresh one"}.get(
            exc.code, "try again in a few seconds")
        raise Fail(f"download failed with HTTP {exc.code}: {hint}")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise Fail(f"download failed: {exc}")
    if len(body) > MAX_IMAGE:
        raise Fail(f"the file is over {MAX_IMAGE // (1024 * 1024)} MB")
    if body[:4] != b"\x89PNG":
        raise Fail("the download is not a PNG as bikinmotion serves it; call get_image again")
    return body


def upload(path: Path, url: object, content_type: str | None) -> dict:
    if not path.is_file():
        raise Fail(f"not found: {path}")
    body = path.read_bytes()
    if len(body) > MAX_UPLOAD:
        raise Fail(f"{path.name} is over {MAX_UPLOAD // (1024 * 1024)} MB, the upload cap")
    ctype = content_type or CONTENT_TYPES.get(path.suffix.lower())
    if ctype not in CONTENT_TYPES.values():
        raise Fail("content type must be image/png, image/jpeg or image/webp; pass --content-type")
    if not allowed_link(url, "upload"):
        raise Fail("--url is not a bikinmotion upload link; call create_upload again")
    req = urllib.request.Request(url, data=body, method="PUT",
                                 headers={"User-Agent": f"bikinmotion-skills/{skills_version()}",
                                          "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            status = res.status
    except urllib.error.HTTPError as exc:
        hint = {404: "the link expired or was already used; call create_upload again",
                403: "the link was refused; call create_upload again",
                413: "the file is too big for this link"}.get(exc.code, "try again in a few seconds")
        raise Fail(f"upload failed with HTTP {exc.code}: {hint}")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise Fail(f"upload failed: {exc}")
    return {"ok": True, "file": str(path), "bytes": len(body), "status": status,
            "next": "pass this upload's id from create_upload in generate_image's refs"}


def _gate(project: Path | None, stage: str | None, *starts: Path | None) -> None:
    inside = production.outside_project_reasons(project, Path.cwd(), *starts)
    if inside:
        out({"ok": False, "blocked": True, "stage": stage, "reasons": inside}, 1)
    if project is None:
        return
    if not stage:
        raise Fail("--project needs --stage so the gate is checked")
    reasons = production.stage_gate(project, stage)
    if reasons:
        out({"ok": False, "blocked": True, "stage": stage, "reasons": reasons}, 1)


def save(result: dict, dest: Path, project: Path | None, stage: str | None) -> dict:
    body = download(result.get("download_url"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        cand = dest.parent / "candidates"
        cand.mkdir(exist_ok=True)
        shutil.move(str(dest), cand / f"{dest.stem}-{datetime.now().strftime('%Y%m%d-%H%M%S')}{dest.suffix}")
    dest.write_bytes(body)
    record = {"provider": "bikinmotion", "job_id": result.get("job_id"),
              "credits_charged": result.get("credits_charged"), "width": result.get("width"),
              "height": result.get("height"),
              "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "file": str(dest)}
    for key in ("prompt", "refs"):
        if result.get(key) is not None:
            record[key] = result[key]
    sidecar = dest.with_suffix(".json")
    tmp = sidecar.with_name(f".{sidecar.name}.tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, sidecar)
    res = {"ok": True, "file": str(dest), "record": str(sidecar), "bytes": len(body),
           "job_id": record["job_id"], "credits_charged": record["credits_charged"],
           "balance": result.get("balance")}
    credits = record["credits_charged"]
    if (project is not None and isinstance(credits, (int, float)) and not isinstance(credits, bool)
            and credits > 0):
        data = production.load(project)
        if not any(c.get("request_id") == record["job_id"] for c in data.get("costs", [])):
            production.log_cost(project, stage, ENDPOINT, 0, request_id=record["job_id"],
                                note=f"{credits:g} credits")
            res["cost_logged"] = f"{credits:g} credits"
    return res


def cmd_upload(a) -> None:
    out(upload(Path(a.file), a.url, a.content_type))


def cmd_save(a) -> None:
    project = Path(a.project) if a.project else None
    dest = _resolve(a.out, project)
    _gate(project, a.stage, dest.parent)
    result = parse_result(sys.stdin.read())
    if result.get("status") != "ready":
        out({"ok": False, "status": result.get("status"), "job_id": result.get("job_id"),
             "next": result.get("next") or "poll get_image again until the job is ready"}, 1)
    out(save(result, dest, project, a.stage))


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("upload", help="PUT a reference image to a create_upload link")
    s.add_argument("file")
    s.add_argument("--url", required=True)
    s.add_argument("--content-type", dest="content_type", choices=sorted(set(CONTENT_TYPES.values())))
    s.set_defaults(fn=cmd_upload)
    s = sub.add_parser("save", help="save a ready get_image result (JSON on stdin) to --out")
    s.add_argument("--out", required=True)
    s.add_argument("--project")
    s.add_argument("--stage", choices=production.STAGES)
    s.set_defaults(fn=cmd_save)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except (Fail, production.Fail) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means blocked; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
