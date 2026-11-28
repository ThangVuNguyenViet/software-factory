#!/usr/bin/env node
// The browser half of bin/ship ui-audit: renders each page in headless Chrome and runs axe-core on it (WCAG 2 A/AA rules).
//
//   node ui/axe.mjs <url-or-html-file>...
//
// Prints one JSON object: {"pages": [{"target", "violations": [{"id", "impact", "help", "helpUrl", "nodes": [selector...]}]}],
// "errors": [{"target", "error"}]}. Exit 0 when every page was audited (violations or not), 1 when one could not be, 2 bad usage.
// The browser: UI_AUDIT_CHROME, else the macOS Google Chrome, else chromium or google-chrome on PATH, else Playwright's own.
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright-core';
export { chromium };

const require = createRequire(import.meta.url);
const AXE = readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const MAC_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

export function browserPath(env = process.env) {
  if (env.UI_AUDIT_CHROME) return env.UI_AUDIT_CHROME;
  if (existsSync(MAC_CHROME)) return MAC_CHROME;
  for (const name of ['chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable']) {
    try {
      return execFileSync('which', [name], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    } catch { /* not on PATH */ }
  }
  return undefined;
}

/** A URL stays a URL; anything else is a local HTML file, opened by its file:// URL. */
export const pageUrl = (target) => (/^(https?|file):\/\//u.test(target) ? target : pathToFileURL(resolve(target)).href);

export async function audit(targets, env = process.env) {
  const executablePath = browserPath(env);
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const pages = [];
  const errors = [];
  try {
    for (const target of targets) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
      try {
        await page.goto(pageUrl(target), { waitUntil: 'load', timeout: 60_000 });
        await page.addScriptTag({ content: AXE });
        const result = await page.evaluate((tags) => globalThis.axe.run(document, { runOnly: { type: 'tag', values: tags } }), TAGS);
        pages.push({
          target,
          violations: result.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, helpUrl: v.helpUrl, nodes: v.nodes.map((n) => n.target.join(' ')) })),
        });
      } catch (error) {
        errors.push({ target, error: error.message.split('\n')[0] });
      } finally {
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
  return { pages, errors };
}

/** The rendered HTML of one page, after its scripts ran: design-os reads a file, so bin/ship ui-audit gives it this for a URL. */
export async function snapshot(target, env = process.env) {
  const executablePath = browserPath(env);
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(pageUrl(target), { waitUntil: 'load', timeout: 60_000 });
    return await page.content();
  } finally {
    await browser.close();
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const targets = process.argv.slice(2);
  if (!targets.length) {
    console.error('usage: node ui/axe.mjs <url-or-html-file>...');
    process.exit(2);
  }
  try {
    const result = await audit(targets);
    console.log(JSON.stringify(result));
    process.exitCode = result.errors.length ? 1 : 0;
  } catch (error) {
    console.log(JSON.stringify({ pages: [], errors: targets.map((target) => ({ target, error: error.message.split('\n')[0] })) }));
    process.exitCode = 1;
  }
}
