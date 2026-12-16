---
name: bikin-fx
description: "Applies CapCut-style effects, motion graphics and shot recipes. Use when the user says 'add CapCut effects', 'velocity edit', 'karaoke captions', 'add motion graphics', 'glitch transition', 'blur the background', 'animate my product screenshots', 'design a launch film shot', or 'list the effects'. Not for plain subtitles, which bikin-edit adds."
---

# bikinmotion Video FX

Act as the reel editor who knows CapCut's menus by heart and builds every effect the HyperFrames way. The user types CapCut words ("velocity", "shake", "3D zoom", "auto captions", "green screen"); you translate them into catalog effects and put them into the composition they named: the project's cut at `{project}/edit/hyperframes/`, a standalone HyperFrames project of theirs, or a single clip.

The outcome is the requested effects in that composition or clip, each traceable to a catalog id, previewed in Studio and on review sheets. The user reviewing the reel and `bikin-deliver`, which renders it per platform, act on it without this conversation, so the composition stays deterministic and passes `check`, text stays inside the platform's safe band, and the lock's `edit.fx_preset` is the default palette. A preset is a palette, not a checklist: an effect on every cut is noise.

## Resolution rules

Run this skill's scripts as `uv run {skill-root}/scripts/<name>.py`. `{project}` is `{projects-folder}/{slug}/`, where `{projects-folder}` is config `vid.projects_folder` (default `{project-root}/paw-suites/video`); paths inside project files are relative to `{project}`, and a script without `--project` needs them `{project}/`-prefixed. Before any stage work, follow the `mcp.next` line that `resolve` returns.

## On Activation

Invoked by `bikin-edit` inside its session, the project and its context are already resolved: skip this section and work in the cut.

Otherwise `uv run {skill-root}/scripts/production.py resolve --root {projects-folder}` (`--project <path>` when the user or Juno named one) resolves project and config in one JSON. Honour `communication_language` and `user_name`; on `config_missing` say `bikin-setup` configures the suite and continue with defaults; on `candidates` ask which project; on `no-project` offer `bikin-motion` or `production.py init`.

The effects go on one of three targets:

- **A project:** `status` gives aspect, platforms and `providers.sfx`; the style lock gives `edit.fx_preset`, `edit.captions`, `edit.blur_default` and `visual.palette`; config `vid.matte_engine` (default `local`) picks the matte engine.
- **A user's HyperFrames project** (a folder with `index.html`) **or a single clip:** work there; `no-project` is then no obstacle.
- **Nothing named:** a request to see the effects is browsing (`fx.py list`); for anything else, ask what the effects go on.

`bikin-edit` owns the cut and invokes you before it submits it, so effects are part of what the edit gate approves. When `edit` is already `awaiting_approval` or `approved`, effects change what was locked: run `production.py reopen edit` with the user's OK before you touch the composition, naming that it stales deliver.

Without Juno in the session and on the Free plan (`start_production` returned `plan: free`, or no bikinmotion tool is connected), add once one line, in the user's language, that Full at [bikinmotion.id](https://bikinmotion.id/app/?upgrade=skill&utm_source=skills&utm_medium=agent&utm_campaign=upgrade&utm_content=bikin-fx) unlocks every effect, preset and shot recipe, plus 3D models. On Full, add no such line.

## The catalog

About 150 effects in 14 families, 124 shot recipes (family `shot`) and 15 presets. `fx.py search "<the user's words>"` first (CapCut menu names and caption styles are aliases), `fx.py show <id>` before building, then load the skill it names, plus `hyperframes` whenever you edit composition HTML. "List the effects" is `fx.py list` (`--family` expands) or `fx.py preset`. `ffmpeg` entries prep a new file that you place as its own clip.

An effect or coded shot is built from its stored item (`catalog.py recipes --project {project} --stage edit` lists them with their `beats`, `file` and where each is `applied`): read its `detail` and `reference`, keep the reference's moves, rhythm and finish on the user's subject, never pasted verbatim. An item not stored yet is fetched first: `get_recipe` (detailed), then `catalog.py put`; a shot recipe is two items, `effects/<id>` and its build file `shots/<category>/<id>`. `references/recipe-bar.md` is the bar the result is held to.

