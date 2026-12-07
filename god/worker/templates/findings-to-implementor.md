Independent review of {{PR}} at head `{{HEAD}}` returned **Must-Fix**.

Fix these first, in order. Each says where, what is wrong and how the reviewer saw it:

{{MUST_FIX}}

Rules:
- Push the fixes to the same PR branch and report the new head SHA through `worker_done`.
- Do not edit the reviewer's manifest or evidence, and do not write your own review verdict.
- There is no second review and no re-verify (owner, 2026-12-03). Fix, run the tests, push, and report the new head through `worker_done`; the review page comes next.
