# Animation pass

Assembly gives a rig shot its layout and a camera move; this pass makes the characters alive in it: they breathe, blink, talk on their words, and move like the style moves. The style lock's `visual.animation` sets the rules (`timing`, `easing`, `motion`, `secondary`, `idle`, `blink`, `lip_sync`, `stabilize`, `notes`); read it first, because the same push-in is right on twos for paper craft and wrong for a smooth 3D look. It runs after the user approves the rough cut and before `bikin-fx` and the lock, on `edit/captions.json` made from that cut with `transcribe.py film`: transcribe before the animation pass; `--allow-silent` only on the user's say-so.

What each shot gets, by how it was made:

- **Rig shots**: the schedule, applied: swaps, idle, acting and ambient.
- **Generated shots** (`lip_sync: model` looks): no swaps. Check each select's motion against its board frame and action (`footage.py contact`): identity, screen side, no morphing. A speaking shot is lip-synced by `bikin-generate`'s polish step; when its select is not yet the polished take, route it there rather than swap mouths over a generated face.
- **Footage shots**: only the stabilize decision. Stabilize with `footage.py stabilize` when the lock says `stabilize: true` or the user asks; found footage, VHS and handheld UGC keep their shake, which is the look. Point the clip at the stabilized file and keep the original in `footage/source/`.
- **Stills**: the camera move only.

## Schedules

`uv run {skill-root}/scripts/animate.py schedule --project {project}` writes `edit/animation/<shot>.json` per shot: blinks, idle and mouth intervals per character layer and the swap events that realise them, snapped to the lock's timing at the project fps. It is seeded, so a re-run gives the same schedule; change `--seed` when the user dislikes a blink pattern, and keep the seed you settle on. It refuses a speaking swap shot without captions, and its warnings name what else is missing: a pose with no `eyes-closed` or `mouth-open` cutout goes to `bikin-bible`, a dialogue shot with no known speaker takes `--speaker SHOT=ID` or a `speaker` field from the storyboard.

`animate.py html --project {project} --copy-assets` turns the schedules into HyperFrames pieces: per character layer, a `<div>` with the assembled `<img>`'s id and box that stacks the base pose and its state images, and one script per shot of `tl.set` swaps and idle tweens at global time. Replace each assembled `<img>` with its `<div>`, and put the script inside the main timeline's build, where the timeline variable is `tl`, before it registers. Animate the character through the `<div>` (moves, turns, hops), so every state moves together.

## Acting and ambient

The cast acts from data, not from whoever writes the tweens: each rig or coded shot carries `acting` beats (`{who, do, at}`) and each rig shot its `ambient`, written at the board. `schedule` plans every beat as eased segments with the animation principles already in them (a counter-move first, squash and stretch that keeps the figure's area, rise and fall on separate eases, loose parts or a skew drag arriving late, an overshoot and a settle), scaled by the lock's `visual.animation.motion` numbers and held on the step grid for `twos` and `threes`. `html` returns them with the swaps: a `-mv` wrapper inside each character layer, overlays to append to the clip under `append`, and the script.

The board wrote the beats before the cut existed, so retime them here: `edit/acting.json` (`{"<shot>": {"acting": [...], "ambient": [...]}}`) overrides the shot list without staling the board. Put each beat on the word or the cut it answers (`edit/captions.json` has the words): a reaction starts two or three frames after its cause, never on it, and a beat that `schedule` reports as delayed or running past the shot is moved rather than left to queue. Then `schedule` and `html` again; the plan is seeded, so only what changed moves.

`animate.py move` prints the same beats for a character inside a coded fragment. What no move covers (a prop handed over, a door, a two-character action) is hand-written with `hyperframes` on the same wrapper, every tween eased, and named in the shot's `notes`; the gate fails a layer that travels with no ease.

Keep the idle running under moves, and let holds be holds: a stepped style reads as handmade because poses are held, so the answer to stiffness is a beat with a strong anticipation and a landing, not constant motion.

## Review

`animate.py strips --project {project}` writes one sheet per acted shot, each beat sampled every 0.2 s: read a row left to right for the counter-move, the action in few frames, the landing and the late parts, since a still at the midpoint shows none of them.

One `npx hyperframes snapshot --review --json` call, read against each rig shot's board frame: each character on its side of the 180° line, feet on the ground band, faces swapping cleanly in the same place (a state that jumps was cut on its own; `bikin-bible` recuts it with `--group`), nothing popping between shots, the mouth closed in every pause.

Show the user the pass applied, in the Studio preview, before invoking fx; no render is needed.

The pass is done when `animate.py check --project {project}` passes (the gate's `motion` check: every cast shot has beats, every place its ambient, both placed in the composition, strips made) and when every rig shot has its schedule applied, every speaking shot has lip-sync (swapped here, or a polished select from generate), each generated shot's motion was checked, and each footage shot's stabilize decision is recorded in `edit/animation/<shot>.json` or was run.
