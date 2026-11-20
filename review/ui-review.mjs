#!/usr/bin/env node
// Reads and checks the UI review of a ship report (review/ui-review-brief.md says how it is written, sf#217). No model turn is spent here.
//
//   node review/ui-review.mjs --report DIR --commit SHA [--json]
//   node review/ui-review.mjs --report DIR --commit SHA --carry [--repo DIR]
//
// --carry (sf#323) moves a review that ships from the commit it names to SHA, by script and with no model, when SHA descends from it and
// no file between them matches ship.json ui.globs (a merge of main that touched no screen): the pairs stay, ui-review.md names SHA and
// `carried-from:` the commit a reviewer saw. Exits 0 when it carried (or already named SHA), 1 saying why it did not; then capture and
// review again.
//
// Checks DIR/ui-review.md against DIR/pairs/: it names SHA, says who reviewed, gives a verdict for every captured after image, and its
// disposition is the one its findings give (recapture when a pair needs recapture, else fix when anything is Blocking, else ship).
// A report with no captures needs no UI review. Exits 0 when the review holds (prints the parsed review with --json), 1 with every
// reason when it does not, 2 on bad usage. A project's page builder imports `uiReviewFor` to show the "UI review" row and to refuse a
// page whose captures were never reviewed for its commit.
import { execFileSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join, matchesGlob } from 'node:path';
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
  const reviewer = field('reviewer');
  const disposition = field('disposition');
  const blocking = section(text, 'Blocking');
  const notes = section(text, 'Notes');
  const pairLines = section(text, 'Pairs');
  const problems = [];
  if (!commit) problems.push('no commit: line');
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
  return { commit, carriedFrom, reviewer, independent: reviewer === 'independent', disposition, blocking: blocking ?? [], notes: notes ?? [], pairs, problems };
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
export function uiReviewFor(report, commit) {
  const pairs = capturedPairs(report);
  if (!pairs.length) return { needed: false, reasons: [] };
  const file = join(report, 'ui-review.md');
  if (!existsSync(file)) return { needed: true, missing: true, reasons: [`no ui-review.md for ${pairs.length} captured screen(s)`] };
  const review = parseUiReview(readFileSync(file, 'utf8'));
  const reasons = [...review.problems];
  if (review.commit && commit && review.commit !== commit) reasons.push(`it reviews ${review.commit}, not ${commit}`);
  const unreviewed = pairs.filter(pair => !review.pairs.has(pair));
  if (unreviewed.length) reasons.push(`no verdict for ${unreviewed.join(', ')}`);
  if (review.disposition && DISPOSITIONS.includes(review.disposition) && review.disposition !== derivedDisposition(review)) {
    reasons.push(`disposition is ${review.disposition}, but its findings give ${derivedDisposition(review)}`);
  }
  return { needed: true, missing: false, ...review, pairs: Object.fromEntries(review.pairs), reasons };
}

/** ship.json's `ui` at a commit, or null when the commit has no ship.json or it does not parse. */
function uiAt(git, commit) {
  try {
    return JSON.parse(git('show', `${commit}:ship.json`))?.ui ?? null;
  } catch {
    return null;
  }
}

/** A glob as fnmatch reads it, widened to fail safe: `*` and `**` cross `/`, `{a,b}` expands, dot files match, any case. */
function looseGlob(glob) {
  let out = '';
  let depth = 0;
  for (let i = 0; i < glob.length; i++) {
    const c = glob[i];
    if (c === '*') {
      while (glob[i + 1] === '*') i++;
      out += '.*';
    } else if (c === '?') out += '.';
    else if (c === '{') {
      depth++;
      out += '(?:';
    } else if (c === '}' && depth) {
      depth--;
      out += ')';
    } else if (c === ',' && depth) out += '|';
    else if (c === '[') {
      const close = glob.indexOf(']', i + 1);
      if (close < 0) out += '\\[';
      else {
        out += `[${glob.slice(i + 1, close).replace(/^!/, '^').replace(/\\/g, '\\\\')}]`;
        i = close;
      }
    } else out += c.replace(/[.+^$()|{}\\/]/g, '\\$&');
  }
  try {
    return new RegExp(`^${out}$`, 'i');
  } catch {
    return /^/; // a glob that does not read (an unclosed brace, a reversed range) counts every path as UI: nothing carries
  }
}

/** Whether any matcher a project's tooling uses would count `path` as UI under `glob` (Node's glob, fnmatch, a bare file-name pattern). */
export function uiPath(path, glob) {
  const name = path.split('/').pop();
  return matchesGlob(path, glob) || looseGlob(glob).test(path) || (!glob.includes('/') && looseGlob(glob).test(name));
}

