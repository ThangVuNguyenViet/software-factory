#!/usr/bin/env node
// One screenshot run for a product repo: a fixed list of screens, each at every width and language in ui-diff/<repo>-states.json.
// A screen's pictures are reused when none of its files (nor the shared ones) changed since they were taken, so a PR that touches
// Billing retakes Billing only. Pictures land in <out>/<screen>-<lang>-<width>.png; the cache lives in <cache> (default <out>/.cache).
//
//   node shots.mjs --repo carehub --checkout <product checkout> --out <folder> [--cache <folder>] [--screens billing,inbox] [--force]
//
// Needs the product checkout's own driver (carehub: .claude/skills/verify-carehub/scripts/drive.mjs) and what it needs
// (Postgres 16 on PATH). Writes <out>/shots.json: which screens were taken and which came from the cache.
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SF = resolve(HERE, '../../../..');
const { values } = parseArgs({ options: { repo: { type: 'string' }, checkout: { type: 'string' }, out: { type: 'string' }, cache: { type: 'string' },
  screens: { type: 'string' }, force: { type: 'boolean', default: false } } });
if (!values.repo || !values.checkout || !values.out) { console.error('usage: shots.mjs --repo <name> --checkout <dir> --out <folder> [--cache <folder>] [--screens a,b] [--force]'); process.exit(2); }
const checkout = resolve(values.checkout);
const out = resolve(values.out);
const cache = resolve(values.cache ?? join(out, '.cache'));
const config = JSON.parse(readFileSync(join(SF, 'ui-diff', `${values.repo}-states.json`), 'utf8'));
const driver = join(checkout, '.claude/skills/verify-carehub/scripts/drive.mjs');
mkdirSync(out, { recursive: true });

function filesUnder(path) {
  if (!existsSync(path)) return [];
  if (statSync(path).isFile()) return [path];
  return readdirSync(path).sort().flatMap((name) => filesUnder(join(path, name)));
}
const hashOf = (paths) => {
  const hash = createHash('sha256');
  for (const path of paths.flatMap((item) => filesUnder(join(checkout, item)))) { hash.update(path.slice(checkout.length)); hash.update(readFileSync(path)); }
  return hash.digest('hex').slice(0, 16);
};
const common = hashOf(config.common);
const wanted = values.screens ? values.screens.split(',') : Object.keys(config.screens);
const names = (screen) => config.languages.flatMap((lang) => config.widths.map((width) => `${screen}-${lang}-${width}.png`));
const keyOf = (screen) => hashOf([...config.screens[screen].paths]) + common;

const stale = [];
const run = { repo: values.repo, taken: [], cached: [] };
for (const screen of wanted) {
  if (!config.screens[screen]) { console.error(`shots.mjs: no screen "${screen}" in ${values.repo}-states.json`); process.exit(2); }
  const folder = join(cache, screen, keyOf(screen));
  if (!values.force && names(screen).every((file) => existsSync(join(folder, file)))) {
    for (const file of names(screen)) copyFileSync(join(folder, file), join(out, file));
    run.cached.push(screen);
  } else stale.push(screen);
}
// Each language and width is its own harness, so they run side by side; the first one builds the web app and fills the harness's
// build cache while the rest start, and they all take the cache's copy when it is there.
const jobs = stale.length === 0 ? [] : config.languages.flatMap((lang) => config.widths.map((width) => ({ lang, width })));
const results = await Promise.all(jobs.map(({ lang, width }) => new Promise((done) => {
  const work = join(out, '.work', `${lang}-${width}`);
  const args = [driver, '--out', work, '--width', String(width), '--lng', lang, ...stale.flatMap((screen) => ['--visit', config.screens[screen].visit])];
  const child = spawn('node', args, { cwd: checkout, stdio: ['ignore', 'inherit', 'inherit'] });
  child.on('close', (status) => done({ lang, width, work, status }));
})));
for (const { lang, width, work, status } of results) {
  if (status !== 0) { console.error(`shots.mjs: the driver failed for ${lang} ${width}`); process.exit(1); }
  const taken = readdirSync(work).filter((file) => file.endsWith('.png')).sort();
  if (taken.length !== stale.length) { console.error(`shots.mjs: expected ${stale.length} pictures for ${lang} ${width}, got ${taken.length}`); process.exit(1); }
  stale.forEach((screen, index) => {
    const folder = join(cache, screen, keyOf(screen));
    mkdirSync(folder, { recursive: true });
    const file = `${screen}-${lang}-${width}.png`;
    copyFileSync(join(work, taken[index]), join(folder, file));
    copyFileSync(join(work, taken[index]), join(out, file));
  });
}
run.taken = stale;
writeFileSync(join(out, 'shots.json'), JSON.stringify(run, null, 2) + '\n');
console.log(`taken: ${stale.join(', ') || 'none'}; reused: ${run.cached.join(', ') || 'none'}`);
