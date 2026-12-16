# Intake

The outcome is an open project, `{project}/production.json` from `production.py init`, and `{project}/brief.md`. Every stage skill reads the brief without this conversation in the room, so it carries everything the user told you and everything you decided.

Mine the user's message first: it usually names the format, the platform or the look, so ask only for the gaps, one or two questions at a time.

The creative choices (format, aspect, length, run mode, providers, look, edit, hooks, framework, structure, effects, captions) are the user's, made in the composer, preselected with what their message already settled. The page carries format, aspect, length, run mode and providers, so chat is for what it does not hold: a budget when a paid provider is chosen, music, missing tools.

Skip the page only when the user has named their picks or said in their own words to leave them to you. Your sense that the choices are obvious is not that signal: whatever you choose for them lands in the brief as their decision, and every stage then defends it.

## Pick the profile

A `Format` the user picked in the composer is the profile, and their `Aspect` and `Length` override its defaults. Otherwise `production.py profiles` prints each profile's stages and defaults. Signals:

| The user describes | Profile |
|---|---|
| Vertical reel, TikTok, Shorts, under ~90 s, made from scratch | `short-reel` |
| YouTube video, video essay, documentary, several minutes | `long-form` |
| Narrative with characters and dialogue, festival or film feel | `short-film` |
| A story told in an animation style (paper craft, anime, clay…) | `animated-story` |
| Teaching or selling an idea, product, process | `explainer` |
| Visuals for a song | `music-video` |
| Their own clips to cut, caption, add effects | `footage-edit` |
| Their clips plus generated B-roll or inserts | `hybrid-edit` |
| Launching a SaaS, app or software tool: launch day, landing page, Product Hunt | `launch-film` |
| One new feature or changelog item of a software product, a short post | `feature-drop` |
| Their screen recording of an app, walked through with voiceover | `product-walkthrough` |

When two fit, pick the one whose gates the work needs and say why in a line. When the signals are thin, propose config `vid.default_profile` (default `short-reel`). Turn on a stage the profile leaves off when the work needs it (`production.py enable`): a recurring character in an explainer or reel needs the bible.

## What the brief holds

`brief.md`, short and in plain prose or a small table:

- Goal and audience: what the viewer should feel, know or do.
- Profile, source (generated, footage, hybrid or coded), platforms, aspect, target length. For `long-form`, the kind: narrative, video essay, documentary or tutorial, because it decides whether the script is a screenplay or an A/V script.
- Providers: the parse's `providers`, else config `vid.image_provider`, `vid.video_provider`, `vid.voice_provider` and `vid.sfx_provider`; they go to `init --providers` and every stage reads them from `status`, so the brief only names them. Two traps to catch now: `host` is the assistant's own image or video tool, so a session without one says so here rather than at the style stage; a coded image provider under a photoreal, painted or 3D-rendered look fails at style, so offer a look code can draw (the composer marks them *drawable in code*) or a provider. `bikinmotion` (image only) is the signed-in account's image credits through the bikinmotion connector — "pakai kredit bikinmotion", "use bikinmotion credits for the images", "kredit gambar" map to `image=bikinmotion`; it needs no key and no budget, only the connector and credits on the account (`get_credits` reports the balance and per-image cost).
- Budget in USD only when `status` reports `paid_providers` (fal, kie or elevenlabs on any capability): propose config `vid.default_budget_usd` and say the previz quote confirms the real number before any video is generated.
- Run mode: the composer's `Run mode` line, else ask once proposing *auto after script* (the story is where their taste lives; everything after it is checkable against its gate), saying that on auto you review each gate yourself and stop only for money, a failing check, or something only they can supply.
- Look and feel in the user's words, plus any reference links or images (copy local files into the project).
- Characters, places or products that must stay consistent.
- Software profiles (`launch-film`, `feature-drop`, `product-walkthrough`): the product's URL or the pages to capture, a demo account or demo data that is safe to show, its logo and design tokens (colours, fonts), and the features in order of importance, because every shot is built from the product's real UI. `product-walkthrough` also needs the recording paths, recorded like footage.
- Fixed elements: brand, logo, music track, voice, dialogue, required lines, deadline.
- Footage projects: the clip paths as the user gave them. `bikin-edit`'s footage intake copies them into `footage/source/` and leaves the originals untouched, so record the paths rather than copying.
- Open questions you could not settle.
- `## Selections`: the composer block as pasted, or the same `Label: value` lines from a chat choice; omitted when the user left everything to you. Every line is one the user saw and answered, since story, style and fx read a `Juno chooses` as the user handing that section over.

With `Video: coded`, `init` sets `source: coded`: generate is off, previz closes on a recorded $0 quote (an animatic from `coded.py build --animatic` is optional, offered when the user wants to feel the timing), and the edit builds the film from the board with `coded.py build`. Say so in a line, since it is the normal case.

For long form, tell the user the scale once: at 5–10 seconds per generated shot, ten minutes is 60–120 shots, and the previz quote will show what that costs before anything is spent. There is no length cap.

## Open it

Open the project once the composer block is pasted back or the user has told you to skip it, because `init` fixes the profile, aspect, length, run mode and providers the page decides. Slug from the title, lowercase and hyphenated. `production.py init --root {projects-folder} --slug <slug> --title <title>` with the parse's `init_args`, `--platforms`, and `--budget` when a paid provider is among them (without a paste, `auto after script` is `--run-mode auto --auto-from style` and `auto` is `--run-mode auto`); write `brief.md` into the project; tell the user the project path. Then route the manifest's `next_stage` to its skill with the project path: treatment and script → `bikin-story`, board → `bikin-storyboard`, any other stage → `bikin-<stage>`.
