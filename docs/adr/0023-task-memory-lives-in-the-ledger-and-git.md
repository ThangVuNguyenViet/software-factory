# 0023. A task's memory lives in the issue and git, never only in a session

Date: 2026-12-04. Status: accepted. Amends ADR 0019 (one primary thread per task) and ADR 0014 (resume warm or start fresh).

## Context

ADR 0019 keeps one primary thread per task alive across the owner's gates and resumes it with his answer. On 4 Dec the owner compared this with mattpocock/skills `in-progress/software-factory`, where a run's only memory of earlier runs is the ticket tracker, the git host and the orchestrator, and the runner is disposable. His decision (4 Dec 2026): "`Where the task's memory lives` this should follow `Matt's factory`", and he agreed to keep warm threads with a fresh-session fallback.

On 3–4 Dec warm sessions failed in ways a cold start does not: a stale Run binding (`consumer_fenced`), a session that lost its network, a workspace removed under its worker.

## Decision

- The issue (with its labels and comments), the PR and git are the only memory a task has. The orchestrator's own records (the dispatcher's ledger) count as part of the issue.
- The primary thread stays warm and is resumed when it is alive (ADR 0019), so the owner can dive into one session. That is a cache, not memory.
- At every gate and at `worker_done`, the primary thread writes a **state comment** on the issue: what was decided (with the owner's words), what is done (PR, head, page), what is next, and anything a new session must know. Nothing a later step needs may exist only in the session's context.
- When the warm thread is gone, fenced, or older than the resume rule, the dispatcher starts a fresh session briefed only from the issue, its state comments, the PR and git. That path is tested like the warm one.

## Consequences

- Every worker brief and the primary-thread skill text gain the state-comment step.
- Losing a session, a workspace or a machine costs re-reading, never a decision.
- The cleanup after merge (sf#524) loses nothing, because nothing lives only in the session.
