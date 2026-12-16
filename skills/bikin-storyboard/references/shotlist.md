# The shot list and its frames

`board/shotlist.json` is what `uv run {skill-root}/scripts/shotlist.py validate` checks; its `--help` lists the schema, the modes and every error. These are the conventions it does not explain.

## Shot fields

- `id` is `s<scene>-sh<shot>`; it names the frame and every take file, so once frames exist a new shot gets a new id (`s01-sh02b`) and nothing is renumbered.
- `speaker` is the one character whose lines play over the shot, on screen or not; the edit's animation pass moves that mouth and no other, so a shot where two characters talk is split.
- `duration` is the shot's time on screen; `generate.seconds` (paid modes) is the clip requested: at least `duration`, a value the endpoint's `fal.py schema` allows, within its clip limit (5–10 s is typical), and a longer beat becomes several shots.
- `wardrobe` maps each on-screen entity to the refs.json variant on screen (`{"mira": "raincoat", "attic": "night"}`), omitted meaning its default; generate pastes the named variant, so a variant only drawn into the frame is lost in the clip.
- `image_prompt` is the full prompt an `edit` or `generate` frame was made from and `motion_prompt` the full prompt for the clip, so a shot reruns from itself alone; a paid motion prompt asks for modest camera and subject motion, so the composed layout survives the clip.
- `audio_cues` carry `sfx:`, `music:` or `vo:` prefixes; `fx` are effect ids from the lock's `edit.fx_preset`; `notes` carries screen direction, cut points inside the shot, and lyric or beat position.
- `recipes` lists the catalog items a `coded` or composition shot is built from, as the project stores them (`"shots/camera/cursor-guided-tour"`, `"effects/kinetic-slam"`, `"visual/riso"`), so the edit and the gate can hold the shot to them; `"none"` with a `recipe_reason` only after the catalog was searched and nothing fits. `validate` refuses a coded shot without it and a recipe the project has not stored.
- `acting` is what the cast does in a rig or coded shot, as beats the edit animates from: `{"who": "<character id>", "do": "<move>", "at": <seconds into the shot>}`, with `dir`, `amount`, `to`, `emotion` where the move takes them (`shotlist.py --help` lists the moves; the edit's `animate.py` builds each with its anticipation, squash, arc, follow-through and settle from the style's motion numbers). Write it from the script's verbs: who reacts to whom, who arrives, who leans in, who deflates. A listener acts too, and a character on screen past 4 s gets more than one beat, because a figure that only stands in its board pose reads as a cardboard stand however good the frame is. `"acting": "none"` with an `acting_reason` is for a held stare that is the point. `validate` refuses a shot of 1.5 s or longer whose cast has no beats.
- `ambient` is what the place does in a rig shot: `{"do": "drift"}` (the plate pushes in a little, so the room breathes), `flicker` or `pulse` at a light (`"at": {x, y}`), `motes` or `rays` in the air, `steam` at a cup, `sway`, `float` or `scroll` on a prop layer or an SVG group (`"what": "curtain/closed"` or `"#clouds"`). Take it from the location sheet's `## Ambient` list; `validate` refuses a rig shot of 3 s or longer without it, or `"none"` with an `ambient_reason`.
- `frame_mode` is `composite` (plate plus cutout layers placed by fractions) wherever the location has a plate, because only fixed pixels hold layout from shot to shot; `edit` (an image-edit pass over the composite) for photoreal and 3D looks where stickers read as pasted, or to harmonize; `generate` (a fresh image) for inserts no plate covers. With `coded` images an insert is a `coded` shot or a composite on a plate drawn for it.

## Shot types (`type`)

Use the standard codes so previz and edit read them the same way: `EWS`, `WS`, `MWS` (knees up), `MS`, `MCU`, `CU`, `ECU`, `OTS`, `POV`, `2S` (two-shot), `INSERT` (hands, object), `TOP` (overhead). Faces hold best from `MCU` to `CU`; a face in a `WS` is a few dozen pixels and drifts first, so put identity-critical beats in closer shots. Dialogue that will be lip-synced needs the speaker's face clear and frontal or 3/4 in `MCU`/`CU`.

## Coverage and continuity

Per scene, establish (`WS`/`EWS`), work in (`MS`, `MCU`, `CU`) with inserts for objects that matter, and cut back out when geography changes. Keep the 180° line, eyelines and matching sizes in shot/reverse shot, and record screen direction in `notes` ("mira screen-left, facing right") so the next shot's frame keeps it; movement direction carries across cuts. Change size or angle between consecutive shots of one subject, since two near-identical generated frames cut as a jump cut, and board cutaways and inserts to cover continuity breaks between generated clips and give the edit room to trim.

## Shot density by profile

Starting points; the style lock's `edit.avg_shot_seconds` and the script override them.

| Profile | Typical shot | Notes |
|---|---|---|
| short-reel | 0.8–2 s on screen | Hook shot in the first second; generate 3–5 s clips and let the edit cut inside them |
| long-form | 4–8 s | Breathing room; B-roll inserts every 2–3 talking shots |
| short-film | 3–6 s | Coverage per scene as above |
| animated-story | 4–7 s | Fewer, held shots; motion is costly and drifts |
| explainer | 4–8 s | One visual per narration beat of the A/V script |
| music-video | 1–2 bars | Cut on downbeats; at 120 BPM in 4/4 a bar is 2 s. Shorter cuts in the chorus, longer in verses |
| hybrid-edit | 2–4 s inserts | Generated shots fill gaps between footage; match the footage's camera feel |
| launch-film | 2–5 s | One feature per shot on the launch arc: brand open, hero, feature climb with breather cards, launch close |
| feature-drop | 2–4 s | One feature only: its name, the feature working, the wordmark |
| product-walkthrough | 4–8 s | One screen action per segment of the A/V script, cut from the recording; coded title, callout and end-card inserts |

