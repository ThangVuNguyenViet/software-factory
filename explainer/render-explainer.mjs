#!/usr/bin/env node
// Renders an explainer page from its JSON with no model turn: the model writes the content (explainer.schema.json), this writes the
// page, its swimlane graph as inline SVG and its clickable screens. Layout, colours, badges and the legend are fixed here, copied from the
// SC-4 explainer the owner approved on 2026-11-06 (explainer.css).
//
//   node explainer/render-explainer.mjs <explainer.json> [--out <folder>]
//
// Writes <folder>/index.html, by default /mnt/project-files/explainers/<case>/ when /mnt/project-files exists, else explainers/<case>/.
// Run check-explainer first: this renders what it is given.
//
// Text fields take a small markup: **bold**, [label](https://link), {ok:label} for a confirmed badge, {q:label#ref} for an assumed one
// and {?#ref} for a bare ❓, where ref names the question that settles it (or `ours` for what we made up).
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
export const COLOUR = { waste: 'red', ai: 'green', code: 'teal', people: 'gray', risk: 'amber' };

const escape = (text) => String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
export const MARKUP = /\{(ok|q):([^}#]*)(?:#([a-z0-9-]+))?\}|\{\?(?:#([a-z0-9-]+))?\}|\*\*(.+?)\*\*|\[([^\]]+)\]\((https?:[^)\s]+)\)/g;

/** A text field as HTML. */
export function inline(text = '') {
  let html = '';
  let last = 0;
  const plainPart = (part) => escape(part).replaceAll('\n', '<br>');
  for (const match of String(text).matchAll(MARKUP)) {
    html += plainPart(text.slice(last, match.index));
    last = match.index + match[0].length;
    const [, kind, label, , , bold, linkLabel, link] = match;
    if (kind === 'ok') html += `<span class="ok">✅ ${escape(label.trim())}</span>`;
    else if (kind === 'q') html += `<span class="q">❓${label.trim() ? ` ${escape(label.trim())}` : ''}</span>`;
    else if (bold !== undefined) html += `<b>${inline(bold)}</b>`;
    else if (link !== undefined) html += `<a href="${escape(link)}">${escape(linkLabel)}</a>`;
    else html += '❓';
  }
  return html + plainPart(String(text).slice(last));
}

/** A text field as plain text, for the SVG. */
export function plain(text = '') {
  return String(text).replace(MARKUP, (whole, kind, label, ref, bareRef, bold, linkLabel) => {
    if (kind === 'ok') return `✅ ${label.trim()}`;
    if (kind === 'q') return `❓ ${label.trim()}`.trim();
    if (bold !== undefined) return plain(bold);
    if (linkLabel !== undefined) return linkLabel;
    return '❓';
  });
}

// ---- The swimlane graph ----------------------------------------------------------------------------------------------------------------

const LANE = 134;
const NODE = 118;
const ROW_TOP = 69;
const ROW = 74;
const BOX = 54;
const FOOT = 92;
const HALF_W = 60;
const HALF_H = 38;
const PANEL_GAP = 0;

/** Where each node sits and where its edges may attach. Rows can be fractional, to sit a node between two others. */
function place(panel, x0) {
  const laneX = Object.fromEntries(panel.lanes.map((lane, at) => [lane.id, x0 + at * LANE]));
  const nodes = {};
  for (const node of panel.nodes) {
    const top = ROW_TOP + ROW * node.row;
    const cx = laneX[node.lane] + LANE / 2;
    const cy = top + BOX / 2;
    const diamond = node.shape === 'decision';
    const half = diamond ? HALF_W : NODE / 2;
    nodes[node.id] = { ...node, top, cx, cy, left: cx - half, right: cx + half, upper: diamond ? cy - HALF_H : top, lower: diamond ? cy + HALF_H : top + BOX };
  }
  return { laneX, nodes };
}

function lines(texts, cx, cy, tagged) {
  const first = cy - (texts.length - 1) * 7.5 + 4;
  return texts.map((line, at) => `<text x="${cx}" y="${first + at * 15}" text-anchor="middle"${tagged && at === 0 ? ' class="tag"' : ''}>${escape(plain(line))}</text>`).join('\n');
}

function nodeSvg(node) {
  const texts = node.tag ? [node.tag, ...node.text] : node.text;
  const colour = COLOUR[node.does];
  if (node.shape === 'decision') {
    const { cx, cy } = node;
    return `<polygon class="n-${colour}" points="${cx},${cy - HALF_H} ${cx + HALF_W},${cy} ${cx},${cy + HALF_H} ${cx - HALF_W},${cy}"/>\n${lines(texts, cx, cy, !!node.tag)}`;
  }
  return `<rect class="n-${colour}" x="${node.left}" y="${node.top}" width="${NODE}" height="${BOX}" rx="4"/>\n${lines(texts, node.cx, node.cy, !!node.tag)}`;
}

/** An edge as right-angled segments: sideways then down by default, or down then sideways with route "vertical". */
function edgeSvg(edge, nodes) {
  const from = nodes[edge.from];
  const to = nodes[edge.to];
  const fx = from.cx + (edge.from_shift ?? 0);
  const tx = to.cx + (edge.to_shift ?? 0);
  const below = to.cy > from.cy;
  const rightward = to.cx > from.cx;
  let path;
  let start;
  if (Math.abs(from.cy - to.cy) < 1) {
    start = [rightward ? from.right : from.left, from.cy];
    path = `M${start[0]} ${from.cy}H${rightward ? to.left : to.right}`;
  } else if (from.cx === to.cx && (edge.from_shift ?? 0) === (edge.to_shift ?? 0)) {
    start = [fx, below ? from.lower : from.upper];
    path = `M${fx} ${start[1]}V${below ? to.upper : to.lower}`;
  } else if (edge.route === 'vertical') {
    start = [fx, below ? from.lower : from.upper];
    path = `M${fx} ${start[1]}V${to.cy}H${tx > fx ? to.left : to.right}`;
  } else {
    start = [tx > from.cx ? from.right : from.left, from.cy];
    path = `M${start[0]} ${from.cy}H${tx}V${below ? to.upper : to.lower}`;
  }
  const style = edge.style ?? 'ln';
  const marker = style === 'loop' ? 'fr' : 'fa';
  let label = '';
  if (edge.label) {
    const vertical = /^M[^HV]*V/.test(path);
    let [x, y] = vertical ? [start[0] + 5, start[1] + (below ? 18 : -18)] : [start[0] + (rightward ? 4 : -4), start[1] - 8];
    let anchor = !vertical && !rightward ? 'end' : 'start';
    // "under": below the node the edge ends at, for a label too long for the gap between two lanes.
    if (edge.label_at === 'under') [x, y, anchor] = [to.cx, to.lower + 15, 'middle'];
    label = `\n<text x="${x}" y="${y}" text-anchor="${anchor}" class="${style === 'loop' ? 'lab-r' : 'lab'}">${escape(plain(edge.label))}</text>`;
  }
  return `<path class="${style}" marker-end="url(#${marker})" d="${path}"/>${label}`;
}

export function workflowSvg(workflow) {
  let x0 = 0;
  const placed = workflow.panels.map((panel) => {
    const at = { panel, x0, ...place(panel, x0) };
    x0 += panel.lanes.length * LANE + PANEL_GAP;
    return at;
  });
  const lowest = Math.max(...placed.flatMap(({ nodes }) => Object.values(nodes).map((node) => node.lower)));
  const footTop = Math.round(lowest + 33);
  const height = footTop + FOOT + 10;
  const width = x0 + 2;
  const parts = [`<defs><marker id="fa" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="hd" d="M0 0 8 4 0 8z"/></marker><marker id="fr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="hd-r" d="M0 0 8 4 0 8z"/></marker></defs>`];
  for (const { panel, x0: px, laneX, nodes } of placed) {
    parts.push(`<text x="${px}" y="16" text-anchor="start" class="g-${panel.tone}">${escape(plain(panel.title))}</text>`);
    panel.lanes.forEach((lane, at) => {
      parts.push(`<rect class="lane-${at % 2 ? 'b' : 'a'}" x="${laneX[lane.id]}" y="24" width="${LANE}" height="${height - 28}"/>`);
      parts.push(`<text x="${laneX[lane.id] + LANE / 2}" y="41" text-anchor="middle" class="lbl">${escape(plain(lane.name))}</text>`);
      parts.push(`<text x="${laneX[lane.id] + LANE / 2}" y="56" text-anchor="middle" class="tag">${escape(plain(lane.tag ?? ''))}</text>`);
    });
    for (const node of Object.values(nodes)) parts.push(nodeSvg(node));
    for (const edge of panel.edges ?? []) parts.push(edgeSvg(edge, nodes));
    for (const card of panel.footer ?? []) {
      const cx = laneX[card.lane] + LANE / 2;
      parts.push(`<rect class="n-${card.tone === 'loss' ? 'red' : 'green'}" x="${cx - NODE / 2}" y="${footTop}" width="${NODE}" height="${FOOT}" rx="4"/>`);
      parts.push(lines([card.tag, ...card.text], cx, footTop + FOOT / 2 - 4, true));
    }
  }
  return `<svg viewBox="0 0 ${width} ${height}" width="100%" style="min-width:${Math.round(width * 0.9)}px" role="img" aria-label="${escape(workflow.aria)}">\n${parts.join('\n')}\n</svg>`;
}

// ---- The clickable screens ---------------------------------------------------------------------------------------------------------------

function button(item) {
  const label = inline(item.label);
  const go = item.disabled ? ' disabled' : ` data-go="${escape(item.go)}"`;
  if (item.style === 'chip') return `<button class="chip"${go}${item.pressed === undefined ? '' : ` aria-pressed="${item.pressed}"`}>${label}</button>`;
  return `<button class="btn${item.style === 'alt' ? ' alt' : ''}"${go}>${label}</button>`;
}

const cell = (value, tag) => (typeof value === 'string' ? `<${tag}>${inline(value)}</${tag}>` : `<${tag}${value.tone ? ` class="${value.tone}"` : ''}>${inline(value.text)}</${tag}>`);

function block(item) {
  if ('msg' in item) return `<div class="msg">${inline(item.msg)}</div>`;
  if ('me' in item) return `<div class="msg me">${inline(item.me)}</div>`;
  if ('h3' in item) return `<h3>${inline(item.h3)}</h3>`;
  if ('p' in item) return `<p${item.tight ? ' style="margin:0"' : ''}>${inline(item.p)}</p>`;
  if ('note' in item) return `<div class="note ${item.tone}">${inline(item.note)}${(item.rows ?? []).map((row) => `<div class="row" style="margin-top:8px">${row.map(button).join('')}</div>`).join('')}</div>`;
  if ('buttons' in item) return `<div class="row">${item.buttons.map(button).join('')}</div>`;
  if ('options' in item) {
    return `<div class="opts">${item.options.map((option) => `<button class="opt${option.top && !option.off ? ' top' : ''}${option.off ? ' off' : ''}" ${option.off ? 'disabled' : `data-go="${escape(option.go)}"`}><span class="nm">${inline(option.title)}</span><span class="mt">${inline(option.meta)}</span><span>${inline(option.why)}</span></button>`).join('')}</div>`;
  }
  if ('table' in item) return `<div class="scroll"><table class="ev"><thead><tr>${item.table.head.map((head) => cell(head, 'th')).join('')}</tr></thead><tbody>${item.table.rows.map((row) => `<tr>${row.map((value) => cell(value, 'td')).join('')}</tr>`).join('')}</tbody></table></div>`;
  if ('queue' in item) {
    return `<div>${item.queue.map((entry) => (entry.go
      ? `<button class="q-row" data-go="${escape(entry.go)}"><span><b>${inline(entry.title)}</b><br><small>${inline(entry.sub)}</small></span><small>${escape(entry.time)}</small></button>`
      : `<div class="q-row"><span>${inline(entry.title)}<br><small>${inline(entry.sub)}</small></span><small>${escape(entry.time)}</small></div>`)).join('')}</div>`;
  }
  throw new Error(`a screen block has no known kind: ${JSON.stringify(item).slice(0, 80)}`);
}

/** A value with its `$set.field` placeholders filled from env. An array element {each: <set>, as: <name>, ...} becomes one element per
 * item of that set; {"$eq": [a, b]} becomes whether the two are the same. */
export function fill(value, env, sets) {
  if (typeof value === 'string') {
    const lookup = (name, field) => {
      if (!(name in env) || !(field in env[name])) throw new Error(`no value for $${name}.${field}`);
      return env[name][field];
    };
    const whole = /^\$([a-z_]+)\.([a-z_]+)$/.exec(value);
    if (whole) return lookup(whole[1], whole[2]);
    return value.replace(/\$([a-z_]+)\.([a-z_]+)/g, (_, name, field) => String(lookup(name, field)));
  }
  if (Array.isArray(value)) {
    return value.flatMap((item) => {
      if (item === null || typeof item !== 'object' || !('each' in item)) return [fill(item, env, sets)];
      const { each, as, ...rest } = item;
      if (!sets[each]) throw new Error(`no set named ${each}`);
      return sets[each].map((entry) => fill(rest, { ...env, [as ?? each]: entry }, sets));
    });
  }
  if (value !== null && typeof value === 'object') {
    if ('$eq' in value) { const [left, right] = fill(value.$eq, env, sets); return String(left) === String(right); }
    return Object.fromEntries(Object.entries(value).map(([key, inner]) => [key, fill(inner, env, sets)]));
  }
  return value;
}

/** The preview's screens by id, with every screen that says `each` written out once per item (or combination of items) of its sets. */
export function expandScreens(preview) {
  const sets = preview.sets ?? {};
  const screens = {};
  for (const [key, screen] of Object.entries(preview.screens)) {
    const { each = [], ...body } = screen;
    let envs = [{}];
    for (const name of [each].flat()) {
      if (!sets[name]) throw new Error(`screen ${key} uses a set that does not exist: ${name}`);
      envs = envs.flatMap((env) => sets[name].map((entry) => ({ ...env, [name]: entry })));
    }
    for (const env of envs) screens[fill(key, env, sets)] = fill(body, env, sets);
  }
  return screens;
}

/** A screen with what it extends filled in: its parent's fields, with blocks whose id appears in `replace` swapped for the given ones. */
export function resolveScreen(screens, id, seen = []) {
  const screen = screens[id];
  if (!screen.extends) return screen;
  if (seen.includes(id)) throw new Error(`screens extend each other in a loop: ${[...seen, id].join(' → ')}`);
  const parent = resolveScreen(screens, screen.extends, [...seen, id]);
  const blocks = parent.blocks.flatMap((item) => (item.id && screen.replace && item.id in screen.replace ? screen.replace[item.id] : [item]));
  const { extends: _, replace: __, ...own } = screen;
  return { ...parent, ...own, blocks };
}

function previewSection(preview) {
  const screens = {};
  const all = expandScreens(preview);
  for (const id of Object.keys(all)) {
    const screen = resolveScreen(all, id);
    const cards = screen.work.map((card) => `<div class="card c-${COLOUR[card.does]}"><span class="who">${inline(card.who)}</span><br>${inline(card.text)}</div>`).join('');
    screens[id] = {
      actor: screen.actor,
      tabs: screen.tabs ?? {},
      win: `<div class="bar"><b>${inline(screen.bar[0])}</b><span>${inline(screen.bar[1] ?? '')}</span></div><div class="body">${screen.blocks.map(block).join('')}</div>`,
      work: `<h3 class="soft">${inline(preview.work_heading)}</h3>${cards}`,
      next: screen.next ? `<button class="btn alt" data-go="${escape(screen.next.go)}">${inline(screen.next.label)} →</button>` : '',
    };
  }
  const data = {
    start: preview.start,
    actors: preview.actors.map((actor) => actor.id),
    starts: Object.fromEntries(preview.actors.map((actor) => [actor.id, actor.start])),
    today: Object.fromEntries(preview.actors.map((actor) => [actor.id, `<h3>${inline(preview.today_heading)}</h3><ul>${actor.today.map((line) => `<li>${inline(line)}</li>`).join('')}</ul>`])),
    screens,
  };
  return `<section id="experience">
  <h2>${inline(preview.heading)}</h2>
  ${paragraphs(preview.intro)}
  <div class="tabs" role="tablist" aria-label="Choose a person">${preview.actors.map((actor) => `<button role="tab" id="tab-${escape(actor.id)}" data-actor="${escape(actor.id)}"><b>${inline(actor.name)}</b><span>${inline(actor.role)}</span></button>`).join('')}</div>
  <div class="ui">
    <aside class="side"><div class="today" id="today"></div><div class="work" id="work"></div></aside>
    <div class="stage"><div class="win" id="win" aria-live="polite"></div><div class="next"><button class="link" id="reset" type="button">${inline(preview.reset_label)}</button><span id="next"></span></div></div>
  </div>
  ${preview.note ? `<p class="small soft" style="margin-top:12px">${inline(preview.note)}</p>` : ''}
</section>
${SCRIPT_MARK}<script type="application/json" id="screens">${JSON.stringify(data).replaceAll('</', '<\\/')}</script>
<script>
(function(){
var D=JSON.parse(document.getElementById("screens").textContent),cur,seen={};
function $(id){return document.getElementById(id);}
function show(id){var s=D.screens[id];cur=id;seen[s.actor]=id;
 D.actors.forEach(function(a){$("tab-"+a).setAttribute("aria-selected",a===s.actor);});
 $("win").innerHTML=s.win;$("today").innerHTML=D.today[s.actor];$("work").innerHTML=s.work;$("next").innerHTML=s.next;}
$("experience").addEventListener("click",function(e){var t=e.target.closest("[data-actor],[data-go]");if(t===null||t.disabled)return;
 if(t.dataset.go)return show(t.dataset.go);
 var a=t.dataset.actor;show(D.screens[cur].tabs[a]||seen[a]||D.starts[a]);});
$("reset").addEventListener("click",function(){seen={};show(D.start);});
show(D.start);
})();
</script>`;
}

// ---- The page ----------------------------------------------------------------------------------------------------------------------------

/** Where a section's scripts start: renderPage moves them below <main>, as a page's scripts go last. */
const SCRIPT_MARK = '<!--scripts-->';

const paragraphs = (list = []) => [list].flat().map((text) => `<p>${inline(text)}</p>`).join('\n  ');
const smallNote = (text, margin = 'margin-top:10px') => (text ? `<p class="small soft" style="${margin}">${inline(text)}</p>` : '');
const table = (head, rows, className = '') => `<table${className ? ` class="${className}"` : ''}>
      <thead><tr>${head.map((name) => `<th>${inline(name)}</th>`).join('')}</tr></thead>
      <tbody>
        ${rows.map((row) => `<tr>${row.map((value) => `<td>${value.html !== undefined ? value.html : inline(value)}</td>`).join('')}</tr>`).join('\n        ')}
      </tbody>
    </table>`;

const SECTIONS = {
  workflow: (section, page) => `<section>
  <h2>${inline(section.heading)}</h2>
  ${paragraphs(section.intro)}
  <div class="sheet scroll">${workflowSvg(section)}</div>
  <div class="legend">
    ${section.legend.map((item) => `<span><i style="background:var(--${COLOUR[item.does]}-wash);border-color:var(--${COLOUR[item.does]})"></i>${inline(item.text)}</span>`).join('\n    ').replaceAll('var(--gray-wash)', 'var(--sheet)').replaceAll('border-color:var(--gray)', 'border-color:var(--soft)')}
  </div>
  <div class="sheet scroll" style="margin-top:12px">
    ${table(['Actor', 'Responsible for', 'Steps', 'Gains or loses', 'Source'], page.actors.map((actor) => [actor.name, actor.responsible, actor.steps, actor.gains, actor.source]), 'actors')}
  </div>
</section>`,
  roles: (section) => `<section>
  <h2>${inline(section.heading)}</h2>
  <div class="roles">
    ${[['Who asks', section.who_asks], ['What comes in', section.comes_in], ['Who does the work', section.does_work], ['What comes out', section.comes_out], ['Who receives it', section.receives]].map(([name, text]) => `<div><b>${name}</b>${inline(text)}</div>`).join('\n    ')}
  </div>
</section>`,
  steps: (section) => `<section>
  <h2>${inline(section.heading)}</h2>
  ${paragraphs(section.intro)}
  <div class="sheet scroll">
    ${table(['Step', 'Who', 'What happens', 'Source'], section.rows.map((row) => [row.step, row.who, row.what, row.source]))}
  </div>
</section>`,
  table: (section) => `<section>
  <h2>${inline(section.heading)}</h2>
  ${paragraphs(section.intro)}
  <div class="sheet scroll">
    ${table(section.head, section.rows, 'actors')}
  </div>
  ${smallNote(section.note)}
</section>`,
  preview: (section) => previewSection(section),
  real: (section) => `<section>
  <h2>${inline(section.heading)}</h2>
  <div class="real">
    ${section.columns.map((column) => `<div class="sheet"><h3>${inline(column.title)}</h3><ul>
      ${column.items.map((item) => `<li>${inline(item)}</li>`).join('\n      ')}
    </ul>${smallNote(column.note, 'margin:8px 0 0')}</div>`).join('\n    ')}
  </div>
</section>`,
  glossary: (section) => `<section>
  <h2>${inline(section.heading)}</h2>
  <dl class="gloss">
    ${section.terms.map((term) => `<div><dt>${inline(term.term)}</dt><dd>${inline(term.text)}</dd></div>`).join('\n    ')}
  </dl>
</section>`,
  questions: (section, page) => `<section>
  <h2>${inline(section.heading)}</h2>
  ${paragraphs(section.intro)}
  <div class="sheet"><ol>
    ${page.questions.map((question) => `<li>${inline(question.text)}</li>`).join('\n    ')}
  </ol>
  ${smallNote(section.data_needed, 'margin:10px 0 0')}</div>
</section>`,
  pitch: (section) => `<section>
  <h2>${inline(section.heading)}</h2>
  ${paragraphs(section.intro)}
  <div class="sheet">
    ${section.pains.map((pain) => `<div class="pain"><div><b>${inline(pain.name)}</b><br>${inline(pain.problem)}</div><div class="arr" aria-hidden="true">→</div><div>${inline(pain.answer)}</div></div>`).join('\n    ')}
  </div>
  ${smallNote(section.note)}
</section>`,
};

/** What backs a claim: its reference, or `not built` with its ticket. */
export function evidence(item) {
  const ticket = item.ticket && item.ticket !== 'to file' ? `<a href="${escape(item.ticket)}">#${escape(item.ticket.split('/').pop())}</a>` : item.ticket ? 'ticket to file' : '';
  return /^not built$/i.test(item.ref.trim())
    ? `<span class="gap">not built</span> ${ticket}`
    : `<code>${escape(item.ref)}</code>${ticket ? ` ${ticket}` : ''}`;
}

const diagram = (item) => `<figure class="design-figure"><figcaption>${inline(item.title)}</figcaption>
  <p class="po"><b>Product owner:</b> ${inline(item.po)}</p>
  <pre class="mermaid">${escape(item.mermaid)}</pre>
  ${item.caption ? `<p class="small soft">${inline(item.caption)}</p>` : ''}</figure>`;

const sheetTable = (head, rows) => `<div class="sheet scroll">${table(head, rows, 'actors')}</div>`;

/** The five blocks every explainer carries: success measures, system design, data flow, claims against evidence, today versus the pilot. */
export function designSections(page) {
  const { value, journey, success, system, dataflow, claims, today } = page;
  const refs = (list) => list.map((id) => `<code>${escape(id)}</code>`).join(' ');
  const dl = (pairs) => `<dl class="gloss">${pairs.map(([term, text]) => `<div><dt>${escape(term)}</dt><dd>${inline(text)}</dd></div>`).join('')}</dl>`;
  return [
    `<section>
  <h2>Brief to value</h2>
  ${dl([['Problem', `“${value.problem}” — ${value.source}`], ['Who has it', value.who], ['The pain', value.pain], ['Why now', value.why_now], ...(value.ten_star ? [['10-star version', value.ten_star]] : []), ['First version', value.mvp], ['Not doing', value.anti_goal], ['Value, in their metric', success.measures.find((measure) => measure.id === value.metric).name]])}
</section>`,
    `<section>
  <h2>The journey, step by step</h2>
  <p>One worked example. Every block below names these steps by id.</p>
  ${sheetTable(['Step', 'Who', 'What happens', 'Screen'], journey.map((step) => [step.id, step.who, step.what, step.screen ?? '']))}
</section>`,
    `<section>
  <h2>Success measures and what computes them</h2>
  <p>Each measure is the client's own words, a definition and the code that computes it. A measure with nothing that computes it says so and names its ticket.</p>
  ${success.measures.map((measure) => `<div class="sheet measure"><h3>${inline(measure.name)}</h3>
    <p class="small soft">“${inline(measure.words)}” — ${inline(measure.source)}</p>
    ${dl([['Formula', measure.formula], ['Unit', measure.unit], ['Baseline', measure.baseline], ['Target', measure.target], ['Data it needs', `${measure.data} (from ${measure.data_from})`], ['Client owner', measure.owner], ['Measured', measure.cadence], ['Journey steps', measure.steps.join(', ')]])}
    <p><b>Validator:</b> ${evidence(measure.validator)}</p></div>`).join('\n  ')}
  ${success.guards.length ? `<h3>Checks that keep the output honest</h3>
  ${sheetTable(['Check', 'What it refuses', 'Steps', 'Where'], success.guards.map((guard) => [guard.name, guard.what, { html: refs(guard.steps) }, { html: evidence(guard.evidence) }]))}` : ''}
</section>`,
    `<section>
  <h2>System design</h2>
  <p>People by role, the client's systems, third parties and our services. Green is the model, teal our plain code, gray people and the client, amber a third party; dashed is not built or not wired.</p>
  ${[system.context, system.containers, system.components, system.deployment].filter(Boolean).map(diagram).join('\n  ')}
  <h3>Our services</h3>
  ${sheetTable(['Service', 'What it does', 'Kind', 'Port or endpoint', 'Steps', 'Evidence'], system.services.map((service) => [service.name, service.does, service.kind, service.where, { html: refs(service.steps) }, { html: evidence(service.evidence) }]))}
  <h3>Third parties</h3>
  ${system.third_parties.length ? sheetTable(['Third party', 'Gives us', 'Who pays', 'Projected price'], system.third_parties.map((party) => [party.name, party.gives, party.pays, party.price])) : '<p class="small soft">None: the system calls no third party.</p>'}
</section>`,
    `<section>
  <h2>Data flow, end to end</h2>
  <p>Every input, how it is read, where it is stored, each step as code or model, the outputs and the screen that shows them.</p>
  ${dataflow.diagrams.map(diagram).join('\n  ')}
  <h3>Data inventory</h3>
  ${sheetTable(['Data', 'Fields or shape', 'Comes from', 'Format and frequency', 'Today', 'Steps', 'The pilot needs'], dataflow.inventory.map((row) => [row.data, row.shape, row.from, row.format, row.status, { html: refs(row.steps) }, row.pilot]))}
  <h3>Models and their checks</h3>
  ${dataflow.models.length ? sheetTable(['Model call', 'Purpose and input', 'Output schema', 'Check that refuses a bad answer', 'Judged by', 'Steps', 'Evidence'], dataflow.models.map((model) => [model.call, `${model.purpose} Input: ${model.input}`, model.schema, model.check, { html: `${inline(model.evaluator.method)}<br>${evidence(model.evaluator.evidence)}` }, { html: refs(model.steps) }, { html: evidence(model.evidence) }])) : '<p class="small soft">No model call: every step is plain code.</p>'}
</section>`,
    `<section>
  <h2>Claims against evidence</h2>
  <p>Everything we have told the client, and what backs it.</p>
  ${sheetTable(['Claim', 'Said in', 'Evidence'], claims.map((claim) => [claim.claim, claim.said_in, { html: evidence(claim.evidence) }]))}
</section>`,
    `<section>
  <h2>Today versus the pilot</h2>
  <div class="real">
    <div class="sheet"><h3>Real today</h3><ul>${today.real.map((item) => `<li>${inline(item)}</li>`).join('')}</ul></div>
    <div class="sheet"><h3>Generated by us today</h3><ul>${today.generated.map((item) => `<li>${inline(item)}</li>`).join('')}</ul></div>
    <div class="sheet"><h3>Needed for the pilot</h3><ul>${today.pilot.map((item) => `<li>${inline(item.need)} <span class="small soft">(${escape(item.from)}${item.price ? `, ${escape(item.price)}` : ''})</span></li>`).join('')}</ul></div>
  </div>
</section>`,
  ];
}

export function renderPage(page) {
  const legend = page.source.legend.map((item) => `<span class="${item.kind}">${item.kind === 'ok' ? '✅' : '❓'} ${escape(item.label)}</span> means ${inline(item.means)}.`).join(' ');
  const css = readFileSync(join(HERE, 'explainer.css'), 'utf8');
  const shared = readFileSync(join(HERE, '..', 'review', 'review-page.css'), 'utf8');
  const sections = page.sections.map((section) => SECTIONS[section.type](section, page).split(SCRIPT_MARK));
  // The design blocks sit before the questions, or last when the page has none.
  const designAt = page.sections.findIndex((section) => section.type === 'questions');
  sections.splice(designAt === -1 ? sections.length : designAt, 0, ...designSections(page).map((html) => [html]));
  const theme = readFileSync(join(HERE, '..', 'review', 'review-theme.js'), 'utf8');
  return `<!doctype html>
<meta charset="utf-8">
<title>${escape(page.title)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<meta name="explainer" content="owner reading">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo+Narrow:wght@600;700&family=Public+Sans:wght@400;600&family=JetBrains+Mono:wght@500&display=swap">
<style data-review-shared>
${shared.trim()}
</style>
<style>
${css}</style>
<main>
<header>
  <div class="slip">${escape(page.slip)}</div>
  <h1>${inline(page.headline)}</h1>
  <p class="lead">${inline(page.lead)}</p>
  <div class="cases" aria-label="${escape(page.cases_label)}">${page.cases.map((item) => `<span${item.here ? ' class="here"' : ''}>${escape(item.name)}</span>`).join('')}</div>
  <p class="small soft" style="margin-top:12px">Source: <a href="${escape(page.source.url)}">${escape(page.source.label)}</a>. ${legend}${page.source.note ? ` ${inline(page.source.note)}` : ''}</p>
</header>

${sections.map(([html]) => html).join('\n\n')}
</main>
${sections.map(([, script]) => script).filter(Boolean).join('\n')}
<script data-review-theme>
${theme.trim()}
</script>
`;
}

function main() {
  const args = process.argv.slice(2);
  const input = args.find((arg, at) => !arg.startsWith('--') && args[at - 1] !== '--out');
  if (!input) { console.error('Usage: render-explainer.mjs <explainer.json> [--out <folder>]'); process.exit(2); }
  const page = JSON.parse(readFileSync(input, 'utf8'));
  const at = args.indexOf('--out');
  const out = resolve(at === -1 ? (existsSync('/mnt/project-files') ? join('/mnt/project-files/explainers', page.case) : join('explainers', page.case)) : args[at + 1]);
  mkdirSync(out, { recursive: true });
  writeFileSync(join(out, 'index.html'), renderPage(page));
  console.log(JSON.stringify({ page: join(out, 'index.html') }));
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
