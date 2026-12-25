---
name: peer-survey
description: "Cheap peer and state-of-the-art survey before building a new screen, flow or architecture: how 3 to 5 peer products or current best practice solve the same problem, for UI (screens) or backend (architecture, algorithm, API). Use before inventing a new user-facing flow, UI surface or architectural pattern (skip routine bug fixes), and when the owner asks for competitors, references, SOTA, or 'what do others do'."
---

# Peer survey

A short, cited survey that goes before the build, so the choices rest on what the best products and papers already do. It is not `research` (primary sources for facts).

## The pattern list comes first
For a screen, open the repo's list of proven patterns by place (`docs/design/patterns.md` or `docs/ui/patterns.md`). When the
place is on it, apply that pattern and skip the survey. When it isn't, survey, then add the row: place, pattern, who does it
well, link. No new pattern of our own. A repo without the list gets one with its first survey.

## Do
1. State the problem in one line and whether it is UI, backend, or both.
2. Pick 3 to 5 peers: direct competitors, best-in-class products from other domains, and for backend the current standard or paper. Go wide first (do not only look at the obvious rivals).
3. Per peer, a `web-fetcher` agent (Haiku) reads the pages and hands back quoted extracts; screenshots come from a browser tool. You compare and decide from those:
   - UI: one screenshot of the screen that solves the problem (any browser tool you have; a signed-in view only if the owner can sign in) and what it does well and badly.
   - Backend: the approach, its source (docs, code, paper), and its trade-off.
4. Write one file (match the repo's research folder; else `docs/research/peer-survey-<topic>.md`): a table of peer, source link, what they do, takeaway in one line; then 3 patterns worth copying and 2 to avoid. Observed facts apart from inference. No wall of text.
5. Build from the patterns (Steal / Adapt / Reject) and cite the file in the PR.

## Budget
At most about 10 tool-heavy steps per peer for UI, fewer for backend. Stop at 5 peers.
