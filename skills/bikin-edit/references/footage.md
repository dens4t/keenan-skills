# Footage and hybrid edits

The user's clips are the raw material; the cut removes what wastes the viewer's time and keeps what the edit style says to keep. Subcommands named here document themselves in `--help`; a path given to a script without `--project` is `{project}/`-prefixed.

## Intake

`uv run {skill-root}/scripts/footage.py proxy --project {project} <files>` copies the clips into `footage/source/` and makes 720p proxies in `footage/proxies/`. Originals are never modified, because they are the only copy of the take and every re-cut starts from them; work from proxies for analysis and from the source copies for the composition.

Intake (proxies and local transcripts) may run before the edit gate opens, when a hybrid board needs footage ranges from it; a fal transcription logs under the edit stage, so it waits for the gate.

Read the `needs_conform` list `proxy` and `probe` report. HEVC, HDR, 10-bit and variable-frame-rate phone footage can decode black or drift out of sync in the render browser, so those clips go into the composition's `assets/footage/` through `footage.py conform`; clean H.264 clips are copied as they are. Rotation is already applied in the display size `probe` reports.

## Transcripts

`uv run {skill-root}/scripts/transcribe.py run --project {project}` transcribes every proxy into `footage/transcripts/<clip>.json`, with word timings in each clip's own time; name files or a glob to do fewer. The engine is `vid.transcription_engine`: `local` downloads the model once (about 500 MB for `small`, say so before the first run); `--engine fal` costs credit. Pass `--language` when you know it. Transcripts keep "um" and "uh" by default because the filler cuts need them.

When faster-whisper fails to install or load, the error names the fal fallback; offer it with its cost rather than switching silently.

## Finding the cuts

Write each analysis beside the transcript with `--dest` (`footage/transcripts/<clip>.silences.json`, `.fillers.json`, `.retakes.json`) so a later session reuses it.

- **Dead air**: `footage.py silences` on the proxy. The threshold sits just above the room's noise floor (raise toward −30 dB in a noisy room). Padding is the style's breath: 0.08–0.12 s for jump-cut creator styles, 0.2–0.35 s for interview, documentary and anything marked "feels unedited". Keep the pause before a punchline; it is part of the joke.
- **Fillers**: `transcribe.py fillers`. Certain fillers and stutters come marked `"cut": true`; contextual ones ("like", "you know", "I mean") come marked false. Read each in its sentence and flip the flag only where the word adds nothing.
- **Retakes**: `transcribe.py retakes` groups repeated lines and false starts and recommends a take, by default the last complete one. Confirm on a contact sheet of each take (`footage.py contact --start --end`: eyeline, energy, flubbed gesture) before trusting the text.
- **Unscripted footage** (vlog, event, B-roll dumps): `footage.py scenes` for shot boundaries, then pick moments from contact sheets.

Cut points fall on word boundaries from the transcript, and every audio cut gets a 10–20 ms fade so it does not click.

## Placing the cut

`footage.py cutlist --source assets/footage/<clip>.mp4 --keep <silences.json> --remove <fillers or retakes .json> --fps <fps> --prefix <clip> --html` turns the keeps into clips placed end to end, frame-snapped, with linked `<video>`/`<audio>` pairs on lanes 0 and 10. For several clips, start each with `--start` at the previous one's `timeline_end`. The pairs are a starting point; reorder, trim and J/L-cut them like any clip. A hybrid shot list is placed by `footage.py assemble` instead.

## Cutting by the style

- **Jump cuts**: consecutive keeps from one continuous shot are jump cuts. Styles that want them visible (talking-head creator) alternate framing on every other cut, a 1.1–1.2× punch-in then back, which resets attention and hides the jump; invisible-continuity styles cover them with B-roll instead.
- **Punch-ins on emphasis**: the hook line, numbers, claims, the punchline and words the script marks. Space them at the style's rhythm (talking-head creator: every 2–4 s), or they stop meaning anything. Build them with `hyperframes` on a wrapper inside the clip.
- **Best take**: one take per line, per the retakes pass.
- **Length**: dead-air removal often lands the cut under target. Say so and offer what would fill it (B-roll, a stronger open) rather than padding; over target, cut whole beats rather than speeding speech.
