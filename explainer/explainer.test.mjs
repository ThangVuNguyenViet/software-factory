import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { MAX_BLOCKS, blocksOf, dataflowProblems, problems } from './check-explainer.mjs';
import { render } from './render-explainer.mjs';
import { checkPanel } from './check-panel.mjs';
import { browserPath } from '../ui/axe.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const EXAMPLE = join(HERE, 'examples', 'cms-2');
const copy = () => { const dir = mkdtempSync(join(tmpdir(), 'explainer-test-')); cpSync(EXAMPLE, dir, { recursive: true }); return dir; };
const edit = (dir, file, change) => { const p = join(dir, file); const j = JSON.parse(readFileSync(p, 'utf8')); change(j); writeFileSync(p, JSON.stringify(j)); };

test('the CMS-2 reference example passes the checks and has at most 6 blocks', () => {
  assert.deepEqual(problems(join(EXAMPLE, 'explainer.json')), []);
  const blocks = blocksOf(JSON.parse(readFileSync(join(EXAMPLE, 'explainer.json'), 'utf8')));
  assert.ok(blocks.length <= MAX_BLOCKS, blocks.join(', '));
});

test('a box with no In/Out example, no badge, or a schema instead of values is refused', () => {
  const dir = copy();
  edit(dir, 'dataflow-examples.json', (j) => { delete j.nodes.agent.out; j.nodes.split.badge = 'maybe'; j.nodes.setup.in = [{ t: 'note', text: '{"type": "object"}' }]; });
  const found = problems(join(dir, 'explainer.json')).join('\n');
  assert.match(found, /box agent Out: needs at least one example block/u);
  assert.match(found, /box split: badge must be real or stand-in/u);
  assert.match(found, /box setup In: a note that looks like a schema/u);
  rmSync(dir, { recursive: true });
});

test('an arrow with no example and a leading question are refused', () => {
  const dir = copy();
  edit(dir, 'dataflow-examples.json', (j) => { delete j.edges['f-hand']; });
  edit(dir, 'explainer.json', (j) => { j.lifecycle = 'context.json'; j.pitch = 'x'; j.questions[0].ask = 'Would you use this?'; });
  const found = problems(join(dir, 'explainer.json')).join('\n');
  assert.match(found, /arrow f-hand .* has no entry/u);
  assert.match(found, /never "Would you use/u);
  assert.deepEqual(dataflowProblems({ nodes: [], flows: [] }, { nodes: { ghost: {} }, edges: {} }), ['examples name a box ghost that the data flow does not draw']);
  rmSync(dir, { recursive: true });
});

test('the worked example must run through the blocks, and new terms are reported against GLOSSARY.md', () => {
  const dir = copy();
  edit(dir, 'actors-after.json', (j) => { j.nodes.forEach((n) => { n.sublabel = (n.sublabel || '').replace('T33320', 'her'); }); j.lanes.forEach((l) => { l.label = l.label.replace('T33320', 'x'); }); });
  assert.match(problems(join(dir, 'explainer.json')).join('\n'), /\(T33320\) does not run through the actors block/u);
  writeFileSync(join(dir, 'GLOSSARY.md'), '# Glossary\n- trialist: someone who tried a product\n');
  assert.match(problems(join(dir, 'explainer.json'), { glossary: join(dir, 'GLOSSARY.md') }).join('\n'), /terms not in .*: holdout, new buyer, fixed path, touchpoint/u);
  rmSync(dir, { recursive: true });
});

const ARCHIFY = process.env.ARCHIFY || join(homedir(), '.agents/skills/archify/bin/archify.mjs');
test('rendering draws every block with Archify and the In/Out panel opens on all 16 boxes and 19 arrows', { skip: (!existsSync(ARCHIFY) || !browserPath()) && 'Archify or Chrome is not installed' }, async () => {
  const out = mkdtempSync(join(tmpdir(), 'explainer-out-'));
  const { page, blocks } = render(join(EXAMPLE, 'explainer.json'), out);
  assert.ok(existsSync(page));
  assert.equal(blocks.length, 4);
  const result = await checkPanel(join(out, 'blocks', 'dataflow.html'));
  assert.deepEqual({ boxes: result.boxes, ok: result.boxesWithInOut, arrows: result.arrows, arrowsOk: result.arrowsWithExample, problems: result.problems }, { boxes: 16, ok: 16, arrows: 19, arrowsOk: 19, problems: [] });
  rmSync(out, { recursive: true });
});
