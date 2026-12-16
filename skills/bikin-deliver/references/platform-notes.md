# Platform exports

Loaded for rendering, QC fixes, the delivery note and upload copy. Paths are relative to `{project}`; scripts run as `uv run {skill-root}/scripts/qc.py <subcommand>` (`--help` lists them).

## The plan

`qc.py plan --project {project}` prints one render master per distinct canvas size and frame rate with its `commands`, run in order, and the platforms that share it. A platform it does not know exits 1: use the nearest entry and name it as a stand-in in the note. The specs are dated, so at a limit's edge (a 3-minute Short, a 140-second post on X) tell the user to confirm it on the platform's help page.

## Rendering

Deliver is the first and only render of the cut: each master comes from `edit/hyperframes/` through its `commands` from the plan, in order (`edit/picture-lock.mp4` is the source only when that file exists), then copy it to each of its platforms' `final.mp4`. A 4K master renders from the 1920×1080 composition with `--resolution landscape-4k`, an integer supersample that only works at the same aspect. Confirm each master is non-empty and its `ffprobe` duration matches the root `data-duration` before using it. A platform with a conversion in the plan gets it from the master.

The plan renders on the GPU when the machine has one (`gpu` in its output says which, and why): the render commands carry `--gpu --browser-gpu`. Without one, Chrome draws every frame in software, and the plan's render commands carry `--workers N` (`workers` in its output says how many, and why), because HyperFrames' own choice falls back to one worker there; that is about twice as fast on 8 cores (a 30 s coded reel in 2.5 to 5 minutes instead of 6 to 13, three.js at about 1 s per frame instead of 2). Splitting the film into spans rendered side by side is no faster than the workers, and each span holds its own copy of the footage frames in memory. A render that runs the machine out of memory is redone with `qc.py plan --workers off`. Say the expected time before starting a render. A GPU render that fails or differs from the snapshots is redone with `qc.py plan --gpu off`.

Effects are part of the approved lock; `edit/fx.json` lists them, and each one gets a snapshot in review, since effects are where a render most often differs from the Studio preview the cut was approved in.

Captions and on-screen text sit inside the platform's `safe_zone` and `caption_band` (pixels at the preferred resolution, in the plan). Look at a frame from each captioned moment of every final, since QC measures signals and cannot see a caption under TikTok's right rail.

Put each platform's caption file beside its final as the plan says: a copy of `edit/captions.srt`, or `qc.py vtt` for WebVTT.

## QC

`qc.py check deliver/<platform>/final.mp4 --platform <platform> --project {project} --out deliver/<platform>/qc.json` (the project supplies `target_seconds`); each check carries its measured value, expectation and fix. Look at frames too (first, last, one per scene, each fx moment): a file can pass every check and still show the wrong thing.

Fix what deliver owns from each check's `fix` and run `check` again until it passes: loudness and true peak with `qc.py loudnorm` to a new file per export, so the composition stays untouched (still off target afterwards means the mix needs a limiter, edit's fix); faststart with `qc.py faststart`; codec, pixel format, frame rate or resolution by re-rendering with the right flags, since re-encoding a wrong canvas only hides it.

A warning deliver does not own (a frozen picture, silence gaps, black frames, a length more than 10% off target) goes to the user as a question, once per finding ("a 2.4 s freeze at 0:31; is that the held title?"): an intended one is recorded in the note's `## Decisions`, anything else reopens edit. A failure inside the cut (a black first frame, a length outside the platform's limits) reopens edit.

## Revisions

Once a master exists, a change to part of the cut costs only that part. The change still goes through the edit gate first (`reopen edit`, the fix, `gate-check`, submit, approve), because a patched master has to match an approved composition. Then `qc.py patch --project {project} --span <start>-<end>` (repeat `--span` for each changed stretch) renders those seconds with a quarter second of margin on each side, compares the margins with the master, splices the spans in, keeps the old master as `<size>.prev.mp4`, logs the spans in `<size>.patches.json`, and rebuilds and checks every final the master feeds.

Spans are film seconds covering everything the change touches: the shot itself, a transition into or out of it, a sound effect whose tail crosses its edge. A refusal (exit 1, "widen the span") means a margin no longer matches the master, so the change reaches past the span; widen it rather than `--force`, which leaves a visible seam. The margin check sees picture well and sound only roughly, so after a change to the mix itself, patch every stretch whose sound moved, or render in full. Platforms with an aspect conversion are listed under `redo`; run their conversion again from the new master.

To let the user watch the files in a browser, run `qc.py serve --project {project}` in the background and give them the URL. It sends `no-store` and versions each link, so a refresh shows the new file. It listens on 127.0.0.1; use `--host 0.0.0.0` only when the user asks to open it to other machines, since it then serves to anyone who can reach the port.

## Delivery note

`qc.py note --project {project}` writes `deliver/delivery-note.md` from the plan and the `qc.json` files and keeps its `## Decisions` section: write there the reframe choice, each accepted warning with the user's reason, any stand-in platform and CC credits owed, then run `note` again after each QC pass.

Offer titles, descriptions, captions and an upload checklist per platform without writing them unasked; the rest of this file is for when the user wants them.

## Upload copy

Copy limits change; these were current in October 2026, so say "check the current limit" for anything near one.

Draw the copy from `brief.md`, `story/hooks.md` and the cut itself. The title or caption promises what the first three seconds deliver, because a mismatch costs more watch time than a plain title. Lead with the hook in words the audience searches or says, put the keyword early, keep hashtags few and specific, and offer two or three options per platform.

Every platform:

- AI disclosure: realistic AI-generated or altered people, places or events need the platform's label (TikTok's AI-generated content label, YouTube's altered or synthetic content setting, Meta's AI info label). Most of this suite's output qualifies; tell the user where the toggle is.
- Music: upload with the licence the delivery note records; for a trending sound, add it in the app over the music-free export.
- Captions: upload `captions.srt` where the platform takes one, since auto-captions mishear names and jargon.

Per platform:

- **TikTok**: caption up to 4,000 characters; pick the cover frame at upload (frame 0 is the default); upload the original file, not a re-saved copy.
- **Instagram Reels**: caption up to 2,200 characters; the hashtag cap has been tightening, so check it; the grid shows a 3:4 crop of the cover, so keep cover text inside the centre 1080×1440.
- **YouTube Shorts**: 3 minutes or less and vertical or square to count as a Short; title up to 100 characters; link a related long video from the Short.
- **YouTube**: title up to 100 characters, about 60–70 visible in search; description up to 5,000 characters, the first two lines above the fold; chapters as timestamps in the description from 0:00, at least three, each 10 s or longer; custom thumbnail 1280×720, under 2 MB, needs a verified account.
- **X**: post text 280 characters on a free account; the video autoplays muted, so the first seconds need captions on screen.
- **LinkedIn**: post up to 3,000 characters, about 210 visible before "see more"; upload the SRT; a custom thumbnail is allowed.
- **Facebook**: the SRT file name carries the language (`name.en_US.srt`); feed shows 4:5 at most.
- **Vimeo**: SRT or WebVTT; length and storage follow the plan; set a custom thumbnail from a frame.
- **Web**: serve the MP4 with faststart (QC checks it), a poster image from a strong frame, and WebVTT for `<track>` (`qc.py vtt`).
