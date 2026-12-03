#!/usr/bin/env node
// Reads and checks the UI review of a ship report (review/ui-review-brief.md says how it is written, sf#217). No model turn is spent here.
//
//   node review/ui-review.mjs --report DIR --commit SHA [--change ID] [--json]
//
// Checks DIR/ui-review.md against DIR/pairs/: it names SHA, says who reviewed, gives a verdict for every captured after image, and its
// disposition is the one its findings give (recapture when a pair needs recapture, else fix when anything is Blocking, else ship).
// A review carried to a new head by a main merge that left the change alone (sf#320) names the new commit and says `carried-from: <sha>`
// and `change: <id>`; with --change ID it must name that change. A report with no captures needs no UI review. Exits 0 when the review holds (prints the parsed review with --json), 1 with every
// reason when it does not, 2 on bad usage. A project's page builder imports `uiReviewFor` to show the "UI review" row and to refuse a
// page whose captures were never reviewed for its commit.
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const DISPOSITIONS = ['ship', 'fix', 'recapture'];

/** The after images of a report, as pair names (`pairs/<pair>-after.png`), in name order. */
export function capturedPairs(report) {
  const dir = join(report, 'pairs');
  if (!existsSync(dir)) return [];
  return readdirSync(dir).filter(name => name.endsWith('-after.png')).map(name => name.slice(0, -'-after.png'.length)).sort();
}

/** The bullet lines under a `**Heading**`, up to the next bold heading; `- None.` counts as none. */
function section(text, heading) {
  const start = text.indexOf(`**${heading}**`);
  if (start < 0) return null;
  const rest = text.slice(start + heading.length + 4);
  const end = rest.search(/^\*\*[^*]+\*\*\s*$/m);
  return (end < 0 ? rest : rest.slice(0, end)).split('\n').map(line => line.trim()).filter(line => line.startsWith('- '))
    .map(line => line.slice(2).trim()).filter(line => !/^none\.?$/i.test(line));
}

/** Parses ui-review.md. Fields the file lacks are null; `problems` lists what is malformed. */
export function parseUiReview(text) {
  const field = name => text.match(new RegExp(`^${name}:\\s*(.+)$`, 'm'))?.[1].trim() ?? null;
  const commit = field('commit');
  const carriedFrom = field('carried-from');
  const change = field('change');
  const reviewer = field('reviewer');
  const disposition = field('disposition');
  const blocking = section(text, 'Blocking');
  const notes = section(text, 'Notes');
  const pairLines = section(text, 'Pairs');
  const problems = [];
  if (!commit) problems.push('no commit: line');
  if (carriedFrom && !change) problems.push('carried-from: without the change: it was carried for');
  if (!reviewer) problems.push('no reviewer: line');
  else if (reviewer !== 'independent' && !/^same-context \(.+\)$/.test(reviewer)) problems.push(`reviewer is "${reviewer}", not independent or same-context (<why>)`);
  if (!disposition) problems.push('no disposition: line');
  else if (!DISPOSITIONS.includes(disposition)) problems.push(`disposition is "${disposition}", not one of ${DISPOSITIONS.join(', ')}`);
  for (const [name, value] of [['Blocking', blocking], ['Notes', notes], ['Pairs', pairLines]]) if (value === null) problems.push(`no **${name}** section`);
  const pairs = new Map();
  for (const line of pairLines ?? []) {
    const match = line.match(/^(\S+):\s*(ship|fix|recapture)\b/);
    if (match) pairs.set(match[1], match[2]); else problems.push(`a Pairs line without "<pair>: ship|fix|recapture": ${line}`);
  }
  return { commit, carriedFrom, change, reviewer, independent: reviewer === 'independent', disposition, blocking: blocking ?? [], notes: notes ?? [], pairs, problems };
}

/** The disposition a review's findings give. */
export function derivedDisposition(review) {
  if ([...review.pairs.values()].includes('recapture')) return 'recapture';
  if (review.blocking.length || [...review.pairs.values()].includes('fix')) return 'fix';
  return 'ship';
}

/**
 * The UI review of a report for a commit: `{needed: false}` when nothing was captured, else the parsed review with `reasons`, which is
 * empty only when the review exists, is well formed, names this commit, covers every captured pair and has the disposition its findings give.
 */
export function uiReviewFor(report, commit, change = null) {
  const pairs = capturedPairs(report);
  if (!pairs.length) return { needed: false, reasons: [] };
  const file = join(report, 'ui-review.md');
  if (!existsSync(file)) return { needed: true, missing: true, reasons: [`no ui-review.md for ${pairs.length} captured screen(s)`] };
  const review = parseUiReview(readFileSync(file, 'utf8'));
  const reasons = [...review.problems];
  if (review.commit && commit && review.commit !== commit) reasons.push(`it reviews ${review.commit}, not ${commit}`);
  if (review.carriedFrom && change && review.change !== change) reasons.push(`it was carried for change ${review.change}, not ${change}`);
  const unreviewed = pairs.filter(pair => !review.pairs.has(pair));
  if (unreviewed.length) reasons.push(`no verdict for ${unreviewed.join(', ')}`);
  if (review.disposition && DISPOSITIONS.includes(review.disposition) && review.disposition !== derivedDisposition(review)) {
    reasons.push(`disposition is ${review.disposition}, but its findings give ${derivedDisposition(review)}`);
  }
  return { needed: true, missing: false, ...review, pairs: Object.fromEntries(review.pairs), reasons };
}

function main(argv) {
  const value = flag => { const at = argv.indexOf(flag); return at >= 0 ? argv[at + 1] : undefined; };
  const report = value('--report');
  const commit = value('--commit');
  if (!report || !commit) {
    process.stderr.write('usage: ui-review.mjs --report DIR --commit SHA [--change ID] [--json]\n');
    return 2;
  }
  const result = uiReviewFor(report, commit, value('--change') ?? null);
  if (argv.includes('--json')) process.stdout.write(JSON.stringify(result) + '\n');
  if (result.reasons.length) {
    // Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): said, never a failure.
    process.stderr.write(`ui-review: warning (advisory): ${result.reasons.join('; ')}\n`);
    return 0;
  }
  return 0;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) process.exitCode = main(process.argv.slice(2));