/**
 * Carries the report's UI review to `head` when nothing a screen is built from changed since the commit it reviewed (sf#323): the review
 * holds and ships for that commit, `head` descends from it, ship.json `ui` is the same at both, no screens.yaml changed, and no file
 * between them matches ship.json ui.globs (renames counted at both ends). Then ui-review.md names `head` with `carried-from:` the reviewed
 * commit, and the captures stay. A file outside ui.globs that still changes pixels (a lockfile, theme config, data) carries: ui.globs is
 * the project's word on what is UI. `{carried, from, why}`; `why` says what stops it.
 */
export function carryUiReview(report, head, repo = process.cwd()) {
  const no = why => ({ carried: false, why });
  const file = join(report, 'ui-review.md');
  if (!capturedPairs(report).length || !existsSync(file)) return no('no reviewed captures to carry');
  const text = readFileSync(file, 'utf8');
  const named = parseUiReview(text).commit;
  if (!named) return no('ui-review.md names no commit');
  const git = (...args) => execFileSync('git', ['-c', 'core.quotePath=false', ...args], { cwd: repo, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
  const sha = name => {
    try {
      return git('rev-parse', '--verify', '--end-of-options', `${name}^{commit}`).trim();
    } catch {
      return null;
    }
  };
  const reviewed = sha(named);
  const to = sha(head);
  if (!reviewed) return no(`the reviewed commit ${named.slice(0, 9)} is not a commit here`);
  if (!to) return no(`${head} is not a commit here`);
  if (reviewed !== named) return no(`ui-review.md names ${named}, not a full commit sha`);
  const held = uiReviewFor(report, reviewed);
  if (held.reasons.length) return no(`the review does not hold for ${reviewed.slice(0, 9)}: ${held.reasons.join('; ')}`);
  if (held.disposition !== 'ship') return no(`the review says ${held.disposition}, so the screens change anyway`);
  if (reviewed === to) return { carried: true, from: reviewed };
  try {
    git('merge-base', '--is-ancestor', reviewed, to);
  } catch {
    return no(`${to.slice(0, 9)} does not descend from the reviewed ${reviewed.slice(0, 9)} (a rebase or a rewrite): every screen may differ`);
  }
  const before = uiAt(git, reviewed);
  const after = uiAt(git, to);
  if (JSON.stringify(before) !== JSON.stringify(after)) return no(`ship.json ui changed since ${reviewed.slice(0, 9)}`);
  const globs = after?.globs;
  if (!Array.isArray(globs) || !globs.length) return no('ship.json names no ui.globs, so a UI file cannot be told from another');
  const changed = git('diff', '--no-renames', '--name-only', '-z', reviewed, to).split('\0').filter(Boolean);
  const screens = changed.filter(path => /(^|\/)screens\.ya?ml$/.test(path));
  if (screens.length) return no(`the screens to capture changed: ${screens.join(', ')}`);
  const ui = changed.filter(path => globs.some(glob => uiPath(path, glob)));
  if (ui.length) return no(`UI files changed since ${reviewed.slice(0, 9)}: ${ui.slice(0, 5).join(', ')}${ui.length > 5 ? ', ...' : ''}`);
  const moved = text.replace(/^commit:.*$/m, `commit: ${to}`).replace(/^carried-from:.*\n/m, '');
  const temporary = `${file}.${process.pid}.tmp`;
  writeFileSync(temporary, moved.replace(/^(commit:.*\n)/m, `$1carried-from: ${reviewed}\n`));
  renameSync(temporary, file);
  return { carried: true, from: reviewed };
}

function main(argv) {
  const value = flag => { const at = argv.indexOf(flag); return at >= 0 ? argv[at + 1] : undefined; };
  const report = value('--report');
  const commit = value('--commit');
  if (!report || !commit) {
    process.stderr.write('usage: ui-review.mjs --report DIR --commit SHA [--json] | --carry [--repo DIR]\n');
    return 2;
  }
  if (argv.includes('--carry')) {
    const carried = carryUiReview(report, commit, value('--repo') ?? process.cwd());
    process.stdout.write(JSON.stringify(carried) + '\n');
    if (!carried.carried) process.stderr.write(`ui-review: not carried: ${carried.why}\n`);
    return carried.carried ? 0 : 1;
  }
  const result = uiReviewFor(report, commit);
  if (argv.includes('--json')) process.stdout.write(JSON.stringify(result) + '\n');
  if (result.reasons.length) {
    process.stderr.write(`ui-review: ${result.reasons.join('; ')}\n`);
    return 1;
  }
  return 0;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) process.exitCode = main(process.argv.slice(2));
