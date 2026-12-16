# Shots: product promos, launch films, feature videos

Load this file once per film. A shot recipe is one tuned motion-design move (a hero card arc, a dealt grid, a type-and-filter demo, a closing lineup) written for HyperFrames; this file covers choosing shots, ordering them across a film and the rules review kept enforcing. Invoke the `hyperframes` skill for motion craft (ease by role, stagger, title holds and sizes, transitions with a cause, motion blur, the beat grid), which this file does not repeat.

## Finding a shot

- A recipe is two catalog items: its entry `effects/<id>` and its build file `shots/<category>/<id>`. The bikinmotion `list_recipes` tool browses both sections; fetch each chosen one with `get_recipe` (detailed) and store it with `catalog.py put`, after which the commands below read it from the project (`fx.py --project {project} <subcommand>`: the flag goes before the subcommand).
- `fx.py search "<the move>"` matches the user's words; `uv run {skill-root}/scripts/fx.py list --family shot [--category <c>]` lists shots by category.
- `fx.py show <id>` prints the recipe's Timing and Tuning tables and its Traps, values tuned over many review rounds that a shot rebuilt from its name alone loses: read them every time; `--full` (the build prose) when building a shot for the first time.
- Every shot is `verified: false` until a HyperFrames render proves it. Tell the user, then look hard at its snapshots: `snapshot --zoom` on text, and `--angle iso` on any 3D shot.

## The recipe is the floor

- Adapt durations, element counts, layout and copy to the content; the recipe keeps its structure, motion grammar and rhythm.
- A value a Traps bullet names (a minimum hold, a blur floor, a stagger limit, a texture scale) can go up but never down: each one marks a shot review caught reading cheap, blurry or jittery.
- Re-skin every recipe from the product's tokens; the recipe's placeholders are not the look.

## Product first

Capture any page the product already has with `uv run {skill-root}/scripts/capture.py` (`--help`): per state it writes a 2x full-page texture, 4x crops of the hero elements you select and a JSON of their coordinates, and a `--steps` file clicks through the product so each state a shot shows (a panel open, an item added, a button pressed) is its own capture to animate between. A shot then moves a cursor to a measured element and swaps or crossfades states, where a single screenshot can only be pushed in on. Capture, because a hand-rebuilt copy reads fake beside the real one, and hand-build UI only where no page exists (an abstract opening, a brand segment, a standalone showcase), at publication grade. Type, layout and colour come from the product's design system, source or computed styles, since a promo skin unrelated to the product reads as an ad for something else; a departure the story needs gets its reason to the user first. Scrub customer, personal, internal, secret and live data before capturing, because a capture keeps everything on the page (public demo data stays only when the brief confirms it), and give document and report shots mock content at real density in the product's own typography, because viewers pause and read every word.

## Sequencing across the energy arc

The default shape of a 30–60 s film for a web product with several features; depart from it on purpose. In a 15 s film or a single-feature product, merge stages but keep the opening hold and the peak close.

| Stage | Share | Energy | Job | Look in |
|---|---|---|---|---|
| Brand open | 8–12% | low | the wordmark lands and holds ≥1 s, then hands off to the product | opening |
| Hero | 12–15% | medium: slowest pace, richest finish | one subject and one complete action arc ≥3 s that sets up the product's core unit (a card, a row, a doc) | opening, camera |
| Feature climb | 55–65% | alternates between mid-high and low | one feature per shot, with breather cards between | ui-entrance, interaction, data, typography, effects |
| Launch close | 13–16% | the film's peak | each feature shown sends one representative element in around the wordmark, then a sign-off hold ≥1 s | outro |

- List the product's features first and map each to a shot and the recipe it is built from, written in the shot's `recipes`: a core feature with no shot means a reshoot later, and a shot with no recipe is rebuilt from its name alone.
- Reserve the rests in each shot's slot before you place any motion: settled information holds ≥1 s and a batch entrance ends on a 0.5 s rest. Holds fitted in after the animation get squeezed out.
- Alternate high-energy shots (dealing, stacking) with steady ones (interaction, reading); a run of high-energy shots reads as noise, and the alternation is the rhythm.
- Put the densest shot (document or report) second or third from last, just before the peak.
- Breather title cards: ~1.8 s each, 2–4 per film, one after every 1–2 feature shots or as a lead-in before an important feature. A card that repeats the closing line gets cut.
- Choose each seam's transition after the shots are placed (the transition category); its time comes out of the two neighbouring shots' budgets.

