#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Check the machine dependencies of bikinmotion and print one JSON report.

Checks: Node >= 22, FFmpeg and ffprobe, the HyperFrames CLI (`npx --no -- hyperframes
--version`, never installs), the HyperFrames agent skills (including `media-use`, which
previz, edit and fx use for scratch TTS, grades and free sound effects), uv, the API keys
FAL_KEY, KIE_API_KEY and ELEVENLABS_API_KEY (presence only; values are never read into
the report), the Codex CLI (searched like `codex_image.py find`: --codex-path, $CODEX_PATH,
PATH, %LOCALAPPDATA%/OpenAI/Codex/bin/*/codex.exe), and the optional local extras
faster-whisper and rembg (probed with `uv run --with`, which may download them into the
uv cache; skip with --quick), the bikinmotion catalog scripts (`catalog.py status`; optional,
the catalog itself is read through the bikinmotion MCP tools), and earshot (optional,
Leonxlnx/earshot on PATH, whose critique the edit gate adds as an advisory mix check).

Which keys and tools are `required` follows --providers (image=, video=, voice=, sfx=, the
values production.py accepts): FAL_KEY when any capability is fal, KIE_API_KEY when any is
kie, ELEVENLABS_API_KEY when any is elevenlabs, codex when image is codex-cli. With the
free defaults (coded, coded, local, local) no key is required: HyperFrames, Node and
FFmpeg are the whole engine.

Each check reports `ok`, what was found (version, path), `required`, `needed_for`, and
`fix`: the exact command for this OS, or null when ok. The report never blocks setup;
the caller decides what to do with missing items.

Output: JSON on stdout, exit 0 whenever the check ran. Errors: JSON on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NODE_MIN = (22,)
# The skills heygen-com/hyperframes ships that the stage skills invoke by name.
HYPERFRAMES_SKILLS = ["hyperframes", "hyperframes-cli", "hyperframes-registry", "media-use"]
EXTRAS = {
    "faster_whisper": {"with": "faster-whisper", "module": "faster_whisper", "config": "transcription_engine",
                       "needed_for": "local transcription in bikin-edit (else transcription_engine: fal)"},
    "rembg": {"with": "rembg[cpu]", "module": "rembg", "config": "matte_engine",
              "needed_for": "local background removal in bikin-edit and bikin-fx (else matte_engine: fal)"},
}

_VERSION_RE = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+)*)")


# --- pure helpers (unit-tested) -------------------------------------------------------

def parse_version(text: str | None) -> tuple[int, ...] | None:
    """First dotted version number in `text`, as an int tuple. `v24.1.0` -> (24, 1, 0).

    Returns None when no number is present (e.g. FFmpeg git builds like `N-112345-g...`).
    """
    if not text:
        return None
    m = _VERSION_RE.search(text)
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def version_str(version: tuple[int, ...] | None) -> str | None:
    return ".".join(str(p) for p in version) if version else None


def meets(found: tuple[int, ...] | None, minimum: tuple[int, ...]) -> bool:
    """True when `found` >= `minimum`, comparing missing trailing parts as 0."""
    if found is None:
        return False
    width = max(len(found), len(minimum))
    pad = lambda v: tuple(v) + (0,) * (width - len(v))  # noqa: E731
    return pad(found) >= pad(minimum)


def ffmpeg_version(first_line: str | None) -> str | None:
    """Version token from `ffmpeg -version` / `ffprobe -version` first line.

    `ffmpeg version 7.1-full_build-www.gyan.dev Copyright ...` -> `7.1-full_build-www.gyan.dev`;
    git builds (`N-112345-gabc`) are returned as-is since presence is what matters.
    """
    if not first_line:
        return None
    m = re.search(r"\bversion\s+(\S+)", first_line)
    return m.group(1) if m else None


def os_family(platform: str) -> str:
    if platform.startswith("win"):
        return "windows"
    if platform == "darwin":
        return "macos"
    return "linux"


def env_fix(name: str, family: str, where: str) -> str:
    """How to set an environment variable on this OS, with a placeholder, never a value."""
    if family == "windows":
        return (f'PowerShell, this session: $env:{name} = "<your-key>"; persist for new terminals: '
                f'setx {name} "<your-key>" (then restart the terminal and the agent). Get a key at {where}')
    profile = "~/.zshrc" if family == "macos" else "~/.bashrc (or ~/.zshrc)"
    return (f'Add export {name}="<your-key>" to {profile}, then open a new terminal or run '
            f'source on it. Get a key at {where}')


FIXES = {
    "node": {
        "windows": "winget install OpenJS.NodeJS.LTS  (or the LTS installer from https://nodejs.org)",
        "macos": "brew install node  (or the LTS installer from https://nodejs.org)",
        "linux": "Install Node 22+ from https://nodejs.org or with nvm: nvm install 22",
    },
    "ffmpeg": {
        "windows": "winget install Gyan.FFmpeg  (then open a new terminal)",
        "macos": "brew install ffmpeg",
        "linux": "sudo apt install ffmpeg  (or your distro's package manager)",
    },
    "uv": {
        "windows": 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"',
        "macos": "curl -LsSf https://astral.sh/uv/install.sh | sh  (or brew install uv)",
        "linux": "curl -LsSf https://astral.sh/uv/install.sh | sh",
    },
}


def summarize(checks: dict) -> dict:
    out = {"ok": [], "missing_required": [], "missing_optional": [], "skipped": []}
    for name, c in checks.items():
        if c.get("skipped"):
            out["skipped"].append(name)
        elif c["ok"]:
            out["ok"].append(name)
        elif c["required"]:
            out["missing_required"].append(name)
        else:
            out["missing_optional"].append(name)
    return out


# --- probes ---------------------------------------------------------------------------

def run(cmd: list[str], timeout: int) -> tuple[int | None, str]:
    """Run a command; returns (exit code or None if it could not start, combined output)."""
    exe = shutil.which(cmd[0])
    if not exe:
        return None, ""
    try:
        p = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return -1, f"timed out after {timeout}s"
    except OSError as e:
        return None, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def first_line(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if ln.strip()), "")


def check_node(family: str) -> dict:
    code, out = run(["node", "--version"], 20)
    ver = parse_version(out) if code == 0 else None
    ok = meets(ver, NODE_MIN)
    fix = None
    if not ok:
        fix = FIXES["node"][family] if ver is None else f"Node {version_str(ver)} is below 22; upgrade: {FIXES['node'][family]}"
    return {"ok": ok, "required": True, "version": version_str(ver), "path": shutil.which("node"),
            "minimum": "22", "needed_for": "HyperFrames CLI (previz, edit, deliver renders)", "fix": fix}


def check_ffmpeg_tool(tool: str, family: str) -> dict:
    code, out = run([tool, "-version"], 20)
    ok = code == 0
    return {"ok": ok, "required": True, "version": ffmpeg_version(first_line(out)) if ok else None,
            "path": shutil.which(tool),
            "needed_for": "footage prep, probing durations, HyperFrames rendering",
            "fix": None if ok else FIXES["ffmpeg"][family]}


def check_hyperframes_cli(node_ok: bool) -> dict:
    code, out = run(["npx", "--no", "--", "hyperframes", "--version"], 120)
    ok = code == 0
    ver = parse_version(first_line(out)) if ok else None
    if ok:
        fix = None
    elif not node_ok:
        fix = "Install Node 22+ first (see node), then: npx --yes -- hyperframes --version"
    else:
        fix = "npx --yes -- hyperframes --version  (downloads and caches the CLI; skills run it as npx hyperframes)"
    return {"ok": ok, "required": True, "version": version_str(ver) or (first_line(out) if ok else None),
            "needed_for": "animatics, cuts and final renders", "fix": fix}


def skill_dirs(project_root: Path) -> list[Path]:
    home = Path.home()
    return [home / ".claude" / "skills", home / ".agents" / "skills",
            project_root / ".claude" / "skills", project_root / ".agents" / "skills"]


def is_hyperframes_skill(name: str) -> bool:
    return name.startswith("hyperframes") or name == "media-use"


def check_hyperframes_skills(project_root: Path) -> dict:
    found: dict[str, list[str]] = {}
    for d in skill_dirs(project_root):
        if not d.is_dir():
            continue
        for child in sorted(d.iterdir()):
            if child.is_dir() and is_hyperframes_skill(child.name) and (child / "SKILL.md").is_file():
                found.setdefault(str(d), []).append(child.name)
    names = sorted({n for ns in found.values() for n in ns})
    ok = "hyperframes" in names
    return {"ok": ok, "required": True, "skills": names, "locations": found,
            "missing_expected": [s for s in HYPERFRAMES_SKILLS if s not in names],
            "needed_for": "HyperFrames composition know-how the stage skills defer to; media-use for scratch TTS, "
                          "grades and free sound effects",
            "fix": None if ok else "npx skills add heygen-com/hyperframes"}


def check_uv(family: str) -> dict:
    code, out = run(["uv", "--version"], 20)
    ok = code == 0
    return {"ok": ok, "required": True, "version": version_str(parse_version(out)) if ok else None,
            "path": shutil.which("uv"), "needed_for": "every suite script (uv run scripts/...)",
            "fix": None if ok else FIXES["uv"][family]}


def persisted_windows(name: str) -> bool | None:
    """Whether `name` is set in HKCU\\Environment (setx target); None off Windows. Value never read out."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            winreg.QueryValueEx(k, name)
        return True
    except OSError:
        return False


def check_env(name: str, required: bool, needed_for: str, where: str, family: str) -> dict:
    in_session = bool(os.environ.get(name, "").strip())
    persisted = persisted_windows(name)
    result = {"ok": in_session, "required": required, "set_in_session": in_session,
              "needed_for": needed_for, "fix": None if in_session else env_fix(name, family, where)}
    if persisted is not None:
        result["set_persistently"] = persisted
        if persisted and not in_session:
            result["fix"] = f"{name} is saved with setx but this session predates it; restart the terminal and the agent."
    return result


def check_extra(key: str, quick: bool) -> dict:
    spec = EXTRAS[key]
    base = {"required": False, "needed_for": spec["needed_for"], "config_key": spec["config"]}
    probe = f'uv run --no-project --with "{spec["with"]}" python -c "import {spec["module"]}"'
    if quick:
        return {**base, "ok": False, "skipped": True, "fix": None, "probe": probe}
    code, out = run(["uv", "run", "--no-project", "--quiet", "--with", spec["with"], "python", "-c",
                     f"import {spec['module']} as m; print(getattr(m, '__version__', ''))"], 600)
    ok = code == 0
    tail = "\n".join(out.strip().splitlines()[-3:]) if not ok else None
    return {**base, "ok": ok, "version": (first_line(out) or None) if ok else None,
            "error": tail, "fix": None if ok else f"{probe}  (needs network once; or set {spec['config']}: fal)"}


EARSHOT_FIX = ('uv tool install "git+https://github.com/Leonxlnx/earshot@v0.4.1"  (CPU-only, about 1 GB with torch; '
               "the PyPI package named earshot is a different project)")


def check_earshot() -> dict:
    """Optional: Leonxlnx/earshot, whose critique the edit gate adds as an advisory check of the mix."""
    base = {"required": False, "needed_for": "an advisory listening check of the mix in the edit gate (earshot critique)"}
    exe = shutil.which("earshot")
    if not exe:
        return {**base, "ok": False, "fix": EARSHOT_FIX}
    code, out = run([exe, "critique", "--help"], 60)
    ok = code == 0 and "launch films" in out
    return {**base, "ok": ok, "path": exe,
            "fix": None if ok else f"{exe} is not Leonxlnx/earshot (no launch-film critique); {EARSHOT_FIX}"}


def catalog_check(status: dict | None) -> dict:
    """The bikinmotion catalog: read through the MCP tools item by item, so this only checks catalog.py runs."""
    ok = status is not None and status.get("ok") is True
    return {"ok": ok, "required": False, "skills_version": (status or {}).get("skills_version"),
            "needed_for": "the picked style, edit, fx, story and hook items the stage skills read from the project",
            "fix": None if ok else "catalog.py did not run; reinstall the bikinmotion skills from https://bikinmotion.id/app/skills",
            "note": "the catalog is read through the bikinmotion MCP connector (https://bikinmotion.id/app/mcp); "
                    "nothing is downloaded"}


def check_catalog() -> dict:
    code, out = run([sys.executable, str(Path(__file__).with_name("catalog.py")), "status"], 30)
    try:
        status = json.loads(out) if code == 0 else None
    except ValueError:
        status = None
    return catalog_check(status)


CODEX_FIX = ("npm install -g @openai/codex  (or install the Codex app), then sign in with `codex login`; "
             "or set vid.codex_path / $CODEX_PATH to codex(.exe)")


def codex_candidates(explicit: str | None) -> list[str]:
    """Where codex is looked for, in codex_image.py's order: config value, $CODEX_PATH, PATH, Windows app folder."""
    cands = [explicit, os.environ.get("CODEX_PATH"), shutil.which("codex")]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands += sorted(glob.glob(os.path.join(local, "OpenAI", "Codex", "bin", "*", "codex.exe")),
                        key=os.path.getmtime, reverse=True)
    return [c for c in cands if c]


def find_codex(explicit: str | None) -> str | None:
    return next((c for c in codex_candidates(explicit) if Path(c).is_file()), None)


def check_codex(provider: str, explicit: str | None) -> dict:
    required = provider == "codex-cli"
    path = find_codex(explicit)
    version = None
    if path:
        code, out = run([path, "--version"], 30)
        version = version_str(parse_version(out)) if code == 0 else None
    ok = path is not None
    fix = None
    if not ok:
        fix = CODEX_FIX if required else None
    elif explicit and Path(explicit).resolve() != Path(path).resolve():
        fix = f"vid.codex_path {explicit} is not a file; found codex at {path} instead, fix or clear the setting"
    return {"ok": ok, "required": required, "path": path, "version": version, "image_provider": provider,
            "needed_for": "images (style frames, bible, storyboard) when the image provider is codex-cli"
                          + ("" if required else f"; not used with image provider {provider}"),
            "fix": fix}


CAPABILITIES = ("image", "video", "voice", "sfx")
DEFAULT_PROVIDERS = {"image": "coded", "video": "coded", "voice": "local", "sfx": "local"}
CAPABILITY_WORDS = {"image": "images (style frames, bible, board)", "video": "video shots", "voice": "voice",
                    "sfx": "sound effects"}


def parse_providers(spec: str | None) -> dict:
    """`image=fal,video=coded` over the free defaults; values are checked by production.py, not here."""
    providers = dict(DEFAULT_PROVIDERS)
    for item in (spec or "").split(","):
        if not item.strip():
            continue
        if "=" not in item:
            raise ValueError(f"--providers expects CAPABILITY=PROVIDER, got '{item}'")
        cap, value = (x.strip() for x in item.split("=", 1))
        if cap not in CAPABILITIES:
            raise ValueError(f"unknown capability '{cap}'; capabilities are {', '.join(CAPABILITIES)}")
        providers[cap] = value
    return providers


def key_needed_for(provider: str, providers: dict) -> str:
    """What a provider's key is needed for, from the capabilities that chose it."""
    caps = [CAPABILITY_WORDS[c] for c in CAPABILITIES if providers.get(c) == provider]
    if caps:
        return f"{', '.join(caps)} on {provider}; the other stages work without it"
    free = ", ".join(f"{c}={providers.get(c)}" for c in CAPABILITIES)
    return f"nothing in this project ({free}); only when a provider is switched to {provider}"


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", default=".", help="project root to search for project-level skills (default: cwd)")
    ap.add_argument("--quick", action="store_true", help="skip the faster-whisper and rembg probes (no downloads)")
    ap.add_argument("--providers", default="",
                    help="CAPABILITY=PROVIDER pairs (image, video, voice, sfx) over the free defaults; decides "
                         "which keys and tools are required")
    ap.add_argument("--codex-path", default=None, help="vid.codex_path, searched first when set")
    args = ap.parse_args()

    providers = parse_providers(args.providers)
    chosen = set(providers.values())
    root = Path(args.project_root).resolve()
    family = os_family(sys.platform)
    checks: dict[str, dict] = {}
    checks["node"] = check_node(family)
    checks["ffmpeg"] = check_ffmpeg_tool("ffmpeg", family)
    checks["ffprobe"] = check_ffmpeg_tool("ffprobe", family)
    checks["hyperframes_cli"] = check_hyperframes_cli(checks["node"]["ok"])
    checks["hyperframes_skills"] = check_hyperframes_skills(root)
    checks["uv"] = check_uv(family)
    checks["fal_key"] = check_env("FAL_KEY", "fal" in chosen, key_needed_for("fal", providers),
                                  "https://fal.ai/dashboard/keys", family)
    checks["kie_key"] = check_env("KIE_API_KEY", "kie" in chosen, key_needed_for("kie", providers),
                                  "https://kie.ai/api-key", family)
    checks["codex"] = check_codex(providers["image"], args.codex_path or None)
    checks["elevenlabs_key"] = check_env("ELEVENLABS_API_KEY", "elevenlabs" in chosen,
                                         key_needed_for("elevenlabs", providers),
                                         "https://elevenlabs.io/app/settings/api-keys", family)
    for key in EXTRAS:
        checks[key] = check_extra(key, args.quick)
    checks["catalog"] = check_catalog()
    checks["earshot"] = check_earshot()

    print(json.dumps({"platform": sys.platform, "os": family, "project_root": str(root), "quick": args.quick,
                      "providers": providers, "checks": checks, "summary": summarize(checks)}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # report, never traceback
        print(json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"}), file=sys.stderr)
        sys.exit(2)
