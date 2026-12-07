# 0036. Housekeeping and the page keeper run beside the fast tick, never inside its round

Date: 2026-12-07. Decided by: the owner, on the sf#774 grill page (accepted Q1 A and Q2 A).

## Question

The fast tick took 2 to 5.5 minutes on the Mac instead of about one (sf#774). The loop ran everything in a row: the tick, its mail,
housekeeping every 10 minutes (minutes of ssh), the page keeper at the end of the tick, then a 60-second sleep. Where do housekeeping and
the page keeper run?

## Decision

- Housekeeping: the loop starts it as its own process every 10 minutes and goes straight on ticking; a second one never starts while one
  still runs (a lock).
- The page keeper: the loop starts it as its own process every 30 seconds, reading the waiting list the last tick wrote and the open
  tasks; a pass never starts while one still runs. A dead owner page is back within about 30 seconds, however long a tick takes.

Both are started from the loop's Orca terminal, so they keep its environment.

## Why

Nothing in a tick waits for housekeeping's result, and the keeper needs only files the tick writes. On 7 Dec the owner saw a 331 s gap
between ticks that fits a housekeeping round, and a dead review page (#765) down for 5.5 minutes. The owner's pages are where a slow loop
shows, so they get their own lane.

## Rejected

- Housekeeping split into slices after each tick: still delays every tick by a slice, and the slow part (ssh to a sleeping machine) cannot be
  sliced.
- Housekeeping left inline: the cause of the longest gaps.
- The keeper inside the page server: the keeper would die with the server it is meant to restart.
- The keeper left in the tick: a dead page still waits for a whole tick and the sleep.
