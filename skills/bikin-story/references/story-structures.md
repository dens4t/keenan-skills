# Story structures

Pick the structure that fits the profile and the length, name it in the treatment, and turn its percentages into the beat budget. A concept the length cannot hold is cut down or given a longer `target_seconds`, agreed with the user; squeezed in, it produces scenes too short to land.

## Turning a structure into a beat budget

Each beat's seconds is its share of the structure times `target_seconds`, rounded to whole seconds (half seconds in reels), with the last beat adjusted so the total is exact; the hook takes its own beat at the front, since its timing is fixed in seconds, not percent. `uv run {skill-root}/scripts/script.py budget` does this for the built-in structures (`structures` lists them) or for your own shares with `--beats`.

## The structures

`assets/story-structures.json` holds them, grouped narrative, persuade and explain, by video type, long form and music video, each with its beats and timings, what it suits and any notes. An entry's `budget` names the `script.py budget --structure` it maps to; the rest take `--beats` with shares read from their beats.

For a music video the treatment maps the song's sections (intro, verse, chorus, bridge, outro) with timestamps and says which carry narrative and which performance, since the script stage is off for `music-video` and the lyric and beat map are built in the board.