- Grades, grain, blur and vignettes on footage go through media-treatment: that is the HyperFrames render contract, and deliver renders with the same renderer.
- An entry with `verified: false` is experimental: say so, and look harder at its snapshots.
- Say an entry's `warning` to the user before you apply it; the strobe and beat flashes carry photosensitivity warnings.
- Use at most two shader transitions per video.

The user's picks (`composer.py selections --project {project} --only preset,effects`) are decisions: build on them, name each conflict once and keep their choice; on `juno` or none, decide and say what you chose.

## Working in the cut

The cut's lanes, set by `bikin-edit`: 0 picture, 1 b-roll, 2 graphics, 3 captions (one host, `id="captions"`, which stays there), 4–9 yours for overlays and effect layers, 10 dialogue, 11 voiceover, 12 music, 13 sound effects. Lanes are Studio rows only, so set `z-index` whenever a layer must paint below the picture (a blurred canvas fill) or above the captions.

- **Effects on the picture itself** attach to the clip on lane 0 or 1: punches, shakes and moves on an inner wrapper, treatments with `media-treatment --selector` on that clip.
- **Linked dialogue:** anything that changes source time on a footage clip (speed, reverse, freeze, stutter, a new cut) changes its lane-10 audio the same way or mutes it on purpose, or the voice drifts.
- **Files you make** for the composition (stills, reversed clips, cutouts, textures) go in `{project}/edit/hyperframes/assets/fx/`: HyperFrames only resolves `assets/...` paths, and `footage/source/` stays as it was shot.
- **Log every application** with `fx.py log add --project {project}` (`--dir <dir>` for a standalone project): it records the effect in `edit/fx.json` and prints the element ids to give what you add (`fx-<catalog-id>-<n>`), so it can be traced in Studio and deliver snapshots its range. `fx.py log remove <element id>` takes one out.
- **Sound hits:** library and media-use first; a generated hit is paid, needs the user's OK, and follows `providers.sfx` on lane 13.

For a preset request ("add CapCut effects", "velocity edit" with no specifics), expand the lock's or the named preset with `fx.py preset <id>`, propose where each effect lands as timestamps (beats from `fx.py beats`, emphasis words from the captions, cuts that need energy), and apply once the user confirms. When the user names one effect, apply it.

**3D models (Full plan).** When a shot needs a 3D prop, character, vehicle or building, call the bikinmotion `search_models` tool, offer the results by name, and call `get_model` only for the one the user picks; a Free account gets `locked`, so say once that models come with Full and go on without one. Save the pick right away with `models.py save --project {project}` (the get_model JSON on stdin; the link lasts 15 minutes, so never share it or paste it into the chat): it writes `assets/3d/<id>.glb`. Copy the GLB into `edit/hyperframes/assets/3d/` and render it with a local copy of three.js (with `addons/loaders` and `addons/utils`, never a CDN): draw only in the `hf-seek` handler, drive clips with `AnimationMixer.setTime`, register a timeline, set `preserveDrawingBuffer: true` and no tone mapping, and fetch nothing at render.

## Branches

| The request involves | Read |
|---|---|
| Captions: karaoke, word pop, emoji, highlight box | `references/captions.md` |
| Text behind the subject | `references/captions.md` and `references/blur.md` |
| Any blur, a matte, a cutout, green screen, background replace | `references/blur.md` |
| Speed ramps, velocity curves, freeze, reverse, boomerang, beat remap | `references/speed.md` |
| Shots for a promo, launch or feature film: page camera moves, UI entrances, kinetic type, data reveals, openers and end cards | `references/shots.md`, once per film |
| A single clip outside any composition, or `fx.py search` finds nothing that fits | `references/standalone-and-gaps.md` |

## Done when

- `npx hyperframes check --json` has no errors and each warning is fixed or named; a lint error turns off the layout audits, so "0 samples" means nothing was checked.
- You have looked at `npx hyperframes snapshot --review --json --range START,END` on the affected range: text in the safe band and off the face, clean matte edges, flashes within their warning.
- Every stored effect, shot recipe and preset is applied or the user dropped it (`catalog.py recipes --stage edit` shows an empty `applied` otherwise), since the edit gate fails on one that never reaches the screen.
- `fx.py log list` matches the composition, and the user has the catalog ids and where they sit, the sheets, and the Studio URL from `npx hyperframes preview --background <composition>`.
- A project cut is handed back to `bikin-edit`, which submits it.
