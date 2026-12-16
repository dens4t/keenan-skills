#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""kie.ai client for bikinmotion: run a market model, wait, download; upload files.

Auth: KIE_API_KEY in the environment. kie.ai publishes no price API, so with --project a
call takes --estimate-usd, the price from the model's page (one credit is about $0.005);
the gate for --stage, the hard gate for a video model whatever --stage says, the budget (a
paid call with no budget is refused) and the cost log then work as with fal.py. A generate
take passes `--shot ID` instead: model and estimate come from previz/quote.json, the take is
named take-NN under shots/ID, and a take past the planned number needs `--extra-take --reason`.
Run inside a project folder without --project, it refuses. When the finished task reports
creditsConsumed, that amount is logged instead of the estimate.

Models and their input fields live on https://kie.ai (the model page shows the `input`
JSON). Local file paths in --args are uploaded first (base64 upload; the link lives 24 hours)
and replaced with the returned URL. Outputs are downloaded at once; the raw task record is
kept beside them and in {project}/kie/.

Subcommands:
  upload FILE [FILE ...]
  run    MODEL --args @file.json [--estimate-usd X | --shot ID [--extra-take --reason R]]
         [--project DIR --stage S] [--out DIR] [--name BASE] [--timeout 1800]
  result TASK_ID [--model M] [--args @file] [--estimate-usd X] [--project DIR --stage S]
         [--out DIR] [--name BASE] [--cost-logged]

Exit codes: 0 ok; 1 blocked by gate or budget, or timed out (resume command in the output);
2 error, including a failed download after a paid task (resume command in the output).
Write --args to a file and pass @file: PowerShell strips the quotes from inline JSON.
With --project, relative paths in --out, --args @file and file-valued args resolve under the project.
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fal  # noqa: E402  (bundled beside this script: shared download and path helpers)
import production  # noqa: E402

API = "https://api.kie.ai/api/v1/jobs"
UPLOAD = "https://api.kie.ai/api/file-base64-upload"
USD_PER_CREDIT = 0.005
Fail = fal.Fail
out, progress = fal.out, fal.progress


def key() -> str:
    k = os.environ.get("KIE_API_KEY")
    if not k:
        raise Fail("KIE_API_KEY is not set. Get a key at https://kie.ai/api-key and set it in your shell "
                   "(PowerShell: $env:KIE_API_KEY='...'; bash: export KIE_API_KEY=...).")
    return k


def call(method: str, url: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key()}", "Content-Type": "application/json",
                                          "Accept": "application/json", "User-Agent": "pawvid-kie/1"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise Fail(f"kie.ai {method} {url} failed: HTTP {exc.code} {exc.read().decode(errors='replace')[:400]}")
    except urllib.error.URLError as exc:
        raise Fail(f"kie.ai unreachable: {exc.reason}")
    if res.get("code") != 200:
        raise Fail(f"kie.ai {res.get('code')}: {res.get('msg')}")
    return res.get("data") or {}


