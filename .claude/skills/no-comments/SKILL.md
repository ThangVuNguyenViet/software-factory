---
name: no-comments
description: "Strip narration, dead code and workaround comments from a diff with a fresh comment-hating subagent, then fix what it flags. Use for /no-comments, or as part of the fresh review before a Go/No-Go when a diff adds comments."
---

# No comments

Scope: the caller's files or diff, else the current diff against `origin/main` including the working tree.

1. Spawn one read-only subagent (`Agent`, `model: opus`, fresh context) with the scope and the full text of [references/comment-sicko.md](references/comment-sicko.md) as its brief. It reports; it edits comments only and never application code.
2. Check its report. Reject application-code edits, scope escapes, deletions that a keep clause protects, and `MUST KILL` reasons that are not true. Before accepting a thin `IMPORTANT` or `do not remove` keep or kill, trace the symbol. An ambiguous kill stays killed; a refuted or ambiguous keep is deleted. A `HOLD` that names a rule of a dependency, platform, vendor or protocol, and where to check it, stays and is reported open.
3. Fix trivial accepted flags directly: delete the dead path, drop the parameter, use the real API.
4. For each `MUST KILL`, make the smallest root-cause fix inside the scope (rename, extract, type) so the code is obvious without the comment. Out-of-scope root causes are reported open. Never add a symptom guard.
5. A constraint comment ("do not remove", "talk to X first") is turned into the cheapest check that fails (type, test or lint) when that fits in scope; otherwise delete it and report the constraint open.
6. Report: deletions, restored comments, `HOLD`s, fixes, encodings, and open work.

Adapted from pstack's `no-comments` skill and `comment-sicko` agent (MIT); see NOTICE.
