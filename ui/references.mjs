import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import * as path from 'node:path';

const { dirname, join, resolve } = path;

/** path.matchesGlob (Node 22.5+ and 20.17+); older hosts get a small translation of *, ** and {a,b} so the extension still loads. */
export function globMatch(file, glob, native = path.matchesGlob) {
  if (typeof native === 'function') return native(file, glob);
  let re = '';
  for (let i = 0; i < glob.length; i++) {
    const c = glob[i];
    if (c === '*' && glob[i + 1] === '*') { re += glob[i + 2] === '/' ? '(?:.*/)?' : '.*'; i += glob[i + 2] === '/' ? 2 : 1; }
    else if (c === '*') re += '[^/]*';
    else if (c === '?') re += '[^/]';
    else if (c === '{') re += '(?:';
    else if (c === '}') re += ')';
    else if (c === ',') re += '|';
    else re += c.replace(/[.+^$()|[\]\\]/u, '\\$&');
  }
  return new RegExp(`^${re}$`, 'u').test(file);
}

/**
 * The UI references a change is designed from, and which files are UI. One schema for the worker gate
 * (worker-gate.mjs, before a UI file is written) and the PR check (bin/ship ui-references, before a UI change ships).
 *
 * references.json: { "topic": "...", "references": [{ "url", "screenshot", "takeaway", "avoid" }, ...] }
 * - url: the http(s) page studied; screenshot: an image file, relative to the JSON, that exists;
 * - takeaway: one line, what we take; avoid: one line, what we do not copy.
 *
 * A project configures UI in ship.json → "ui": { "globs": [...], "exempt": [...], "explainers": [...], "minReferences": 3,
 * "research": "docs/research/ui" }. "explainers" adds file name globs, relative to the session artifact folder, of owner-reading
 * pages (explainers, walkthroughs, reports) that the worker gate never treats as UI.
 */

export const RESEARCH_PROCEDURE = 'procedures/ui-research';
export const MIN_REFERENCES = 3;
export const DEFAULT_EXEMPT = Object.freeze(['review*.html', '*-review.html', '**/review*.html', 'research/**', '**/*.test.*', '**/*.spec.*', '**/test/**', '**/tests/**']);
export const DEFAULT_EXPLAINERS = Object.freeze(['**/*explainer*.html', '**/*walkthrough*.html', '**/*report*.html']);

/**
 * The page marker of an owner-reading page: <meta name="review-page"> or <meta name="explainer"> (bin/ship review-page and
 * explainer/render-explainer.mjs write one), or the shared review stylesheet both inline (<style data-review-shared>).
 */
