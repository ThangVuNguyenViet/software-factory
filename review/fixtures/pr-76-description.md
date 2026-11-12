## Summary

A worker's long bash command (a gate, a test run, `sleep 300`) no longer holds the agent, and a message sent while it runs reaches the model in the same turn. For a session killed mid-call, a `context` hook repairs the tool call left without a result. All of it is in the Pi extension `pi/ao-role-tools` (on top of #73): no app reinstall, no settings change.

```mermaid
sequenceDiagram
    participant O as Orchestrator (ao send)
    participant AO as AO daemon
    participant Pi as Pi worker
    participant Sh as bash job
    Pi->>Sh: bash sleep 300 (job in its own process group)
    O->>AO: ao send / ao send --steer
    AO-->>Pi: queued turn (or steer into Pi's queue with 0002)
    Pi->>AO: ao session get --transcript (local, ≤1/s, only while a command runs)
    Pi-->>Pi: bash result: "moved to the background, job-…", plus the message
    Pi->>Pi: next model call in the same turn reads it
    Note over Sh: keeps running; bash_job output / wait / kill
```

```text
bash (workers)
  run command as a job (detached group, log + record in $TMPDIR/ao-pi-jobs/<pi session>/)
  until it exits:
    message waiting (Pi steer via `input`, or AO queued turn) -> return job id + message
    yield_after (120 s) passed                                -> return job id
    timeout <= yield_after passed                             -> kill, "timed out" (as before)
  exited -> output, exit code (as before)
bash_job  status | output (since last read) | wait (≤120 s, ends early on a message) | kill (group)
context   tool call with no result -> add error result "Interrupted: the session stopped…" (request only)
session_shutdown -> kill jobs;  session_start -> adopt jobs whose pid + start time match
orchestrator: Pi's own bash after the guard; background, yield_after, bash_job refused (direct and nested)
```

Research with citations: `docs/research/research-261112-pi-tool-call-blocks-steer.md`. Pi's `bash` returns only on exit, and Pi reads steering only after the tool batch (`agent-loop.js runLoop`), so 0002 alone still waits for the tool. Claude Code backgrounds a command at its 2-min timeout and hands queued messages to Claude "within the same turn".

## Evidence

- **Before (live, software-factory-37, a Pi Chat worker):** `sleep 300` started 02:32:55Z; `ao send` ALPHA-7 at 02:33:39Z was queued; `ao send --steer` was refused with `CHAT_STEER_UNSUPPORTED`; the model read ALPHA-7 at 02:38:00Z, 4 min 21 s later.
  **After (`background.e2e.test.mjs`, a real Pi `AgentSession` loading `extension.ts`):** same `sleep 300`, steer at 1.0 s. `steer sent 1.0s into sleep 300; model read it 0.06s later; turn ended at 1.1s`. Under Bun 1.3.14 (pi-acp's runtime): 0.032 s and 1.035 s.
- **Before:** software-factory-31's Pi session, entry 80: tool call `toolu_0143XNe93Mye9UMMWZAtRGmP` (bash `sleep 600…`) with no result after the 08:53 restart; 7 prompts failed with `tool_use ids were found without tool_result blocks`.
  **After:** the same shape restored into a real session goes to the model with `toolResult(toolu_0143…, isError, "Interrupted: …")` right after the call; the session file is left unchanged. Unit tests cover an orphan in the middle, at the end, a partly answered batch, errored/aborted turns, and idempotence.
- `node --test *.test.mjs`: 227 pass (198 + 2 skipped without Pi, as in CI). The tests cover the AO-queued message without 0002, codemode (the script resolves with the job; later nested calls refused), auto-yield + `bash_job wait`, an explicit timeout, orchestrator refusals, a job adopted or not after a restart (a reused pid is never signalled), kill of the whole process group, at most one `ao` call per second, and no job left after the tests.

## Merge Danger

**Door:** two-way. Revert the commit and Pi's own bash returns; jobs on disk are plain processes in `$TMPDIR/ao-pi-jobs`.

**Blast Radius:** workers' bash

Every worker's `bash` call now goes through this tool. Its output, exit code, `timeout` and codemode result shape stay as before, but a command running past 120 s now returns a job id instead of its output, and the model has to follow it with `bash_job`. A daemon kill skips `session_shutdown`, so its jobs run on until the restarted session adopts them. AO patch 0002 is not needed; with it, steers are seen without polling. The app install (software-factory-38) does not change any of this.

