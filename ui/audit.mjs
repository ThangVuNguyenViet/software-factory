#!/usr/bin/env node
// bin/ship ui-audit runs this. The design check every project shares (software-factory#176): the deterministic checks of the design skills
// the owner installed, run on the UI a change touches, with no model and under any agent harness.
//
//   ui-audit [--base REF] [--file PATH]... [--url URL]... [--json]
//
// Run from a project checkout. The UI files are ship.json → "ui": {"globs": [...], "exempt": [...]} (the same globs bin/ship ui-references
// reads). Without --file, the targets are the UI files the change from the merge base with REF (default origin/main) to HEAD adds or
// modifies; --url adds rendered pages (a dev server or staging), which a project's screenshot step passes. Three checks run:
//   - impeccable: its detector (`impeccable detect --json`, 62 rules: AI-slop tells, typography, contrast, layout, motion) on the
//     changed .html/.css/.scss/.jsx/.tsx/.vue/.svelte files and on each URL;
//   - design-os: `ui gate <file.html> --json` (layout, a11y, taste, tell, content and design-system families) on each changed .html
//     file and on each URL's rendered HTML; error-severity findings fail, warnings are listed;
//   - product-ui (opt-in, ui/product-ui.mjs): the owner's product-UI rules, no panel over about 3 lines of plain text, no coloured border-left stripe,
//     a stacked bar is one continuous bar;
//   - axe: axe-core's WCAG 2 A/AA rules in headless Chrome (ui/axe.mjs) on each changed .html file and each URL; serious and critical
//     violations fail, moderate and minor ones are listed.
// ship.json "ui": {"audit": {"checks": ["impeccable", "design-os", "axe", "product-ui"], "ignore": ["<rule id>", ...]}} narrows the checks and
// accepts findings by rule id (impeccable antipattern, design-os check id, axe rule id). A check that cannot run fails the audit with
// its reason, never passes silently. The commands are pinned and overridable for tests and offline use: UI_AUDIT_IMPECCABLE (default
// `npx -y impeccable@4.9.1`), UI_AUDIT_DESIGN_OS (default `npx -y -p ease-design@0.7.1 ui`), UI_AUDIT_AXE (default
// `node ui/axe.mjs`). Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): findings and checks that could not run are printed as warnings and the exit code is 0; 2 is still bad usage.
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, extname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { uiConfig, uiGlob } from './references.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const CHECKS = ['impeccable', 'design-os', 'axe', 'product-ui'];
/** product-ui is for product UI (an app's screens), so a project turns it on in ship.json ui.audit.checks; marketing pages keep long text. */
export const DEFAULT_CHECKS = ['impeccable', 'design-os', 'axe'];
export const DEFAULT_COMMANDS = {
  impeccable: 'npx -y impeccable@4.9.1',
  'design-os': 'npx -y -p ease-design@0.7.1 ui',
  axe: `node ${JSON.stringify(join(HERE, 'axe.mjs'))}`,
  'product-ui': `node ${JSON.stringify(join(HERE, 'product-ui.mjs'))}`,
};
const ENV = { impeccable: 'UI_AUDIT_IMPECCABLE', 'design-os': 'UI_AUDIT_DESIGN_OS', axe: 'UI_AUDIT_AXE', 'product-ui': 'UI_AUDIT_PRODUCT_UI' };
const IMPECCABLE_FILES = new Set(['.html', '.htm', '.css', '.scss', '.jsx', '.tsx', '.vue', '.svelte']);
const HTML = new Set(['.html', '.htm']);
const AXE_FAILS = new Set(['serious', 'critical']);

/** A command line as words: "npx -y pkg" or a JSON-quoted path ("node \"/a b/axe.mjs\""). */
export function words(command) {
  return [...command.matchAll(/"((?:[^"\\]|\\.)*)"|(\S+)/gu)].map((m) => (m[1] !== undefined ? JSON.parse(`"${m[1]}"`) : m[2]));
}

function run(command, args, cwd) {
  const [bin, ...pre] = words(command);
  const result = spawnSync(bin, [...pre, ...args], { cwd, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, timeout: 15 * 60_000 });
  return { status: result.error ? -1 : result.status, stdout: result.stdout ?? '', stderr: result.error ? result.error.message : result.stderr ?? '' };
}

const firstLine = (text) => (text || '').trim().split('\n').filter(Boolean).slice(-1)[0] ?? '';
const parse = (text) => { try { return JSON.parse(text); } catch { return undefined; } };

