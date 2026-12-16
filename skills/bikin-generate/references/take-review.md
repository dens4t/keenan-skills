# Take review

Judge a take beside the board frame, the bible's canonical images for everyone on screen, and the neighbouring selects in the scene. It passes when it does what the shot list says and has none of the failures below inside the part the edit will use; a flaw outside that window (the edit cuts inside a long clip) is not a reject: pick the take with `--note` giving the usable range (`usable 1.0-3.5s`), which the edit reads from `selects.json` `notes` and keeps its window inside.

## Failures and what to change

| Failure | Where it shows | Retake change |
|---|---|---|
| Hands and fingers morph, merge or multiply | Any frame with hands in motion; worst mid-gesture | Simplify the action ("hands rest on the table"), frame hands out, or a model stronger on anatomy; a new seed alone rarely fixes it |
| Face drifts or melts | Turns, close-ups, the last second | Attach `face.png` as a reference, shorten the shot, reduce head motion in the prompt |
| Identity drift from the bible | Hair, colours, marks, proportions, outfit against the canonical and `locks` | Add or strengthen references (elements), restate the anchor and the do-not-change items, keep the model the character's other shots used |
| Text garbled | Signs, screens, labels, captions in frame | Keep text out of generated frames; put it in as an overlay in the edit |
| Physics breaks | Objects passing through each other, liquids, cloth, walking feet sliding, things appearing from nowhere | Fewer simultaneous actions, slower motion, a shorter shot, a model better at that material |
| Camera ignores the prompt | A push-in that pans, a static shot that drifts, wrong direction | Put the camera move first in the prompt in plain terms, one move per shot, turn down prompt expansion |
| Action ignores the prompt | The character does nothing or something else | One verb, stated early and concretely; use an end frame when the result must land |
| Style drift from the lock | Rendering turns photoreal or generic, palette shifts, texture disappears | Restate the style anchors, add negative anchors, a model suited to the look (`model_hints.video`), or a style reference image |
| Start frame not honoured | First frame differs from the board, a jump in the opening | Check the start-frame field name in the schema; check the frame's aspect matches the request |
| Wrong length or aspect | The sidecar or a frame grab disagrees with the plan | Check duration type and aspect field in the schema; the plan's seconds must be sent exactly |
| Audio wrong | Unwanted speech or music, wrong language, lips out of sync | Audio off and add sound in the edit, or move dialogue to a lip-sync pass on the final VO |
| Layout drift from the composite | Path, ground or background shifting, a character sliding off the ground band or across the 180° line during the clip | Less camera and subject motion ("static camera, background stays fixed"), a shorter shot, or, when the style is layered, propose making the shot `rig` (a board change) |
| Continuity break with neighbours | Screen direction flips, lighting or time of day changes, a prop moves hands | Compare with the adjacent select; restate position and direction from the bible's location notes |

## Verdicts

Pick the take that best serves the cut, not the prettiest: a slightly softer take that matches its neighbours beats a striking one that breaks continuity. Reject with the failure and its timestamp. When two takes both pass, pick one and reject the other with a reason starting `alternate:` ("alternate: warmer light, same action"), stored as `take-NN: alternate: ...`, so the edit knows it may swap it in; every other reject stays out of the cut.
