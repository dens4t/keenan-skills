# Aspect conversion

A platform that does not accept the composition's aspect gets a conversion to its `preferred` aspect in `assets/platform-specs.json`. Ask once per project which conversion to use, then record the choice in the `## Decisions` section of `deliver/delivery-note.md` so later sessions and other platforms reuse it.

## The choice

- **Canvas blur fill** (the default, and the answer when the style lock's `edit.blur_default` is `canvas-blur` or absent): the whole frame, scaled to fit, over a scaled-up, blurred and slightly darkened copy of itself that fills the bars. Nothing is cut off; the picture gets smaller.
- **Center crop**: the frame scaled to cover the target and cropped. Fills the screen; loses the edges, which is fatal when the subject or text sits there.
- **Tracked reframe**: a crop window that follows the subject shot by shot. Best result for people and action, slowest to make.
- **Letterbox**: fit with black bars. The convention for film ratios wider than 16:9 going into 16:9 (a 2.39:1 short film on YouTube), where blur fill would look like a phone video.

When the style lock says `none`, the style avoids blur: suggest center crop or letterbox instead, with the reason.

## Building it

Each target aspect gets its own small HyperFrames project, `deliver/_reframe/<aspect>/` (`npx hyperframes init`), at the target's default resolution and the master's frame rate. It places the master render as media, not the edit composition, and renders to the platform's `final.mp4`:

- Blur fill: the `bikin-fx` skill's `canvas-blur` entry builds it; here only the QC difference matters: sound stays on the front copy (`data-has-audio="true"`, the back copy muted).
- Center crop: one `<video>` scaled to cover, checked by snapshot at every shot for a subject drifting out of frame; nudge per shot with a keyframed offset where it does.
- Tracked reframe: nothing in this stack tracks a subject automatically, so invoke the `hyperframes` skill and author the geometry: sample frames from each shot of the master (about two per second), read where the subject is, and keyframe the crop window between those positions, holding still while the subject holds. Tell the user it is placed by eye and takes time per shot.
- Letterbox: one `<video>` fitted on black.

`qc.py canvas-blur` (`--fill black` for letterbox) does blur fill or letterbox with FFmpeg alone, for a finished file the user brings or when HyperFrames cannot render here.

## Captions and text

Blur fill and letterbox shrink everything, captions included: check that captions in the final are still readable (nothing meant to be read under about 28 px) and inside the target's `safe_zone`.

Crop and tracked reframes cut the frame's edges, and burned-in captions with them. Render a caption-free master from a copy of the composition (copy `edit/hyperframes/` to `deliver/_reframe/src/` and add `data-hidden` to the `captions` host in the copy, leaving the locked cut untouched), then copy the captions host into the reframe project and position it in the target's `caption_band`.
