#!/usr/bin/env node
// Local additions to Archify's explainer charts (owner, 2026-11-29): a funnel and a heatmap, drawn as static SVG in the page's own colours.
// Archify is third-party (~/.agents/skills/archify, updated by `npx skills update`), so nothing here edits it: the explainer renderer and
// the prototype call these functions, and driver-tree.mjs builds a candidate for Archify's own `tree` type. See UPSTREAM-PROPOSAL.md.
//
//   node archify-additions/charts.mjs funnel  <in.json> <out.html>    in: {title, unit, stages: [{label, value}]}
//   node archify-additions/charts.mjs heatmap <in.json> <out.html>    in: {title, unit, rows: [label], cols: [label], values: [[n]]}
//
// Both read colours from the host page's CSS variables (--acc, --ink, --mute, --line, --bg) with light fallbacks, so they follow a theme.
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const esc = (s) => String(s).replace(/[&<>"]/gu, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const num = (n) => Number(n).toLocaleString('en-US');
const VARS = 'font:13px -apple-system,"Segoe UI",sans-serif';

export function funnelSvg({ title = '', unit = '', stages }) {
  if (!Array.isArray(stages) || stages.length < 2) throw new Error('a funnel needs at least two stages');
  for (const s of stages) if (!s.label || !Number.isFinite(s.value) || s.value < 0) throw new Error(`funnel stage ${JSON.stringify(s)} needs a label and a number`);
  for (let i = 1; i < stages.length; i++) if (stages[i].value > stages[i - 1].value) throw new Error(`a funnel only narrows: ${stages[i].label} (${stages[i].value}) is larger than ${stages[i - 1].label}`);
  const W = 720; const rowH = 44; const gap = 6; const labelW = 190; const barW = W - labelW - 150; const top = title ? 28 : 6;
  const H = top + stages.length * (rowH + gap);
  const first = stages[0].value || 1;
  const rows = stages.map((s, i) => {
    const w = Math.max(2, (s.value / first) * barW); const y = top + i * (rowH + gap); const x = labelW + (barW - w) / 2;
    const share = `${Math.round((s.value / first) * 100)}% of ${stages[0].label.toLowerCase()}`;
    const drop = i ? `${Math.round((1 - s.value / (stages[i - 1].value || 1)) * 100)}% lost` : '';
    return `<g><text x="${labelW - 12}" y="${y + rowH / 2 + 4}" text-anchor="end" fill="var(--ink,#14201a)" font-weight="600">${esc(s.label)}</text>`
      + `<rect x="${x}" y="${y}" width="${w}" height="${rowH}" fill="var(--acc,#0f7a62)" opacity="${1 - i * (0.55 / stages.length)}"/>`
      + `<text x="${labelW + barW + 12}" y="${y + rowH / 2 - 2}" fill="var(--ink,#14201a)" font-weight="700">${num(s.value)}${unit ? ` ${esc(unit)}` : ''}</text>`
      + `<text x="${labelW + barW + 12}" y="${y + rowH / 2 + 13}" fill="var(--mute,#56655d)" font-size="11.5">${esc(i ? `${share} · ${drop}` : 'start')}</text></g>`;
  }).join('');
  const head = title ? `<text x="0" y="14" fill="var(--mute,#56655d)" font-weight="700">${esc(title)}</text>` : '';
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title || 'Funnel')}" style="${VARS};width:100%;max-width:${W}px">${head}${rows}</svg>`;
}

export function heatmapSvg({ title = '', unit = '', rows, cols, values }) {
  if (!rows?.length || !cols?.length || values?.length !== rows.length || values.some((r) => r.length !== cols.length)) throw new Error('a heatmap needs one value for each row and column');
  const flat = values.flat();
  if (flat.some((v) => !Number.isFinite(v))) throw new Error('a heatmap value is not a number: a blank is missing data, not zero');
  const lo = Math.min(...flat); const hi = Math.max(...flat); const span = hi - lo || 1;
  const labelW = 150; const cw = Math.max(46, Math.min(84, Math.floor(560 / cols.length))); const ch = 36; const top = (title ? 24 : 4) + 22;
  const W = labelW + cw * cols.length + 8; const H = top + ch * rows.length + 8;
  const cells = values.map((r, i) => r.map((v, j) => {
    const t = (v - lo) / span;
    return `<g><rect x="${labelW + j * cw + 1}" y="${top + i * ch + 1}" width="${cw - 2}" height="${ch - 2}" fill="var(--acc,#0f7a62)" opacity="${(0.12 + 0.88 * t).toFixed(2)}"/>`
      + `<text x="${labelW + j * cw + cw / 2}" y="${top + i * ch + ch / 2 + 4}" text-anchor="middle" font-size="12" font-weight="600" fill="${t > 0.55 ? '#fff' : 'var(--ink,#14201a)'}">${num(v)}${unit}</text></g>`;
  }).join('')).join('');
  const colHead = cols.map((c, j) => `<text x="${labelW + j * cw + cw / 2}" y="${top - 8}" text-anchor="middle" fill="var(--mute,#56655d)" font-size="11.5">${esc(c)}</text>`).join('');
  const rowHead = rows.map((r, i) => `<text x="${labelW - 10}" y="${top + i * ch + ch / 2 + 4}" text-anchor="end" fill="var(--ink,#14201a)" font-weight="600">${esc(r)}</text>`).join('');
  const head = title ? `<text x="0" y="14" fill="var(--mute,#56655d)" font-weight="700">${esc(title)}</text>` : '';
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title || 'Heatmap')}" style="${VARS};width:100%;max-width:${W}px">${head}${colHead}${rowHead}${cells}</svg>`;
}

export const CHARTS = { funnel: funnelSvg, heatmap: heatmapSvg };

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [kind, input, output] = process.argv.slice(2);
  if (!CHARTS[kind] || !input || !output) {
    console.error('usage: node archify-additions/charts.mjs funnel|heatmap <in.json> <out.html>');
    process.exit(2);
  }
  try {
    const svg = CHARTS[kind](JSON.parse(readFileSync(input, 'utf8')));
    writeFileSync(output, `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${kind}</title><body style="margin:16px;background:#fff">${svg}</body></html>`);
    console.log(`charts: wrote ${kind} to ${output}`);
  } catch (error) {
    console.error(`charts: ${error.message}`);
    process.exit(1);
  }
}
