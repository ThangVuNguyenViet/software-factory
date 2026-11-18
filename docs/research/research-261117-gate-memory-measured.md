# Gate memory and queue wait, measured 17 Nov 2026 (sf#223)

Machine: the owner's Mac, 11 cores, 18 GB, swap 8.2 of 9.2 GB used, memory pressure level 1 (normal) all through.

## How it was measured (read-only)

- A sampler read `ps -axo pid,ppid,rss,%cpu,command` every 3 s from 15:38 to 16:40. It summed the RSS and CPU of each outermost
  `ship gate` / `gate-run` process tree. Nothing was started in the queue and no running gate was touched.
- Queue waits come from the 107 "took the gate after N min" lines in hackathon's `.git/worktrees/*/ship-run/progress.log`.
- Gate durations come from `~/.dsh/state/ship-gate.lock.history.jsonl` (the last 120 runs).
- `~/.dsh/state/ship-ledger` does not exist on this Mac, so it was not read.

## Peak memory and CPU of one gate

| Gate | Peak tree RSS | Peak CPU | Notes |
| --- | --- | --- | --- |
| Full hackathon gate (`ship gate`, KFC `ship-check.mjs` and CAREHUB vitest), pid 2321 | 4.6 GB | 634 % (6.3 of 11 cores) | 12+ min. The largest processes were vitest workers and the tsx scripts. |
| Full hackathon gate, pid 70877 | 4.6 GB | 629 % | The second full gate measured; same peak. |
| Full hackathon gate, CAREHUB only, pid 40206 | 1.3 GB | 241 % | |
| Capture (`gate-run --label capture`: two servers, Chrome), pids 36143 and 57985 | 1.3 and 1.5 GB | 290 % | |
| Whole machine's gate trees at the peak | 4.8 GB | | One gate held the slot and 7 to 19 others waited (about 20 MB each). |

What this does not count:

- The CAREHUB tests use the long-running Postgres on port 5538 (pid 755, parent launchd). It sits outside every gate tree and idles
  near 5 MB per connection.
- The capture's own `initdb` servers start through `pg_ctl` and are re-parented away from the tree.
- Summed RSS counts shared pages (Chrome renderers, node's shared libraries) more than once, so it overstates a gate a little. That
  is the safe side for an admission estimate.

No static (ESLint) gate ran while the sampler watched. From
now on every gate records its own `peakMB` and `waitedSeconds` in the history (`bin/shipgate.py`). After three measured runs of a
kind, the estimate comes from those runs instead of the defaults (full 4600 MB, static 2500 MB).

## Queue wait before the change (one gate at a time)

| | n | median | p90 | max |
| --- | --- | --- | --- | --- |
| Wait for the gate, hackathon ship runs | 107 | 18 min | 42 min | 56 min |
| Gate duration, full | 87 | 34 s | 709 s | 1347 s |
| Gate duration, static | 10 | 103 s | 146 s | 146 s |

## What the new admission does with these numbers

A gate starts beside running gates only when this holds:

available − (what running gates may still grow) ≥ its peak + 1 GB floor, and the 1-minute load per core is under 1.5.

Today's available memory (free + inactive + speculative + purgeable) was 4.3 to 4.9 GB, with a running full gate at its peak.

| Available memory | A second full gate (4.6 GB + 1 GB) | A static gate (2.5 GB + 1 GB) | A capture (1.5 GB + 1 GB, after three measured captures) |
| --- | --- | --- | --- |
| 4.9 GB (17 Nov, 15:50) | waits | starts | starts |
| 6 GB | starts | starts | starts |
| 11 GB (fewer agent sessions) | starts, and a third fits | starts | starts |

On today's Mac the gain goes to static gates, captures, installs and short runs. The history keys each estimate on the gate's kind and its gate-run label, so after three captures the capture's own 1.5 GB peak sets its estimate. Most gate runs are short: the median full run took 34 s. Full
gates run two at a time only when agent sessions leave about 6 GB free. A count would have fixed neither case: one slot wasted the
headroom, and two slots would have pushed a second 4.6 GB gate into 4.9 GB.

After-numbers for a day of real runs come from the history once this merges:

```bash
python3 -c "import json; r=[json.loads(l) for l in open('$HOME/.dsh/state/ship-gate.lock.history.jsonl') if 'waitedSeconds' in l]; print(len(r), sorted(x['waitedSeconds'] for x in r)[len(r)//2], max(x.get('peakMB',0) for x in r))"
```

## OUTSIDE runs in gate-census

The OUTSIDE rows on 17 Nov (pids 36143 and 57985, both `gate-run --label capture -- node scripts/ship/capture-pairs.mjs …`) were
captures waiting in the queue: `ship status` listed them at queue positions 1 and 4. The capture goes through `gate-run` by design
(hackathon `scripts/ship/run.sh`) and does not bypass the slot. The census's heavy pattern `capture-pairs\.mjs` matched the gate-run's
own command line, so the waiting gate looked like work running outside. The census now never counts a gate process as heavy work.
On the live machine it reports 1 gate in the slot, 19 waiting and none OUTSIDE.

## Sharing the heavy pieces

- **Browser.** `capture-pairs.mjs` already starts one Chrome per side (before, then after) and reuses its one page for every shot on
  that side. One Chrome for both sides is a hackathon change and is left to the follow-up.
- **Postgres.** `ship gate-postgres` (new) keeps one Postgres 16 server for the Mac. It gives each run a throwaway database, swept
  when its owner process ends. Moving hackathon onto it is a hackathon change, left to the follow-up. That change replaces the
  `initdb` per capture server in `scripts/ship-postgres.mjs` and the `/tmp/carehub-testdb.lock` that makes two CAREHUB test runs wait
  for each other.