## Modes (`generate.mode`)

- `status` → `providers.video` decides what is open: with `coded` (the default) every shot is `rig`, `still` or `coded`; `host`, `fal` and `kie` open the paid modes too.
- In those terms a character scene is a rig on a plate, and a title, diagram, map, 3D turn or particle beat is a coded shot.
- With a paid provider `rig` stays the default when the lock's visual family is paper craft, cutout, collage, flat 2D or puppet, since those styles move like layers anyway and cost nothing.
- Otherwise the shot is image-to-video from the composited frame, which starts the motion from a locked layout.
- `endpoint_hint` with `fal` is an endpoint id from `fal.py models --category image-to-video`, picked against `visual.model_hints.video`, and previz prices from it; with `kie` it is the kie.ai model id and previz prices it from `--prices`.
- `rig`, `still` and `coded` need no `seconds` or `motion_prompt`.

## Coded shots

- A `coded` shot's fragment is `board/code/<id>.html` under the contract in `coded.py --help`; `validate` requires the file. The storyboard owns the fragment's look and layout; the edit owns its timing against the cut.
- Write each fragment from its own recipes rather than from one template: `validate` fails a board where one fragment structure sits under four or more shots and a third of the film, because a layout repeated shot after shot reads as a slide deck. Shots that are one idea are one shot with cuts inside it.
- Frames of coded fragments come from ONE call, `uv run {skill-root}/scripts/coded.py frames --files {project}/board/code/<id>.html@<seconds> ... --out-dir {project}/board/frames --aspect <aspect>` (no `--project` with `--files`), which renders every fragment in one launch (one `snapshot` per shot starts Chrome per frame). `@<seconds>` picks the instant, since a fragment at 0 is before its animation; `shotlist.py contact` then tiles the sheet. A fragment's motion does not show in one frame, so also render three or more instants of each (one `--out-dir` under `{project}/board/review/` per instant, because a frame is named by its file) and judge its recipe on those.
- In a coded project (`status` → `source: coded`) the board is the shot list plus frames and nothing is generated. A film the edit will build as one composition lists its shots with `"source": "composition"`, which `validate` accepts; when the composition exists first, `shotlist.py from-composition --project {project} --composition edit/hyperframes --dest board/shotlist.json` derives the list from it (a clip's `data-recipes` becomes the shot's `recipes`) and `coded.py frames --project {project}` (no `--files`) snapshots each shot's time from the composition.

## Placing layers

The same numbers place a PNG sticker on a generated plate and an SVG cutout on a coded one (`layers.py compose` reads `x`, `y`, `h`, `view` either way).

Coordinates are fractions of the output frame. `x` is the sticker's centre, `y` is where its feet sit, `h` its height.

- **Feet on the ground band.** Put `y` inside the band the layout says characters stand on (the path, the floor), mid-band unless the action says otherwise. A `y` above the band floats; below it stands in the foreground grass.
- **Sides from the layout.** Who is screen-left and screen-right comes from the layout table and stays for the whole scene; the camera never crosses the 180° line it names. Note the side in `notes` too.
- **Height by depth.** At one depth a character keeps one `h` across every shot that uses the same plate and view; read it off the first approved wide and reuse it. Two characters side by side keep their relative heights from the bible.
- **Facing.** `flip` mirrors a sticker for screen direction. It also mirrors asymmetric details, so when the bible locks one (a bag on the left shoulder, a parting), make a mirrored pose instead of flipping.
- **Order.** Later layers paint on top; put the nearer character last. `contact: true` adds a ground shadow where feet touch a lit floor; `shadow` (default on) is the paper drop shadow.

## Frames

Frames compose at the project aspect. Build in this order, because each step fixes what the next places on: the location's layout table and plates (the bible's), derived plates for closer framings, cutouts for every pose the shots need, composite frames, then fresh images for inserts only. A pose the bible lacks is made here into the bible's `cutouts/` folder (a sticker, or an SVG when images are coded) and named to the user so `bikin-bible` syncs refs.json.

Images come from `status` → `providers.image`; `production.py providers --project {project} --stage board` prints the live provider's command template. `coded` is an SVG you draw; `host` is your own image tool (none in this session → say so and draw it coded); `fal`, `kie` and `codex-cli` run with `--project {project} --stage board` so the gate and cost log apply (read `fal.py schema` once per endpoint; ask for png); `bikinmotion` spends the signed-in account's image credits through the bikinmotion tools instead — `get_credits` for the balance and per-image cost, `create_upload` plus `credits_image.py upload <img> --url <upload_url>` for each reference image, `generate_image` (prompt, aspect, refs, label), `get_image` until `ready`, then `credits_image.py save --out board/frames/<id>.png --project {project} --stage board` on its reply (`insufficient_credits` sends the user its buy link). Write each prompt to a file first.

Composite frames cost nothing: `uv run {skill-root}/scripts/layers.py compose --project {project} --check`, then without `--check`. It writes `board/frames/<id>.png`; for coded (SVG) plates and cutouts it writes `board/frames/<id>.html` and snapshots every composite to its PNG in one launch.

## Draft boards

When the user wants to iterate on timing and composition first, draw drafts to `board/drafts/<shot_id>.png`: plain SVG blocking (boxes for figures, a line for the ground) rendered in one `coded.py frames --files <drafts> --out-dir board/drafts` call, or a fast, cheap text-to-image model when the project has one. `board.md` shows drafts where finals are missing; generate needs finals, so `validate` counts only `board/frames/`.
