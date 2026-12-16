# Compositing frames from plates and layers

A frame generated fresh re-imagines the whole scene: the path turns, the pond swaps sides, characters jump across the 180° line, and references do not stop it. A composited frame cannot drift, because the plate is the same pixels every shot and every placement is a number. `layers.py --help` documents the fields and commands; this file is how to choose the numbers.

## What exists before you board

The bible owns plates and the starter cutouts: per location a `## Layout` section in `bible/locations/<loc>/sheet.md` (camera side, horizontal bands with their height ranges, what is screen-left and screen-right, the 180° line, fixed props) and plates at `bible/locations/<loc>/plates/<name>.png`; per character `bible/characters/<id>/cutouts/<pose>.png` (props under `bible/props/`). `refs.json` lists them as `layout`, `plates` and `cutouts`. A location with no plate, or a shot needing a reverse angle or another time of day (a new plate, not a derived one), goes back to `bikin-bible` before you composite it.

## Placing a character

Coordinates are fractions of the output frame. `x` is the sticker's centre, `y` is where its feet sit, `h` its height.

- **Feet on the ground band.** Put `y` inside the band the layout says characters stand on (the path, the floor), mid-band unless the action says otherwise. A `y` above the band floats; below it stands in the foreground grass.
- **Sides from the layout.** Who is screen-left and screen-right comes from the layout table and stays for the whole scene; the camera never crosses the 180° line it names. Note the side in `notes` too.
- **Height by depth.** At one depth a character keeps one `h` across every shot that uses the same plate and view; read it off the first approved wide and reuse it. Two characters side by side keep their relative heights from the bible.
- **Facing.** `flip` mirrors a sticker for screen direction. It also mirrors asymmetric details, so when the bible locks one (a bag on the left shoulder, a parting), make a mirrored pose instead of flipping.
- **Order.** Later layers paint on top; put the nearer character last. `contact: true` adds a ground shadow where feet touch a lit floor; `shadow` (default on) is the paper drop shadow.

## Framing closer: view or derived plate

A medium or close shot of the same setup is the master plate framed tighter, never a new generation. `view: {cx, cy, zoom, blur}` crops at compose time: `cx`/`cy` are the plate point the frame centres on, `zoom` ≥ 1. A framing used across several shots, or one with background blur, is better made once with `layers.py derive --project {project} --plate LOC/mid --name cu --cx ... --zoom ... --blur ...`, which writes a named plate the shots reference with no view.

When a view is set, layout positions move. A plate point `px` (fraction of the plate width) lands in the frame at `(px − x0) × zoom`, where `x0 = clamp(cx − 1/(2·zoom), 0, 1 − 1/zoom)`; the same for `y` with `cy`, and `h` scales by `zoom`. Use it to keep the feet in the path band and each character on its side after the push in.

## New poses

The bible made a starter set (front, 3/4 left, 3/4 right, walking, key expressions). When a shot needs a pose it lacks, make it into the same folder:

1. Write the sticker prompt to a file: the style anchors, the character's anchor and wardrobe variant verbatim, the pose, then: one subject on a perfectly flat pure #00FF00 background filling the canvas, no ground, no cast shadow on the background, no scenery, generous margin (a thin white die-cut border is fine for paper and cutout styles). A green subject goes on magenta #FF00FF instead and is cut with `--key FF00FF`. Attach the character's canonical image or an existing cutout as image 1 so identity holds.
2. Generate to `bible/characters/<id>/cutouts/raw/<pose>.png` through the image provider (below).
3. `uv run {skill-root}/scripts/layers.py cut {project}/bible/characters/<id>/cutouts/raw/<pose>.png --dest {project}/bible/characters/<id>/cutouts`, then look at the cutout: no green halo, no missing limbs or bitten edges. Regenerate what fails.
4. Tell the user the new cutouts so `bikin-bible` runs `refs.py sync` and refs.json lists them.

Images come from `status` → `providers.image`; `production.py providers --project {project} --stage board` prints the live provider's command template. `coded` is an SVG you draw (a new pose is the canonical copied with the parts moved, saved straight to `cutouts/<pose>.svg`, no raw and no cut); `host` is your own image tool (none in this session → say so and draw it coded); `fal`, `kie` and `codex-cli` run with `--project {project} --stage board` so the gate and cost log apply (read `fal.py schema` once per endpoint; ask for png); `bikinmotion` spends the signed-in account's image credits through the bikinmotion tools instead — `get_credits` for the balance and per-image cost, `create_upload` plus `credits_image.py upload <img> --url <upload_url>` for each reference image, `generate_image` (prompt, aspect, refs, label), `get_image` until `ready`, then `credits_image.py save --project {project} --stage board --out <path>.png` on its reply. Write each prompt to a file first.

## Building and checking frames

`layers.py compose --project {project} --check` until it reports nothing skipped, then `layers.py compose --project {project}` writes `board/frames/<id>.png`; where the plate or a cutout is an SVG it writes `board/frames/<id>.html` (the placed `<img>`s, the same geometry the edit gives a rig clip) and snapshots every such frame to its PNG in one HyperFrames launch (`--no-snapshot` writes the HTML only while placing). Look at every frame against the location's layout table: feet in the ground band, the fixed elements where the table puts them (the pond behind, not beside), each character on its side, heights consistent with the neighbouring shots, no sticker cut off by the frame edge unless the shot means it.

## Frame modes beyond composite

- `edit`: for photoreal and 3D looks, where pasted stickers read as stickers, or as a harmonize pass over a composite. Give the shot its `plate` and `layers` as for a composite; `layers.py compose` writes the base to `board/composites/<id>.png`. Then run an image-edit model with that composite as image 1 and the prompt "keep the layout and the placement of every character exactly; ..." followed by what to unify (light, contact shadows, edges). Write the result to `board/frames/<id>.png` and compare it with the composite: a moved character or a changed background is a failed edit.
- `generate`: inserts no plate covers (a hand on an object, an abstract shot). Use a multi-reference image model, attaching each entity's `canonical` (plus `face` for close-ups) and citing them by order ("the girl from image 1"); the prompt is the style anchors, each entity's anchor with its `wardrobe` variant, then composition, pose and light, then the locks. With `fal`, write the args to `board/args/<id>.json` and run `--args @board/args/<id>.json --project {project} --stage board --out board/frames --name <id>`; tell the user the `fal.py price` total before a batch.
