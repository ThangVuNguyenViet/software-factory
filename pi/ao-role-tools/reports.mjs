// Worker reports as the orchestrator reads them: each shown once, and marked when the PR state they describe has moved on.
//
// Why (software-factory-58, read from AO's ao.db and its report coordinator, 2026-11-12):
// - AO coalesces repeats only for `stuck` reports (coordinator.go coalesceReports). A worker that runs `ao report` twice with the same
//   note, or reports a note and then `ao send`s the same text, reached the orchestrator twice (hackathon-141, software-factory-20, -56).
// - A checkpoint waits up to an hour for its batch (domain.ReportBatchFallback). 41 of 150 checkpoints were delivered more than ten
//   minutes after they were written, one 296 minutes late, and the orchestrator acted on PR states that had changed.
// So every prompt that reaches an orchestrator passes `filterPrompt`: a report or `[from <session>]` message whose session, PR heads
// and text were already shown is replaced by one line saying so, and a report naming a PR whose state factory-status read since is
// marked STALE with the current state. factory-status's last answer is a file; nothing here calls GitHub.

const BLOCK_START = 'Reports since your previous turn:';
const ENTRY = /^\[(information|checkpoint|needs_input|stuck|done)\] \[((?:\\.|[^\]])*)\]\(ao:\/\/sessions\/([^/)]+)\/([^/)]+)\)(?: \(repeated (\d+) times\))?$/u;
const FROM = /^\[from ([A-Za-z0-9._-]+)\] /u;
const SHA = /\b[0-9a-f]{40}\b/gu;
const PR_REF = /(?:\/pull\/|#|\bPR )(\d+)\b/gu;

/** The identity of a report for repeat checks: session, the full heads it names, and its text with whitespace folded. */
export function reportKey(session, text) {
  const heads = [...new Set(text.match(SHA) ?? [])].sort().join(',');
  return `${session}\u0000${heads}\u0000${text.replace(/\s+/gu, ' ').trim()}`;
}

/** Splits a "Reports since your previous turn:" block into its entries: {state, label, project, session, repeated, body}. */
export function parseBlock(text) {
  const lines = text.split('\n');
  const entries = [];
  for (const line of lines.slice(1)) {
    const match = ENTRY.exec(line);
    if (match) {
      entries.push({ state: match[1], label: match[2], project: match[3], session: decodeURIComponent(match[4]), repeated: Number(match[5] ?? 1), header: line, body: [] });
    } else if (entries.length) {
      entries.at(-1).body.push(line);
    }
  }
  for (const entry of entries) {
    while (entry.body.length && entry.body.at(-1) === '') entry.body.pop();
  }
  return entries;
}

/** The PR rows a text names, from factory-status's last answer: [{row, reportedHead}]. */
function namedPrs(text, project, status) {
  const numbers = new Set([...text.matchAll(PR_REF)].map((match) => Number(match[1])));
  return (status?.rows ?? []).filter((row) => numbers.has(row.number) && (!project || row.project === project));
}

/**
 * Why a report is out of date, or null. It is when a PR it names is MERGED or CLOSED now and the report does not say so, or its head
 * now differs from every full head the report names. With no fresh factory-status answer nothing is claimed either way.
 */
export function staleness(text, project, status, now = Date.now()) {
  if (!status?.fetched_at || now - Date.parse(status.fetched_at) > (status.stale_after_seconds ?? 120) * 1000) return null;
  const heads = new Set(text.match(SHA) ?? []);
  const reasons = [];
  for (const row of namedPrs(text, project, status)) {
    if ((row.state === 'MERGED' || row.state === 'CLOSED') && !new RegExp(`\\b${row.state.toLowerCase()}\\b`, 'iu').test(text)) {
      reasons.push(`#${row.number} is ${row.state}${row.merged_at ? ` since ${row.merged_at}` : ''} at head ${row.head}`);
    } else if (heads.size && !heads.has(row.head) && row.state !== 'MERGED') {
      reasons.push(`#${row.number} is now at head ${row.head} (${row.state}, ${row.merge_state ?? 'merge state unknown'}, checks ${row.checks ?? 'unknown'})`);
    }
  }
  return reasons.length ? `STALE, factory-status at ${status.fetched_at}: ${reasons.join('; ')}. Read factory-status before acting on it.` : null;
}

/**
 * The prompt as the orchestrator should read it. `seen` is a Set of report keys already shown (kept across turns by the caller);
 * `status` is factory-status's last JSON answer or null. Returns {text, changed}.
 */
export function filterPrompt(text, { seen, status = null, now = Date.now() }) {
  let changed = false;
  const from = FROM.exec(text);
  if (from) {
    const key = reportKey(from[1], text.slice(from[0].length));
    if (seen.has(key)) return { text: `[from ${from[1]}] (the same message from ${from[1]} was shown before; not repeated)`, changed: true };
    seen.add(key);
  }
  const start = text.indexOf(BLOCK_START);
  if (start < 0) return { text, changed };
  const endTag = text.indexOf('</ao-worker-reports>', start);
  const end = endTag < 0 ? text.length : endTag;
  const block = text.slice(start, end).replace(/\n+$/u, '');
  const out = [BLOCK_START];
  const inBatch = new Map();
  for (const entry of parseBlock(block)) {
    const body = entry.body.join('\n');
    const key = reportKey(entry.session, `${entry.state}\u0000${body}`);
    if (inBatch.has(key)) {
      inBatch.get(key).repeated += entry.repeated;
      changed = true;
      continue;
    }
    if (seen.has(key)) {
      out.push('', `[${entry.state}] ${entry.header.slice(entry.header.indexOf('] ') + 2).replace(/ \(repeated \d+ times\)$/u, '')} (shown before; not repeated)`);
      changed = true;
      continue;
    }
    seen.add(key);
    const stale = staleness(body, entry.project, status, now);
    if (stale) changed = true;
    inBatch.set(key, { entry, body, stale, repeated: entry.repeated, slot: out.length });
    out.push(null);
  }
  for (const item of inBatch.values()) {
    const header = item.entry.header.replace(/ \(repeated \d+ times\)$/u, '') + (item.repeated > 1 ? ` (repeated ${item.repeated} times)` : '');
    out[item.slot] = ['', header, ...(item.stale ? [item.stale] : []), ...(item.body ? [item.body] : [])].join('\n');
  }
  if (!changed) return { text, changed };
  return { text: text.slice(0, start) + out.filter((line) => line !== null).join('\n') + (endTag < 0 ? '' : `\n${text.slice(end)}`), changed };
}
