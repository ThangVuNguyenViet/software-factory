---
name: correct
description: "Turn a mistake agents keep repeating into a check that fails, at the highest layer that works: architecture, then types, then a lint whose error names the fix, then a test, and a rule in AGENTS.md last. Proves each check fails on the real past mistake and keeps the AGENTS.md rule table. Use when the owner corrects an agent, when a ship review finds the same thing twice, after a revert, or for /correct."
---

# Correct

The owner keeps correcting agents for the same mistakes. Change the repository so the next agent cannot make them.

Assume every contributor is an agent that sees only the files it opened, copies the nearest example, and takes the shortest path that compiles. A change that looks right from one file must be right for the whole repository.

## Find the mistake classes

Read, newest first:

- the owner's corrections: feedback memories (`~/.claude/projects/<project>/memory/*.md` with `type: feedback`) and `docs/agents/owner-rules.md` with its history;
- reverts and fix-up commits (`git log --grep='^Revert' --grep='^fix' -i`);
- ship review findings (`plans/reports/*/review.md`, the AI review section of each review page);
- AGENTS.md rules and code comments that explain a workaround.

Group them into classes. A class counts once it has happened twice. Then ask of each one: which layer should have caught it?

## Fix each class at the highest layer that works

1. **Architecture.** Give each piece of state one owner and each task one supported way. Hide internals so the wrong import fails. Replace hand-synced lists with one source of truth. Delete old ways and dead code an agent would copy.
2. **Types**, so the bad state cannot be written. If bad code still compiles, add a lint, hook or gate step whose error names the file, type or function to use instead. If the pattern is already common, fail only on new instances: run the linter through `bin/ship ratchet` with a committed baseline.
3. **A test of the behaviour.** Fix or delete any test that still passes when its behaviour breaks, or that fails when only the internals change.
4. **A rule in AGENTS.md, last,** and only for judgement calls. Nothing fails when an agent skips it.

## Fix and prove

Fix the most frequent class now, one commit each, with the repository's ticket trailer. Prove each new check fails on the real past mistake: replay the commit, the file or the command that broke the rule, show the check failing on it, and keep that replay as a test. A check is a command the owner or an agent may run; nothing makes it block a PR or a merge (owner, 2026-11-20). An exception goes on the offending line with a reason and an expiry date (`ratchet-ignore <rule> until <date>: <reason>`), and the owner approves it.

## Keep the rules

Each AGENTS.md lists its rules as plain text under "Rules". Nothing enforces them or fails when one is broken (owner, 2026-11-20).

When the owner corrects you, fix the mistake and add the rule as a line there. If the rule was already listed, that is a repeat: fix it at the highest layer that works in the same change. Drop a rule once its mistake cannot happen.

**Reply:** each class with its evidence, the layer you picked, why a higher layer did not work, and the command that shows the check failing on the past mistake.

Adapted from pstack's `correct` skill (MIT); see NOTICE.
