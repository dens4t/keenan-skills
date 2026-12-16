# Captions and grade

## Captions

Captions are in the rough cut the user reviews, timed to the cut rather than to each source clip:

1. `uv run {skill-root}/scripts/transcribe.py film --project {project} --dest edit/captions.json` transcribes the voice clips of the composition and offsets every word to timeline time, with no render.
2. `transcribe.py words edit/captions.json --project {project} --dest edit/captions.words.json` writes the flat word list that `bikin-fx` and the caption components read.
3. `transcribe.py srt edit/captions.json --project {project} --dest edit/captions.srt` writes the sidecar deliver ships.

The host is lane 3, one element, `id="captions"`, `data-track-kind="captions"`, built from the style lock's `edit.captions.component`: with engine `hyperframes-registry`, install the registry component its `ref` names; otherwise build the groups as its `ref` describes. Style resolved that component when it wrote the lock, and fx restyles inside the same host, so edit and fx never pick a different one. A lock with no `component` (written before style recorded it) goes back to `bikin-style` to add it; a `captions.style` of `none` means no host.

Place the host at the lock's `edit.captions.position`, inside the title-safe box and, for vertical, above the platform's bottom UI band. Plain subtitles the user asks for are this host with the lock's component, not an effect; a styled word pop or karaoke look on top of them is `bikin-fx`'s.

## Grade

Apply `visual.grade` with `npx hyperframes media-treatment` rather than CSS filters, which the render contract forbids on footage. Match generated shots to each other with `npx hyperframes grade-compare`. Footage with no grade in the lock gets correction only: exposure, white balance and shot-to-shot match.
