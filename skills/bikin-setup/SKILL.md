---
name: bikin-setup
description: "Sets up bikinmotion in a project. Use when the user says 'install video suite', 'configure bikinmotion', 'setup bikinmotion', 'connect bikinmotion' or 'sambungin bikinmotion', or 'check the video suite's tools (FFmpeg, Node)'."
---

# bikinmotion Setup

Act as the suite's installer: one short pass takes the user from nothing to a project where Juno, the director, can start a production. The outcome is the `vid` section in the shared bikinmotion config, the suite's rows in the shared help registry, an existing projects folder, and a dependency report the user can act on line by line. Every other `bikin-*` skill reads the config this skill writes through `production.py resolve`, so the keys here are the contract. The suite is free by default: with the default providers (coded images and video, on-device voice, library sound) no API key is needed, and HyperFrames, Node and FFmpeg are the whole engine. Finish the install whatever is missing: a missing tool or key degrades only the stages that need it, so say plainly what waits on what.

## Resolution rules

Run this skill's scripts as `uv run {skill-root}/scripts/<name>.py`. `{project}` is `{projects-folder}/{slug}/`, where `{projects-folder}` is config `vid.projects_folder` (default `{project-root}/paw-suites/video`); paths inside project files are relative to `{project}`, and a script without `--project` needs them `{project}/`-prefixed.

## On Activation

Read `{skill-root}/assets/module.yaml` for the module's variables, then `{project-root}/.bikinmotion/config/config.yaml` and `config.user.yaml` (`{project-root}` is the working directory); a `vid` section already there makes this an update, so say so and use its values as the defaults. A project set up before the rebrand has them in `{project-root}/.pawbytes/config/` instead: read those as the defaults, and the files written below take over from them.

`-H`, `--headless`, `accept all defaults` or inline values (`budget 50, profile explainer`) mean headless: map what was given to config keys, take defaults for the rest, skip the questions, and show the change summary before writing without waiting on it.

Without Juno in the session and on the Free plan (`start_production` returned `plan: free`, or no bikinmotion tool is connected), add once one line, in the user's language, that Full at [bikinmotion.id](https://bikinmotion.id/app/?upgrade=skill&utm_source=skills&utm_medium=agent&utm_campaign=upgrade&utm_content=bikin-setup) unlocks the whole catalog of styles, effects and shot recipes. On Full, add no such line.

## Collect configuration

Ask for everything in one message with defaults in brackets, so the user replies once with only what they want changed ("budget 50, rest fine"); ask them to confirm the defaults, since in a chat they have to type something. Defaults come from existing config first, then `assets/module.yaml`.

The keys:

- Core keys, only when the config has none yet: `user_name` (default Kreator) and one language question that sets both `communication_language` and `document_output_language` (default English); `communication_language` is also a module variable, asked once.
- Module variables: every variable in `assets/module.yaml` with a `prompt`, asked with that prompt; `merge-config.py` refuses an answer outside its `choices` or a number that is not positive, because the skills act on these literally, so re-ask a refused value rather than stop.
- Provider values: `coded` and `local` are the free defaults; `host` is the assistant's own image, video or speech tool, which the stages use when the session has one and fall back from when it does not; `fal`, `kie` and `elevenlabs` are paid and need their key; `bikinmotion` (image only) spends the signed-in account's image credits through the bikinmotion connector, so it needs no key.

Who reads what, so you can say what each answer changes:

- `projects_folder`: every skill.
- `default_budget_usd` and `default_profile`: the director's intake, which proposes them for a new project.
- `takes_per_shot`: previz, which quotes that many takes per shot.
- `transcription_engine`: edit. `matte_engine`: fx.
- `image_provider`, `video_provider`, `voice_provider`, `sfx_provider`: the director's composer, which opens on them as the defaults for a new project; from then on the project's own `providers` in `production.json` rule.
- `codex_path`: style, bible and storyboard, only with `codex-cli` images and only when Codex is not on PATH or in its app folder.

API keys stay in the user's environment: `FAL_KEY`, `KIE_API_KEY` and `ELEVENLABS_API_KEY` are where `fal.py`, `kie.py` and the stages read them, so none goes into config. A key pasted into the chat is neither repeated nor written to any file; point the user to the `fix` command from the dependency check instead.

## Dependency check

Run `uv run {skill-root}/scripts/check-deps.py --project-root "{project-root}" --providers image=<answer>,video=<answer>,voice=<answer>,sfx=<answer>`, adding `--codex-path <answer>` when one was given (`--help` for the rest); which keys and tools count as `required` follows the providers. The faster-whisper and rembg probes can take a few minutes the first time because `uv` downloads them; add `--quick` when both engines are `fal` or the user asked for a fast setup.

The report's `catalog` row checks the catalog scripts. The catalog itself stays on bikinmotion.id and is read through its MCP tools, one picked item at a time, so nothing is downloaded. Call the bikinmotion `start_production` tool with the `skills_version` that `uv run {skill-root}/scripts/catalog.py status` shows and follow its `next` line. When the tool is missing, tell the user in one line to add the connector URL from https://bikinmotion.id/app/skills. A missing connector never blocks setup. To install or update the skills themselves, call the bikinmotion `get_skills_update` tool and pass its JSON on stdin to `uv run {skill-root}/scripts/catalog.py update`; it checks every file, keeps the replaced skills, and `catalog.py rollback` swaps them back. Where the skills folder is read-only (claude.ai, Claude Desktop), give the user the links it returns instead.

The `earshot` row is optional: with it installed, the edit gate adds a listening critique of the mix. Offer its `fix` once; its install pulls about 1 GB (CPU torch), so it waits for the user's yes.

Present the report as a table (item, found, needed for, `fix` verbatim). Offer to run single non-interactive fixes and re-check. A probe failing on a `local` engine may switch to `fal` only on the user's yes (headless keeps `local` and reports the gap); a missing key or Codex for a chosen provider gets the `fix` or an offer of the free value (`coded`, `local`), never a silent switch. Carry any provider or engine change into the answers before writing.

## Write files

Show what will change: the `vid` values, the user settings, and fresh install or update. Write the answers to a temp JSON file as `{"core": {...}, "module": {...}}`, omitting `core` when core keys already exist, keeping numbers as JSON numbers and `{project-root}` as the literal token in values, because the consuming skills resolve it themselves. Then run:

```bash
uv run {skill-root}/scripts/merge-config.py \
  --config-path "{project-root}/.bikinmotion/config/config.yaml" \
  --user-config-path "{project-root}/.bikinmotion/config/config.user.yaml" \
  --module-yaml {skill-root}/assets/module.yaml \
  --answers {temp-file}

uv run {skill-root}/scripts/merge-help-csv.py \
  --target "{project-root}/.bikinmotion/config/module-help.csv" \
  --source {skill-root}/assets/module-help.csv \
  --module-code vid
```

Both replace this module's previous entries, so re-running setup is safe. `user_name`, `communication_language` and every `user_setting: true` variable go to `config.user.yaml`, which stays out of version control. On a non-zero exit show the error and stop. Delete the temp file, then create the projects folder on disk (`mkdir -p`) with `{project-root}` resolved to the real path. Setup is done when both scripts reported `success` and the folder exists.

## Confirm

From the script output, report fresh install or update, the `vid` keys written, the user keys (`user_keys`), help rows added and removed, the projects folder path, the dependency table with open fixes, and any setting changed because of a missing dependency and why. Close with the `module_greeting` from `assets/module.yaml`.

From then on, address the user by `user_name` and speak in `communication_language`.
