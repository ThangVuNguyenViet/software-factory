# 0036. A fast tick starts on the minute, and every tick is timed

Date: 2026-12-07. Decided by: the owner, on the sf#774 grill page (accepted Q4 A and Q5 B).

## Question

The loop slept 60 s after its work, so ticks were the work time plus 60 s apart (2 to 5.5 minutes on the Mac on 7 Dec). Nothing recorded
how long a tick or any part of it took. When does the next tick start, and how do we know a tick stays near a minute?

## Decision

- Fixed rate: each tick starts 60 s after the previous one started. When a tick runs over, the next one starts after 15 s of rest.
- Every tick line in `wakeups.jsonl` records the seconds each part took (issues, workers and PR heads, fold and intake, each task over 2 s,
  the waiting list) and the gap since the previous tick started. `dispatch stats` shows the slowest parts over the last day.
- When the gap stays over 90 s for 15 minutes, the dispatcher files one fix issue (deduped by signature, like every fix issue) that names
  the slowest part.

## Why

Starting on the minute keeps the gap at 60 s whenever a tick fits inside it. The 15 s of rest keeps a slow GitHub from turning the loop into
back-to-back ticks that use up the account's 5,000 calls an hour, which the workers share. The timings are what tell a later session which
cut comes next (checking tasks in parallel, one GitHub query for every repo's issues; both were left out in sf#774 Q3) without a profile run.
The fix issue brings a slow loop to a design session instead of leaving it until the owner notices a late page.

## Rejected

- Start at once after an overrun: back-to-back ticks in a slow hour, against the shared API limit.
- Keep the 60 s wait after the work: the cause of the 2 to 3 minute gaps.
- Only the total seconds per tick: says that a tick is slow but not where.
- Timings with no fix issue: a slow loop goes unseen until a page is late.
