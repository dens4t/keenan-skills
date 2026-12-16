# Stages in sub-agents

Loaded when this host can start a sub-agent that has the project's files and a shell. A session re-reads everything it holds on every turn: two measured productions run in one chat reached 400k tokens, and three quarters of their cost was that re-reading. So this session keeps the conversation with the user, the manifest and the verdicts, and a stage's reading, building and looking happen in a context that is discarded when the stage hands back.

Without such a tool, stages run in this session as before. When it has grown long at a stage boundary, offer to continue in a new chat: `production.json` holds the state, and "where is my video project" resumes it.

## What goes out

Dispatch a stage whose work is reading and writing project files or looking at images: style, bible, generate, edit (fx runs inside it), deliver, and story, board or previz when they build more than a page. Keep here what is a conversation (intake, the composer, a treatment the user is shaping line by line) and a stage smaller than its own brief (the $0 quote of a coded project).

One stage at a time, since each builds on the approved output of the one before.

The sub-agent hears none of this chat, so before dispatch the project holds everything the stage must honour: what the user asked for is in `brief.md`, and `production.py resolve` shows `mcp.missing` empty. The bikinmotion tools stay in this session, because a sub-agent often has no connector and one caller keeps the account's quota readable; a sub-agent that needs an item returns its name and you fetch and store it.

Where the host lets you choose a sub-agent's model, story, style, bible, edit and every review get the strongest one, because their bar is judgment. Deliver's bar is scripted, so it can run on a cheaper model; a gate-check it fails twice is rerun on the strongest.

## The brief

```text
Run the bikin-<stage> skill with --project <absolute path>. Juno dispatched you; the user is not in this conversation.
Work to the stage's own close: submit, and stop before approve.
<auto> Answer the stage's check-ins yourself from the approved stages and the stored recipes.
<gated> At a check-in only the user can answer, stop and return the question with your proposed answer.
Do not call bikinmotion tools; when a script exits 3, return the item it names.
Return at most 15 lines: the artifact submitted, the gate-check result with each failing check, the decisions you made, anything the user must supply, the spend. No file contents.
```

A returned question goes to the user, and their answer goes back to the same sub-agent, which still holds the stage.

## The review

A gate with `looks` (style, bible, board, edit, and previz with an animatic) is looked at by a second sub-agent that did not build the stage, on the strongest model: a builder's summary of its own work is the rubber stamp `gates.md` warns about. Give it the gate's row from `gates.md`, the absolute path of `recipe-bar.md`, and the `looks`, `recipes` and `bar` that `gate-check` returned, and ask for one line per criterion (holds or misses, with the sheet or frame that shows it), 20 lines at most. Its look is the look `gates.md` asks of you: on auto you record `approve --auto --note` from its lines, and at a human gate you show the user the looks and its findings.

A gate without looks (treatment, script, a quote, deliver's `qc.json`) you read yourself.

A miss goes back to the builder that made it, with the reviewer's line, rather than to a fresh one that would read the stage again. After a second miss the run stops as `gates.md` says.

When a sub-agent ends without a clear hand-back, `production.py status` is the truth: a stage still `in_progress` is dispatched again.
