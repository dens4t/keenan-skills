# Captions: karaoke, word pop, emphasis

Invoke the `hyperframes` skill for captions: group sizes, hard kills, fit, blend over footage and the text-behind-speaker stack. This file adds what is specific to this suite.

## Where the words come from

- The caption words are `{project}/edit/captions.words.json`, written by `bikin-edit` from the rough cut: the flat HyperFrames list `[{"id", "text", "start", "end"}]` in timeline seconds, so a word needs no mapping while its clip keeps its timing.
- When you retime a clip (ramp, speed change), run `fx.py ramp` with `--words {project}/edit/captions.words.json --clip-start <data-start> --dest {project}/edit/captions.words.json`: it moves the clip's words through the new timing, drops the ones whose source no longer plays, and shifts every later word by the change in length. For freezes and stutters, or a cut retimed past repair, transcribe the cut's own sound instead (`npx hyperframes transcribe` on a draft render).
- `bikin-edit` built the captions host on lane 3 (`id="captions"`, `data-track-kind="captions"`) from the style lock's `edit.captions.component` and exported `{project}/edit/captions.srt`. Restyling changes no words; when the words change (a corrected word, a retime), update `captions.words.json` and regenerate the sidecar so it matches the picture: `npx hyperframes transcribe {project}/edit/captions.words.json --to srt -o {project}/edit/captions.srt`.

## Style

- The style lock's `edit.captions.component` (`effect`, `engine`, `ref`) is the component the edit built; restyle within it, so edit and fx never resolve different ones.
- A user who asks for another caption look (karaoke, word pop, highlight box, emoji) gets that registry caption style rebuilt inside the same host element, keeping its id, lane and track kind, and logged like any effect; plain subtitles stay the edit's.
- Colors come from the style lock's `visual.palette`: one base color, and the accent reserved for emphasis.

## How many words

The edit's pace decides, using `edit.avg_shot_seconds`:

| Pace | Words on screen |
|---|---|
| under 1 s per shot (velocity, brainrot) | 1–3 |
| 1–2.5 s | 3–4 |
| slower (documentary, minimal) | up to 6, at most two lines |

In 9:16, a group is one line except in `subtitle-clean`. Cut words rather than shrink the type below the minimum fit size.

## Emphasis

- Emphasize at most one word per group, so the emphasis still reads as emphasis: the hook's payload, numbers and prices, names, the twist word ("but", "actually", "never"), the CTA verb.
- `keyword-pop` scales the word, so divide the group's fit width by the pop scale and the line still fits at its peak.
- `color-shift-twist` recolors only on the turn of the sentence; a colored word on every line means none stands out.
- An emoji sits beside the word, at most one about every 5 s.

## Safe zones

Invoke the `hyperframes` skill for the vertical safe band (for 16:9, inside the title-safe box near the bottom); with several platforms (`production.py status` lists them), the strictest. Captions sit at the bottom of the band and never cover the speaker's face: heads move, so check snapshots across the whole range.

## Text behind the subject

Make the cutout with `uv run {skill-root}/scripts/matte.py cutout <clip> --dest {project}/edit/hyperframes/assets/fx/<clip>.cutout.webm`. Place it with the same `data-start`, `data-media-start` and rate as its clip, on an fx lane, with a `z-index` above the captions host. Put `data-layout-allow-occlusion` on the cutout, then judge the coverage from snapshots.

## Check

Run `npx hyperframes check --json` and read the `text_occluded` and contrast findings. Then snapshot at a few word times (`snapshot --at`) and look at fit, safe band and face.
