// The review round counter, one record per PR in <state>/rounds.json. Pure functions over the parsed file; the
// privileged queue and review gate are the only writers.
//
// { version: 1, prs: { "<owner/repo#n>": {
//     pr, item, implementor: { dispatch, terminal }, rounds: [ {
//       n, kind: "full" | "reverify", head, status, reviewerDispatch, ui, uiSource, verifies: [Must-Fix ids],
//       mustFix: [{ id, where, what, seen, visual? }], shouldFix: [{ where, what, priority }], approval, findings, at, settledAt } ] } } }
//
// status: queued -> launched -> approve | must-fix (counted) | incomplete | rejected (not counted).
// A "full" round is a complete review of the PR. Only FULL_ROUND_CAP full rounds run. After them, a reviewer may run only
// as a re-verify of a Must-Fix that the last counted round verified and that is still open. The cap is never approval:
// a PR is merge-ready only with an approval of its live head.
import { FULL_ROUND_CAP } from './policy.mjs';

export const COUNTED = new Set(['approve', 'must-fix']);
export const IN_FLIGHT = new Set(['queued', 'launched']);

export const emptyRounds = () => ({ version: 1, prs: {} });
export const counted = (rec) => (rec?.rounds || []).filter((r) => COUNTED.has(r.status));
export const fullCount = (rec) => counted(rec).filter((r) => r.kind === 'full').length;
export const lastCounted = (rec) => counted(rec).at(-1) || null;
export const inFlight = (rec) => (rec?.rounds || []).find((r) => IN_FLIGHT.has(r.status)) || null;
export function openMustFix(rec) {
  const last = lastCounted(rec);
  return last && last.status === 'must-fix' ? last.mustFix.map((m) => m.id) : [];
}

// The next round whatever the checks say: { round, kind, mustFix }. A past-the-cap round with no open Must-Fix is 'full'.
export function nextRound(rec) {
  const n = (rec?.rounds || []).filter((r) => COUNTED.has(r.status)).length + 1;
  if (fullCount(rec) < FULL_ROUND_CAP) return { round: n, kind: 'full', mustFix: [] };
  const open = openMustFix(rec);
  return open.length ? { round: n, kind: 'reverify', mustFix: open } : { round: n, kind: 'full', mustFix: [] };
}

// What the next reviewer for this PR at `head` may be. { round, kind, mustFix } and, when a check finds a problem, `problems`
// (advisory since 2026-12-03: the round it would have been is still returned).
/** @returns {{ round: number, kind: string, mustFix: string[], problems?: string[] }} */
export function planNext(rec, head) {
  const p = [];
  const fly = inFlight(rec);
  if (fly) p.push(`round ${fly.n} for head ${fly.head.slice(0, 8)} is still ${fly.status}; verify it, or mark it incomplete with review-gate.mjs abandon --pr ${rec.pr} --round ${fly.n}`);
  const last = lastCounted(rec);
  if (last && last.head === head && last.status === 'approve') p.push(`round ${last.n} already approved head ${head.slice(0, 8)}`);
  if (last && last.head === head && last.status === 'must-fix') p.push(`round ${last.n} found Must-Fix at head ${head.slice(0, 8)}; send the findings to implementor ${rec.implementor?.dispatch} and wait for a new head`);
  if (p.length) return { problems: p, ...nextRound(rec) };
  const n = (rec?.rounds || []).filter((r) => COUNTED.has(r.status)).length + 1;
  if (fullCount(rec) < FULL_ROUND_CAP) return { round: n, kind: 'full', mustFix: [] };
  const open = openMustFix(rec);
  if (open.length) return { round: n, kind: 'reverify', mustFix: open };
  const why = last && last.status === 'approve'
    ? `the round ${last.n} approval covers ${last.head.slice(0, 8)}, not ${head.slice(0, 8)}, and the ${FULL_ROUND_CAP} full rounds are spent`
    : `the ${FULL_ROUND_CAP} full rounds are spent and no verified Must-Fix is open`;
  return { problems: [`review cap reached: ${why}. Only a Must-Fix re-verify may run past round ${FULL_ROUND_CAP}. The cap is not approval: ask the owner.`], ...nextRound(rec) };
}

// Enqueue-time checks for a reviewer. marker: the parsed spec marker.
export function reviewerRoundProblems(rec, { head, implementorDispatch, marker }) {
  const p = [];
  if (rec?.implementor?.dispatch && implementorDispatch !== rec.implementor.dispatch) {
    p.push(`${rec.pr} was implemented by ${rec.implementor.dispatch}; reviews and fixes stay with that implementor, not ${implementorDispatch}`);
  }
  const plan = planNext(rec || { pr: marker?.pr, rounds: [] }, head);
  if (plan.problems) return [...p, ...plan.problems];
  if (marker) {
    if (marker.kind !== plan.kind || marker.round !== plan.round) {
      p.push(`spec is for round ${marker.round} (${marker.kind}); the next round is ${plan.round} (${plan.kind}). Rebuild it with spec.mjs`);
    }
    if (plan.kind === 'reverify') {
      if (!marker.mustFix.length) p.push('a re-verify spec must list the open Must-Fix ids');
      const extra = marker.mustFix.filter((id) => !plan.mustFix.includes(id));
      if (extra.length) p.push(`re-verify lists ${extra.join(', ')}, which are not open Must-Fix (${plan.mustFix.join(', ') || 'none'})`);
    }
  }
  return p;
}

export function ensurePr(state, pr, { item, implementorDispatch, implementorTerminal }) {
  state.prs[pr] ||= { pr, item: item ?? null, implementor: { dispatch: implementorDispatch, terminal: implementorTerminal ?? null }, rounds: [] };
  const rec = state.prs[pr];
  if (!rec.implementor?.dispatch) rec.implementor = { dispatch: implementorDispatch, terminal: implementorTerminal ?? null };
  if (!rec.item && item) rec.item = item;
  return rec;
}

export function addQueuedRound(state, { pr, head, item, implementorDispatch, implementorTerminal, marker }) {
  const rec = ensurePr(state, pr, { item, implementorDispatch, implementorTerminal });
  const r = {
    n: marker.round, kind: marker.kind, head, status: 'queued', reviewerDispatch: null, ui: marker.ui, uiSource: marker.uiSource,
    verifies: marker.mustFix, mustFix: [], shouldFix: [], approval: null, findings: null, at: new Date().toISOString(),
  };
  rec.rounds.push(r);
  return r;
}

export const findRound = (state, pr, head) => [...(state.prs[pr]?.rounds || [])].reverse().find((r) => r.head === head && r.status !== 'rejected') || null;

// Merge-ready: the PR's last counted round approved exactly this approval and its head, and no Must-Fix is open.
export function mergeReadyProblems(rec, { head, approvalPath }) {
  if (!rec) return ['no review rounds recorded for this PR; it was never reviewed through the queue'];
  const last = lastCounted(rec);
  const p = [];
  if (!last) p.push('no counted review round');
  else {
    if (last.status !== 'approve') p.push(`round ${last.n} returned ${last.status}; fix and re-verify before a card`);
    if (last.head !== head) p.push(`the last counted round reviewed ${last.head.slice(0, 8)}, the approval is for ${head.slice(0, 8)}`);
    if (approvalPath && last.approval && last.approval !== approvalPath) p.push('the approval is not the one the last round recorded');
  }
  if (inFlight(rec)) p.push('a review round is still in flight');
  return p;
}
