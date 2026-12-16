# Voice, music and sound effects

Everything here is made or bought through the project's providers (`status` → `providers.voice`, `providers.sfx`), then placed on its lane and mixed. Paid fal calls go through `uv run {skill-root}/scripts/fal.py run <endpoint> --args @<file> --project {project} --stage edit --units <n> --out {project}/audio/<vo|music|sfx> --name <id>`: the project and stage make fal.py check the gate and budget and log the cost, and its sidecar JSON records the endpoint and args so a line can be remade in the same voice. Read `fal.py schema <endpoint>` before an endpoint's first call and `fal.py price <endpoint>` for the billing unit; tell the user what a batch costs before running it.

## Voiceover

Reuse `audio/vo/voice.json` when generate already created it for a lip-sync shot's line: that voice is already on screen. Lines come from `story/script.md` and the shot list's `vo`. By provider:

- `local` (the default): `npx hyperframes tts` on-device (`media-use`): pick the voice and rate once, keep them in `voice.json`, and say in the report that the voice is synthetic on-device, so the user can choose a paid voice if it is not enough.
- `host`: your own speech tool in this session, the same voice settings for every line, recorded in `voice.json`; with no such tool, local.
- `elevenlabs`: called directly with `$ELEVENLABS_API_KEY`, and counted against the budget like any paid call (see ElevenLabs below); keep the voice id and settings in `voice.json`.
- `fal`: find a current model with `fal.py models --category text-to-speech`; known good in October 2026, to verify rather than pick from: `elevenlabs/tts/eleven-v4` for named voices, audio tags and character timestamps; `google/gemini-3.8-flash-tts` (`style_instructions`) for delivery directions and two-speaker dialogue; `fal-ai/minimax/voice-design` for a voice designed from a description, then a MiniMax speech model with the voice it returns.

When the bible describes a voice, it is the brief: design a voice from it, or match a prebuilt voice and put the description's delivery into the style field. Once chosen, every line in the project uses the same provider and voice args, kept in `audio/vo/voice.json`, because a voice that drifts between lines reads as a different person. TTS is usually billed per character.

One file per line or per scene (`audio/vo/vo-<shot_id>.mp3`). A line longer than its shot is a finding for the user (trim words or extend the shot), not something to fix by speeding past about 1.1×.

## Sound effects

Cues come from the shot list's `audio_cues`, the style's `sound_design` and what is visibly happening. Describe the sound physically, not by name of the moment: "short dry paper rustle, close, small room".

- `local` (the default): HyperFrames `media-use` resolves bundled offline effects and Openverse sounds; CC BY sounds need their credit in the delivery note. A cue the library cannot cover is named to the user, who may switch the provider.
- `fal`: `fal-ai/elevenlabs/sound-effects/v2` with `text`, `duration_seconds` (0.5–22) and `loop` for beds.
- `elevenlabs`: called directly with `$ELEVENLABS_API_KEY` (see ElevenLabs below).

## ElevenLabs

ElevenLabs has no script of its own, so `production.py cost` is its one path through the gate and the cost log. Before each call or batch, `uv run {skill-root}/scripts/production.py cost --project {project} --stage edit --endpoint elevenlabs:<tts|sfx> --usd <estimate> --check`: exit 1 means the gate or the budget refuses it (no budget set, or the spend would pass it), so report its reasons and make no call. After the call, the same command without `--check` and with the amount billed (the characters or seconds times the plan's rate) logs it.

## Music

The user's own track, or a generated one when the project has a paid provider: `fal.py models --q "music generation"` (October 2026: `google/lyria-3.5` and `minimax/music-3` for scored beds, `fal-ai/stable-audio-3` variants for instrumentals, `mureka/api/generate/song` for songs with vocals), or a music model on kie.ai through `kie.py run` with `--estimate-usd` from its page. A free project cuts to the user's track or to no music; say so rather than generate unasked.

Licensing decides whether the video survives upload. A commercial track the user does not license gets claimed or muted on YouTube and muted on Instagram and TikTok outside their in-app libraries; for trending sounds, tell the user to add the sound in the app and keep a music-free export. Generated music carries the model's own terms on commercial use; read the model page. Beside every file in `audio/music/` write `<stem>.license.json` with `{"source": "user"|"<endpoint>", "title", "license", "risk"}`, generated tracks included; fal.py's `<stem>.json` is the call record, not the licence. Deliver copies these into the delivery note and flags a track without one.

Cut music on phrase ends and end on a resolved note or the button rather than a fade mid-phrase, unless the style says otherwise.

## Mix

Place VO on lane 11 (`vo-<line>`, group `voice`), music on 12 (`music-<name>`, group `music`, `data-timeline-role="music"`), sound effects on 13 (`sfx-<name>`, group `sfx`). Carve the bed against the `voice` group with `media-use`'s `carve.mjs` (it needs `@hyperframes/core` in the project; name `--bed` and `--voice` when detection guesses wrong), then confirm with `npx hyperframes check`. Put a `truepeak` limiter last on the master bus at −1.5 dBTP so the mix stays legal before deliver normalises it.

Level sound effects against the music under them, not at a fixed gain: the bed swings 30 dB across a film, so a fixed whoosh is 40 dB over a quiet intro and lost under the drop. `uv run {skill-root}/scripts/mix.py level --project {project} --write` sets each cue's `data-volume` by its role: ui and whoosh 8 LU under the bed, texture (pages, clocks, paper, ticks) 12 under, riser 5 under, hit level with it. Set `data-sfx-role` on a cue the file name misreads. A cue over a near-silent bed is flagged rather than levelled: lift the music there (a gain ramp on the bed) or confirm by ear that the effect should stand alone.

`mix.py check --project {project}` is the gate's `mix` check: the summed mix at −16 to −14 LUFS and ≤ −1 dBTP, and no cue more than 4 LU over its role. When `earshot` is installed, the gate adds its launch-film critique of the same mix as advisory; read its fixes, and run `earshot critique <final.mp4> --video <final.mp4>` without `--fast` before shipping a launch film, since sound on the cuts and music presence need the full run.