export const hasPageMarker = (html) =>
  /<meta\s+name=["']?(?:review-page|explainer)["'\s>]/iu.test(html) || /<style\s+data-review-shared[\s>]/iu.test(html);

/**
 * What makes a UI change BIG, the only UI work that needs research and references (owner, 2026-11-26: a small UI edit goes straight
 * through). ship.json ui.big { newFiles, files, lines }: a change is big when it adds a UI file (newFiles, default true), changes
 * `files` or more UI files (default 4), or changes `lines` or more lines in them (default 150). Code, never a judgement.
 */
export const BIG_UI = Object.freeze({ newFiles: true, files: 4, lines: 150 });

const bigConfig = (big) => ({
  newFiles: typeof big?.newFiles === 'boolean' ? big.newFiles : BIG_UI.newFiles,
  files: Number.isInteger(big?.files) && big.files > 0 ? big.files : BIG_UI.files,
  lines: Number.isInteger(big?.lines) && big.lines > 0 ? big.lines : BIG_UI.lines,
});

/**
 * Why a change is big, or undefined when it is small. `changes` is [{ file, status ('A' added, 'M' modified, 'R' renamed ...),
 * lines (added + deleted) }] for every changed file; only the ones uiGlob accepts count.
 */
export function bigUiReason(changes, config) {
  const ui = changes.filter((change) => uiGlob(change.file, config));
  const { newFiles, files, lines } = config.big;
  const added = ui.find((change) => change.status === 'A');
  if (newFiles && added) return `it adds the UI file ${added.file}`;
  if (ui.length >= files) return `it changes ${ui.length} UI files (ui.big.files is ${files})`;
  const total = ui.reduce((sum, change) => sum + (change.lines || 0), 0);
  if (total >= lines) return `it changes ${total} lines in UI files (ui.big.lines is ${lines})`;
  return undefined;
}

/** The project's UI settings from ship.json `ui`. */
export function uiConfig(root) {
  let ui = {};
  try {
    ui = JSON.parse(readFileSync(join(root, 'ship.json'), 'utf8')).ui ?? {};
  } catch { /* no ship.json, or no ui: only the session-artifact rule applies */ }
  return uiConfigOf(ui);
}

/** The same settings from a ship.json `ui` object already read. */
export function uiConfigOf(ui = {}) {
  return {
    globs: Array.isArray(ui.globs) ? ui.globs : [],
    exempt: Array.isArray(ui.exempt) ? [...DEFAULT_EXEMPT, ...ui.exempt] : [...DEFAULT_EXEMPT],
    explainers: Array.isArray(ui.explainers) ? [...DEFAULT_EXPLAINERS, ...ui.explainers] : [...DEFAULT_EXPLAINERS],
    minReferences: Number.isInteger(ui.minReferences) && ui.minReferences > 0 ? ui.minReferences : MIN_REFERENCES,
    big: bigConfig(ui.big),
    research: typeof ui.research === 'string' && ui.research ? ui.research : 'docs/research/ui',
  };
}

export const matchAny = (file, globs) => globs.find((glob) => globMatch(file, glob));

/** The glob a repository-relative path matches as UI, or undefined. */
export function uiGlob(relativePath, config) {
  if (matchAny(relativePath, config.exempt)) return undefined;
  return matchAny(relativePath, config.globs);
}

/** Reads one references.json: { references, problems }, `references` being the complete ones. */
export function readReferences(file, minimum = MIN_REFERENCES) {
  let data;
  try {
    data = JSON.parse(readFileSync(file, 'utf8'));
  } catch (error) {
    return { references: [], problems: [`${file} is not valid JSON (${error.message})`] };
  }
  const list = Array.isArray(data) ? data : data?.references;
  if (!Array.isArray(list)) return { references: [], problems: [`${file} has no "references" list`] };
  const problems = [];
  const references = list.filter((ref, index) => {
    const missing = [];
    if (typeof ref?.url !== 'string' || !/^https?:\/\/\S+$/u.test(ref.url)) missing.push('a source url (http or https)');
    const shot = typeof ref?.screenshot === 'string' && ref.screenshot ? resolve(dirname(file), ref.screenshot) : undefined;
    if (!shot || !existsSync(shot) || statSync(shot).size === 0) missing.push(`a screenshot file that exists${shot ? ` (${shot} is missing)` : ''}`);
    for (const key of ['takeaway', 'avoid']) {
      if (typeof ref?.[key] !== 'string' || !ref[key].trim() || ref[key].includes('\n')) missing.push(`a one-line "${key}"`);
    }
    if (missing.length) problems.push(`${file} reference ${index + 1} needs ${missing.join(', ')}`);
    return missing.length === 0;
  });
  if (references.length < minimum) problems.unshift(`${file} has ${references.length} complete reference(s); at least ${minimum} are needed`);
  return { references, problems: references.length >= minimum ? [] : problems };
}

export const referenceProblems = (file, minimum) => readReferences(file, minimum).problems;

/** `<folder>/references.json` and `<folder>/<topic>/references.json` that exist. */
export function referenceFiles(folder) {
  if (!existsSync(folder)) return [];
  const files = [join(folder, 'references.json')];
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    if (entry.isDirectory()) files.push(join(folder, entry.name, 'references.json'));
  }
  return files.filter((file) => existsSync(file));
}
