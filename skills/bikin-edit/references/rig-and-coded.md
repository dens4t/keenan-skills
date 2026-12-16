# Rig and coded shots

No take exists for these shots: they are built in the composition from the board's own pieces, so the layout is the approved one. `coded.py build` places every coded fragment and holds a rig shot's board frame until `footage.py assemble` replaces it with the layered clip; a missing plate, cutout or fragment blocks and goes back to `bikin-storyboard`.

- **Rig shots** (`generate.mode: rig`, or the quote's mode): `footage.py assemble` builds the clip from the board's plate and layers. Animate the whole div with `hyperframes` from `camera` and `action`: slow scale for a push-in, the plate moving less than the characters, a walk as a slide along the ground band with a small bob, a turn as a swap between poses of the same entity (another file in its `cutouts/` folder, shown and hidden at the moment); keep feet on the band and each character on its side, and keep moves few, because layered styles read as handmade only while pieces move like pieces. Faces come in the animation pass. Check snapshots against the board frame.
- **Coded shots** (`generate.mode: coded`): `coded.py build` inlines `board/code/<shot>.html` at its clip's start under the contract in `coded.py --help` (a fragment that uses CSS animations or timers: rewrite its motion as tweens on `tl`); a `<div class="clip coded" data-code="...">` that `footage.py assemble` emitted is filled the same way, with `T0` set to the clip's `data-start`. Files the fragment references by relative path (`../../bible/...`) are copied into `assets/` and repointed. An SVG cutout works wherever a PNG does, so a rig shot of a coded project assembles and animates like one of stickers. A character inside a coded fragment acts from the shot's `acting` beats like any other: `animate.py move --project {project} <shot> --who <id> --target '<its wrapper selector>' --height <px on screen>` (`--part tail='#cat-tail'` for each loose piece) prints the timeline calls for the fragment's script, with the anticipation, squash, arc and follow-through already in them; paste them rather than hand-writing the move, since the gate looks for their marker.

## Module looks

When the look's stored `reference` has `kind: "module"`, the look is code: a canvas or three.js ES module whose `render(t, variant)` draws the 1280x720 frame for any instant, a pure function of time (`runtime` in the reference says the rest). Run it, never redraw it by hand or generate it:

1. Write `reference.code` to `assets/modules/<reference.path>` and each `reference.deps` entry to `assets/modules/<key>`, so the relative imports resolve. Map the bare `three` import to a local three.js r160 with an import map in the composition's head, and declare the fonts the runtime names with `@font-face` from local files.
2. Adapt a copy per film, not per shot: the subject, the character's avatar and clips (`makeActor`, `poseActor`), the copy and the palette change to the project's; the moves, the light, the texture pass and the opening reveal stay. A `variants` look keeps the variant the lock's notes name.
3. Each shot is a coded fragment: a `<canvas>` host sized to the clip, a `<script type="module">` that imports the adapted module and awaits `init()` inside `window.__hf.buildReady["<shot>"]`, then draws the module's canvas into the host from the composition's time, `render((time - T0) % loop_seconds + offset, variant)`, in an `hf-seek` listener (`e.detail.time`) or a GSAP proxy tween's `onUpdate` on `tl`. `offset` picks which stretch of the loop the shot plays, so shots do not all open on the reveal. Nothing reads the clock.
4. Snapshot each shot at its start, middle and end against its board frame and the reference's `beats`, then render the module spans at draft quality, as for three.js below; software WebGL is slow, so keep one module instance per fragment.

## Three.js and CSS3D shots

A camera moving through a three.js scene with real UI on CSS3D planes is the suite's depth look; its failures show up only in the render, after 30 minutes of it, so build against them from the start:

- CSS3D writes each plane's `transform` on every frame, so a GSAP tween on that same element is overwritten in the render even when snapshots look right. Tween an inner element of the plane.
- Text belongs to the object it labels: put it inside that object's plane, sized to stay inside the frame at the camera's closest framing. A label floating beside a sample leaves the frame when the camera pushes in.
- The end card holds the camera still, centred, to the last frame, because a move after the final line reads as a mistake.

Before submitting, render each three.js or CSS3D span at draft quality (`npx hyperframes render --quality draft --start <s> --end <e>`) and look at it beside the snapshots.
