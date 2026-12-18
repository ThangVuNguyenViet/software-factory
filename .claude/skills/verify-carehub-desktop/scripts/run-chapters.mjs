#!/usr/bin/env node
// One command per chapter of the CareHub desktop e2e list. Each chapter launches the real Electron app from the CareHub checkout on a new
// empty profile (apps/carehub_desktop/scripts/desktop-tour.mjs), drives it, and fails on a wrong screen, a call that left the computer, an
// uncaught main-process error or a console error. Writes one pass/fail row per chapter between the result markers of the chapter table.
//
//   node run-chapters.mjs --carehub <checkout> --out <folder> [--chapters 1,3,13] [--table <feature-chapters.md>] [--recordings <folder>] [--as <user>]
//
// --as <user>: run the app as that user (Linux cloud runs as root, which Postgres and Chromium refuse); it is wrapped in xvfb-run.
// --recordings <folder>: recorded model answers for the chapters that need the model (Get started: build and Try).
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

const argument = (name, fallback) => { const at = process.argv.indexOf(`--${name}`); return at === -1 ? fallback : process.argv[at + 1]; };

/** chapter -> the stages of the tour that cover it. `stages: []` means no stage drives it yet: the row says so instead of passing. */
export const CHAPTERS = [
  { n: 1, name: 'Install and first run', stages: ['first-run'] },
  { n: 2, name: 'Account and shop', stages: [], gap: 'no stage: sign-in on the computer and brand switcher are not driven' },
  { n: 3, name: 'Get started: learn the shop', stages: ['get-started', 'build', 'try'], model: true },
  { n: 4, name: 'Connect a channel', stages: ['setup', 'shops', 'chrome-import'], gap: 'the Seller Center windows themselves and a real Chrome import are not driven (no Chrome with sign-ins in the cloud)' },
  { n: 5, name: 'Turn the bot on', stages: ['chatbot'] },
  { n: 6, name: 'Inbox and replies', stages: ['inbox'] },
  { n: 7, name: 'Ask the team, then learn', stages: ['chat-history'] },
  { n: 8, name: 'Handbook and knowledge', stages: ['handbook'] },
  { n: 9, name: 'CatHub', stages: [], gap: 'no stage: the CatHub panel is not driven' },
  { n: 10, name: 'Team and staff', stages: ['team'] },
  { n: 11, name: 'Paired staff computers', stages: [], gap: 'no route built yet' },
  { n: 12, name: 'Billing and credits', stages: ['pay'], gap: 'test VietQR payments on a loopback server only: no real money, no real staging server, no card' },
  { n: 13, name: 'Keys and privacy on the computer', stages: ['ai-window'], gap: 'egress record, telemetry and backup are not driven' },
  { n: 14, name: 'Updates', stages: [], gap: 'no stage: needs a hosted build on the update feed' },
  { n: 15, name: 'Public pages', stages: [], gap: 'not the desktop app (web harness)' },
];

/** The smoke subset a desktop merge runs. */
export const SMOKE = [1, 3, 13];
// The pre-merge smoke in carehub's scripts/carehub-checks.sh runs these stages in one app start: first-run, get-started, ai-window.

function runChapter(chapter, options) {
  if (chapter.stages.length === 0) return { ...chapter, result: 'NOT COVERED', detail: chapter.gap, seconds: 0 };
  const folder = join(options.out, `chapter-${String(chapter.n).padStart(2, '0')}`);
  mkdirSync(folder, { recursive: true });
  chmodSync(folder, 0o777);
  const tour = ['scripts/desktop-tour.mjs', '--out', folder, '--only', chapter.stages.join(','), ...(chapter.model && options.recordings ? ['--model-replay', options.recordings] : [])];
  const stagesNeedModel = chapter.model && !options.recordings;
  const stages = stagesNeedModel ? chapter.stages.filter((stage) => stage === 'get-started') : chapter.stages;
  if (stagesNeedModel) tour[tour.indexOf('--only') + 1] = stages.join(',');
  const cwd = join(options.carehub, 'apps', 'carehub_desktop');
  const command = options.as
    ? ['su', [options.as, '-c', `PATH=${process.env.PATH} xvfb-run -a node ${tour.join(' ')}`]]
    : [process.platform === 'linux' && !process.env.DISPLAY ? 'xvfb-run' : 'node', process.platform === 'linux' && !process.env.DISPLAY ? ['-a', 'node', ...tour] : tour];
  const began = Date.now();
  const run = spawnSync(command[0], command[1], { cwd, encoding: 'utf8', timeout: 12 * 60 * 1000 });
  const seconds = Math.round((Date.now() - began) / 1000);
  const output = `${run.stdout ?? ''}${run.stderr ?? ''}`.trim().split('\n');
  const last = output.at(-1) ?? '';
  const partial = stagesNeedModel ? 'only the Get started page ran: build and Try need recorded model answers (--recordings)' : chapter.gap;
  if (run.status === 0) return { ...chapter, result: partial ? 'PARTIAL' : 'PASS', detail: partial ?? last, seconds };
  return { ...chapter, result: 'FAIL', detail: last.slice(0, 240) || `exit ${String(run.status)}`, seconds };
}

export function tableFor(rows, when) {
  const lines = ['| # | Chapter | Result | Detail | Seconds |', '| --- | --- | --- | --- | --- |', ...rows.map((row) => `| ${String(row.n)} | ${row.name} | ${row.result} | ${row.detail ?? ''} | ${String(row.seconds)} |`)];
  return `<!-- chapter-results:start -->\n## Chapter results, ${when} (real desktop app, new profile)\n${lines.join('\n')}\n<!-- chapter-results:end -->`;
}

export function withTable(text, table) {
  const block = /<!-- chapter-results:start -->[\s\S]*?<!-- chapter-results:end -->/;
  return block.test(text) ? text.replace(block, table) : `${text.trimEnd()}\n\n${table}\n`;
}

function main() {
  const carehub = resolve(argument('carehub', process.cwd()));
  const out = resolve(argument('out', '/tmp/desktop-chapters'));
  mkdirSync(out, { recursive: true, mode: 0o777 });
  const wanted = (argument('chapters', '') || '').split(',').filter(Boolean).map(Number);
  const rows = CHAPTERS.filter((chapter) => wanted.length === 0 || wanted.includes(chapter.n)).map((chapter) => {
    const row = runChapter(chapter, { carehub, out, as: argument('as'), recordings: argument('recordings') ? resolve(argument('recordings')) : null });
    console.log(`${row.result.padEnd(11)} ${String(row.n).padStart(2)} ${row.name}${row.detail ? ` - ${row.detail}` : ''}`);
    return row;
  });
  const when = new Date().toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
  writeFileSync(join(out, 'results.json'), JSON.stringify({ when, rows }, null, 2));
  const tablePath = argument('table');
  if (tablePath && wanted.length === 0) {
    const old = existsSync(tablePath) ? readFileSync(tablePath, 'utf8') : '';
    writeFileSync(tablePath, withTable(old, tableFor(rows, when)));
  }
  process.exitCode = rows.some((row) => row.result === 'FAIL') ? 1 : 0;
}

if (import.meta.url === `file://${process.argv[1]}`) main();
