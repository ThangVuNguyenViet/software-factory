---
status: accepted
date: 2026-12-06
decided-by: owner (6 Dec 2026, round 1)
---

# GOD's memory is the wiki, whatever Orca's AGENTS.md says

Orca writes GOD's AGENTS.md and CLAUDE.md, which say "MEMORY.md is your memory". GOD's SOUL overrides that: the dated wiki (`~/.orca/bots/god/wiki`, ADR for #562) is the memory and MEMORY.md is retired. On 6 Dec 2026 the 17 entries written to MEMORY.md after the migration were added to the wiki (`libexec/god-wiki add`, dated), and MEMORY.md and MEMORY.md.pre-wiki moved to `~/tmp/god-old-home` with the stale pre-cut-over scripts and backups of GOD's home. What GOD's home keeps in `bin/`: `review-gate.mjs` (the critic manifest check AGENTS.md names), `queue.mjs` and `lib/` (review-gate calls `queue.mjs resume`), `spawn-gate.sh` (the dispatcher's default capacity check).
