#!/usr/bin/env node
// PRIVILEGED. The only way GOD puts a Needs-you card on an Item.
//
//   item-needs-you.mjs --item <n> --ask "<q>" --option "<c>"... --file <artifact.html|md> --approval <state>/approvals/<key>.json
//                      [--file <shot.png>...] [--comment-file <path> | --comment "<text>"] [--recommended <k>]
//   item-needs-you.mjs --no-pr --item <n> --ask "<q>" --file <page.html|md> ...
//
// A PR Decision card needs an approval that makes the PR merge-ready (lib/approval.mjs checkArtifact): the approval is
// for the PR's live head and base, it is the approval of the PR's last counted review round, no round is in flight, a UI
// PR's visual verdict passed at three widths, and the first .md/.html --file is the artifact assemble.mjs built from it.
// ADVISORY since 2026-12-03 (owner: remove checks and restrictions for now): each condition below is checked and printed as
// an ADVISORY, and the card is put on the Item anyway. Only usage errors and an attached --file that does not exist stop it.
// The round cap is never approval: a PR whose rounds are spent without an approval gets no Merge card.
// --no-pr used to be refused for an Item that has a reviewed PR in the round counter or any PR linked in Orca (use the PR card),
// and when the Item's links cannot be read.
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { readJson, stateDir, warn } from '../lib/io.mjs';
import { checkArtifact } from '../lib/approval.mjs';
import { emptyRounds } from '../lib/rounds.mjs';
import { linkedPrs } from '../lib/items.mjs';

const ORCA = process.env.ORCA_CLI_COMMAND || 'orca';
const argv = process.argv.slice(2);
let item = null; let ask = null; let recommended = null; let comment = null; let commentFile = null; let approval = null; let noPr = false;
const options = []; const files = [];
for (let i = 0; i < argv.length; i++) {
  const k = argv[i]; const v = argv[i + 1];
  if (k === '--item') { item = v; i++; }
  else if (k === '--ask') { ask = v; i++; }
  else if (k === '--recommended') { recommended = v; i++; }
  else if (k === '--comment') { comment = v; i++; }
  else if (k === '--comment-file') { commentFile = v; i++; }
  else if (k === '--option') { options.push(v); i++; }
  else if (k === '--file') { files.push(v); i++; }
  else if (k === '--approval') { approval = v; i++; }
  else if (k === '--no-pr') { noPr = true; }
}
const refuse = (m) => { console.error(`REFUSED: ${m}`); process.exit(1); };
let advised = false;
const advise = (m) => { advised = true; warn(m); };
if (!item || !ask) { console.error('Usage: item-needs-you.mjs --item <n> --ask "<question>" --file <review-artifact.html|md> --approval <approval.json> [--option "..."]'); process.exit(2); }
if (!files.some((f) => existsSync(f) && /\.(html|md)$/i.test(f))) advise('A review artifact (an existing .html or .md --file) is expected.');
for (const f of files) if (!existsSync(f)) refuse(`attached file does not exist: ${f}`);

const STATE = stateDir();
if (noPr) {
  const prs = Object.values(readJson(join(STATE, 'rounds.json'), emptyRounds()).prs).filter((r) => String(r.item) === String(item)).map((r) => r.pr);
  if (prs.length) advise(`item ${item} has reviewed PR ${prs.join(', ')}; a card for it would normally take --approval, not --no-pr.`);
  // A PR that never went through the queue (review of #439, S4): the Item's own PR links decide. Fail closed.
  let shown = null;
  try { shown = JSON.parse(execFileSync(ORCA, ['bot', 'item', 'show', String(item), '--json'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })); }
  catch (e) { advise(`could not read item ${item}'s links to confirm it has no PR (${(e.stderr || e.message || '').toString().trim().slice(0, 160)}).`); }
  if (shown?.ok === false) { advise(`could not read item ${item}'s links to confirm it has no PR (${shown.error?.message ?? 'error'}).`); shown = null; }
  const linked = shown ? linkedPrs(shown) : [];
  if (linked.length) advise(`item ${item} links PR ${linked.join(', ')}; a PR card would normally need an independent review and --approval, not --no-pr.`);
} else {
  if (!approval) advise('A PR Decision card would normally carry --approval <approvals/*.json> from review-gate.mjs verify (or --no-pr for a non-PR card).');
  else {
    const artifact = files.find((f) => /\.(html|md)$/i.test(f));
    const p = artifact ? checkArtifact(STATE, approval, artifact) : ['no .html or .md artifact to check against the approval'];
    if (p.length) advise(`the PR is not shown merge-ready: no independent approval covers this artifact and the live PR head.\n  - ${p.join('\n  - ')}`);
  }
}

if (advised) console.error('The card is put on the item anyway (advisory).');
const commentArgs = ['bot', 'item', 'comment', String(item)];
if (commentFile) commentArgs.push('--text-file', commentFile);
else commentArgs.push('--text', comment || 'Attached review artifact.');
for (const f of files) commentArgs.push('--file', f);
execFileSync(ORCA, commentArgs, { stdio: 'inherit' });
const setArgs = ['bot', 'item', 'set', String(item), '--status', 'needs-you', '--ask', ask];
for (const o of options) setArgs.push('--option', o);
if (recommended) setArgs.push('--recommended', String(recommended));
execFileSync(ORCA, setArgs, { stdio: 'inherit' });
