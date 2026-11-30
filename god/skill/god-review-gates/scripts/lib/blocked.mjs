// Blocked-per-item report over the gate state. Read-only; used by blocked.mjs and report.mjs.
import { join } from 'node:path';
import { briefProblem, readJson } from './io.mjs';
import { FULL_ROUND_CAP } from './policy.mjs';
import { emptyRounds, fullCount, inFlight, lastCounted, openMustFix } from './rounds.mjs';

export function blockedReport(dir) {
  const rows = [];
  const add = (item, kind, why, extra = {}) => rows.push({ item: item == null ? null : String(item), kind, why, ...extra });
  for (const j of readJson(join(dir, 'worker-queue.json'), [])) {
    const bp = briefProblem(j.specFile);
    if (bp) add(j.item, 'brief-missing', bp, { job: j.kind, role: j.role });
  }
  for (const b of readJson(join(dir, 'blockers.json'), [])) add(b.item, 'blocker', `${b.reason}${b.posted ? '' : ` (Item comment not posted: ${b.postError ?? 'no item'})`}`, { at: b.at });
  for (const r of readJson(join(dir, 'worker-queue.rejected.json'), [])) add(r.item, 'rejected', (r.reasons || []).join('; '), { at: r.rejectedAt, role: r.role });
  for (const u of readJson(join(dir, 'worker-queue.uncertain.json'), [])) add(u.item, 'uncertain', `launch claimed at ${u.launching?.at} with no recorded result; check Orca before re-queueing`, { at: u.movedAt });
  for (const rec of Object.values(readJson(join(dir, 'rounds.json'), emptyRounds()).prs)) {
    const fly = inFlight(rec);
    const last = lastCounted(rec);
    if (fly) add(rec.item, 'review-in-flight', `${rec.pr} round ${fly.n} (${fly.kind}) at ${fly.head.slice(0, 8)} is ${fly.status}${fly.reviewerDispatch ? ` by ${fly.reviewerDispatch}` : ''}`, { pr: rec.pr });
    else if (last?.status === 'must-fix') add(rec.item, 'awaiting-fix', `${rec.pr} round ${last.n} Must-Fix ${openMustFix(rec).join(', ')}: waiting on implementor ${rec.implementor?.dispatch} for a new head`, { pr: rec.pr });
    else if (fullCount(rec) >= FULL_ROUND_CAP && last?.status !== 'approve') add(rec.item, 'cap-reached', `${rec.pr}: ${FULL_ROUND_CAP} full rounds spent with no approval; owner decides`, { pr: rec.pr });
  }
  const byItem = {};
  for (const r of rows) (byItem[r.item ?? '(no item)'] ||= []).push(r);
  return byItem;
}