/** impeccable detect: exit 0 clean (listed findings are advisories), 2 findings, 1 a target it could not scan. */
export function impeccable(command, targets, cwd) {
  const out = { findings: [], notes: [], cannot: [] };
  if (!targets.length) return out;
  const r = run(command, ['detect', '--json', ...targets], cwd);
  const found = parse(r.stdout);
  if (!Array.isArray(found)) {
    out.cannot.push(`impeccable detect returned no JSON (exit ${r.status}): ${firstLine(r.stderr || r.stdout)}`);
    return out;
  }
  const list = found.map((f) => ({ check: 'impeccable', rule: f.antipattern, where: `${f.file}${f.line ? `:${f.line}` : ''}`, message: f.name, detail: f.snippet }));
  if (r.status === 2 || r.status === 1) out.findings.push(...list);
  else out.notes.push(...list);
  if (r.status === 1) out.cannot.push(`impeccable could not scan every target: ${firstLine(r.stderr)}`);
  else if (r.status !== 0 && r.status !== 2) out.cannot.push(`impeccable detect exited ${r.status}: ${firstLine(r.stderr)}`);
  return out;
}

/** design-os `ui gate <file.html> --json`: {ok, data: {pass, families: {<family>: {findings: [{checkId, severity, message, line}]}}}}. */
export function designOs(command, files, cwd, label = (file) => file) {
  const out = { findings: [], notes: [], cannot: [] };
  for (const file of files) {
    const r = run(command, ['gate', file, '--json'], cwd);
    const parsed = parse(r.stdout);
    if (!parsed) {
      out.cannot.push(`design-os ui gate returned no JSON for ${label(file)} (exit ${r.status}): ${firstLine(r.stderr || r.stdout)}`);
      continue;
    }
    if (parsed.ok === false) {
      out.cannot.push(`design-os ui gate failed on ${label(file)} (${parsed.error?.code}): ${firstLine(parsed.error?.message)}`);
      continue;
    }
    let errors = 0;
    for (const [family, found] of Object.entries(parsed.data?.families ?? {})) {
      for (const f of found?.findings ?? []) {
        const entry = { check: 'design-os', rule: `${family}/${f.checkId}`, where: `${label(file)}${f.line ? `:${f.line}` : ''}`, message: f.message };
        if (f.severity === 'error') { out.findings.push(entry); errors += 1; } else out.notes.push(entry);
      }
    }
    if (!errors && (r.status === 1 || parsed.data?.pass === false)) {
      out.findings.push({ check: 'design-os', rule: 'gate', where: label(file), message: 'ui gate failed without a listed finding; run `ui gate` on it by hand' });
    }
  }
  return out;
}

/** axe through ui/axe.mjs: {pages: [{target, violations: [{id, impact, help, nodes}]}], errors: [{target, error}]}. */
export function axe(command, targets, cwd, check = 'axe') {
  const out = { findings: [], notes: [], cannot: [] };
  if (!targets.length) return out;
  const r = run(command, targets, cwd);
  const parsed = parse(r.stdout);
  if (!parsed) {
    out.cannot.push(`${check} returned no JSON (exit ${r.status}): ${firstLine(r.stderr || r.stdout)}`);
    return out;
  }
  for (const page of parsed.pages ?? []) {
    for (const v of page.violations ?? []) {
      const entry = { check, rule: v.id, where: `${page.target} (${(v.nodes ?? []).slice(0, 3).join(', ')})`, message: `${v.impact}: ${v.help}` };
      (check === 'product-ui' || AXE_FAILS.has(v.impact) ? out.findings : out.notes).push(entry);
    }
  }
  for (const e of parsed.errors ?? []) out.cannot.push(`${check} could not audit ${e.target}: ${e.error}`);
  return out;
}

/** The rendered HTML of each URL, for design-os, which reads a file: {url: file}. */
async function snapshots(urls, folder) {
  if (!urls.length) return {};
  const { snapshot } = await import('./axe.mjs');
  const files = {};
  for (const [i, url] of urls.entries()) {
    const file = join(folder, `page-${i}.html`);
    writeFileSync(file, await snapshot(url));
    files[url] = file;
  }
  return files;
}

function options(argv) {
  const opts = { files: [], urls: [], base: 'origin/main', json: false };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--file') opts.files.push(argv[++i]);
    else if (a === '--url') opts.urls.push(argv[++i]);
    else if (a === '--base') opts.base = argv[++i];
    else if (a === '--json') opts.json = true;
    else throw Object.assign(new Error(`unknown argument ${a}`), { usage: true });
  }
  if ([...opts.files, ...opts.urls, opts.base].some((v) => v === undefined)) throw Object.assign(new Error('a flag is missing its value'), { usage: true });
  return opts;
}

