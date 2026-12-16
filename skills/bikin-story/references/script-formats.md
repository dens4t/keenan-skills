# Script formats

`script.md` is parsed by the storyboard skill into shots and by the bible skill into characters, locations and props, so its shape is a contract: the scene index first, then the body in the profile's format.

## Scene index (every format)

A table `Scene | Location | Characters | Seconds`, one row per scene, ids `s01`, `s02` … in order (the shot list's `scene` field), closed by a `Total: N s` line whose rows sum within ±10% of `target_seconds`. Location and character ids are kebab-case and match the treatment's character list, since the bible files sheets under those ids. Characters lists who appears on screen; an unseen narrator is a voice, not a character, and goes in the VO line.

## Screenplay

Fountain plain text inside a ```` ```fountain ```` fenced block, so Markdown does not reflow it. Each scene heading ends with the scene id in Fountain's scene-number marks and the next line notes its seconds:

```
INT. ATTIC - NIGHT #s01#
[[12 s]]
```

Cue names are the treatment's character names in capitals; a character's first appearance in action is in capitals too, so the bible finds every entrance.

## Beat script

One table `Scene | Time | Visual | VO / on-screen text | Audio cue`, one row per beat, `Time` as absolute seconds contiguous from 0 to the scene index total with no gaps, and every entry in the `VO / on-screen text` column prefixed `VO:` or `TEXT:` so the edit can tell voice from captions. A pre-hook is its own first row.

## Two-column A/V script

One table `Scene | Time | Video | Audio`, a row per segment, `Time` as `m:ss` ranges contiguous from 0:00; `SUPER:` marks on-screen text in either column, `SOT:` an interviewee's sync sound, and interviewees are characters in the scene index.

## Music video

The script stage is off for `music-video` by default; the lyric and beat map belong to the board. When the user enables it, one table `Scene | Section | Time | Mode | Action | Lyric cue`, one row per song section, `Mode` narrative or performance.

## Duration math

Write to the rates `script.py check` applies: 2.5 spoken words a second (a 12 s scene holds about 30 words), 3 on-screen words a second with no card under a second, and about a quarter of a dialogue scene unspoken for reactions and movement. The pre-hook's 0.5 s counts toward the total. Generated shots run 5–10 s, so total seconds ÷ 5–10 is the rough shot count the previz quote will price.

`uv run {skill-root}/scripts/script.py check --project {project}` reports the total against ±10% of `target_seconds`, index and body scene for scene, words over each scene's seconds, gaps in beat times, and the character and location ids the bible will file. Fix every problem it lists; its warnings are judgement calls.
