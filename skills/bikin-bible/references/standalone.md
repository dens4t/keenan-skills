# Standalone bible (no project)

A user who just wants a character sheet still gets the full bible layout (`bible/<characters|locations|props>/<id>/sheet.md` with the headings `refs.py` reads, the images under their standard names, `bible.md`, `refs.json`), so the result drops into a project later unchanged. Two ways to hold it:

- **A project** (default offer): `uv run {skill-root}/scripts/production.py init` with the profile closest to their plans, then `production.py skip` each earlier stage with the reason "standalone bible", so the bible gate opens and spend is logged; from there the skill runs as with any project.
- **A folder they name**: the same layout under `<folder>/bible/`. Scripts take `--project <folder>` where they have it (`refs.py sync --project <folder>`, `layers.py`); `fal.py run` runs without `--project`, so `--out` and the image paths in `--args` carry the `<folder>/` prefix and no cost is logged. There is no `submit`: done is `refs.py check --project <folder>` clean with the user's yes on the canonical images.
