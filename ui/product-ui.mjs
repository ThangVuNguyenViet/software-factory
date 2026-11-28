#!/usr/bin/env node
// The product-UI rules the owner set on 2026-11-29 (CMS-2 retro), checked in headless Chrome on the rendered page:
//   long-text-panel   no panel holds more than about 3 lines of plain text (data-prose marks text that is meant to be read, such as a message);
//   side-stripe       no coloured border-left stripe on a block, chip or card;
//   split-bar         a stacked bar is one continuous bar, not separate rounded blocks.
//
//   node ui/product-ui.mjs [--click SELECTOR]... <url-or-html-file>...
//
// Output is axe.mjs's: {"pages": [{"target", "violations": [{"id", "impact", "help", "nodes"}]}], "errors": [...]}. --click opens a state (a tab,
// a drawer) before the check; the rules run once per state. Exit 0 when every page was checked, 1 when one could not be, 2 bad usage.
// bin/ship ui-audit runs it as the `product-ui` check, which ship.json ui.audit.checks turns on for a product UI.
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';
import { browserPath, pageUrl } from './axe.mjs';

export const MAX_LINES = 3;

/** Runs in the page. Returns {rule: [selector...]}. */
export function inPage(maxLines) {
  const path = (el) => {
    const parts = [];
    for (let e = el; e && e.nodeType === 1 && parts.length < 4; e = e.parentElement) {
      parts.unshift(e.tagName.toLowerCase() + (e.id ? `#${e.id}` : e.classList[0] ? `.${e.classList[0]}` : ''));
    }
    return parts.join(' > ');
  };
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const out = { 'long-text-panel': [], 'side-stripe': [], 'split-bar': [] };
  const SKIP = 'pre, code, textarea, script, style, svg, [data-prose], [contenteditable], blockquote';
  const BLOCK = new Set(['block', 'flex', 'grid', 'table', 'list-item', 'flex-item']);
  for (const el of document.body.querySelectorAll('*')) {
    if (!visible(el) || el.closest(SKIP)) continue;
    const s = getComputedStyle(el);
    // 1. a text block (no block child) that wraps over more than maxLines lines
    const own = [...el.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).map((n) => n.textContent.trim()).join(' ');
    const blockKids = [...el.children].some((c) => BLOCK.has(getComputedStyle(c).display));
    if (own.length > 60 && !blockKids) {
      const lh = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.4;
      const lines = Math.round(el.getBoundingClientRect().height / lh);
      if (lines > maxLines && !['TD', 'TH', 'LI'].includes(el.tagName)) out['long-text-panel'].push(`${path(el)} (${lines} lines)`);
    }
    // 2. a coloured stripe on one side only
    const bl = parseFloat(s.borderLeftWidth);
    if (bl >= 2 && s.borderLeftStyle !== 'none' && !/rgba\(0, 0, 0, 0\)|transparent/u.test(s.borderLeftColor)
        && parseFloat(s.borderRightWidth) === 0 && parseFloat(s.borderTopWidth) === 0 && parseFloat(s.borderBottomWidth) === 0) out['side-stripe'].push(path(el));
    // 3. a row of filled segments that are separate blocks
    const kids = [...el.children].filter(visible);
    if ((s.display === 'flex' || s.display === 'grid') && kids.length >= 2 && el.getBoundingClientRect().height <= 48 && s.flexDirection !== 'column') {
      const ks = kids.map((k) => ({ s: getComputedStyle(k), r: k.getBoundingClientRect() }));
      const filled = ks.every((k) => !/rgba\(0, 0, 0, 0\)|transparent/u.test(k.s.backgroundColor));
      const row = ks.every((k) => Math.abs(k.r.top - ks[0].r.top) < 1 && Math.abs(k.r.height - ks[0].r.height) < 1);
      const plain = kids.every((k) => !k.matches('button, a, input, select, textarea') && !k.querySelector('button, a, input, select, textarea'));
      if (filled && row && plain) {
        const gap = ks.slice(1).some((k, i) => k.r.left - ks[i].r.right > 1);
        const rounded = ks.slice(1, -1).some((k) => parseFloat(k.s.borderTopLeftRadius) > 0 || parseFloat(k.s.borderTopRightRadius) > 0)
          || ks.length === 2 && ks.some((k, i) => parseFloat(i ? k.s.borderTopLeftRadius : k.s.borderTopRightRadius) > 0);
        if (gap || rounded) out['split-bar'].push(path(el));
      }
    }
  }
  return out;
}

const HELP = {
  'long-text-panel': `a panel holds more than ${MAX_LINES} lines of plain text: show it as a chart, a table or a short line (mark a message that is meant to be read data-prose)`,
  'side-stripe': 'a coloured border-left stripe on a block, chip or card: use a background tint or an icon',
  'split-bar': 'a stacked bar built from separate rounded blocks: draw one continuous bar (one rounded container, square inner segments, no gaps)',
};

export async function audit(targets, clicks = [], env = process.env) {
  const executablePath = browserPath(env);
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const pages = [];
  const errors = [];
  try {
    for (const target of targets) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
      try {
        await page.goto(pageUrl(target), { waitUntil: 'load', timeout: 60_000 });
        await page.waitForTimeout(300);
        const found = {};
        const run = async () => { for (const [rule, nodes] of Object.entries(await page.evaluate(inPage, MAX_LINES))) found[rule] = [...new Set([...(found[rule] ?? []), ...nodes])]; };
        await run();
        for (const selector of clicks) { await page.click(selector); await page.waitForTimeout(200); await run(); }
        pages.push({ target, violations: Object.entries(found).filter(([, n]) => n.length).map(([id, nodes]) => ({ id, impact: 'serious', help: HELP[id], helpUrl: '', nodes })) });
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

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const clicks = [];
  const targets = [];
  for (let i = 0; i < args.length; i++) args[i] === '--click' ? clicks.push(args[++i]) : targets.push(args[i]);
  if (!targets.length) {
    console.error('usage: node ui/product-ui.mjs [--click SELECTOR]... <url-or-html-file>...');
    process.exit(2);
  }
  try {
    const result = await audit(targets, clicks);
    console.log(JSON.stringify(result));
    process.exitCode = result.errors.length ? 1 : 0;
  } catch (error) {
    console.log(JSON.stringify({ pages: [], errors: targets.map((target) => ({ target, error: error.message.split('\n')[0] })) }));
    process.exitCode = 1;
  }
}
