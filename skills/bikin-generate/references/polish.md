# Polish

Lip-sync, then stabilize, then interpolate, then upscale: lip-sync models are trained and priced for ordinary resolutions and read the face best before anything has resampled it; stabilizing first gives the interpolator steady motion to fill between; upscaling last means every paid step before it ran on fewer pixels and the upscaler sharpens the final frames.

## When each step helps or hurts

- **Lip-sync** helps a speaking face in `MCU`/`CU`, frontal or 3/4. It hurts a profile, a face under 10 % of frame height, a mouth covered by a hand or mask, and stylised faces with no real mouth anatomy (some 3D toys, minimal cartoons), where models invent lips. Swap styles (paper, cutout, flat 2D, pixel) lip-sync by mouth swaps on rig shots in the edit; a generated take in a swap style gets the model only when the user wants it. VO-only shots are synced only when the speaker is on screen; name the shot with `--step lipsync`.
- **Stabilize** helps footage-like takes with shake that is not meant: drone wobble, a generated "locked-off" shot that drifts. It hurts intended motion: found footage, VHS, handheld UGC, a deliberate whip or shake effect, and stepped looks whose jitter is the style (paper, clay, stop motion). It crops slightly (`optzoom`); check that framing still holds the action.
- **Interpolate** helps smooth looks generated below delivery fps (a 16 fps take for a 24 fps cut). A stepped look (stop motion, claymation, paper or anime on twos or threes, pixel art) stays uninterpolated, because smoothed in-betweens are exactly what kills it; the edit holds frames on twos instead. Interpolation smears fast crossing limbs and hands; look at those frames.
- **Upscale** helps a take below delivery size. Generative upscalers (SeedVR-type) add detail and can change faces, text and fine pattern; precision upscalers (Topaz Proteus/Gaia) stay closer to the source. For identity-critical close-ups prefer precision; for soft wides generative can be better. Upscaling never fixes a take that failed review.

## After each paid step

- After lip-sync, check identity: contact sheet against the bible's `face.png` and the original take, since models can redraw the lower face, shift skin tone, or soften teeth into a blur. Check the line lands: mouth closed in gaps, no chewing during silence, sync at the first and last word.
- After upscale, look at faces, hands and any text at full size; reject over-sharpened halos or invented texture.
- After interpolation, scrub the fastest motion at 2–4 tiles a second.

A polished file that fails these checks stays unpicked: the original remains the select, and the user hears what failed and what you would change (another endpoint, skipping the step). The polished file becomes the select only by `selects.py pick`, which keeps the original under `originals`.

## Choosing an endpoint

Endpoints change faster than this file. Search live (`fal.py models --q lipsync`, `--q "video upscale"`, `--q interpolation`), read `fal.py schema` and `fal.py price` for the two or three newest, and prefer the one whose limits fit the take (length, resolution, file size) at the lowest price per second. Pass a choice with `--endpoint STEP=ENDPOINT`; an endpoint the script has no builder for gets `video_url` (and `audio_url`) plus `--extra-args STEP=@file`.

Hints as of 2026-10-29:

| Step | Endpoint | Fits |
|---|---|---|
| lipsync | `fal-ai/sync-lipsync/v3` | default; any length, `sync_mode` decides a length mismatch (`cut_off` used) |
| lipsync | `veed/lipsync/v2` | simple video + audio, cheap retry |
| lipsync | `fal-ai/kling-video/lipsync/audio-to-video` | 2–10 s video, 720–1920 px, audio 2–60 s, ≤ 5 MB |
| upscale | `fal-ai/seedvr/upscale/video` | default, generative; `target_resolution` 720p–2160p |
| upscale | `topaz/upscale/video/precision` | precision; `model` Proteus for live action, Gaia CG or Theia for CG and animation (set via `--extra-args`) |
| upscale | `fal-ai/bytedance-upscaler/upscale/video` | `enhancement_preset` `aigc` for generated takes; its `target_fps` default 30 retimes, so the script sends delivery fps |
| interpolate | `fal-ai/film/video` | default; `num_frames` in-betweens per frame |
| interpolate | `topaz/interpolate/video` | `target_fps`; keep `slowdown_factor` 1 unless slow motion is the intent |

## Cost

Each paid step is a fal call at the planned take length, so on a long film polish can add a meaningful share of the generation spend. Previz quoted it; when the plan here is larger than the quote (more shots under delivery size than expected), say what it adds before running.
