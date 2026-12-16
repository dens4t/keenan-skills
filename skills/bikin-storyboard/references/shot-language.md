# Shot language for AI video boards

How to phrase camera and motion so that current image-to-video models execute the shot.

## Camera moves (`camera`) and how to phrase them

One move per shot, with its speed. Models follow plain film terms:

| Want | Phrase that works |
|---|---|
| No movement | "static locked-off camera" (say it, or most models add drift) |
| Move closer | "slow dolly in" / "slow push-in toward her face" |
| Move away, reveal | "slow dolly out revealing the room" |
| Rotate on the spot | "slow pan left", "tilt up to the sky" |
| Follow a subject | "tracking shot following him from the side, matching his walking pace" |
| Circle a subject | "slow orbit around her, 90 degrees" |
| Rise | "crane up over the rooftops" |
| Energy | "handheld, slight shake" |

Prefer a dolly to a zoom: zooms often render as a crop or a morph. Fast whip pans, crash zooms and speed ramps come out better as edit effects (`fx`) on a static or slow shot than as generated motion.

## Motion prompts

- Two sentences, camera first, then subject: "Camera: slow push-in. Subject: she lifts the lantern and looks up." Models mix them up when one sentence carries both.
- Describe the change from the start frame, since the image already fixes who and where; name the subject once so the model knows what moves.
- One main action per 5 s; two sequential actions ("she stands, crosses the room, opens the door") blur into one smeared move, so they become two shots.
- Physical motion, not emotion: "her shoulders drop and she exhales" rather than "she feels relief".
- Hands, fingers, text, crowds and fast limb motion morph first; keep them small, slow, or off screen.
- Each shot is one continuous take: no cuts, scene changes or "then" inside it.

## Start frames

The board frame is frame one of the clip. Compose the pose the action starts from, not its climax, and leave room for the move: a push-in starts wider than where it ends, a pan starts with the subject off-centre on the side it will leave. Keep text and captions out of frames; the edit adds them.
