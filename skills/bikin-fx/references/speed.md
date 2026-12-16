# Speed: ramps, velocity curves, freezes, reverses

Invoke the `hyperframes` skill for constant speed and speed ramps (`data-playback-rate`, the `rate` lane in `data-automation`). This file adds the source math for ramps, the curve shapes and the linked-audio rule of this suite's cut.

## Source a ramp consumes

`data-duration` is timeline time, and a ramp consumes more or less source than that. Run `uv run {skill-root}/scripts/fx.py ramp` for every ramped clip before you place it: it integrates the lane, says whether the total fits in the source left after `data-media-start` (a ramp that runs out freezes on its last frame or ends short, and `source_runs_out_at_t` says where), and prints the `automation` string to paste. With `--words` it retimes the captions too.

## The linked dialogue audio

Footage dialogue in the cut is a muted `<video>` with a linked `<audio>` on lane 10. Dialogue and VO share `data-audio-group="voice"`, and the music ducks under that group. Every source-time change on the video needs a matching decision for the audio, and you tell the user which one you chose:

- **Keep the voice:** copy `data-start`, `data-duration`, `data-media-start` and the rate or rate lane onto the linked audio exactly.
- **Drop the voice** (usual for velocity edits, freezes and reverses): draw a `volume` lane to 0 on the linked audio over the range (invoke the `media-use` skill for volume lanes), or trim the audio clip around it, and the music carries the range. When the voice drops out its duck releases, so check the music level across the range.

## Velocity curve shapes

Shapes in the spirit of CapCut's curve presets; `fx.py ramp --shape <name> --duration <data-duration>` scales one to the clip, and its `points` are the starting point you move onto the beats.

| Shape | Feel |
|---|---|
| `montage` | two slow hits in one clip |
| `hero` | one held hero moment |
| `bullet` | near-freeze in the middle |
| `jump-cut` | a skip forward mid-clip |
| `flash-in` | arrives fast, settles |
| `flash-out` | leaves fast into the cut |

- Put the slow troughs on the hits and the fast stretches between beats and across cuts. `npx hyperframes beats` writes the beat file in music-file seconds; `fx.py beats --beats <file> --clip-start <data-start> --clip-duration <data-duration>`, with the music clip's own start and media start, gives each beat's `t` inside the clip (`--bpm` builds the grid from each beat's index instead, so rounding never drifts).
- Cut at the fastest frame; `whip-pan`, `flash-white` and `motion-blur` sit on those seams.
- Re-run `fx.py ramp` after moving points: a `bullet` curve is cheap, but a `flash-in` start eats source quickly.

## Freeze, reverse, boomerang, stutter

These are prep or placement steps. The new files go in `{project}/edit/hyperframes/assets/fx/`.

- **Freeze:** HyperFrames cannot freeze mid-source. Export the still with `ffmpeg -ss T -i <clip> -frames:v 1`, split the clip at T, place the still as its own clip for the hold, and resume the source with `data-media-start=T`. Usually drop the voice over the hold and add `record-scratch` or `camera-shutter` on lane 13.
- **Reverse:** trim to the range first, because `reverse` buffers the whole input. Reversed speech sounds wrong, so drop the voice and let the music carry.
- **Boomerang:** forward then reversed, concatenated, from 2 s of source or less.
- **Stutter:** the same source range placed two or three times back to back, with the linked audio repeated with it, or the words desync.

After any of these, every later `data-start` shifts by the change in length. Move them by the same delta, captions and sound hits included.
