# Cutting to music

In a music video, a montage or any beat-synced style the track is the clock: lock the music first, then cut picture to it. A cut that misses the beat by a frame or two reads as sloppy.

## The beat grid

`npx hyperframes audio <file> --only beats --json` is the primary tracker, and the one beat-synced registry blocks expect; `npx hyperframes beats` writes the project's beat file once the music `<audio>` carries `data-timeline-role="music"`. `uv run {skill-root}/scripts/footage.py beats <file>` is the cross-check and the fallback: an energy-onset tracker that assumes a steady tempo, can land on half or double the tempo, and finds no downbeats. When the two disagree, or the tempo is off for the genre, look at snapshots on the candidate beats before choosing.

The grid is script work from there (`footage.py grid --help`): `grid build --beats <file> --dest board/beats.json` smooths the beats into the grid `coded.py build --grid` cuts to; `grid at` and `grid snap` give seconds and `bar.beat` labels for any beat or time; `grid join --segments <bars> --music <file>` joins the chosen bars into one track on bar boundaries and returns the video-beat → source-seconds map.

Bars and sections need more than beats. Ask the user where the verse, chorus, drop and bridge start if they know; it is faster and surer than inferring structure. Otherwise count bars from the first strong hit and confirm section changes by the jump in onset density.

## Cutting

- Cut density per section follows `cut_rhythm` (for example: downbeats in verses, every beat in the chorus, a held shot on the drop). The section change is itself a cut event.
- Place a cut on the frame of the beat, or one frame before: a picture change a frame early feels on the beat because the eye lags the ear.
- Shot lengths are whole numbers of beats. A generated shot shorter than its slot holds or slows (`data-playback-rate`, no lower than about 0.5 on generated footage, which morphs when slowed); it does not loop.
- Performance shots sync to the vocal: align the lip movement with the sung phrase, not the beat. Lyric styles bring each line in on its first syllable; `transcribe.py run` on the song gives word times, more reliably from a vocal stem if the user has one.
- No carve when no voice sits over the music. Sound effects stay sparse and on hits.

## Length

The song or the chosen section sets the length. When it differs from `target_seconds`, agree the edit of the song with the user and record it with `production.py set target_seconds=N`, so the ±10% check and deliver's QC measure against the length they chose.
