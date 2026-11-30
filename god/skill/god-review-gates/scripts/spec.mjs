#!/usr/bin/env node
// Builds the reviewer spec for one PR head. Reads the round counter (read-only) to pick the round and its kind,
// and derives the UI classification from the diff's paths unless --ui / --no-ui overrides it.
//
//   spec.mjs --pr o/r#n --head <sha> --implementor-dispatch <ctx> --ticket <url> [--spec-ref <path|url>]
//            [--ui | --no-ui] [--paths-file <file with one changed path per line>] --out <durable file>
//
// Without --paths-file the paths come from `gh pr diff <n> -R <repo> --name-only`. The spec's v2 marker carries
// pr, head, implementor, round, kind (full | reverify), ui and the Must-Fix ids a re-verify must check; queue.mjs
// refuses a reviewer whose marker does not match the next allowed round.
// Env: GOD_STATE_DIR / GOD_GATES_CONFIG (state, read-only here), GOD_GH_COMMAND.
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { die, ephemeralProblem, parseArgs, readJson, stateDir } from './lib/io.mjs';
import { CTX_RE, FULL_ROUND_CAP, PR_RE, SHA_RE, specMarker } from './lib/policy.mjs';
import { emptyRounds, planNext } from './lib/rounds.mjs';
import { deriveUi } from './lib/ui.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const GH = process.env.GOD_GH_COMMAND || 'gh';

function changedPaths(a, repo, n) {
  if (a['paths-file']) return readFileSync(a['paths-file'], 'utf8').split('\n').map((s) => s.trim()).filter(Boolean);
  try {
    return execFileSync(GH, ['pr', 'diff', n, '-R', repo, '--name-only'], { encoding: 'utf8' }).split('\n').map((s) => s.trim()).filter(Boolean);
  } catch (e) { return die(`could not list the diff's paths (gh pr diff --name-only): ${(e.stderr || e.message).toString().trim()}; pass --paths-file`); }
}

const a = parseArgs(process.argv.slice(2));
const p = [];
if (!PR_RE.test(a.pr || '')) p.push('--pr owner/repo#n');
if (!SHA_RE.test(a.head || '')) p.push('--head <40-char sha>');
if (!CTX_RE.test(a['implementor-dispatch'] || '')) p.push('--implementor-dispatch ctx_...');
if (!a.ticket || a.ticket === true) p.push('--ticket <issue url>');
if (!a.out || a.out === true) p.push('--out <file>');
if (a.ui === true && a['no-ui'] === true) p.push('--ui and --no-ui together');
if (a.out && a.out !== true) { const t = ephemeralProblem(a.out); if (t) p.push(`--out ${t}`); }
if (p.length) die(p);

const [repo, n] = a.pr.split('#');
const state = readJson(join(stateDir(), 'rounds.json'), emptyRounds());
const rec = state.prs[a.pr] || { pr: a.pr, rounds: [] };
if (rec.implementor?.dispatch && rec.implementor.dispatch !== a['implementor-dispatch']) {
  die([`${a.pr} was implemented by ${rec.implementor.dispatch}; reviews and fixes stay with that implementor`]);
}
const plan = planNext(rec, a.head);
if (plan.problems) die(plan.problems);

const derived = deriveUi(changedPaths(a, repo, n));
const flag = a.ui === true ? true : a['no-ui'] === true ? false : null;
const ui = flag ?? derived.ui;
const uiSource = flag === null ? 'diff' : 'flag';
const why = flag !== null
  ? `Set by hand (${ui ? '--ui' : '--no-ui'}); the diff said ${derived.ui ? 'yes' : 'no'}${derived.hits.length ? ` (${derived.hits.slice(0, 5).join(', ')})` : ''}.`
  : derived.hits.length ? `Visible paths: ${derived.hits.slice(0, 8).join(', ')}${derived.hits.length > 8 ? ', ...' : ''}.` : 'No visible path in the diff.';

const prior = (rec.rounds || []).filter((r) => r.status === 'must-fix').at(-1);
const mustFixList = plan.kind === 'reverify'
  ? plan.mustFix.map((id) => { const m = prior?.mustFix.find((x) => x.id === id) || { id }; return `- \`${id}\` ${m.where ?? ''}: ${m.what ?? ''}`; }).join('\n')
  : '';

const tpl = readFileSync(join(HERE, '..', 'templates', 'reviewer-spec.md'), 'utf8');
const body = tpl
  .replaceAll('{{PR}}', a.pr).replaceAll('{{REPO}}', repo).replaceAll('{{N}}', n)
  .replaceAll('{{HEAD}}', a.head).replaceAll('{{ROUND}}', String(plan.round)).replaceAll('{{KIND}}', plan.kind)
  .replaceAll('{{TICKET}}', a.ticket).replaceAll('{{SPEC_REF}}', a['spec-ref'] && a['spec-ref'] !== true ? a['spec-ref'] : '(none: the ticket is the spec)')
  .replaceAll('{{UI}}', ui ? 'yes' : 'no').replaceAll('{{UI_WHY}}', why).replaceAll('{{MUST_FIX_LIST}}', mustFixList)
  .replace(/<!-- ui:start -->([\s\S]*?)<!-- ui:end -->/g, ui ? '$1' : '')
  .replace(/<!-- reverify:start -->([\s\S]*?)<!-- reverify:end -->/g, plan.kind === 'reverify' ? '$1' : '');
const marker = specMarker({ pr: a.pr, head: a.head, implementor: a['implementor-dispatch'], round: plan.round, kind: plan.kind, ui, uiSource, mustFix: plan.mustFix });
mkdirSync(dirname(resolve(a.out)), { recursive: true });
writeFileSync(a.out, `${marker}\n${body}`);
console.log(`Wrote reviewer spec ${resolve(a.out)}: round ${plan.round} (${plan.kind}${plan.kind === 'reverify' ? `, Must-Fix ${plan.mustFix.join(', ')}` : `, ${FULL_ROUND_CAP} full rounds max`}), ui=${ui ? 'yes' : 'no'} from ${uiSource}`);
