# The blur family, mattes and cutouts

## Which blur

| The user means | Effect |
|---|---|
| The aspect changes and there are bars to fill ("blur the background" in CapCut's Canvas menu) | `canvas-blur` |
| Same frame, busy background behind a person | `portrait-blur` |
| A fast move should smear | `motion-blur`; `zoom-blur` for a punch |
| Miniature or toy-town look | `tilt-shift` (experimental) |
| Hide a face, plate, address or screen | `privacy-blur` (no tracking) |
| Text has to stay readable over busy footage | `frosted-glass` panel behind it |

"Blur the background" means canvas blur when the aspect is changing and portrait blur when it is not; when both could apply, ask.

## Canvas blur: 16:9 into 9:16

The style lock's `edit.blur_default` names the default treatment for aspect changes.

- **Background:** a second `<video>` of the same source, `muted`, with the same `data-start`, `data-duration`, `data-media-start` and rate (or rate lane) as the picture, `object-fit: cover` over the whole 1080×1920 frame, on an fx lane with a `z-index` below the picture. Treat it with `--grading '{"effects":{"blur":0.6},"adjust":{"exposure":-0.15}}'`: at that crop (about 3.2× scale) every detail has to dissolve, and the slight darkening keeps the foreground dominant.
- **Foreground:** the picture clip with `object-fit: contain`, full width (1080×608), centred vertically, so captions in the lower band sit on blurred image instead of hard black.
- Both copies decode, which doubles the cost of that range, so keep the background copy for the ranges that need it.
- **9:16 source in a 16:9 frame:** the registry block `yt-vertical-fill` (blurred-scale, mirror or copy side fills).
- **Check:** a snapshot at a fast-motion moment. The two copies must stay in lockstep, so a lagging background means its timing attributes differ from the picture's.

## Mattes and cutouts

`uv run {skill-root}/scripts/matte.py` makes the subject layer (`matte`, `cutout`, `blur-bg`; `--help` for the models and flags), written into `{project}/edit/hyperframes/assets/fx/`. `--engine {vid.matte_engine}`, rembg by default, its first run downloads a model which the script announces; try `hyperframes` when edges are poor; `fal` is paid: quote with `fal.py price`, get the user's OK, run with `--project`.

Check the edges in snapshots: hair, hands, mic arms and held objects are where the model drops or flickers, and flicker is what `--smooth` is for.

## Portrait blur in the composition

Apply media-treatment `effects.blur` (about 0.5) to the picture clip itself, then place the cutout on an fx lane above it with identical timing and a `z-index` above the picture. A strong blur spreads the subject's colors into a halo around its edges: lower the blur, or use `npx hyperframes remove-background <clip> --background-output plate.webm` and put the subject-free plate under the blurred layer.

## Single clip

`uv run {skill-root}/scripts/matte.py blur-bg <clip> --strength 20 --dest <new file>`. The strength is the gaussian sigma in pixels (20 soft at 1080p, 40 heavy), so scale it with resolution. The audio is copied.

## Motion and zoom blur

Blur one to three beats that snap (slams, whips, spins, punches) and leave slow drifts and text the viewer is reading sharp. The registry `motion-blur` component smears selected elements; root `data-motion-blur="on"` smears the whole frame at render time, video included, and is the one that integrates zooms and spins. Invoke the `hyperframes` skill for motion blur.

## Tilt-shift

Stack a blurred duplicate of the clip over the sharp base, with a `mask-image` linear gradient that is transparent across the middle band: CSS cannot blur selectively, which is why this uses two media layers. Check the band edges in snapshots, and label the result experimental.

## Privacy blur

Treatments blur the whole layer they are on. To blur a region, put a duplicate of the clip above the original, pixelate or blur the duplicate, and clip it to the region with a `clip-path` keyed by hand every 0.25–0.5 s across the range. Nothing here tracks motion, so step through every frame of the range in snapshots.

When the region cannot be keyed reliably (fast motion, many faces), cover it with a sticker or box, cut away, or use an external tracker. Tell the user privacy blur is best effort and to check it before publishing.

## Frosted glass

Put a panel behind the captions or cards with `backdrop-filter: blur(22px)` over a dark glass base and scrim; invoke the `hyperframes` skill for overlays. It works in any render browser, where the registry's Liquid Glass blocks need WebGPU.
