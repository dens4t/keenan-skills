# Building and running a call

Build each call from `fal.py schema` once per endpoint: start frame = the board frame; prompt = motion and camera, then style anchors and each on-screen entity's anchor and wardrobe text, asking for modest motion with positions held so the composite survives; references where the model takes them, cited as its schema says; duration = the plan's seconds exactly (never 'auto'); aspect from the project where the schema has the field; native audio on when the plan calls for dialogue or sound, else as the schema's price note suggests; a seed where offered. Args in `shots/<id>/.args.json`. A blocked call exits 1 with reasons: stop and relay them, never work around the gate. A timed-out call or a failed download is already paid for: run the `resume` command it printed.

The inputs per shot: its entry in `board/shotlist.json`; the style lock's `visual.prompt_anchors` and `negative_anchors` (negative anchors go into a negative-prompt field where one exists); and from `bible/refs.json` each on-screen entity's `anchor`, the variant its `wardrobe` names (else `default_variant`), `locks` and images (`canonical.png`, and `face.png` for close-ups). Identity holds through references, not adjectives.

A lip-sync shot needs its final line before its take. Make it through the project's voice provider as `bikin-edit`'s sound reference does (`local` is `npx hyperframes tts`; `fal` is `fal.py run <tts-endpoint> --args @... --project {project} --stage generate --units <units> --out audio/vo --name vo-<shot_id>`, units in the price's billing unit), and keep the provider and voice args (everything but the text) in `audio/vo/voice.json`, reusing it when it exists, because the edit voices every other line from it and a voice that drifts reads as a different person.

## Running

Write the args to `shots/<shot_id>/.args.json`, then run the `command` that `uv run {skill-root}/scripts/selects.py next-take --project {project} <shot_id> --json` returns, as given: it names the take, and its `--shot` takes the endpoint and billing units from the quote, so fal.py or kie.py checks the gate and budget and logs the cost. A take past the planned ones carries `--extra-take --reason`, in the words you told the user. Project-relative image paths in the args file are uploaded by fal.py. On `kie` the model page gives the `input` fields in place of `fal.py schema`. A request reported as failed logs no cost: run it fresh.

## Polish

Once a shot has its select, `uv run {skill-root}/scripts/polish.py plan --project {project}` lists the lip-sync, stabilize, interpolate and upscale steps each take needs from the lock's `visual.animation`, and `polish.py run` writes `take-NN.polished.mp4` through fal.py, so gate and budget apply. Review each polished file as a take, and pick it with `selects.py pick` only when it passes.
