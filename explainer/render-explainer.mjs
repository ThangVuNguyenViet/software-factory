#!/usr/bin/env node
// Draws an explainer from its inputs (domain-explainer skill): checks them, runs `archify finalize` on each diagram, adds the In/Out panel to the
// data flow, draws the funnel or driver tree of the measure, and writes index.html with the blocks in order.
//
//   node explainer/render-explainer.mjs <folder|explainer.json> [--out DIR]     prints {"page": "<out>/index.html", "blocks": [...]}
//
// ARCHIFY (env) overrides the archify entry, default ~/.agents/skills/archify/bin/archify.mjs. Archify draws every graph; nothing here draws one.
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { problems } from './check-explainer.mjs';
import { badgeTags, injectPanel } from './inout-panel.mjs';
import { funnelSvg } from '../archify-additions/charts.mjs';
import { driverTree } from '../archify-additions/driver-tree.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const ARCHIFY = process.env.ARCHIFY || join(homedir(), '.agents/skills/archify/bin/archify.mjs');
const esc = (s) => String(s).replace(/[&<>"]/gu, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const json = (file) => JSON.parse(readFileSync(file, 'utf8'));

/** Archify finalizes in a scratch folder (it writes receipts beside the page); only the page is kept. */
function finalize(type, candidate, name, scratch, out) {
  const spec = { ...candidate, meta: { ...candidate.meta, output: `${name}.html` } };
  writeFileSync(join(scratch, `${name}.json`), JSON.stringify(spec));
  const run = spawnSync('node', [ARCHIFY, 'finalize', type, `${name}.json`, `${name}.html`, '--quality', 'showcase', '--json'], { cwd: scratch, encoding: 'utf8' });
  let receipt;
  try { receipt = JSON.parse(run.stdout.split('\n')[0]); } catch { throw new Error(`archify ${type} ${name}: ${(run.stderr || run.stdout).split('\n')[0]}`); }
  if (receipt.status !== 'pass') throw new Error(`archify ${type} ${name} failed: ${(receipt.diagnostics ?? []).slice(0, 2).map((d) => d.message.split('\n')[0]).join(' | ')}`);
  return readFileSync(join(scratch, `${name}.html`), 'utf8');
}

export function render(file, outDir) {
  const found = problems(file);
  if (found.length) throw new Error(`fix these in ${file}:\n${found.map((p) => `- ${p}`).join('\n')}`);
  const base = dirname(file);
  const x = json(file);
  const scratch = mkdtempSync(join(tmpdir(), 'explainer-'));
  mkdirSync(join(outDir, 'blocks'), { recursive: true });
  try {
    const blocks = [];
    const put = (name, html) => { writeFileSync(join(outDir, 'blocks', `${name}.html`), html); return `blocks/${name}.html`; };
    const examples = json(join(base, x.dataflow.examples));
    const flow = json(join(base, x.dataflow.candidate));
    const hint = `Click a box to see what goes in and what comes out, with example data following ${esc(x.example.name)} through one morning. Click an arrow to see what travels along it.`;
    blocks.push({ id: 'actors-before', title: 'Today', src: put('actors-before', finalize('workflow', json(join(base, x.actors.before)), 'actors-before', scratch)) });
    blocks.push({ id: 'actors-after', title: 'With our system', src: put('actors-after', finalize('workflow', json(join(base, x.actors.after)), 'actors-after', scratch)) });
    blocks.push({ id: 'dataflow', title: 'Data flow: hover a box or an arrow', src: put('dataflow', injectPanel(finalize('dataflow', badgeTags(flow, examples), 'dataflow', scratch), examples, hint)) });
    blocks.push({ id: 'context', title: 'The system in context', src: put('context', finalize('architecture', json(join(base, x.context)), 'context', scratch)) });
    if (x.lifecycle) blocks.push({ id: 'lifecycle', title: 'Life cycle', src: put('lifecycle', finalize('lifecycle', json(join(base, x.lifecycle)), 'lifecycle', scratch)) });
    let measure = '';
    const m = x.headline.measure;
    if (m) {
      const spec = json(join(base, m.file));
      if (spec.kind === 'funnel') measure = funnelSvg(spec);
      else if (spec.kind === 'driver-tree') measure = `<iframe src="${put('driver-tree', finalize('tree', driverTree(spec), 'driver-tree', scratch))}" title="Driver tree" loading="lazy"></iframe>`;
      else throw new Error(`headline.measure.kind ${spec.kind} is not funnel or driver-tree`);
    }
    const frame = (b) => `<section id="${b.id}"><h2>${esc(b.title)}</h2><iframe src="${b.src}" title="${esc(b.title)}" class="${b.id}" allow="fullscreen *" allowfullscreen></iframe></section>`;
    const css = readFileSync(join(HERE, 'explainer.css'), 'utf8');
    const shared = readFileSync(join(HERE, '..', 'review', 'review-page.css'), 'utf8').trim();
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="explainer" content="${esc(x.case)}"><title>${esc(x.case)} explained</title><style data-review-shared>
${shared}
</style><style>${css}</style></head><body><main>
<header><h1>${esc(x.headline.stuck)} is stuck on ${esc(x.headline.on)}</h1><p class="example"><b>One example, all the way through:</b> ${esc(x.example.summary)}${x.example.invented ? ' <span class="pill">invented</span>' : ''}</p>${measure ? `<div class="measure">${measure}</div>` : ''}</header>
<section id="actors"><h2>Who does what, before and after</h2><div class="pair">${frame(blocks[0])}${frame(blocks[1])}</div></section>
${frame(blocks[2])}${frame(blocks[3])}${blocks[4] ? frame(blocks[4]) : ''}
<section id="questions"><h2>Questions for the client's expert</h2><ol>${x.questions.map((q) => `<li><b>${esc(q.ask)}</b><span>${esc(q.why)}</span>${q.data_needed ? `<i>Data we need: ${esc(q.data_needed)}</i>` : ''}</li>`).join('')}</ol></section>
</main></body></html>`;
    writeFileSync(join(outDir, 'index.html'), html);
    return { page: join(outDir, 'index.html'), blocks: blocks.map((b) => b.src) };
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const o = args.indexOf('--out');
  const out = o >= 0 ? args.splice(o, 2)[1] : undefined;
  const target = args[0];
  if (!target) { console.error('usage: node explainer/render-explainer.mjs <folder|explainer.json> [--out DIR]'); process.exit(2); }
  const file = existsSync(join(resolve(target), 'explainer.json')) ? join(resolve(target), 'explainer.json') : resolve(target);
  try { console.log(JSON.stringify(render(file, resolve(out ?? dirname(file))))); } catch (error) { console.error(error.message); process.exit(1); }
}
