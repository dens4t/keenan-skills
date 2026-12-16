# A single clip, and effects the catalog lacks

## A single clip

For a clip outside any composition, the prep effects apply directly and write a new file beside the source: the `ffmpeg` entries, `uv run {skill-root}/scripts/matte.py blur-bg` and `matte.py cutout`. Composition effects need a HyperFrames project: offer `npx hyperframes init <dir>` with the clip as its only media, apply the effects there, and render it, since a standalone clip has no deliver stage to render it later.

## When nothing fits

When `fx.py search` misses, search the registry in English (`npx hyperframes catalog --query "<the move>" --json`), and offer its pre-filled `report_gap` line if that misses too. Then compose the effect from primitives, prove it with `npx hyperframes check` and snapshots, and log it with `fx.py log add --custom`.

Offer `fx.py add --entry <file>` once it works. It lands the effect in the catalog as `verified: false`, so the next search finds it, until a render proves it.
