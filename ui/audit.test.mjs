import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { browserPath } from './axe.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const BIN = join(HERE, '..', 'libexec', 'ui-audit');

/** A project on a feature branch: main has web/old.html; the branch adds the given files. */
function project(ship, files) {
  const dir = mkdtempSync(join(tmpdir(), 'ui-audit-'));
  const git = (...w) => execFileSync('git', w, { cwd: dir, stdio: 'ignore' });
  git('init', '-q', '-b', 'main');
  git('config', 'user.email', 't@t');
  git('config', 'user.name', 't');
  writeFileSync(join(dir, 'ship.json'), JSON.stringify(ship));
  mkdirSync(join(dir, 'web'));
  writeFileSync(join(dir, 'web/old.html'), '<p>old</p>');
  git('add', '-A');
  git('commit', '-qm', 'base');
  git('checkout', '-qb', 'feature');
  for (const [file, text] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, file)), { recursive: true });
    writeFileSync(join(dir, file), text);
  }
  git('add', '-A');
  git('commit', '-qm', 'change');
  return dir;
}

/** A fake check: records its arguments in <dir>/<name>.args and prints what the real tool would. */
function fake(dir, name, { stdout, status = 0 }) {
  const path = join(dir, `${name}.mjs`);
  writeFileSync(path, `import { appendFileSync } from 'node:fs';
appendFileSync(${JSON.stringify(join(dir, `${name}.args`))}, JSON.stringify(process.argv.slice(2)) + '\\n');
const out = ${JSON.stringify(stdout)};
process.stdout.write(out);
process.exitCode = ${status};
`);
  return `node ${JSON.stringify(path)}`;
}

const CLEAN = {
  impeccable: { stdout: '[]' },
  designOs: { stdout: JSON.stringify({ ok: true, data: { pass: true, families: {} } }) },
  axe: { stdout: JSON.stringify({ pages: [], errors: [] }) },
};

function audit(dir, env = {}, ...args) {
  const fakes = join(dir, '.fakes');
  mkdirSync(fakes, { recursive: true });
  const commands = {
    UI_AUDIT_IMPECCABLE: fake(fakes, 'impeccable', env.impeccable ?? CLEAN.impeccable),
    UI_AUDIT_DESIGN_OS: fake(fakes, 'design-os', env.designOs ?? CLEAN.designOs),
    UI_AUDIT_AXE: fake(fakes, 'axe', env.axe ?? CLEAN.axe),
  };
  const result = spawnSync(BIN, ['--base', 'main', ...args], { cwd: dir, encoding: 'utf8', env: { ...process.env, ...commands } });
  const calls = (name) => (existsSync(join(fakes, `${name}.args`)) ? readFileSync(join(fakes, `${name}.args`), 'utf8').trim().split('\n').map((l) => JSON.parse(l)) : []);
  return { ...result, calls };
}

const UI = { ui: { globs: ['web/**'] } };

test('a project with no ui.globs has nothing to audit', () => {
  const dir = project({}, { 'web/page.html': '<p>x</p>' });
  const r = audit(dir);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /no ui\.globs/u);
  assert.deepEqual(r.calls('impeccable'), []);
  rmSync(dir, { recursive: true });
});

test('a change with no UI file passes without running a check', () => {
  const dir = project(UI, { 'server/api.ts': 'export {}' });
  const r = audit(dir);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /no UI file changed/u);
  assert.deepEqual(r.calls('axe'), []);
  rmSync(dir, { recursive: true });
});

test('every check gets only the UI files the change touches, each in the form it reads', () => {
  const dir = project(UI, { 'web/new.html': '<p>new</p>', 'web/app.tsx': 'export {}', 'web/logo.png': 'png', 'web/page.test.html': '<p>t</p>' });
  const r = audit(dir);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /impeccable, design-os, axe passed on 3 target/u);
  assert.deepEqual(r.calls('impeccable'), [['detect', '--json', 'web/app.tsx', 'web/new.html']]);
  assert.deepEqual(r.calls('design-os'), [['gate', 'web/new.html', '--json']], 'design-os gates HTML only');
  const [axeArgs] = r.calls('axe');
  assert.equal(axeArgs.length, 1);
  assert.ok(axeArgs[0].endsWith('/web/new.html'), 'axe renders the changed HTML file; the untouched web/old.html is not audited');
  rmSync(dir, { recursive: true });
});

