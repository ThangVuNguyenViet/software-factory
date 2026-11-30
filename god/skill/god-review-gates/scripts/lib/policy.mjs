// Launch and review policy for GOD's gates. Pure functions only: no I/O, so tests import them directly.
//
// Owner's review flow (2026-11-30): implement -> review round 1 -> fixes go to the SAME implementor -> review round 2
// -> only a verified Must-Fix loops past round 2 (fix, re-verify that Must-Fix) -> otherwise the artifact lists the
// remaining Should-Fix items, the owner answers Merge, and each remaining item is filed with a priority.
// The round cap is never approval. Reviewers are fresh Pi claude-code/claude-opus-5-5 workers at medium effort.

export const WORKER_AGENT = 'pi';
export const REVIEWER_AGENT = 'pi';
export const REVIEWER_MODEL = 'claude-code/claude-opus-5-5';
export const OPUS_EFFORT = 'medium';
export const FULL_ROUND_CAP = 2;
export const PRIORITIES = ['P0', 'P1', 'P2', 'P3'];

export const PR_RE = /^[\w.-]+\/[\w.-]+#\d+$/;
export const SHA_RE = /^[0-9a-f]{40}$/;
export const CTX_RE = /^ctx_\w+$/;

// <!-- god-review-spec v2 pr=o/r#n head=<sha> implementor=ctx_x round=2 kind=full ui=yes ui-source=diff mustfix=- -->
export const SPEC_MARKER = /<!--\s*god-review-spec v2 pr=(\S+) head=([0-9a-f]{40}) implementor=(\S+) round=(\d+) kind=(full|reverify) ui=(yes|no) ui-source=(diff|flag) mustfix=(\S+)\s*-->/;
// <!-- god-findings v1 pr=o/r#n head=<sha> implementor=ctx_x round=2 -->
export const FINDINGS_MARKER = /<!--\s*god-findings v1 pr=(\S+) head=([0-9a-f]{40}) implementor=(\S+) round=(\d+)\s*-->/;

export function specMarker({ pr, head, implementor, round, kind, ui, uiSource, mustFix = [] }) {
  return `<!-- god-review-spec v2 pr=${pr} head=${head} implementor=${implementor} round=${round} kind=${kind} ui=${ui ? 'yes' : 'no'} ui-source=${uiSource} mustfix=${mustFix.length ? mustFix.join(',') : '-'} -->`;
}

export function parseSpecMarker(text) {
  const m = SPEC_MARKER.exec(text || '');
  if (!m) return null;
  return {
    pr: m[1], head: m[2], implementor: m[3], round: Number(m[4]), kind: m[5], ui: m[6] === 'yes', uiSource: m[7],
    mustFix: m[8] === '-' ? [] : m[8].split(','),
  };
}

export function parseFindingsMarker(text) {
  const m = FINDINGS_MARKER.exec(text || '');
  return m ? { pr: m[1], head: m[2], implementor: m[3], round: Number(m[4]) } : null;
}

export const isOpus = (model) => typeof model === 'string' && /opus/i.test(model);

// Returns { effort } to launch with, or { error } to refuse.
// Opus: no effort -> medium; explicit medium -> medium; anything else -> refused. Other models pass through.
export function resolveEffort(model, effort) {
  const e = effort === undefined || effort === true || effort === '' ? null : effort;
  if (!isOpus(model)) return { effort: e };
  if (e === null) return { effort: OPUS_EFFORT, defaulted: true };
  if (String(e).toLowerCase() !== OPUS_EFFORT) return { error: `Opus workers run at --effort ${OPUS_EFFORT}; got --effort ${e}.` };
  return { effort: OPUS_EFFORT };
}

// Checks a reviewer job before it is queued and again before it is launched.
export function reviewerProblems(job) {
  const p = [];
  if (job.kind === 'resume') p.push('reviewer jobs cannot be resumed; start a fresh reviewer for the new head');
  if (job.agent !== REVIEWER_AGENT) p.push(`reviewer agent must be ${REVIEWER_AGENT} (got ${job.agent})`);
  if (!isOpus(job.model)) p.push(`reviewer must be Opus (got ${job.model ?? 'no --model'})`);
  else if (job.model !== REVIEWER_MODEL) p.push(`reviewer model must be ${REVIEWER_MODEL} (got ${job.model})`);
  if (job.effort !== OPUS_EFFORT) p.push(`reviewer must run at effort ${OPUS_EFFORT} (got ${job.effort})`);
  if (!['new-child', 'new-top-level'].includes(job.worktree)) p.push(`reviewer needs a fresh worktree (new-child or new-top-level), not ${job.worktree}`);
  if (!job.repo) p.push('reviewer needs --repo for its fresh worktree');
  if (!job.implementorDispatch) p.push('reviewer needs --implementor-dispatch');
  if (job.dispatch || job.terminal) p.push('reviewer cannot reuse a dispatch or terminal');
  if (job.implementorDispatch && (job.dispatch === job.implementorDispatch || job.terminal === job.implementorDispatch)) {
    p.push('reviewer worker id equals the implementor worker id');
  }
  if (job.implementorTerminal && job.terminal === job.implementorTerminal) p.push('reviewer terminal equals the implementor terminal');
  if (!PR_RE.test(job.pr || '')) p.push('reviewer needs --pr owner/repo#n');
  if (!SHA_RE.test(job.head || '')) p.push('reviewer needs --head <40-char commit sha>');
  const m = parseSpecMarker(job.specText);
  if (!m) p.push('reviewer spec must be built by review-gate.mjs spec (v2 marker missing)');
  else if (m.pr !== job.pr || m.head !== job.head || m.implementor !== job.implementorDispatch) {
    p.push('reviewer spec marker does not match --pr/--head/--implementor-dispatch');
  }
  return p;
}

// New workers are Pi (owner, 2026-11-30: "PI for all").
export function workerProblems(job) {
  const p = [];
  if (job.agent !== WORKER_AGENT) p.push(`new workers are ${WORKER_AGENT} (got --agent ${job.agent})`);
  return p;
}
