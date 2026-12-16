# Coded assets

With `providers.image: coded` the bible is drawn, not generated: every canonical, plate and cutout is an SVG you write, and the edit renders them through HyperFrames, so what you draw is what ships. The same folders, names and `refs.json` entries hold, in the same order of work (each location's layout table, then its master plate, then character poses and states); only the file type and how a picture is reviewed change. `coded.py` (`uv run {skill-root}/scripts/coded.py`, `--help`) sizes, checks and snapshots them.

## What an SVG asset is

- One root `<svg>` with a `viewBox`, no `width`/`height` needed; compose and the edit scale by the viewBox, and `h` in the shot list is a fraction of the frame, so a cutout's viewBox is its own bounding box with the feet on the bottom edge and a small margin, nothing else. A plate's viewBox is the project aspect (1920×1080, 1080×1920).
- Everything inline: shapes, gradients, patterns, filters and text with `font-family` from the system list. No `<script>`, no `href` to a file or URL, no web fonts: `coded.py check` refuses them, because the renderer runs offline and a missing font redraws the character.
- Draw the look the style lock describes, in its palette: paper craft is flat fills with a 1–2 px lighter edge and a soft `feDropShadow`; line art is strokes with `stroke-linecap: round`; low poly is triangles; flat explainer is geometry with no outline. A look the catalog marks as not drawable in code (photoreal, painted, 3D rendered, physical materials) is not drawn: say so and let the user pick a provider or a look.
- Group what the edit will move or swap, with ids the shot list and the animation pass can name: `#head`, `#arm-l`, `#arm-r`, `#leg-l`, `#leg-r`, `#eyes`, `#mouth`, and every loose part by its name (`#tail`, `#ear-l`, `#hair`, `#scarf`). Give each movable group its joint as `data-pivot="x y"` in viewBox units (the neck for `#head`, the shoulder for an arm, the root of a tail): the edit swings arms and legs when the character walks or gestures and lets the loose parts arrive late after every move, which is what stops a figure moving like one stiff sticker. Let a part overlap its neighbour under the joint, so a rotation opens no gap. Keep every pose of a character on the same proportions: copy the canonical and move the parts, rather than drawing a new figure, so identity holds the way a reference image would.

## Files

- `canonical.svg`, `turnaround.svg` (the four views side by side in one viewBox), `face.svg` for close-ups, `expressions.svg` and `outfits.svg` as the sheet asks. `refs.py` indexes `.svg` as it does `.png`.
- Plates: `plates/<name>.svg` at the project aspect, layered back to front (sky, far, mid, ground) as groups, with the empty ground band where feet go, drawn from the `## Layout` table. Give whatever moves in the place its own group and id (`#clouds`, `#curtain`, `#lamp`, `#leaves`, `#water`), since a shot's `ambient` sways, floats or scrolls a group by that id and a plate drawn as one picture can only drift. Derived framings are a `view` in the shot list rather than a new file, since an SVG loses nothing when zoomed.
- Cutouts: `cutouts/<pose>.svg` per pose, transparent by nature, so there is no green key and no `layers.py cut`. State cutouts (`<pose>.mouth-open.svg`, `<pose>.eyes-closed.svg`) are copies of the pose with only that group changed, same viewBox, so a swap lands pixel for pixel; `coded.py check` lists the state ids it finds.
- Review: `coded.py frames --files <the set of .svg files> --out-dir <their folder> --aspect <project aspect> --contact <folder>/contact.jpg` renders the whole set the way the edit will in one HyperFrames launch; look at the contact sheet (a cutout at 9:16 shows on black, which is fine) and fix the SVG, not the picture. The PNG beside an SVG is its snapshot, never the asset; `refs.py` indexes the SVG.

## Checks before the gate

- `coded.py check` clean on every SVG (viewBox, no script, nothing external).
- Every character's poses share one scale: the same figure height in each pose's viewBox, or the feet will jump between poses on screen.
- Snapshots looked at against the sheet's `## Do not change` list and, for plates, against the `## Layout` table, band by band; `refs.py sync` after any change, as always.
