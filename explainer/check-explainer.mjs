#!/usr/bin/env node
// Checks an explainer's inputs before anything is drawn (domain-explainer skill, 6 blocks):
//
//   node explainer/check-explainer.mjs <folder|explainer.json> [--glossary GLOSSARY.md]
//
// explainer.json names its files: the headline, the one worked example, the actors before/after (Archify workflow candidates), the data flow
// (an Archify dataflow candidate plus the In/Out examples for every box and arrow), one context diagram, an optional lifecycle, and the questions.
// Exit 0 prints `ok`, or one `warning` line per problem (Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): it never fails); exit 2 is bad usage.
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export const MAX_BLOCKS = 6;
const BADGES = ['real', 'stand-in'];
const BLOCKS = ['table', 'msg', 'note'];
const LEADING = /^\s*(would you|do you think|do you want|could you see)\b/iu;

const readJson = (file) => JSON.parse(readFileSync(file, 'utf8'));

export function blocksOf(explainer) {
  return ['headline', 'actors', 'dataflow', 'context', 'lifecycle', 'questions'].filter((k) => explainer[k]);
}

function textOf(value) { return JSON.stringify(value ?? ''); }

function blockProblems(where, blocks) {
  const found = [];
  if (!Array.isArray(blocks) || !blocks.length) return [`${where}: needs at least one example block (table, msg or note)`];
  for (const b of blocks) {
    if (!BLOCKS.includes(b.t)) found.push(`${where}: block kind ${JSON.stringify(b.t)} is not table, msg or note`);
    else if (b.t === 'table') {
      if (!Array.isArray(b.cols) || !Array.isArray(b.rows) || !b.rows.length) found.push(`${where}: a table needs cols and at least one row`);
      else if (b.rows.some((r) => r.length !== b.cols.length)) found.push(`${where}: a table row does not have one cell per column`);
    } else if (!String(b.text ?? '').trim()) found.push(`${where}: an empty ${b.t}`);
    else if (/^\s*[{[]/u.test(b.text) || /"type"\s*:|\bstring\b.*\bnumber\b/iu.test(b.text)) found.push(`${where}: a ${b.t} that looks like a schema; show example values, not a record shape`);
  }
  return found;
}

export function dataflowProblems(candidate, examples, marks = []) {
  const found = [];
  const nodes = candidate.nodes ?? [];
  const flows = candidate.flows ?? [];
  for (const n of nodes) {
    const e = examples.nodes?.[n.id];
    if (!e) { found.push(`dataflow box ${n.id} has no entry in the examples: add does, who, badge, in and out`); continue; }
    for (const k of ['does', 'who']) if (!String(e[k] ?? '').trim()) found.push(`dataflow box ${n.id}: ${k} is empty`);
    if (!BADGES.includes(e.badge)) found.push(`dataflow box ${n.id}: badge must be real or stand-in (data is real today, or written by us as a stand-in)`);
    found.push(...blockProblems(`dataflow box ${n.id} In`, e.in), ...blockProblems(`dataflow box ${n.id} Out`, e.out));
  }
  for (const f of flows) {
    const e = examples.edges?.[f.id];
    if (!e) { found.push(`dataflow arrow ${f.id} (${f.from} → ${f.to}) has no entry in the examples: add what and one example block`); continue; }
    if (!String(e.what ?? '').trim()) found.push(`dataflow arrow ${f.id}: what is empty`);
    found.push(...blockProblems(`dataflow arrow ${f.id}`, e.data ? [e.data] : []));
  }
  const nodeIds = new Set(nodes.map((n) => n.id));
  const flowIds = new Set(flows.map((f) => f.id));
  for (const id of Object.keys(examples.nodes ?? {})) if (!nodeIds.has(id)) found.push(`examples name a box ${id} that the data flow does not draw`);
  for (const id of Object.keys(examples.edges ?? {})) if (!flowIds.has(id)) found.push(`examples name an arrow ${id} that the data flow does not draw`);
  for (const mark of marks) if (!textOf(examples).includes(mark)) found.push(`the worked example (${mark}) does not run through the data flow examples`);
  return found;
}

export function problems(file, { glossary } = {}) {
  const base = dirname(file);
  const found = [];
  let explainer;
  try { explainer = readJson(file); } catch (error) { return [`${file}: ${error.message}`]; }
  for (const k of ['case', 'headline', 'example', 'actors', 'dataflow', 'context', 'questions']) if (!explainer[k]) found.push(`explainer.json has no ${k}`);
  if (found.length) return found;
  const blocks = blocksOf(explainer);
  if (blocks.length > MAX_BLOCKS) found.push(`${blocks.length} blocks; an explainer has at most ${MAX_BLOCKS}`);
  for (const k of ['stuck', 'on']) if (!String(explainer.headline[k] ?? '').trim()) found.push(`headline.${k} is empty: one sentence on who is stuck, on what`);
  const marks = explainer.example.marks ?? [];
  if (!explainer.example.summary || !marks.length) found.push('example needs a summary and the marks (the words that name it) that every block threads through');
  const files = {
    actorsBefore: explainer.actors.before, actorsAfter: explainer.actors.after, candidate: explainer.dataflow.candidate, examples: explainer.dataflow.examples,
    context: explainer.context, ...(explainer.lifecycle ? { lifecycle: explainer.lifecycle } : {}), ...(explainer.headline.measure ? { measure: explainer.headline.measure.file } : {}),
  };
  const loaded = {};
  for (const [name, rel] of Object.entries(files)) {
    if (!rel || !existsSync(join(base, rel))) { found.push(`${name}: the file ${rel} is not in the folder`); continue; }
    try { loaded[name] = readJson(join(base, rel)); } catch (error) { found.push(`${rel}: ${error.message}`); }
  }
  if (found.length) return found;
  if (loaded.actorsBefore.diagram_type !== 'workflow' || loaded.actorsAfter.diagram_type !== 'workflow') found.push('actors: both files are Archify workflow candidates');
  if (loaded.candidate.diagram_type !== 'dataflow') found.push('dataflow: the candidate is an Archify dataflow candidate');
  for (const [name, text] of Object.entries({ headline: explainer.example.summary, actors: textOf(loaded.actorsAfter), dataflow: textOf(loaded.examples) })) {
    for (const m of marks) if (!text.includes(m)) found.push(`the worked example (${m}) does not run through the ${name} block`);
  }
  found.push(...dataflowProblems(loaded.candidate, loaded.examples));
  for (const q of explainer.questions) {
    if (!q.id || !q.ask || !q.why) found.push(`question ${q.id ?? '?'} needs id, ask and why`);
    if (LEADING.test(q.ask ?? '')) found.push(`question ${q.id}: ask about past, specific behaviour ("Walk me through the last…"), never "${q.ask.split(' ').slice(0, 3).join(' ')}…"`);
  }
  if (glossary) {
    const text = existsSync(glossary) ? readFileSync(glossary, 'utf8').toLowerCase() : '';
    const fresh = (explainer.terms ?? []).filter((t) => !text.includes(t.toLowerCase()));
    if (fresh.length) found.push(`terms not in ${glossary}: ${fresh.join(', ')}; write each back through the domain-modeling skill`);
  }
  return found;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2);
  const g = args.indexOf('--glossary');
  const glossary = g >= 0 ? args.splice(g, 2)[1] : undefined;
  const target = args[0];
  if (!target) { console.error('usage: node explainer/check-explainer.mjs <folder|explainer.json> [--glossary GLOSSARY.md]'); process.exit(2); }
  const file = existsSync(join(resolve(target), 'explainer.json')) ? join(resolve(target), 'explainer.json') : resolve(target);
  const found = problems(file, { glossary });
  if (found.length) { console.log(`warning (advisory):\n${found.map((p) => `- ${p}`).join('\n')}`); process.exit(0); }
  console.log('ok');
}
