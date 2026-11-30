#!/usr/bin/env node
// What is blocked and why, per Item. Read-only: reads the gate state (queue, rejected, uncertain, blockers, rounds) and
// checks each queued brief on disk. Writes nothing and calls no Orca or gh command.
//
//   blocked.mjs [--json] [--item <n>]
//
// Reasons, per item:
//   brief-missing   a queued job whose brief is gone, under /tmp or empty (drain will remove it and post the blocker)
//   blocker         a job drain removed for a missing brief (blockers.json), with whether the Item comment posted
//   rejected        a job refused at drain (rejected.json): stale head, policy
//   uncertain       a launch claim with no recorded result (uncertain.json): check Orca before re-queueing
//   review-in-flight  a reviewer round queued or launched and not verified
//   awaiting-fix    the last counted round is Must-Fix: waiting on the original implementor's new head
//   cap-reached     two full rounds spent, last approval not at the newest reviewed head, no open Must-Fix: owner decision
import { parseArgs, stateDir } from './lib/io.mjs';
import { blockedReport } from './lib/blocked.mjs';

const a = parseArgs(process.argv.slice(2));
let report = blockedReport(stateDir());
if (a.item) report = Object.fromEntries(Object.entries(report).filter(([k]) => k === String(a.item)));
if (a.json) console.log(JSON.stringify(report, null, 2));
else {
  const items = Object.keys(report);
  if (!items.length) console.log('Nothing blocked.');
  for (const it of items) {
    console.log(`item ${it}`);
    for (const r of report[it]) console.log(`  ${r.kind}: ${r.why}`);
  }
}
