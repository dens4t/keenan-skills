# Custom styles

Load when the user brings reference images or describes a look that no catalog entry fits. Scripts run as `uv run {skill-root}/scripts/<name>.py`.

Copy the references into `{project}/style/refs/` so the project keeps them.

Build a new entry from the nearest entry's `styles.py show` output, rewriting each field from what the references show: the palette from `styles.py palette` on the reference images (then adjusted by eye), the materials and light in words, camera language, frame treatment, the `animation` rules (how the look moves, blinks and lip-syncs; a stepped frame treatment never interpolates) and the pitfalls you expect. Add `"kind": "visual"` or `"kind": "edit"`; describe traits rather than artist or studio names, because the names are other people's IP and some models refuse them. Run `styles.py validate` until it passes.

Pass the file path to `lock` in place of an id, together with each `--ref`. Offer to save the entry to `{projects-folder}/_styles/<id>.json` so later projects reuse it under its id; `--styles-dir {projects-folder}/_styles` finds it from then on.