export async function main(argv = process.argv.slice(2), env = process.env) {
  const opts = options(argv);
  const git = (...w) => execFileSync('git', w, { encoding: 'utf8' }).trim();
  const root = git('rev-parse', '--show-toplevel');
  const config = uiConfig(root);
  const audit = (() => { try { return JSON.parse(readFileSync(join(root, 'ship.json'), 'utf8')).ui?.audit ?? {}; } catch { return {}; } })();
  const checks = Array.isArray(audit.checks) && audit.checks.length ? audit.checks : DEFAULT_CHECKS;
  const unknown = checks.filter((c) => !CHECKS.includes(c));
  if (unknown.length) throw Object.assign(new Error(`ship.json ui.audit.checks names unknown checks: ${unknown.join(', ')} (known: ${CHECKS.join(', ')})`), { usage: true });
  const ignore = new Set(Array.isArray(audit.ignore) ? audit.ignore : []);

  let files = opts.files;
  if (!files.length) {
    if (!config.globs.length && !opts.urls.length) {
      console.log('ui-audit: ship.json has no ui.globs, so no file counts as UI here.');
      return 0;
    }
    let base;
    try {
      base = git('merge-base', opts.base, 'HEAD');
    } catch {
      throw new Error(`cannot find the merge base with ${opts.base}; fetch it`);
    }
    files = git('diff', '--name-only', '--diff-filter=AMR', base, 'HEAD').split('\n').filter(Boolean).filter((f) => uiGlob(f, config));
  }
  files = files.filter((f) => existsSync(resolve(root, f)));
  if (!files.length && !opts.urls.length) {
    console.log('ui-audit: no UI file changed and no --url given, so there is nothing to audit.');
    return 0;
  }
  const command = (check) => env[ENV[check]] || DEFAULT_COMMANDS[check];
  const html = files.filter((f) => HTML.has(extname(f).toLowerCase()));
  const results = [];
  const scratch = mkdtempSync(join(tmpdir(), 'ui-audit-'));
  try {
    if (checks.includes('impeccable')) results.push(impeccable(command('impeccable'), [...files.filter((f) => IMPECCABLE_FILES.has(extname(f).toLowerCase())), ...opts.urls], root));
    if (checks.includes('design-os')) {
      results.push(designOs(command('design-os'), html, root));
      let rendered = {};
      try {
        rendered = await snapshots(opts.urls, scratch);
      } catch (error) {
        results.push({ findings: [], notes: [], cannot: [`design-os: could not render the URLs: ${firstLine(error.message)}`] });
      }
      const byFile = Object.fromEntries(Object.entries(rendered).map(([url, file]) => [file, url]));
      results.push(designOs(command('design-os'), Object.keys(byFile), root, (file) => byFile[file]));
    }
    if (checks.includes('axe')) results.push(axe(command('axe'), [...html.map((f) => resolve(root, f)), ...opts.urls], root));
    if (checks.includes('product-ui')) results.push(axe(command('product-ui'), [...html.map((f) => resolve(root, f)), ...opts.urls], root, 'product-ui'));
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
  // Paths read relative to the project, and one finding the detector repeats (one per matching rule set) is listed once.
  const short = (f) => ({ ...f, where: f.where.split(`${root}/`).join('') });
  const once = (list) => [...new Map(list.map((f) => [JSON.stringify(f), f])).values()];
  const kept = (list) => once(list.map(short)).filter((f) => !ignore.has(f.rule) && !ignore.has(f.rule?.split('/').pop()));
  const findings = kept(results.flatMap((r) => r.findings));
  const notes = kept(results.flatMap((r) => r.notes));
  const cannot = results.flatMap((r) => r.cannot);
  const targets = [...files, ...opts.urls];
  if (opts.json) console.log(JSON.stringify({ targets, checks, findings, notes, cannot }, null, 2));
  else {
    const line = (f) => `  ${f.check} ${f.rule}: ${f.where}: ${f.message}${f.detail ? ` (${f.detail})` : ''}`;
    if (findings.length) console.error(`ui-audit: warning (advisory), ${findings.length} finding(s):\n${findings.map(line).join('\n')}`);
    if (cannot.length) console.error(`ui-audit: warning (advisory), a check could not run:\n${cannot.map((c) => `  ${c}`).join('\n')}`);
    if (notes.length) console.log(`ui-audit: ${notes.length} note(s), not failing:\n${notes.map(line).join('\n')}`);
    if (!findings.length && !cannot.length) console.log(`ui-audit: ${checks.join(', ')} passed on ${targets.length} target(s): ${targets.slice(0, 5).join(', ')}${targets.length > 5 ? ', ...' : ''}.`);
    else console.error('Fix them, or accept a rule for this project in ship.json ui.audit.ignore.');
  }
  return 0;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    process.exitCode = await main();
  } catch (error) {
    console.error(`ui-audit: ${error.message}`);
    process.exitCode = 2;
  }
}
