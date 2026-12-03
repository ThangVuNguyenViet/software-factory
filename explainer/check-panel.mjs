#!/usr/bin/env node
// Opens the finished data flow page in headless Chrome, hovers every box and every arrow, and checks the panel shows In and Out (boxes) or one
// example (arrows). It also checks the panel never covers the graph, in the normal view and in Archify's presentation stage, and that entering
// the stage asks the browser for full screen (so the stage is not trapped inside a frame).
//
//   node explainer/check-panel.mjs <dataflow.html>      prints {"boxes": n, "boxesWithInOut": n, "arrows": n, "arrowsWithExample": n, "problems": [...]}; problems are listed, exit 0 (advisory since 2026-12-03)
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { browserPath, chromium, pageUrl } from '../ui/axe.mjs';

const hover = (page, selector) =>
  page.evaluate((s) => document.querySelector(s).dispatchEvent(new PointerEvent('pointerover', { bubbles: true })), selector).then(() => page.waitForTimeout(140));

/** Pixels where the panel and the graph's container overlap; 0 when the panel sits beside the graph. */
const overlap = (page) =>
  page.evaluate(() => {
    const a = document.getElementById('dfx').getBoundingClientRect();
    const g = document.querySelector('.diagram-container').getBoundingClientRect();
    return Math.max(0, Math.min(a.right, g.right) - Math.max(a.left, g.left)) * Math.max(0, Math.min(a.bottom, g.bottom) - Math.max(a.top, g.top));
  });

export async function checkPanel(target) {
  const executablePath = browserPath();
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const result = { boxes: 0, boxesWithInOut: 0, arrows: 0, arrowsWithExample: 0, problems: [] };
  try {
    const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
    await page.goto(pageUrl(target), { waitUntil: 'load' });
    await page.waitForTimeout(400);
    if (await overlap(page)) result.problems.push('the panel covers part of the graph in the normal view');
    const boxes = await page.$$eval('g[data-node-id][id^="node-"]', (els) => els.map((e) => e.getAttribute('data-node-id')));
    for (const id of boxes) {
      result.boxes++;
      await hover(page, `g[data-node-id="${id}"][id^="node-"]`);
      const shown = await page.evaluate(() => ({ tags: [...document.querySelectorAll('#dfx-b .tag')].map((t) => t.textContent), rows: document.querySelectorAll('#dfx-b td, #dfx-b .msg, #dfx-b .note').length, badge: !!document.querySelector('#dfx-b .pill') }));
      if (shown.tags.includes('In') && shown.tags.includes('Out') && shown.rows >= 2 && shown.badge) result.boxesWithInOut++;
      else result.problems.push(`box ${id}: hovering it does not show In, Out and a badge`);
    }
    const arrows = await page.$$eval('[data-edge-id]', (els) => [...new Set(els.map((e) => e.getAttribute('data-edge-id')))]);
    for (const id of arrows) {
      result.arrows++;
      await hover(page, `[data-edge-id="${id}"]`);
      const rows = await page.evaluate(() => document.querySelectorAll('#dfx-b td, #dfx-b .msg, #dfx-b .note').length);
      if (rows >= 1) result.arrowsWithExample++; else result.problems.push(`arrow ${id}: hovering it shows no example`);
    }
    if (await page.$('#btn-present')) {
      await page.evaluate(() => { window.__asked = false; const o = Element.prototype.requestFullscreen; Element.prototype.requestFullscreen = function () { window.__asked = true; return o.call(this).catch(() => {}); }; });
      await page.click('#btn-present');
      await page.waitForTimeout(500);
      if (!(await page.evaluate(() => window.__asked))) result.problems.push('entering the presentation stage does not ask for full screen');
      if (await overlap(page)) result.problems.push('the panel covers part of the graph in the presentation stage');
    }
  } finally {
    await browser.close();
  }
  return result;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (!process.argv[2]) { console.error('usage: node explainer/check-panel.mjs <dataflow.html>'); process.exit(2); }
  const r = await checkPanel(resolve(process.argv[2]));
  console.log(JSON.stringify(r));
  process.exit(0);
}
