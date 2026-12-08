# 0038. agy research is priced at list price outside the spend cap; a merge conflict on an approved PR is fixed by a fresh Sonnet worker

Date: 2026-12-07. Decided by: the owner, on the sf#668 grill page (accepted every recommendation: Q2 B, Q3 A, Q4 A, Q5 A; #738 folded in).

## Decision

1. **agy Spend lines show list price, marked subscription.** Each Antigravity research conversation gets a Spend line with its tokens
   and Google's API list price from Pi's Gemini table. The weekly per-repo table counts it; the $60 spend cap leaves it out, because
   Antigravity is a quota subscription and the cap is about money actually spent.
2. **The dispatcher on the Mac writes it**, from a per-conversation file that an agy status line script saves (agy's documented feed with
   the model, the tokens and its own list-price estimate). Built only once `dispatch doctor` finds agy answering again.
3. **A real merge conflict on an approved PR goes to a fresh Sonnet worker** (role `conflict`), briefed with the conflict brief and the
   PR, never the warm Opus implementor. With sf#736 (no critic on a conflict fix) and ADR 0035 (branch update first), the target is
   under $1 per task after the merge approval.

## Why

#662's build session got 9 dispatches and grew to 280k tokens; $8.91 of its $16.30 came after the owner's Merge, on conflict fixes and
critic rounds, and $5.60 was cache rewrites after idle gaps, so resuming it warm saved nothing (#738). agy has no per-token bill, so
counting its list price toward the cap would stop work over money not spent.

## Rejected

- Counting agy's list price in the cap (would block work on subscription usage); tokens only (hides the agy vs Sonnet comparison).
- The design session writing agy lines (it may run on brother-vm, where the transcript is not).
- Resuming a warm session only when idle under 5 minutes: fights the owner's rule against restarting sessions for size.