def upload_file(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    payload = f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    data = call("POST", UPLOAD, {"base64Data": payload, "uploadPath": "pawvid", "fileName": path.name})
    url = data.get("downloadUrl") or data.get("fileUrl")
    if not url:
        raise Fail(f"upload of {path.name} returned no URL: {json.dumps(data)[:300]}")
    return url


def _upload_local(args: dict, project: Path | None) -> dict:
    def walk(v):
        if isinstance(v, str) and not v.startswith(("http://", "https://", "data:")) and len(v) < 1024:
            p = fal._resolve_path(v, project)
            if p.suffix and p.is_file():
                progress(f"uploading {p.name}")
                return upload_file(p)
            return v
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v
    return walk(args)


def cmd_upload(a) -> None:
    urls = {}
    for f in a.files:
        p = Path(f)
        if not p.is_file():
            raise Fail(f"no such file: {f}")
        urls[f] = upload_file(p)
    out({"ok": True, "urls": urls})


def _blocked(a, est, reasons: list[str]) -> None:
    out({"ok": False, "blocked": True, "model": a.model, "stage": a.stage, "estimate_usd": est,
         "reasons": reasons}, 1)


def _preflight(a) -> tuple[Path | None, float | None]:
    project = Path(a.project) if a.project else None
    inside = production.outside_project_reasons(project, Path.cwd(), Path(a.out) if a.out else None)
    if inside:
        _blocked(a, None, inside)
    if project and not a.stage:
        raise Fail("--project needs --stage so the gate and cost log are correct")
    reasons = []
    est = round(a.estimate_usd, 4) if a.estimate_usd is not None else None
    if a.shot:
        if project is None:
            raise Fail("--shot needs --project: the take plan is the project's quote")
        plan = production.shot_plan(project, a.shot)
        if plan["endpoint"] != a.model:
            raise Fail(f"the quote plans {plan['endpoint']} for {a.shot}, not {a.model}; rebuild the quote to change it")
        if a.estimate_usd is not None:
            raise Fail("--shot takes the estimate from the quote; drop --estimate-usd")
        if plan["estimate_usd"] is None:
            raise Fail(f"the quote has no price for {a.shot}; rebuild it with `quote.py build --record`")
        est, a.name, a.out = plan["estimate_usd"], a.name or plan["next_take"], a.out or plan["out"]
        reasons = production.take_reasons(plan, a.extra_take, a.reason)
    if project:
        reasons += production.call_gate(project, a.stage, est, production.is_video_endpoint(a.model))
        if est is None:
            reasons.append("kie.ai has no price API; pass --estimate-usd with the price from the model page "
                           "(credits × $0.005) so the budget can be checked")
        if reasons:
            _blocked(a, est, reasons)
    return project, est


def _out_dir(a, project: Path | None) -> Path:
    if a.out:
        p = Path(a.out)
        return project / p if project is not None and not p.is_absolute() else p
    return project / "kie" if project is not None else Path.cwd()


def _base(a, model: str) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return a.name or f"{fal._slug(model.split('/')[-1])}-{stamp}"


def _resume_hint(a, task_id: str, model: str, out_dir: Path, base: str, est, cost_logged: bool) -> str:
    hint = [f"kie.py result {task_id} --model {model}"]
    args_file = out_dir / f"{base}.args.json"
    if args_file.is_file():
        hint.append(f'--args "@{args_file}"')
    for flag, val in (("--project", a.project), ("--stage", a.stage), ("--out", str(out_dir)),
                      ("--name", base), ("--estimate-usd", est)):
        if val is not None:
            hint.append(f'{flag} "{val}"')
    if cost_logged:
        hint.append("--cost-logged")
    return " ".join(hint)


def _urls(record: dict) -> list[str]:
    raw = record.get("resultJson")
    parsed = json.loads(raw) if isinstance(raw, str) and raw.strip() else (record.get("response") or {})
    urls = list(parsed.get("resultUrls") or [])
    if parsed.get("lastFrameUrl"):
        urls.append(parsed["lastFrameUrl"])
    return urls


def _finish(a, project, est, model: str, task_id: str, record: dict, args: dict | None, out_dir: Path,
            base: str, cost_logged: bool) -> None:
    credits = record.get("creditsConsumed")
    usd = round(float(credits) * USD_PER_CREDIT, 4) if isinstance(credits, (int, float)) else est
    spent = None
    if project and usd is not None and not cost_logged:
        note = f"{credits} credits" if credits is not None else "estimate from model page"
        if getattr(a, "extra_take", False):
            note += f"; extra take: {a.reason}"
        spent = production.log_cost(project, a.stage, f"kie:{model}", usd, None, task_id, note=note)
        cost_logged = True
    try:
        saved = fal._download(_urls(record), out_dir, base)
    except Exception as exc:  # the task is paid for; never make the user pay twice to get the files
        out({"ok": False, "download_failed": True, "model": model, "task_id": task_id, "error": str(exc),
             "cost_logged": cost_logged, "resume": _resume_hint(a, task_id, model, out_dir, base, est, cost_logged)},
            2)
    rec = {"provider": "kie", "endpoint": model, "task_id": task_id, "args": args, "estimate_usd": est,
           "credits": credits, "usd": usd, "files": saved, "result": record}
    sidecar = out_dir / f"{base}.json"
    fal._write_json(sidecar, rec)
    if project and sidecar.parent.resolve() != (project / "kie").resolve():
        fal._write_json(project / "kie" / f"{base}-{fal._slug(model)}.json", rec)
    out({"ok": True, "model": model, "task_id": task_id, "files": saved, "record": str(sidecar), "usd": usd,
         "credits": credits, "spent_usd": spent})


def cmd_run(a) -> None:
    key()
    project, est = _preflight(a)
    out_dir, base = _out_dir(a, project), _base(a, a.model)
    args = _upload_local(fal._args(a.args, project), project)
    fal._write_json(out_dir / f"{base}.args.json", args)
    data = call("POST", f"{API}/createTask", {"model": a.model, "input": args})
    task_id = data.get("taskId")
    if not task_id:
        raise Fail(f"createTask returned no taskId: {json.dumps(data)[:300]}")
    progress(f"submitted {a.model} task_id={task_id}" + (f" (~${est:.2f})" if est is not None else ""))
    deadline = time.time() + a.timeout
    last = None
    while True:
        rec = call("GET", f"{API}/recordInfo?taskId={task_id}")
        state = rec.get("state")
        if state != last:
            progress(f"{state}" + (f" {rec.get('progress')}" if rec.get("progress") else ""))
            last = state
        if state == "success":
            break
        if state == "fail":
            raise Fail(f"{a.model} task {task_id} failed: {rec.get('failCode')} {rec.get('failMsg')} "
                       "(failed tasks are not charged)")
        if time.time() > deadline:
            out({"ok": False, "timeout": True, "model": a.model, "task_id": task_id,
                 "resume": _resume_hint(a, task_id, a.model, out_dir, base, est, False)}, 1)
        time.sleep(4)
    _finish(a, project, est, a.model, task_id, rec, args, out_dir, base, cost_logged=False)


def cmd_result(a) -> None:
    key()
    project = Path(a.project) if a.project else None
    if project and not a.stage:
        raise Fail("--project needs --stage so the cost lands on the right stage")
    est = round(a.estimate_usd, 4) if a.estimate_usd is not None else None
    rec = call("GET", f"{API}/recordInfo?taskId={a.task_id}")
    if rec.get("state") != "success":
        out({"ok": False, "state": rec.get("state"), "task_id": a.task_id, "fail": rec.get("failMsg")}, 1)
    model = a.model or rec.get("model") or "unknown"
    _finish(a, project, est, model, a.task_id, rec, fal._args(a.args, project) if a.args else None,
            _out_dir(a, project), _base(a, model), cost_logged=a.cost_logged)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("upload", help="upload local files; prints their URLs (valid 24 h)")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_upload)
    for name, fn in (("run", cmd_run), ("result", cmd_result)):
        s = sub.add_parser(name, help="create a task, wait, download" if name == "run" else "download a finished task")
        if name == "run":
            s.add_argument("model", help="market model id, e.g. google/nano-banana")
            s.add_argument("--args", required=True, help="@file.json (preferred) or a JSON object; local file "
                                                         "paths, cwd- or project-relative, are uploaded")
            s.add_argument("--timeout", type=int, default=1800)
            s.add_argument("--shot", help="a generate take: model and estimate come from the quote's row")
            s.add_argument("--extra-take", action="store_true", help="a take past the quote's planned number")
            s.add_argument("--reason", help="why the extra take is needed; kept in the cost log")
        else:
            s.add_argument("task_id")
            s.add_argument("--model", help="the model the task ran (default: from the task record)")
            s.add_argument("--args", help="the @file originally sent, to keep in the record")
            s.add_argument("--cost-logged", action="store_true",
                           help="the cost was already logged (set by the resume hint after a failed download)")
        s.add_argument("--estimate-usd", type=float, help="price from the model page; required with --project")
        s.add_argument("--project")
        s.add_argument("--stage", choices=production.STAGES)
        s.add_argument("--out", help="output folder; relative paths are under --project when given")
        s.add_argument("--name")
        s.set_defaults(fn=fn)
    return p


def main(argv=None) -> None:
    p = parser()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    a = p.parse_args(argv)
    try:
        a.fn(a)
    except (Fail, production.Fail) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:  # exit 1 means "blocked"; an unexpected failure must not look like one
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
