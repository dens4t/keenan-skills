# Gate reviews

A gate passes when the user, having seen the artifact, says yes, and the manifest holds the proof. `submit <stage> --artifact <path>` needs a file that exists; it stores the file's hash and runs `gate-check` (the stage's scripted checks, plus `looks`, the artifacts to open), and keeps the result. At a gate you show what matters, open the `looks`, judge what the table asks, and record the decision with `production.py`:

- `approve <stage> --user-said "<words>"` with the user's own words of approval, quoted as they said them; they go into the stage's note and the history. Approve is refused when the artifact changed since submit (submit again) or the stored gate-check failed.
- When it failed and the user still wants it, `approve <stage> --user-said "<words>" --accept-failing "<reason>"`, after you told them which check failed; the reason is recorded.
- `skip --reason`, `reopen` and `enable` as before; `status` shows where things stand.

A stage skill often records the approval itself when the user approves in its session, so check `status` before recording twice. A gate-check whose result carries `skill_not_installed` cannot pass until that skill is installed: route to `bikin-setup`. On auto (`status` → `auto_gate`) the yes is yours: see Auto mode.

Before deliver nothing is rendered to `.mp4` unless the user asks for a file; previz and edit are reviewed in HyperFrames Studio or on the review sheets `gate-check` lists in `looks`, and a render exists only on request.

## What each gate must prove

| Gate | Show | Judge, with gate-check passing |
|---|---|---|
| treatment | Logline, hook, structure | The idea fits the length and platform; the hook lands in the first seconds |
| script | Script path, runtime estimate | Every scene names location, characters, action, dialogue or VO |
| style | Style frames, the visual and editing style chosen | Frames read as one look; the lock is filled (anchors, palette, pacing, captions, fx preset) |
| bible | Each character's sheet, turnaround and cutouts; each location's layout table beside its master plate | A canonical front view per character the user approved; every location's plate agrees with its `## Layout` (the bible skill reviewed the image against the table; a script cannot); every character the board needs has a starter cutout set; props the script names have entries |
| board | `board/board.md` thumbnails, shot count, runtime | Fresh generation only for inserts no plate covers |
| board, coded source | The frames or `board/contact.jpg`, shot count, runtime | The frames, looked at, read as the film's shots in order |
| previz | The Studio preview URL or the review sheets, `previz/quote.json` total vs budget | The timing works; the quote is recorded |
| previz, coded source | `previz/quote.json` at $0, and the animatic's preview or sheets when one was made | The quote is recorded; with an animatic, the timing works |
| generate | Selects per scene | Characters match the bible; where `polish.py plan` called for polish, the select is the polished take or the step was skipped with the user. Off in a coded project |
| edit | The review sheets from `gate-check edit` (`looks`) and `edit/fx.json` | Root `data-duration` within ±10 % of the target; the mix check, read from the composition, clean; captions inside safe zones; schedules in `edit/animation/` applied to every rig shot and lip-sync to every speaking shot, polish run or skipped with the user; effects applied before picture lock |
| edit, coded source | The review sheets from `gate-check edit` (`looks`) and `edit/fx.json` | The composition checks pass; the sheets, looked at, match the board; root `data-duration` within ±10 % of the target |
| style, board, previz and edit, with stored recipes | The same looks beside the files in `gate-check`'s `recipes` | Every line of `references/recipe-bar.md` holds on the frames or sheets; the `recipes` check passes (each stored item is applied); the note says how each line holds |
| deliver | Each platform's `qc.json` | Every export passes QC, or the failures are listed with fixes |

## Skips, refusals and reopens

- Soft gates can be skipped when the user chooses; record their reason with `skip` and say what the next stage loses ("no bible means characters may drift between shots").
- When `production.py`, `fal.py`, `kie.py`, `codex_image.py` or `credits_image.py` refuses, report its reasons as given. They refuse a paid call made inside a project without `--project`, a call that makes video before the previz is approved and its quote bound (whatever `--stage` it names), and any paid call with no budget.
- A provider change (`set providers.*`) stales the work made through the old one, from the earliest owning stage with work onward (images → style, bible and board; video → previz and generate; voice and sfx → edit), and clears the quote when that reaches previz; it returns `staled`. A paid provider needs a budget in the same call (`set --budget N providers.video=fal`): without one it exits 1 with `needs_budget`. Tell the user what was staled, and re-review each stale stage.
- The quote is `quote.py build --record`, bound to `previz/quote.json` and the shot list; a changed shot list or provider means building it again before generate opens.
- Over budget at previz: offer previz's levers (a cheaper model for B-roll, one take on simple shots, `still`, `rig` or `coded` shots, fewer or shorter shots) before a higher budget; an accepted overage is `ack-budget --reason`, and the accepted total becomes the new cap.
- Before a `reopen`, tell the user what will need redoing and roughly what regeneration costs; reopening previz or any stage before it also clears the quote, so previz prices again.
- A stale stage is re-reviewed against the upstream change: when it still holds, `approve` it as is; when it does not, route to its skill, which reworks and resubmits.

## Auto mode

`status` → `auto_gate` means the user chose to see the finished video rather than every gate, so the review they would have done here is yours, held to the same table.

- Run `gate-check` now and look at the artifact itself (frames, plates, the review sheets for previz and edit; the treatment and script in full), then `approve <stage> --auto --note` with each check and its result, since the note is the user's only review of the run; a review from file names or the stage's own summary is a rubber stamp the next stage spends on. Where `gate-check` returns `recipes` and `bar`, open those recipe files and judge the looks against them line by line: scripts that pass prove the film plays, not that it delivers what the user picked. `--auto` runs the gate-check again and never passes a failing one. A check that could not measure (`measured: false`, the edit's mix on a machine without the audio tool) needs `--waive mix`, which the note records, so the user sees what was not measured.
- A failing check, or a look that misses the table, goes back to the stage skill with the finding; after a second failure the run stops, the stage stays `awaiting_approval`, and the user gets the finding, the evidence and the choices.
- Money, skips, paid-provider switches and anything only the user can supply that the gate depends on (footage paths, a voice, a track, a brand file, a question the brief left open) stop the run as at a human gate; a stage the profile turned on is built unless the brief says otherwise; a `host` provider with no such tool in the session falls back to the free value and the note says so.

A stage's own mid-course check-ins (the bible's cast list, the edit's rough cut, where effects land, a paid fallback inside the budget) are yours to answer on auto, by the same table. After each approval, one line on what passed, then route to the next stage without asking. The run ends at the deliver gate, where every platform's `qc.json` passes (a failure is a fix, not a choice to ship), with one report: the finals, spend against quote and budget, and every stage's approval note.
