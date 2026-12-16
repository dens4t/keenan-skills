---
name: local-self-learning
description: Self-improving skill for AI coding agents — harvest a hard-won "golden path" from the current session into a reusable skill (Recognize → Capture → Reuse), with a strict promotion rule. Local copy of Kulaxyz/self-learning-skills (MIT).
---

# local-self-learning

Local copy of [Kulaxyz/self-learning-skills](https://github.com/Kulaxyz/self-learning-skills) (MIT, commit `1304fce`, installed 2026-11-10). Scan: 0 prompt-injection findings in all `.md` files. Installed verbatim; this hub file is the only local addition.

## Contents

- `skills/self-learning/SKILL.md` — the skill itself (name `self-learning`, frontmatter valid: name + description + license MIT + metadata author kulaxyz, version 1.0)
- `skills/self-learning/references/skill-authoring.md` — full authoring spec for harvested skills
- `skills/self-learning/assets/SKILL.template.md` — fill-in template for new skills
- `.cursor/rules/self-learning.mdc` — Cursor adapter; `.claude-plugin/marketplace.json` — Claude Code plugin manifest; `skills.sh.json` — skills.sh metadata
- `AGENTS.md`, `README.md`, `LICENSE` (MIT, Copyright (c) 2026 kulaxyz)

## How it works

Meta-skill: it does not do the work, it captures **how** work got done.

1. **Recognize** — harvest cue: task only worked after several attempts, project facts rediscovered mid-task, a recurring operational workflow, or the user says "remember this" / "save this as a skill". Act immediately, don't ask permission first.
2. **Triage** — multi-step reusable procedure → new skill; single fact/one-liner → memory note (`MEMORY.md`) instead; genuine one-off → skip.
3. **Capture** — distill the golden path (exact commands, paths, order, gotchas) **and the failures** (ruled-out approaches and why). Delegate the write to a subagent with this conversation's context, or do it inline.
4. **Reuse** — future sessions start already knowing the proven route.

**Promotion rule** — a skill is only written when all three hold: (1) a passing check (test passed / command exited clean / build green — record what it was); (2) a named failure pattern; (3) at least one ruled-out dead-end. If any is missing, leave a tentative memory note or skip.

**Hard rules:** never write secret VALUES into a skill file (only where to find them); dedupe — update an existing skill instead of duplicating; scope project by default, global only when it generalizes; keep `SKILL.md` tight (< 500 lines).

## Adaptation to Muse (this deployment)

- Skills live in `~/workspace/custom-skills/` (this folder), not `~/.claude/skills` — harvested project skills go under the project's own skills area, global ones under `~/workspace/custom-skills/local-<name>/`.
- Lightweight memory facility = `~/MEMORY.md` (and `~/memory/` daily notes) — single facts go there, per the triage rule.
- No scripts were run during installation (repo contains none); nothing here needs execution to work.
