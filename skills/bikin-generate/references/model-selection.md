# Model selection

Load this when a shot needs a model the plan did not name, a retake needs a capability the planned model lacks, or the user asks which model to use. The plan in `previz/quote.json` stays the default; a switch is a choice with a price.

## Contents

- The method
- Capabilities and the fields that carry them
- Consistency across shots
- Hints as of 2026-10

## The method

1. Name what the shot needs, from the shot list and the failure you are fixing: start frame only, start and end frame, recurring character, dialogue, a length, a resolution.
2. Find candidates live: `fal.py models --category image-to-video` (reference-to-video endpoints are listed there too), `--category text-to-video`, `--q <family>`, `--recent` for new releases. Descriptions say which inputs a model takes.
3. Read `fal.py schema <endpoint>` for each candidate; the schema decides, not the name.
4. `fal.py price <endpoint>` for each finalist, and compare per take: a per-second price times the seconds against a per-video price. Tell the user the difference from the planned endpoint before the first call.
5. Run one take, review it, then commit the rest of the scene to it.

`visual.model_hints.video` in the style lock names capabilities the look depends on (strong stylization, limited motion, stepped frames); a model that fights the look wastes every take, however good its realism.

## Capabilities and the fields that carry them

- **End frame.** `end_image_url`; some also take ordered middle keyframes. Use it when a shot must land on a composition (a match cut, a reveal), with an end frame drawn from the bible or a board variant.
- **References and elements.** Kling's `elements` is a list of `{frontal_image_url, reference_image_urls: [1-3 more angles]}` cited in the prompt as `@Element1`; its reference-to-video endpoints add `image_urls` cited as `@Image1`, and cap elements plus images at a small total. MiniMax reference-to-video takes `reference_image_urls` (and video and audio clips) cited as "Image 1", "Video 1". The schema's descriptions give the citation form and the limits; `fal.py schema` truncates long descriptions, so check the model page on fal.ai when an array's item shape is unclear. Feed `canonical.png` as the frontal or first image, the turnaround or `face.png` as the extra angles.
- **Native audio and dialogue.** `generate_audio` or `audio`. Speech comes out lip-synced on models that say so, often only in some languages (Kling translates others to English), and audio changes the price on some models. For exact lines in a chosen voice, generate the picture silent and run a lip-sync model on the final VO, made first under `--stage generate` into `audio/vo/vo-<shot_id>` with its voice kept in `audio/vo/voice.json`.
- **Lip-sync.** An image plus `audio_url`; the output length follows the audio, which usually has a minimum length.
- **Resolution.** Higher tiers cost more and are often upscales of a lower native mode. Match the delivery resolution; drafts at the lowest tier are a fair way to test a prompt on an expensive model.
- **Prompt expansion.** Some models rewrite prompts by default (`enable_prompt_expansion`, `prompt_expansion_mode`). Turn it down when the model keeps adding things the shot does not want.
- **Multi-shot.** `multi_prompt` makes several shots in one call. Keep one shot per call here: a take per shot is what selects and the edit expect.

## Consistency across shots

Identity and look drift more between models than between takes. Keep a character's shots on one model where possible, and a scene on one model unless a shot needs a capability the others lack. When a switch is unavoidable, review the new take against a neighbouring select, not only against the bible.

## Hints as of 2026-10

Verified live against `fal.py models` and `fal.py schema` on 2026-10-28; prices not checked. Treat them as a starting search, not a list: models churn, and newer ones may beat all of these.

| Need | Endpoint | Notes |
|---|---|---|
| Hero character shots | `fal-ai/kling-video/v3/pro/image-to-video` | start frame, `elements`, end frame, native audio, 3–15 s as a string enum, no seed |
| Character from references | `fal-ai/kling-video/o3/pro/reference-to-video` | `elements` + `image_urls`, optional start/end frame, aspect 16:9, 9:16, 1:1 |
| Long or keyframed shots | `kling/v4/image-to-video` | 3–30 s integer, end and middle keyframes, no aspect field, no seed |
| Long with audio | `bytedance/seedance-2.5/us/image-to-video` | 4–30 s, end frame, native audio on by default, aspect follows the image |
| Multi-reference subject and style | `minimax/h3/reference-to-video` | up to 9 images plus video and audio refs, seed, aspect field |
| Cheap B-roll | `bytedance/seedance-2.0/fast/image-to-video`, `fal-ai/kling-video/v2.5-turbo/standard/image-to-video`, `alibaba/wan-3.0/image-to-video` | Seedance fast is 480p/720p, 4–15 s; Wan has a seed and a 480p tier |
| Lip-sync onto VO | `minimax/h3-max/lip-sync/image-to-video` | audio at least 5 s, output matches the audio, seed |
| Text-to-video inserts | `kling/v4/text-to-video`, `bytedance/seedance-2.0/fast/text-to-video` | only for shots the board left without a frame |
