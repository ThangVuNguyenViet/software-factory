#!/usr/bin/env node
// Checks an explainer's JSON before it is rendered: its shape (explainer.schema.json) and the checks before posting from the
// domain-explainer skill, so that none of them depends on a model remembering it.
//
//   node explainer/check-explainer.mjs <explainer.json>
//
// Prints "ok" and exits 0, or prints one problem per line and exits 1.
//
// The checks before posting:
//   - every ❓ names the question that settles it, or `ours` for what we made up;
//   - one worked example, and each word that names it appears on the page;
//   - no label says AI on a step done by plain code or people, and every AI step is labelled AI;
//   - every team the source names appears as an actor;
//   - every button, tab and start leads to a screen that exists, and every screen belongs to an actor;
//   - the graph's edges join nodes that exist, its nodes sit in lanes that exist, and its legend names every colour it uses.
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { MARKUP, expandScreens, plain, resolveScreen } from './render-explainer.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
export const SCHEMA = JSON.parse(readFileSync(join(HERE, 'explainer.schema.json'), 'utf8'));

const typeOf = (value) => (value === null ? 'null' : Array.isArray(value) ? 'array' : Number.isInteger(value) ? 'integer' : typeof value);

/** The problems with value against a JSON Schema, for the keywords explainer.schema.json uses. */
export function validate(value, schema, path = '$', root = schema) {
  if (schema.$ref) return validate(value, schema.$ref.split('/').slice(1).reduce((at, key) => at[key], root), path, root);
  if (schema.anyOf) {
    const tries = schema.anyOf.map((option) => validate(value, option, path, root));
    if (tries.some((problems) => problems.length === 0)) return [];
    // Name the closest option's problems: the one that failed deepest into the value.
    return tries.sort((a, b) => Math.max(...b.map((p) => p.length)) - Math.max(...a.map((p) => p.length)))[0];
  }
  const problems = [];
  if ('const' in schema && value !== schema.const) return [`${path} must be ${JSON.stringify(schema.const)}`];
  if (schema.enum && !schema.enum.includes(value)) return [`${path} must be one of ${schema.enum.join(', ')}`];
  if (schema.type) {
    const actual = typeOf(value);
    if (!(schema.type === actual || (schema.type === 'number' && actual === 'integer'))) return [`${path} must be a ${schema.type}`];
  }
  if (typeof value === 'string') {
    if (schema.minLength && value.length < schema.minLength) problems.push(`${path} must not be empty`);
    if (schema.pattern && !new RegExp(schema.pattern).test(value)) problems.push(`${path} must match ${schema.pattern}`);
  }
  if (typeof value === 'number' && schema.minimum !== undefined && value < schema.minimum) problems.push(`${path} must be at least ${schema.minimum}`);
  if (Array.isArray(value)) {
    if (schema.minItems && value.length < schema.minItems) problems.push(`${path} needs at least ${schema.minItems} item(s)`);
    if (schema.maxItems && value.length > schema.maxItems) problems.push(`${path} takes at most ${schema.maxItems} item(s)`);
    if (schema.items) value.forEach((item, at) => problems.push(...validate(item, schema.items, `${path}[${at}]`, root)));
  }
  if (typeOf(value) === 'object') {
    for (const key of schema.required ?? []) if (!(key in value)) problems.push(`${path}.${key} is missing`);
    for (const [key, inner] of Object.entries(value)) {
      if (schema.properties?.[key]) problems.push(...validate(inner, schema.properties[key], `${path}.${key}`, root));
      else if (schema.additionalProperties === false) problems.push(`${path}.${key} is not a known field`);
      else if (typeof schema.additionalProperties === 'object') problems.push(...validate(inner, schema.additionalProperties, `${path}.${key}`, root));
    }
  }
  return problems;
}

/** Every string in value with where it is. */
function strings(value, path = '$') {
  if (typeof value === 'string') return [[path, value]];
  if (Array.isArray(value)) return value.flatMap((item, at) => strings(item, `${path}[${at}]`));
  if (value !== null && typeof value === 'object') return Object.entries(value).flatMap(([key, inner]) => strings(inner, `${path}.${key}`));
  return [];
}

const SAYS_AI = /\bAI\b/;

