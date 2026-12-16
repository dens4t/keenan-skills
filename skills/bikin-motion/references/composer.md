# Composer

The outcome is the user's own creative choices, made with every option in view, written into `{project}/brief.md` under `## Selections`, where the stage skills read them. The user asked to see everything rather than have three curated picks put in front of them, so this is where they decide and you advise.

## Pick on the dashboard

The picker is the bikinmotion dashboard at https://bikinmotion.id/app: every option the user's plan opens, each with its animated preview. Say in one message: open it, pick what they want, leave the rest on **Juno chooses**, copy the prompt and paste it back, or say "let's do it in chat". The sections' owners decide what a later change reopens:

| Sections | Owner |
|---|---|
| `profile` (and the provider lines) | you, at intake (a provider changed later is `production.py set providers.<capability>=`) |
| `hooks`, `framework`, `structure` | `bikin-story` |
| `visual`, `edit`, `preset`, `captions` | `bikin-style` |
| `effects` | `bikin-fx` |

## Read the paste

A block copied from the bikinmotion dashboard or written by `compose_prompt` has one shape. Pipe it to `uv run {skill-root}/scripts/composer.py parse --paste - --json` (add `--project {project}` once the picked items are stored, so it can check them against each other), which returns the profile, aspect, seconds, run mode, providers, the picks per section (`juno` or `none` where the user chose those), `notes`, `conflicts` and the `init_args` for `production.py init`.

Name each conflict once, with its cost, and keep the pick unless the user changes it. Add the ones a script cannot see, such as a style whose pitfall hits this subject or a vertical frame for an ensemble scene. A `juno` section stays with its owning stage, which chooses from the catalog (`list_recipes`) and stores its choice like a pick, so every look, effect and shot in the film still comes from a recipe, except format, aspect, length and run mode, which you settle now because `init` needs them. `none` is a decision, meaning no burned-in captions or no extra effects.

## In chat instead

Work section by section, a few at a time. The bikinmotion `list_recipes` tool pages through a section, 20 items at a time, each with its name, gist and use_when, exactly as the dashboard shows them; show a page with your proposed pick marked, so the choice stays theirs. `effects` is long, so ask what they want first and pass it as `query`. Fetch nothing in detail while browsing. Once the choices are made, call the `compose_prompt` tool with the picks for the exact block the dashboard copies, so the brief holds one shape.

## Record

`## Selections` in `brief.md` holds the block verbatim, and each stage reads its own sections with `composer.py selections --project {project} --only <sections>`. Then store the picked items: `catalog.py picked --project {project}` lists them, and each takes one `get_recipe` (detailed) call piped to `catalog.py put --project {project} --section <section> --id <id>`. Only picked items are fetched and stored. A later change replaces its line. To change picks, the user re-picks on the dashboard at bikinmotion.id/app (or in chat, and you call compose_prompt) and the new lines replace theirs in `## Selections`; when the owning stage is already approved, say what reopening stales before you reopen it.