## Taste rules

**Rhythm**

- **Start slow.** The first version is almost always too fast: in review, feedback only ever asked for slower. The hero's action arc runs ≥3 s, and simulated typing, filtering and clicking run at real human speed, so a viewer could follow along.
- **Key information breathes.** Anything that carries information (a title card, a number, a finished grid) holds still ≥1 s before the cut, with the longest holds on the opening and closing wordmark.
- **Speed comes from acceleration, not constant speed**, which reads as a cheap slideshow. Batch entrances get faster as they go, with uneven gaps, tied to a physical metaphor such as dealing cards (an abstract flood never converged in review; the metaphor passed first time), and the full board then holds 0.5 s.
- **Lock to the beat in timing, not in amplitude.** With a strong-beat track, cuts and motion land on beats. Whole-frame or camera hits (a frame scale pump, a shake, a flash frame, a negative frame) are ≤3 per film, on the strongest hits, ≥16 beats apart, because every-beat frame hits read as camera judder; a beat-pump run lasts ≤4 beats and appears at most once; the other beats move only the hero element's layer, and the list of kicks is a pool to choose from, not a trigger list. One use of a set-piece counts once, even when it contains three flashes or three cuts.
- **One motion idea per shot.** A technique (fly-in, stack, page flip) leads only once per film; cut any shot that repeats information or footage.

**Camera and look**

- **Keep the camera steady.** Handheld shake on a bright UI film reads as a rendering bug; only a dark atmospheric piece takes a tiny amount, and you check its frames.
- **Give the opening one subject:** one hero element with a complete arc (spotlight, push in, hover, edge light, settle). A group moving together cannot carry a first impression.
- **Choose the angle shot by shot.** Dense shots (lists, stacks, grids) face-on; text close-ups from the side at eye level; a tilt only for a reason you can state, since a tilt applied to the whole film was rolled back.
- **Close-ups of an object:** a side tilt, a stack tall enough to show volume, an orbiting camera, a dark material backdrop that contrasts with the main scene (brushed metal, for example), and a pull-back that carries the viewer into it.
- **Fly-ins land in real layout slots.** An element left floating above the page reads fake; extend the scroll rather than overlap the page.
- **Glints and sheens:** at most one per shot, on the hero only, clipped by its border-radius; batch entrances carry themselves by their motion and get none. Light spilling past a rounded corner is the classic cheap look.
- **The close is the film's energy peak:** a crane move, stage light, particles. First versions of a close are too timid, so push it one notch further.
- **Text in a 3D shot lives in the same 3D space:** page coordinates, the same camera, lifted with translateZ and casting a shadow; flat text over a 3D scene looks detached.

**Legibility**

- **Text is either texture or meant to be read.** Text meant to be read gets full size and contrast, judged by its effective size (fontSize × every ancestor's scale × cos(rotateY)) measured on rendered frames, and tested at 480 px wide, as on a phone. Small text inside screenshots is texture: blur or dim it so nobody tries to read it, and delete text that is meant to be read but cannot be.
- **Keep UI sharp in 3D.** Chromium rasterizes a 3D layer at layout size and then scales it up, so rasterize textures at 2–4× their display size and scale them down; magnify with CSS `zoom` rather than `transform: scale`, converting the translation for the zoom (Tx = 960/zoom − cx at 1920 wide) so the framing does not drift; crossfade from the page texture to the 4x hero crop in ~0.2 s during the push. Blurry text is a resolution problem, so look at the capture scale and the scaling path first; depth of field is for mood only.
- **Everything stays deterministic:** any pseudo-random value comes from mulberry32 seeded with the element's index, so every frame renders the same way twice.