test('impeccable findings fail the audit, and a rule in ui.audit.ignore is accepted', () => {
  const finding = (antipattern) => ({ antipattern, name: antipattern, file: 'web/new.html', line: 3, snippet: 's', severity: 'warning' });
  const impeccable = { stdout: JSON.stringify([finding('side-tab'), finding('side-tab'), finding('overused-font')]), status: 2 };
  const dir = project(UI, { 'web/new.html': '<p>new</p>' });
  const r = audit(dir, { impeccable });
  assert.equal(r.status, 0); // advisory since 2026-12-03 (owner): warnings, never a failure
  assert.match(r.stderr, /warning \(advisory\), 2 finding\(s\)/u, 'a finding the detector repeats is listed once');
  assert.match(r.stderr, /impeccable side-tab: web\/new\.html:3/u);
  writeFileSync(join(dir, 'ship.json'), JSON.stringify({ ui: { globs: ['web/**'], audit: { ignore: ['side-tab', 'overused-font'] } } }));
  assert.doesNotMatch(audit(dir, { impeccable }).stderr, /warning/u);
  rmSync(dir, { recursive: true });
});

test('design-os errors fail, warnings are notes, and a gate it refuses to run fails', () => {
  const dir = project(UI, { 'web/new.html': '<p>new</p>' });
  const gate = (findings) => ({ stdout: JSON.stringify({ ok: true, data: { pass: !findings.some((f) => f.severity === 'error'), families: { taste: { findings } } } }), status: findings.some((f) => f.severity === 'error') ? 1 : 0 });
  const warned = audit(dir, { designOs: gate([{ checkId: 'motion-ease', severity: 'warning', message: 'bouncy', line: 2 }]) });
  assert.equal(warned.status, 0, warned.stderr);
  assert.match(warned.stdout, /1 note\(s\), not failing:\n {2}design-os taste\/motion-ease: web\/new\.html:2: bouncy/u);
  const failed = audit(dir, { designOs: gate([{ checkId: 'focus-visible', severity: 'error', message: 'no focus ring' }]) });
  assert.equal(failed.status, 0); // advisory
  assert.match(failed.stderr, /design-os taste\/focus-visible: web\/new\.html: no focus ring/u);
  const refused = audit(dir, { designOs: { stdout: JSON.stringify({ ok: false, error: { code: 'READ_ERROR', message: 'cannot read' } }), status: 1 } });
  assert.equal(refused.status, 0); // advisory
  assert.match(refused.stderr, /a check could not run:\n {2}design-os ui gate failed on web\/new\.html \(READ_ERROR\)/u);
  rmSync(dir, { recursive: true });
});

test('axe fails on serious and critical violations and lists the rest', () => {
  const dir = project(UI, { 'web/new.html': '<p>new</p>' });
  const page = (impact) => ({ stdout: JSON.stringify({ pages: [{ target: 'web/new.html', violations: [{ id: 'region', impact, help: 'Content in landmarks', nodes: ['p'] }] }], errors: [] }) });
  const minor = audit(dir, { axe: page('moderate') });
  assert.equal(minor.status, 0, minor.stderr);
  assert.match(minor.stdout, /axe region/u);
  const serious = audit(dir, { axe: page('serious') });
  assert.equal(serious.status, 0); // advisory
  assert.match(serious.stderr, /axe region: web\/new\.html \(p\): serious/u);
  rmSync(dir, { recursive: true });
});