/** The checks before posting, on a page whose shape is valid. */
export function postingChecks(page) {
  const problems = [];
  const questions = new Set(page.questions.map((question) => question.id));
  const sectionAt = (type) => page.sections.findIndex((section) => section.type === type);

  // Every ❓ names its question. The questions section's own intro may show one, as a legend.
  const legendPath = `$.sections[${sectionAt('questions')}].intro`;
  for (const [path, text] of strings(page)) {
    if (path.startsWith(legendPath)) continue;
    if (text.includes('❓')) problems.push(`${path}: write ❓ as {q:label#question} or {?#question}, so it names the question that settles it`);
    for (const match of text.matchAll(MARKUP)) {
      const [, kind, , ref, bareRef] = match;
      const question = kind === 'q' ? ref : match[0].startsWith('{?') ? bareRef : null;
      if (kind !== 'q' && !match[0].startsWith('{?')) continue;
      if (!question) problems.push(`${path}: ${match[0]} names no question; add #<question id>, or #ours for what we made up`);
      else if (question !== 'ours' && !questions.has(question)) problems.push(`${path}: ${match[0]} names a question that does not exist: ${question}`);
    }
  }

  // One worked example, threaded through the page.
  const body = strings({ ...page, example: undefined }).map(([, text]) => text).join('\n');
  for (const mark of page.example.marks) if (!body.includes(mark)) problems.push(`$.example: "${mark}" names the worked example but appears nowhere on the page`);

  // Every team the source names is an actor.
  for (const team of page.source.teams) {
    if (!page.actors.some((actor) => actor.name.toLowerCase().includes(team.toLowerCase()))) problems.push(`$.source.teams: "${team}" is named by the source but is not an actor`);
  }

  // AI labels match what does the work.
  const label = (path, does, text) => {
    const says = SAYS_AI.test(plain(text ?? ''));
    if (says && does !== 'ai') problems.push(`${path}: the label says AI, but the step is ${does === 'code' ? 'plain code' : does}`);
    if (!says && does === 'ai' && text !== undefined) problems.push(`${path}: an AI step's label must say AI`);
  };

  page.sections.forEach((section, at) => {
    const where = `$.sections[${at}]`;
    if (section.type === 'workflow') {
      const used = new Set();
      section.panels.forEach((panel, p) => {
        const lanes = new Set(panel.lanes.map((lane) => lane.id));
        const nodes = new Set();
        panel.nodes.forEach((node, n) => {
          const path = `${where}.panels[${p}].nodes[${n}]`;
          if (nodes.has(node.id)) problems.push(`${path}: the id ${node.id} is used twice`);
          nodes.add(node.id);
          used.add(node.does);
          if (!lanes.has(node.lane)) problems.push(`${path}: lane ${node.lane} does not exist`);
          // A step with no tag shows no label; a decision is judged by its question.
          if (node.tag !== undefined) label(path, node.does, node.tag);
        });
        (panel.edges ?? []).forEach((edge, e) => {
          for (const end of [edge.from, edge.to]) if (!nodes.has(end)) problems.push(`${where}.panels[${p}].edges[${e}]: node ${end} does not exist`);
        });
        (panel.footer ?? []).forEach((card, f) => {
          if (!lanes.has(card.lane)) problems.push(`${where}.panels[${p}].footer[${f}]: lane ${card.lane} does not exist`);
        });
      });
      const named = new Set(section.legend.map((item) => item.does));
      for (const does of used) if (!named.has(does)) problems.push(`${where}.legend: says nothing about the ${does} colour the graph uses`);
    }
    if (section.type === 'preview') problems.push(...checkScreens(section, where, label));
  });
  return problems;
}

function checkScreens(preview, where, label) {
  const problems = [];
  let screens;
  try {
    screens = expandScreens(preview);
  } catch (error) {
    return [`${where}.screens: ${error.message}`];
  }
  const actors = new Set(preview.actors.map((actor) => actor.id));
  const exists = (id, path) => { if (!(id in screens)) problems.push(`${path}: leads to a screen that does not exist: ${id}`); };
  exists(preview.start, `${where}.start`);
  preview.actors.forEach((actor, at) => exists(actor.start, `${where}.actors[${at}].start`));
  for (const [id, screen] of Object.entries(screens)) {
    const path = `${where}.screens.${id}`;
    if (screen.extends && !(screen.extends in screens)) { problems.push(`${path}: extends a screen that does not exist: ${screen.extends}`); continue; }
    let full;
    try { full = resolveScreen(screens, id); } catch (error) { problems.push(`${path}: ${error.message}`); continue; }
    const shape = validate(full, SCHEMA.$defs.screen, path, SCHEMA);
    problems.push(...shape);
    if (shape.length) continue;
    if (!actors.has(full.actor)) problems.push(`${path}: actor ${full.actor} is not in the preview's actors`);
    full.work.forEach((card, at) => label(`${path}.work[${at}]`, card.does, card.who));
    for (const [at, target] of Object.entries(full.tabs ?? {})) { exists(target, `${path}.tabs.${at}`); if (!actors.has(at)) problems.push(`${path}.tabs: ${at} is not an actor`); }
    if (full.next) exists(full.next.go, `${path}.next`);
    for (const [inner, text] of strings(full.blocks, `${path}.blocks`)) if (inner.endsWith('.go')) exists(text, inner);
  }
  return problems;
}

export function check(page) {
  const shape = validate(page, SCHEMA);
  return shape.length ? shape : postingChecks(page);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const file = process.argv[2];
  if (!file) { console.error('Usage: check-explainer.mjs <explainer.json>'); process.exit(2); }
  let page;
  try { page = JSON.parse(readFileSync(file, 'utf8')); } catch (error) { console.log(`${file}: ${error.message}`); process.exit(1); }
  const problems = check(page);
  console.log(problems.length ? problems.join('\n') : 'ok');
  process.exit(problems.length ? 1 : 0);
}
