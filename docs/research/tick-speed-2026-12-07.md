# Why the dispatcher's fast tick takes 2 to 5.5 minutes (sf#774), 7 Dec 2026

## What the owner saw

On the Mac, the ticks in `wakeups.jsonl` landed at 10:16:09, 10:18:54, 10:21:58 and 10:27:29 on 7 Dec. That is 165 s, 184 s and 331 s apart against a goal of 60 s. A dead review page (#765) was killed at 10:21:29 and came back at 10:26:55.

## How a round of `dispatch loop` runs today (code, `dispatcher/host.py` `loop`)

Everything happens in sequence in one process:

1. `bind_runs`: one `orca orchestration run-use` per Run.
2. `tick`, which runs these steps one after another:
   - handle the page clicks;
   - read the issues (`ledger.load`): 9 repos, a light `gh issue list` each, and a full read for any repo that changed;
   - `gate.orca_rows` (worker-list) and `gate.pr_heads` (one `gh pr list` per repo with a PR);
   - fold and intake;
   - every task that is not skipped by the change gate. Each task makes its own `gh` and `orca` calls, and `workers.status` makes one `orca orchestration worker-show` per worker even though `orca_rows` already listed every worker;
   - after the tick line is written: the waiting list, the page keeper (`keep_pages`: a 3 s probe per page, and when a page is dead a serve-again that can take up to 30 s locally or 45 s over ssh), and page tidying.
3. `mail`.
4. `housekeeping`, once every 600 s: wt-cap on each machine over ssh, sync, install, outcomes, weekly metrics, wiki lint and doctor. The docstring says "never inside the fast tick", but it runs inside the same loop round, so the next tick waits for it to finish.
5. `time.sleep(60)`. This is a delay after the work, not a period, so the time between two ticks is the work time plus 60 s.
6. `update_code`: a git fetch and fast-forward.

Subtracting the 60 s sleep from the owner's gaps leaves about 105 s, 124 s and 271 s of work per round. The 271 s round fits a housekeeping round, which comes due every 10 minutes.

## What was measured (brother-vm, dry-run, full pass; `~/tmp/774/tick.prof`)

`python3 -m cProfile bin/dispatch --state ~/tmp/774/state tick --dry-run` took 121 s of wall time and 24 s of CPU. The other 97 s went to waiting on 202 subprocesses, one after another.

| Phase | Seconds | Calls |
| --- | ---: | --- |
| Read issues, 9 repos (no cache in dry-run) | 22.7 | 9 full `gh issue list`, about 2.5 s each |
| orca rows + PR heads | 1.7 | 1 + 9 |
| Per task, 59 tasks checked | 63.9 | 70 `gh` calls in all (68 s), 103 `orca worker-show` calls (18.7 s, 0.18 s each on the VM) |
| Housekeeping: wt-cap alone | 31.4 | 9 calls; brother-vm and my-pc were "host not found" from the VM |

The VM numbers are an upper bound on the per-task part. The dry run checks every task (`full`), and on the VM 45 tasks looked lost because the VM's Orca does not see the Mac's workers, so each one added `gh` reads before a write. The Mac's own `wakeups.jsonl` and loop output could not be read from brother-vm: there is no ssh to the Mac and no coordinator answered. The shape still holds on the Mac, because the calls are serial and each one is mostly waiting.

## How others keep a control loop on its period (prior art)

- Fixed rate versus fixed delay. Java's `ScheduledExecutorService` separates `scheduleAtFixedRate` (the next run starts one period after the last start, and an overrun starts the next run at once) from `scheduleWithFixedDelay` (wait the delay after each run ends, so the period drifts by the run time). Our loop is fixed delay. https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ScheduledExecutorService.html
- Kubernetes controllers. Reconciles run from a work queue with a bounded number of parallel workers (`MaxConcurrentReconciles`), and a slow periodic resync never blocks event handling. https://pkg.go.dev/sigs.k8s.io/controller-runtime/pkg/controller#Options
- Separate slow maintenance from the hot loop. Kubernetes garbage collection and Prometheus compaction run on their own goroutines and timers, never in the scrape or reconcile path. https://prometheus.io/docs/prometheus/latest/storage/#compaction
- Cheaper GitHub reads. Conditional requests (`If-None-Match` with an ETag) return 304, which does not count against the rate limit, and a single GraphQL query can read every repo's open issues in one round trip. https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#use-conditional-requests-if-appropriate