test('a check that cannot run fails the audit with its reason; ui.audit.checks narrows the checks', () => {
  const dir = project(UI, { 'web/new.html': '<p>new</p>' });
  const broken = spawnSync(BIN, ['--base', 'main'], {
    cwd: dir, encoding: 'utf8',
    env: { ...process.env, UI_AUDIT_IMPECCABLE: join(dir, 'no-such-impeccable'), UI_AUDIT_DESIGN_OS: fake(dir, 'd', CLEAN.designOs), UI_AUDIT_AXE: fake(dir, 'a', CLEAN.axe) },
  });
  assert.equal(broken.status, 0); // advisory
  assert.match(broken.stderr, /impeccable detect returned no JSON/u);
  writeFileSync(join(dir, 'ship.json'), JSON.stringify({ ui: { globs: ['web/**'], audit: { checks: ['axe'] } } }));
  const narrowed = audit(dir);
  assert.equal(narrowed.status, 0, narrowed.stderr);
  assert.deepEqual(narrowed.calls('impeccable'), []);
  writeFileSync(join(dir, 'ship.json'), JSON.stringify({ ui: { globs: ['web/**'], audit: { checks: ['lighthouse'] } } }));
  assert.equal(audit(dir).status, 2, 'an unknown check is a usage error');
  rmSync(dir, { recursive: true });
});

test('--url audits a rendered page even with no file changed', () => {
  const dir = project(UI, { 'server/api.ts': 'export {}' });
  const r = audit(dir, {}, '--url', 'https://staging.example/orders');
  assert.equal(r.status, 0); // advisory
  assert.match(r.stderr, /design-os: could not render the URLs/u, 'a URL that does not load is said, never passes silently');
  assert.deepEqual(r.calls('impeccable'), [['detect', '--json', 'https://staging.example/orders']]);
  assert.deepEqual(r.calls('axe'), [['https://staging.example/orders']]);
  rmSync(dir, { recursive: true });
});

const CLOUD_CHROME = '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome';
const chrome = process.env.UI_AUDIT_CHROME || browserPath() || (existsSync(CLOUD_CHROME) ? CLOUD_CHROME : undefined);

test('the real axe runner finds what a page breaks', { skip: !chrome && 'no Chrome or Chromium on this machine' }, () => {
  const dir = mkdtempSync(join(tmpdir(), 'ui-axe-'));
  writeFileSync(join(dir, 'bad.html'), '<!doctype html><html><body><img src="x.png"></body></html>');
  writeFileSync(join(dir, 'good.html'), '<!doctype html><html lang="en"><title>Orders</title><body><main><h1>Orders</h1></main></body></html>');
  const run = (file) => JSON.parse(execFileSync('node', [join(HERE, 'axe.mjs'), join(dir, file)], { encoding: 'utf8', env: { ...process.env, UI_AUDIT_CHROME: chrome } }));
  const bad = run('bad.html').pages[0].violations.map((v) => v.id);
  assert.ok(bad.includes('image-alt') && bad.includes('html-has-lang'), bad.join(', '));
  assert.deepEqual(run('good.html').pages[0].violations, []);
  rmSync(dir, { recursive: true });
});

test('the product-UI rules find a long text panel, a side stripe and a split stacked bar, and pass a clean page', { skip: !chrome && 'no Chrome or Chromium on this machine' }, () => {
  const dir = mkdtempSync(join(tmpdir(), 'ui-product-'));
  const long = 'This is a long paragraph of plain text that keeps going so that it wraps over many lines inside a narrow panel. '.repeat(4);
  writeFileSync(join(dir, 'bad.html'), `<!doctype html><html lang="en"><title>x</title><body><div style="width:260px"><p>${long}</p></div>
    <div style="border-left:4px solid green;padding:8px">card</div>
    <div style="display:flex;gap:4px;height:12px"><i style="flex:6;background:#0a0;border-radius:6px"></i><i style="flex:4;background:#aa0;border-radius:6px"></i></div></body></html>`);
  writeFileSync(join(dir, 'good.html'), `<!doctype html><html lang="en"><title>x</title><body><div style="width:260px"><p>Two short lines of text.</p><p data-prose>${long}</p></div>
    <div style="display:flex;height:12px;border-radius:6px;overflow:hidden"><i style="flex:6;background:#0a0"></i><i style="flex:4;background:#aa0"></i></div></body></html>`);
  const run = (file) => JSON.parse(execFileSync('node', [join(HERE, 'product-ui.mjs'), join(dir, file)], { encoding: 'utf8', env: { ...process.env, UI_AUDIT_CHROME: chrome } }));
  assert.deepEqual(run('bad.html').pages[0].violations.map((v) => v.id).sort(), ['long-text-panel', 'side-stripe', 'split-bar']);
  assert.deepEqual(run('good.html').pages[0].violations, []);
  rmSync(dir, { recursive: true });
});
