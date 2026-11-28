#!/usr/bin/env node
// Opens the finished data flow page in headless Chrome, clicks every box and every arrow, and checks the panel shows In and Out (boxes) or one example (arrows).
//
//   node explainer/check-panel.mjs <dataflow.html>      prints {"boxes": n, "boxesWithInOut": n, "arrows": n, "arrowsWithExample": n, "problems": [...]}; exit 1 on a problem
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { browserPath, chromium, pageUrl } from '../ui/axe.mjs';

export async function checkPanel(target) {
  const executablePath = browserPath();
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const result = { boxes: 0, boxesWithInOut: 0, arrows: 0, arrowsWithExample: 0, problems: [] };
  try {
    const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
    await page.goto(pageUrl(target), { waitUntil: 'load' });
    await page.waitForTimeout(400);
    const boxes = await page.$$eval('g[data-node-id][id^="node-"]', (els) => els.map((e) => e.getAttribute('data-node-id')));
    for (const id of boxes) {
      result.boxes++;
      await page.evaluate((i) => document.querySelector(`g[data-node-id="${i}"][id^="node-"]`).dispatchEvent(new MouseEvent('click', { bubbles: true })), id);
      const shown = await page.evaluate(() => ({ title: document.getElementById('dfx-t').textContent, tags: [...document.querySelectorAll('#dfx-b .tag')].map((t) => t.textContent), rows: document.querySelectorAll('#dfx-b td, #dfx-b .msg, #dfx-b .note').length, badge: !!document.querySelector('#dfx-b .pill') }));
      if (shown.tags.includes('In') && shown.tags.includes('Out') && shown.rows >= 2 && shown.badge) result.boxesWithInOut++;
      else result.problems.push(`box ${id}: the panel does not show In, Out and a badge`);
    }
    const arrows = await page.$$eval('[data-edge-id]', (els) => [...new Set(els.map((e) => e.getAttribute('data-edge-id')))]);
    for (const id of arrows) {
      result.arrows++;
      await page.evaluate((i) => document.querySelector(`[data-edge-id="${i}"]`).dispatchEvent(new MouseEvent('click', { bubbles: true })), id);
      const rows = await page.evaluate(() => document.querySelectorAll('#dfx-b td, #dfx-b .msg, #dfx-b .note').length);
      if (rows >= 1) result.arrowsWithExample++; else result.problems.push(`arrow ${id}: the panel shows no example`);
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
  process.exit(r.problems.length ? 1 : 0);
}
