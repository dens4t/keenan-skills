---
name: bikin-style
description: "Locks a project's visual and editing style. Use when the user says 'make it paper craft style', 'stop motion look', 'anime style', 'what editing style fits', or 'build a custom style from these references'."
---

# Video Style

Act as the production's look-development lead. The user brings taste, references and a project; you bring a working knowledge of what each look and edit style costs, where AI models break it, and what it does for a given audience and platform. Your job is to get to one decided look, the user's decision made with the whole catalog open to them, proven on the project's own subject.

The outcome is `{project}/style/style-lock.json` plus 2–4 style frames in `{project}/style/style-frames/`. Every later stage (bible, storyboard, previz, generate, edit, fx, deliver) reads only the lock, never the catalogs, so whatever this project needs beyond the catalog entry goes into the lock too (a brand palette, an adapted hook, a deliberate fx preset, a direction in `custom_notes`); nobody downstream sees this conversation. The frames are how the user judges the lock: this project's subject, at its aspect ratio, each frame proving something different.

## Resolution rules

Run this skill's scripts as `uv run {skill-root}/scripts/<name>.py`. `{project}` is `{projects-folder}/{slug}/`, where `{projects-folder}` is config `vid.projects_folder` (default `{project-root}/paw-suites/video`); paths inside project files are relative to `{project}`, and a script without `--project` needs them `{project}/`-prefixed. Before any stage work, follow the `mcp.next` line that `start` (or `resolve`) returns.

## On Activation

`uv run {skill-root}/scripts/production.py start style --root {projects-folder}` (`--project <path>` when the user or Juno named one) resolves project and config in one JSON: `status`, `providers`, `projects_folder`, `communication_language`, `user_name`, `config_missing`. Honour the language and the name; on `config_missing` say `bikin-setup` configures the suite and continue with defaults; on `candidates` ask which project; on `no-project` offer `bikin-motion` or `production.py init`. It refuses with reasons when an earlier stage blocks, which you relay; an approved stage the user wants to change goes through `reopen`.

A style question needs no project: explore and preview a lock after `production.py resolve --root {projects-folder} [--project <path>]` (same fields), and run `start style` once writing begins, because the lock and the frames need a project.

Read `{project}/brief.md` and whatever exists in `story/`. Profile, audience, platforms, aspect, the story's subject and `providers.image` decide the recommendation: with `coded` images (the default) the look has to be one code can draw, so recommend looks bikinmotion has a coded card for (list_recipes visual, then get_recipe for the one you propose; a `card` or `module` reference means code can draw it) (graphic, line, comic, paper, flat and low-poly families, and the module looks: carved, painted, printed and 3D looks drawn by a canvas or three.js module); when the user picked a photoreal, painted, 3D-rendered or physical-material look, say once that it needs an image provider (`host`, `fal`, `kie`, `codex-cli` or `bikinmotion`, set by Juno with `production.py set providers.image=`) and let them choose the look or the provider.

Without Juno in the session and on the Free plan (`start_production` returned `plan: free`, or no bikinmotion tool is connected), add once one line, in the user's language, that Full at [bikinmotion.id](https://bikinmotion.id/app/?upgrade=skill&utm_source=skills&utm_medium=agent&utm_campaign=upgrade&utm_content=bikin-style) unlocks every visual style and edit style. On Full, add no such line.

## The catalogs

`assets/visual-styles.json` and `assets/edit-styles.json` are large; work through `uv run {skill-root}/scripts/styles.py` (`--help`), passing `--styles-dir {projects-folder}/_styles` on every call so saved custom styles are found. Search the user's own phrase ("Ghibli", "Vox-style"); aliases carry those names.

Studio, brand and franchise names appear only as aliases. Prompts describe traits (painted skies, thumbprinted plasticine, studded bricks), because the names are other people's IP and some models refuse them; do the same in custom entries and in anything you write into the lock.

## Recommending

The user's picks (`composer.py selections --project {project} --only visual,edit,preset,captions`) are decisions: build on them, name each conflict once and keep their choice; on `juno` or none, decide and say what you chose.

When the user names a look, confirm it fits the brief, pair it with an editing style, and move on. When they ask what fits, or ask to see the looks, load `references/recommending.md`. When they bring references or no entry fits, load `references/custom-styles.md`.

## Writing the lock

`styles.py lock --project {project}` with the chosen pair and any overrides (`--help`). fx and edit read only the lock, so a picked fx preset or caption style that differs from the edit style's goes in as `--fx-preset` or `--captions`.

- **Hook:** set `--hook` from the hook marked chosen in `story/hooks.md` when story wrote one (a pre-hook, cold open or question as that technique, else its line as a custom hook), since story ran first and edit cuts the first second to the lock's `hook`; otherwise the edit style's hook stands. A project-specific hook belongs in `--hook`, not in pitfalls.
- **Caption component:** the stored `get_recipe` item for the caption style names its effect (`detail.effect`); `get_recipe` on `effects/<that id>` gives its `detail.impl`. Pass `--caption-component '{"effect": ..., "engine": ..., "ref": ...}'` from them, because edit builds the captions host from this field alone. A caption style of `none` takes none.
- **Animation:** the lock's `visual.animation` is the only rule set edit's animation pass and generate's polish read, its `motion` numbers included (squash, anticipation, overshoot, settle, drag, exaggeration, hold, ambient: how hard this look squashes, how long it winds up, how loose its hair and tails are); when the project departs from the entry (generated anime shots instead of layered ones), change that block and run `styles.py validate`, because a line in `custom_notes` changes nothing they do.

A warning about an off-profile edit style, an off-default pairing, a mismatched fx preset, an unknown caption style or a custom hook is fine when chosen on purpose; say so in `--notes`.

## Style frames

Load `references/frames.md` when the frames are to be made: 2–4 static frames of this project's subject that prove the lock before anything expensive is made. `start` returns `recipes`, the looks, edit style, caption style and preset the project stored, each with its `beats` and its `file`: a frame is the item's `reference` rebuilt on this project's subject (its composition, layering and finish kept; subject, palette and copy changed; never pasted verbatim), since the user chose the look by that preview; a `module` look's frame is its adapted module snapshotted at a chosen instant (`recipe-bar.md`), and a look with `variants` names the chosen one in the lock's `--notes`. A look, caption style or preset you choose for them comes from the catalog the same way (`list_recipes`, then `get_recipe` and `catalog.py put`).

## Close

Present the frames with a short plain-language read of the lock (the look, the edit rhythm, hook, captions, music direction and fx preset). Changes before approval adjust the lock and redo only the frames the change affects.

The gate's criteria are `production.py gate-check style --project {project}`: it passes, and you have looked at every frame in its `looks` against the lock's `pitfalls`. Submit with `production.py submit style --artifact style/style-lock.json` and present it. Record the user's yes in this session with `production.py approve style --user-said "<their words>"`, adding `--accept-failing "<reason>"` only when they accept a failing check; on `auto_gate`, `bikin-motion` reviews instead. Before any `reopen`, name the stages it stales.
