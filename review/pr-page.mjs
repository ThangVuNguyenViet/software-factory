#!/usr/bin/env node
// The review page of a PR from system.md (and screens.json for a change with screens) and the PR's real diff: the one review-page builder.
//
//   node review/review-page.mjs review --dir DIR [--git CHECKOUT] [--base REF] [--head REF] [--out PAGE.html] [--title T]
//        [--pr N] [--commit SHA] [--no-archify]
//
// DIR holds system.md (headings, a caption, and ```mermaid graphs, each optionally followed by a
// ```nodes block naming the files and lines each node covers: review/node-diff.mjs). --base and --head default to DIR/base.txt and
// DIR/request.json's "commit"; --git (default: the current checkout) is the repository they are read from, read-only. --out defaults to
// DIR/index.html, and nothing else is written.
//
// The page has two parts and nothing else (owner, 2026-12-04): a title line (PR number, title, short head SHA), then
//   Screens (only with DIR/screens.json: {"pairs":[{"scenario","viewport","before","after"}],"flow":"<mermaid>"}): before/after pictures
//   with a draggable slider, and the screen-flow graph; and System: the graphs on the left and a diff panel on the right (stacked on a
//   narrow screen), with one coverage caption. A change with no graph in system.md gets a one-node graph claiming every non-UI file.
// The head SHA also goes into <meta name="pr-head">, which the review page reads; it is not shown.
// Clicking a node, or its chip under the graph, shows the hunks it claims, file by file with their line ranges; clicking it again clears
// the panel. Every non-UI hunk no node claims is in the "Other changes" chip, so every non-UI change is reachable from a node; UI hunks
// (ui/references.mjs uiGlob, on the project's ship.json `ui` at the head) are only counted: "N UI hunks, see the screens".
// Each graph is drawn by archify (libexec/archify_graph.py --json: finalize validates layout, routes and both themes) and embedded as an
// iframe whose page posts the clicked node's id to this one; without archify the Mermaid box stays and its nodes click the same way.
// The coverage numbers print on stdout. Nothing refuses (owner, 2026-12-03: checks are advisory); a node map naming a node that is not in
// its graph, or a claim that matches no hunk, is a printed warning.

import { execFileSync, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, extname, isAbsolute, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { uiConfigOf, uiGlob } from '../ui/references.mjs'
import { renderMarkdown } from './markdown-page.mjs'
import { claim, claims, parseDiff, parseNodeMap, prDiff, unitsOf } from './node-diff.mjs'
import { GRILL_CSS, build } from './review-page.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
export const DRAWER = join(HERE, '..', 'libexec', 'archify_graph.py')
const PER_HUNK = 200 // lines of one hunk the page carries; the rest is "N more lines"
const PAGE_LINES = 40000 // lines of diff the whole page carries; a hunk past it shows only its header

const escape = (value) => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')

const MERMAID_FENCE = /^```mermaid[^\n]*\n([\s\S]*?)\n```[ \t]*$/gm
const NODES_FENCE = /^\s*```nodes[^\n]*\n([\s\S]*?)\n```[ \t]*\n?/

/**
 * system.md split into its graphs: each ```mermaid fence, and the ```nodes block right after it (blank lines between allowed).
 * Returns { markdown (the nodes blocks taken out), graphs: [{ source, map, nodes: { id: label } }] }.
 */
export function splitSystem(text) {
  const graphs = []
  let out = ''
  let at = 0
  const source = String(text).replace(/\r\n?/g, '\n')
  for (const m of source.matchAll(MERMAID_FENCE)) {
    if (m.index < at) continue
    out += source.slice(at, m.index + m[0].length)
    at = m.index + m[0].length
    const rest = source.slice(at)
    const nodes = rest.match(/^\n*/)[0]
    const block = rest.slice(nodes.length).match(NODES_FENCE)
    const graph = { source: m[1], map: null, nodes: mermaidNodes(m[1]) }
    if (block) {
      graph.map = parseNodeMap(block[1])
      at += nodes.length + block[0].length
      out += '\n'
    }
    graphs.push(graph)
  }
  return { markdown: out + source.slice(at), graphs }
}

/** { id: label } of a Mermaid flowchart, stateDiagram or sequenceDiagram, read as plainly as the node map needs it. */
export function mermaidNodes(source) {
  const nodes = {}
  const lines = source.split('\n')
  const sequence = /^\s*sequenceDiagram\b/.test(lines[0] ?? '')
  for (const line of lines.slice(1)) {
    if (/^\s*(%%|classDef|class |style |linkStyle|click |subgraph|end\s*$|direction)/.test(line)) continue
    if (sequence) {
      const p = /^\s*(?:participant|actor)\s+(\w+)(?:\s+as\s+(.+))?\s*$/.exec(line)
      if (p) nodes[p[1]] ??= (p[2] ?? p[1]).trim()
      const msg = /^\s*(\w+)\s*(?:-->>|->>|--\)|-\)|-->|->|--x|-x)\s*[+-]?(\w+)\s*:/.exec(line)
      if (msg) for (const id of [msg[1], msg[2]]) nodes[id] ??= id
      continue
    }
    for (const n of line.matchAll(/(?:^|[\s&>|;-])([A-Za-z0-9_][\w-]*)\s*(?:\(\[|\[\[|\[\(|\(\(|\[\/|\[\\|\{\{|\[|\(|\{|>)\s*(?:"([^"]*)"|([^"\]\)\}]*))/g)) {
      if (!nodes[n[1]] || nodes[n[1]] === n[1]) nodes[n[1]] = (n[2] ?? n[3]).trim() || n[1]
    }
    const states = line.replace(/:::\w[\w-]*/g, '').split(/\s*(?:-\.\s[^>]*?\s\.->|--\s[^>]*?\s-->|==\s[^>]*?\s==>|<-->|<-\.->|<==>|-->|---|-\.->|-\.-|==>|===|--o|--x)\s*(?:\|[^|]*\|)?\s*/)
    if (states.length > 1) for (const part of states) {
      const id = /^\s*([A-Za-z0-9_][\w-]*)/.exec(part)?.[1]
      if (id && id !== 'state') nodes[id] ??= id
    }
  }
  return nodes
}

/** The finalized archify drawing of a graph and its node ids ({archify id: Mermaid id}), or null when archify cannot draw it. */
export function drawGraph(title, source, drawer = DRAWER) {
  const done = spawnSync('python3', [drawer, '--json'], { input: JSON.stringify({ title, source }), encoding: 'utf8', maxBuffer: 64 << 20, timeout: 300_000 })
  if (done.status !== 0 || !done.stdout) return null
  try {
    const drawn = JSON.parse(done.stdout)
    return drawn.html ? drawn : null
  } catch {
    return null
  }
}

// Posts the id of the archify node clicked (or opened with Enter) to the page around it; capture phase, so archify's own handlers
// cannot swallow it. No colours, no network.
const frameScript = (graph) =>
  `<script data-node-diff>(function(){function send(e){var n=e.target&&e.target.closest&&e.target.closest('svg [data-node-id]');` +
  `if(!n)return;if(e.type==='keydown'&&e.key!=='Enter')return;parent.postMessage({ndGraph:${graph},ndNode:n.getAttribute('data-node-id')},'*')}` +
  `document.addEventListener('click',send,true);document.addEventListener('keydown',send,true)})()</script>`

// archify's relationship lens opens over the drawing on a node click and covers the next node in an embedded frame; the panel beside the
// graph does its job here, so the embed hides it.
// The archify drawing takes grill's palette (owner, 5 Dec 2026: one style for every owner page). grill's tokens come in renamed to --g-*
// (archify has its own --bg and --panel), then archify's variables point at them in both of its themes.
const GRILL_TOKENS = (GRILL_CSS.match(/:root\s*\{[\s\S]*?\n\}/) || [''])[0].replace(/--([a-z])/g, '--g-$1')
const ARCHIFY_MAP = {
  bg: 'bg', panel: 'panel', 'panel-border': 'rule', text: 'ink', 'text-muted': 'ink-2', 'text-dim': 'ink-3', 'text-faint': 'ink-3',
  'lane-fill': 'panel', 'lane-stroke': 'rule', arrow: 'ink-3', 'arrow-emphasis': 'accent', grid: 'rule', mask: 'bg', 'canvas-dot': 'rule',
  'toolbar-bg': 'panel', 'toolbar-border': 'rule', 'toolbar-menu-bg': 'panel', 'toolbar-text': 'ink', 'toolbar-hover': 'hover',
  'frontend-fill': 'panel', 'frontend-stroke': 'taste', 'backend-fill': 'panel', 'backend-stroke': 'ok', 'database-fill': 'panel', 'database-stroke': 'stage',
  'cloud-fill': 'panel', 'cloud-stroke': 'ink-2', 'security-fill': 'panel', 'security-stroke': 'careful', 'messagebus-fill': 'panel',
  'messagebus-stroke': 'taste', 'external-fill': 'panel', 'external-stroke': 'ink-3',
}
const ARCHIFY_THEME = GRILL_TOKENS.replace(':root', ':root,:root[data-theme]') +
  `:root[data-theme="dark"]{color-scheme:dark}:root[data-theme="light"]{color-scheme:light}` +
  `:root,:root[data-theme],[data-theme] body{${Object.entries(ARCHIFY_MAP).map(([a, g]) => `--${a}:var(--g-${g})!important`).join(';')}}` +
  `html,body{background:var(--g-bg)!important;font-family:var(--g-sans)}` +
  `html[data-preset] body{background-image:none!important}` +
  `html[data-preset] .diagram-container,html[data-preset] .card{background:var(--g-panel)!important;box-shadow:none!important;border-color:var(--g-rule)!important}` +
  `html[data-preset] .diagram-container::before{display:none!important}`
const FRAME_STYLE = `<style data-node-diff>#focus-chip,.relationship-lens{display:none!important}${ARCHIFY_THEME}</style>`

const withFrameScript = (html, graph) => (/<\/body>/i.test(html) ? html.replace(/<\/body>(?![\s\S]*<\/body>)/i, `${FRAME_STYLE}${frameScript(graph)}</body>`) : html + FRAME_STYLE + frameScript(graph))

/** The ship.json `ui` of the project at `head`, read from git (never the working tree), or {} when it has none. */
export function uiAtHead(gitDir, head) {
  try {
    return JSON.parse(execFileSync('git', ['-C', gitDir, 'show', `${head}:ship.json`], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] })).ui ?? {}
  } catch {
    return {}
  }
}

/** What the panel shows of each non-UI unit, cut to PER_HUNK lines a hunk and PAGE_LINES a page. */
function panelUnits(units, uiIds, highlight = null) {
  let budget = PAGE_LINES
  const out = {}
  for (const u of units) {
    if (uiIds.has(u.id)) continue
    const room = Math.max(0, Math.min(PER_HUNK, budget))
    const lines = u.lines.slice(0, room)
    budget -= lines.length
    out[u.id] = { path: u.path, oldPath: u.oldPath, status: u.status, kind: u.kind, label: u.label, header: u.header, lines, more: u.lines.length - lines.length, why: u.why ?? null }
    if (highlight && lines.length) {
      const hl = highlight(u.path, lines)
      if (hl) out[u.id].hl = hl
    }
  }
  return out
}

const LANG = { mjs: 'js', cjs: 'js', yml: 'yaml', sh: 'bash', zsh: 'bash', ps1: 'powershell', h: 'c', kt: 'kotlin', rb: 'ruby', md: 'markdown', mdx: 'mdx' }
const NAMES = { Dockerfile: 'docker', Makefile: 'make', dispatch: 'python', ship: 'python', heavy: 'bash' }

/** Shiki (the VS Code grammars) with GitHub's light and dark themes, the standard colours per file type (owner, 5 Dec 2026).
 *  Returns highlight(path, lines) -> one token list per diff line, [text, light colour index, dark colour index]; palette holds the
 *  colours. No shiki installed (npm ci in review/) means plain lines and one warning. */
export async function makeHighlighter(diff) {
  let shiki
  try { shiki = await import('shiki') } catch { console.error('warning (advisory): shiki is not installed in review/ (npm ci), so the diff has no syntax colours'); return null }
  const langOf = (path) => {
    const base = path.split('/').pop()
    const ext = base.includes('.') ? base.split('.').pop().toLowerCase() : ''
    const id = NAMES[base] ?? LANG[ext] ?? ext
    return id && shiki.bundledLanguages[id] ? id : null
  }
  const paths = [...new Set((diff || '').split('\n').filter((l) => l.startsWith('+++ b/')).map((l) => l.slice(6)))]
  const langs = [...new Set(paths.map(langOf).filter(Boolean))]
  const hl = await shiki.createHighlighter({ themes: ['github-light', 'github-dark'], langs })
  const palette = []
  const index = new Map()
  const colour = (c) => { if (!c) return -1; if (!index.has(c)) { index.set(c, palette.length); palette.push(c) } return index.get(c) }
  const highlight = (path, lines) => {
    const lang = langOf(path)
    if (!lang) return null
    const code = lines.map((l) => (l[0] === '+' || l[0] === '-' || l[0] === ' ' ? l.slice(1) : l)).join('\n')
    try {
      const { tokens } = hl.codeToTokens(code, { lang, themes: { light: 'github-light', dark: 'github-dark' }, defaultColor: false })
      return tokens.map((row) => row.map((t) => [t.content, colour(t.htmlStyle?.['--shiki-light']), colour(t.htmlStyle?.['--shiki-dark'])]))
    } catch { return null }
  }
  highlight.palette = palette
  return highlight
}

const PANEL_SCRIPT = `(function(){
var data=JSON.parse(document.getElementById('nd-data').textContent);
var panel=document.getElementById('nd-panel');var current=null;
var STATUS={A:'added',D:'deleted',M:'changed',R:'renamed'};
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function show(key){
  current=key;
  document.querySelectorAll('[data-nd-node]').forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-nd-node')===key?'true':'false')});
  panel.textContent='';
  if(!key){panel.appendChild(el('p','nd-empty','Click a node to see the changes it covers.'));panel.removeAttribute('data-nd-shown');return}
  panel.setAttribute('data-nd-shown',key);
  var ids=key==='other'?data.other:(data.byNode[key]||[]);
  panel.appendChild(el('h3','nd-title',String(data.labels[key]||key).replace(/\\\\n/g,' \\u00b7 ')+' \\u00b7 '+ids.length+' hunk'+(ids.length===1?'':'s')));
  if(!ids.length){panel.appendChild(el('p','nd-empty',key==='other'?'Every change is claimed by a node.':'This node claims no hunk of the diff.'));return}
  var byFile=[];var seen={};
  ids.forEach(function(id){var u=data.units[id];if(!u)return;if(!seen[u.path]){seen[u.path]={path:u.path,oldPath:u.oldPath,status:u.status,units:[]};byFile.push(seen[u.path])}seen[u.path].units.push(u)});
  byFile.forEach(function(f){
    var box=el('section','nd-file');box.setAttribute('data-nd-file',f.path);
    var head=el('div','nd-file-head');
    head.appendChild(el('span','nd-status nd-'+(STATUS[f.status]||'changed'),STATUS[f.status]||'changed'));
    head.appendChild(el('code','nd-path',(f.oldPath?f.oldPath+' \\u2192 ':'')+f.path));
    head.appendChild(el('span','nd-ranges',f.units.map(function(u){return u.label}).join(', ')));
    box.appendChild(head);
    f.units.forEach(function(u){
      if(u.kind==='file'){box.appendChild(el('p','nd-note',u.why+': no lines to show'));return}
      box.appendChild(el('div','nd-hunk-head',u.header));
      var pre=el('pre','nd-hunk');
      if(u.hl)pre.setAttribute('data-shiki','');
      u.lines.forEach(function(line,i){var c=line[0]==='+'?'nd-add':line[0]==='-'?'nd-del':'nd-ctx';var row=el('span',c);var toks=u.hl&&u.hl[i];
        if(!toks){row.textContent=line||' ';pre.appendChild(row);return}
        row.appendChild(el('span','nd-mark',line[0]||' '));
        toks.forEach(function(t){var s=el('span',null,t[0]);var l=data.pal[t[1]],d=data.pal[t[2]];if(l)s.style.setProperty('--shiki-light',l);if(d)s.style.setProperty('--shiki-dark',d);row.appendChild(s)});
        if(!toks.length)row.appendChild(document.createTextNode(' '));pre.appendChild(row)});
      if(u.more>0)pre.appendChild(el('span','nd-more','\\u2026 '+u.more+' more lines'));
      if(!u.lines.length&&u.more>0)pre.firstChild.textContent='page budget reached: '+u.more+' lines not embedded';
      box.appendChild(pre);
    });
    panel.appendChild(box);
  });
}
function pick(key){show(current===key?null:key)}
// The Mermaid box captures the pointer to pan, so the click lands on the box: the node is the one under the press, if it did not move.
// The node a Mermaid box's element belongs to: a flowchart or state node (g.node, its id names the node), or a sequence participant
// (the g holding rect.actor[name], top or bottom box).
function nodeAt(t){
  if(!t||!t.closest)return null;var graph=t.closest('.nd-graph[data-nd-graph]');if(!graph)return null;var k='g'+graph.getAttribute('data-nd-graph')+':';
  var n=t.closest('g.node');var m=n&&/(?:^|-)(?:flowchart|state)-(.+?)-\\d+$/.exec(n.id||'');if(m)return k+m[1];
  var g=t.closest('g');var r=t.matches('rect.actor[name]')?t:g&&g.querySelector(':scope>rect.actor[name]');
  return r?k+r.getAttribute('name'):null;
}
var down=null;
document.addEventListener('pointerdown',function(e){down={key:nodeAt(e.target),x:e.clientX,y:e.clientY}},true);
document.addEventListener('click',function(e){
  var chip=e.target.closest('[data-nd-node]');if(chip){pick(chip.getAttribute('data-nd-node'));return}
  var key=nodeAt(e.target);
  if(!key&&down&&down.key&&Math.abs(e.clientX-down.x)<5&&Math.abs(e.clientY-down.y)<5)key=down.key;
  if(key)pick(key);
});
window.addEventListener('message',function(e){
  var d=e.data;if(!d||d.ndGraph==null||!d.ndNode)return;
  var frames=document.querySelectorAll('iframe[data-nd-frame]');var ok=false;
  for(var i=0;i<frames.length;i++)if(frames[i].contentWindow===e.source)ok=true;if(!ok)return;
  var id=(data.ids[d.ndGraph]||{})[d.ndNode];if(id)pick('g'+d.ndGraph+':'+id);
});
show(null);
})()`

/** The one coverage caption of the System part: hunks in all, claimed by a node, in Other changes, and the UI hunks left to the screens. */
function coverageCaption(counts) {
  return `<p class="nd-coverage small" data-nd-coverage>${counts.nonUi} non-UI hunks, ${counts.claimed} claimed by a node, ${counts.other} in Other changes, ${counts.ui} UI hunks, see the screens</p>`
}

/**
 * The evidence line of the System part (ADR 0029; owner, 7 Dec 2026: the full Red panel read as failures and as a merge blocker). The
 * critic checks the evidence; the owner sees a line only when a test the PR adds does not pass at head. Nothing wrong draws nothing.
 */
export function redPanel(red) {
  if (!red) return ''
  const failing = (red.slices ?? []).filter((s) => s.green !== 'passes at head')
  if (!failing.length) return ''
  const items = failing.map((s) => `<li class="rp-slice"><code>${escape(s.test)}</code> does not pass at head</li>`)
  return `<div class="rp-red" data-red><h3>Tests that do not pass</h3><ul>${items.join('')}</ul></div>`
}

const SLIDER_SCRIPT = `document.addEventListener('input',function(e){var r=e.target;if(!r.matches||!r.matches('.rp-slider input[type=range]'))return;r.parentElement.style.setProperty('--rp-pos',r.value+'%')})`

/**
 * The Screens part: before/after screenshots per scenario and viewport with a draggable slider, then the screen-flow graph.
 * `screens` is { pairs: [{ scenario, viewport, before, after }], flow, atlas }, or null. Returns '' when there is nothing to show.
 * `atlas` (optional) is the UI atlas diff the repo's own deterministic command made (baron: `pnpm ui:review`, a Projections
 * comparison): a self-contained .html (embedded as an iframe) or a picture, relative to the folder.
 */
function screensPart(screens, uiHunks, draw, dir, warnings) {
  const pairs = (screens?.pairs ?? []).filter((p) => p?.before && p?.after)
  const atlasHtml = atlasPart(screens?.atlas, dir, warnings)
  // The atlas diff is the deterministic screen graph of the change, so it replaces the hand-made screen flow when there is one.
  const flow = !atlasHtml && typeof screens?.flow === 'string' ? screens.flow.trim() : ''
  if (!pairs.length && !flow && !atlasHtml) return ''
  const figures = pairs.map((p) => {
    const name = [p.scenario, p.viewport].filter(Boolean).join(' · ')
    return `<figure class="rp-compare" data-scenario="${escape(p.scenario ?? '')}" data-viewport="${escape(p.viewport ?? '')}"><figcaption>${escape(name)}</figcaption>` +
      `<div class="rp-slider"><img src="${escape(p.before)}" class="rp-before" alt="Before: ${escape(name)}"><img src="${escape(p.after)}" class="rp-after" alt="After: ${escape(name)}">` +
      `<input type="range" min="0" max="100" value="50" aria-label="Drag to compare before and after: ${escape(name)}"><span class="rp-end rp-end-before">Before</span><span class="rp-end rp-end-after">After</span></div></figure>`
  }).join('\n')
  let flowHtml = ''
  if (flow) {
    const drawn = draw('Screen flow', flow)
    if (!drawn) warnings.push('the screen-flow graph could not be drawn by archify, so it keeps its Mermaid box (drawn from a CDN, so not offline)')
    flowHtml = `<figure class="nd-graph" data-screen-flow>${drawn ? `<iframe title="Screen flow" srcdoc="${escape(drawn.html)}"></iframe>` : `<pre class="mermaid">${escape(flow)}</pre>`}</figure>`
  }
  let body = `${figures}\n${flowHtml}\n${atlasHtml}`
  if (dir) {
    const missing = []
    body = inlinePictures(body, dir, missing)
    for (const src of missing) warnings.push(`picture ${src} is not an image file in ${dir}; the page keeps its address`)
  }
  return `<section class="rp-part" data-part="screens"><h2>Screens</h2>\n<p class="nd-coverage small">${uiHunks} UI hunks, see the screens</p>\n${body}\n</section>\n<script data-slider>${SLIDER_SCRIPT}</script>`
}

/** The UI atlas diff figure: an .html file embedded whole (it is self-contained), else a picture; '' when there is none. */
export function atlasPart(atlas, dir, warnings = []) {
  if (typeof atlas !== 'string' || !atlas.trim()) return ''
  const src = atlas.trim()
  if (/\.html?$/i.test(src)) {
    const file = dir ? resolve(dir, src) : src
    if (!existsSync(file)) { warnings.push(`atlas ${src} is not in ${dir}; the page has no atlas diff`); return '' }
    return `<figure class="nd-graph" data-ui-atlas><figcaption>UI atlas: what changed</figcaption><iframe title="UI atlas" srcdoc="${escape(readFileSync(file, 'utf8'))}"></iframe></figure>`
  }
  return `<figure class="nd-graph" data-ui-atlas><figcaption>UI atlas: what changed</figcaption><img src="${escape(src)}" alt="UI atlas: what changed"></figure>`
}

/** The graph a change gets when system.md draws none: one node for every non-UI file, so the System part is never empty. */
function fallbackSystem(units, isUi) {
  const files = [...new Set(units.filter((u) => !isUi(u.path)).map((u) => u.path))]
  if (!files.length) return ''
  const label = `${files.length} file${files.length === 1 ? '' : 's'} changed`
  return `# This change\n\nOne node: the PR touches ${files.length} file${files.length === 1 ? '' : 's'} and no graph was drawn for them.\n\n\`\`\`mermaid\nflowchart LR\n  all["${label}"]:::changed\n\`\`\`\n\n\`\`\`nodes\nall: **\n\`\`\`\n`
}

/**
 * The page's HTML and its coverage: a title line, the Screens part (only with screen captures) and the System part (graphs and the
 * clicked node's diff). `system` is system.md's text, `screens` is screens.json's object, `diff` the PR's diff text (or null for a
 * page without the panel); `draw(title, source)` returns { html, ids } or null; `isUi(path)` marks UI files.
 */
export function reviewPage({ title, pr = null, head = null, system = '', screens = null, diff = null, isUi = () => false, draw = drawGraph, dir = null, highlight = null, red = null }) {
  const warnings = []
  const parsed = diff === null ? null : unitsOf(parseDiff(diff))
  if (parsed && !splitSystem(system).graphs.length) system = fallbackSystem(parsed, isUi) || system
  const { markdown, graphs } = splitSystem(system)
  const systemHtml = renderMarkdown(markdown)
  if (dir) {
    const missing = []
    systemHtml.body = inlinePictures(systemHtml.body, dir, missing)
    for (const src of missing) warnings.push(`picture ${src} is not an image file in ${dir}; the page keeps its address`)
  }
  const shortHead = head ? head.slice(0, 9) : ''
  const parts = [pr ? `#${escape(pr)}` : '', title ? escape(title) : '', shortHead ? `<code class="sha">${escape(shortHead)}</code>` : ''].filter(Boolean)
  const titleLine = parts.length ? `<h1 class="rp-title">${parts.join(' ')}</h1>` : ''
  const pageTitle = [pr ? `#${pr}` : '', title || systemHtml.title || 'Review'].filter(Boolean).join(' ')
  const wrap = (shown, uiHunks) => `${titleLine}\n${screensPart(screens, uiHunks, draw, dir, warnings)}\n${shown}`
  if (parsed === null) {
    return { html: build({ title: pageTitle, body: wrap(systemHtml.body ? `<section class="rp-part" data-part="system"><h2>System</h2>\n${systemHtml.body}${redPanel(red)}</section>` : '', 0), head }), counts: null, warnings }
  }
  const units = parsed
  const maps = []
  const labels = { other: 'Other changes' }
  graphs.forEach((graph, k) => {
    for (const [node, list] of Object.entries(graph.map ?? {})) {
      const key = `g${k}:${node}`
      maps.push({ key, claims: list })
      labels[key] = String(graph.nodes[node] ?? node).replace(/\\n|\n/g, ' · ')   // a Mermaid line break is not a label
      if (!(node in graph.nodes)) warnings.push(`graph ${k + 1}: the nodes block names ${node}, which is not a node of the graph`)
      for (const c of list) if (!units.some((u) => claims(c, u))) warnings.push(`graph ${k + 1}: ${node} claims ${c.glob}${c.from === null ? '' : `:${c.from}-${c.to}`}, which matches no hunk`)
    }
  })
  if (!maps.length) warnings.push('system.md has no ```nodes block, so every hunk is in Other changes')
  const result = claim(units, maps, isUi)
  const ids = []
  let heading2 = ''
  let k = -1
  const body = systemHtml.body.replace(/<h[1-6]>([\s\S]*?)<\/h[1-6]>|<pre class="mermaid">([\s\S]*?)<\/pre>/g, (whole, text, source) => {
    if (text !== undefined) {
      heading2 = text.replace(/<[^>]*>/g, '')
      return whole
    }
    k += 1
    const graph = graphs[k]
    const raw = source.replaceAll('&quot;', '"').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')
    const drawn = draw(heading2 || 'Graph', raw)
    ids[k] = drawn ? drawn.ids : {}
    if (!drawn) warnings.push(`graph ${k + 1} (${heading2 || 'Graph'}): archify could not draw it, so it keeps its Mermaid box (drawn from a CDN, so not offline)`)
    if (drawn) for (const node of Object.keys(graph.map ?? {})) if (!Object.values(drawn.ids).includes(node)) warnings.push(`graph ${k + 1}: ${node} is not in archify's drawing; its chip still shows its hunks`)
    const picture = drawn
      ? `<iframe data-nd-frame title="${escape(heading2 || 'Graph')}" srcdoc="${escape(withFrameScript(drawn.html, k))}"></iframe>`
      : whole
    const chips = Object.keys(graph.map ?? {})
      .map((node) => `<button type="button" class="nd-chip" data-nd-node="g${k}:${escape(node)}" aria-pressed="false">${escape(labels[`g${k}:${node}`])} <span class="nd-count">${result.byNode[`g${k}:${node}`].length}</span></button>`)
      .join('')
    return `<figure class="nd-graph" data-nd-graph="${k}">${picture}${chips ? `<div class="nd-chips">${chips}</div>` : ''}</figure>`
  })
  const uiIds = new Set(result.ui)
  const data = { units: panelUnits(units, uiIds, highlight), byNode: result.byNode, other: result.other, labels, ids, pal: highlight?.palette ?? [] }
  const otherChip = `<div class="nd-chips"><button type="button" class="nd-chip nd-other" data-nd-node="other" aria-pressed="false">Other changes <span class="nd-count">${result.other.length}</span></button></div>`
  const system2 = `<section class="rp-part" data-part="system"><h2>System</h2>
${coverageCaption(result.counts)}
<div class="nd-split">
<div class="nd-graphs">${otherChip}
${body}
</div>
<aside class="nd-panel" id="nd-panel" aria-live="polite"></aside>
</div>
${redPanel(red)}
</section>
<script type="application/json" id="nd-data">${JSON.stringify(data).replaceAll('</', '<\\/')}</script>
<script data-node-diff>${PANEL_SCRIPT}</script>`
  return { html: build({ title: pageTitle, body: wrap(system2, result.counts.ui), head }), counts: result.counts, warnings }
}

function option(args, name) {
  const at = args.indexOf(name)
  return at === -1 ? undefined : args[at + 1]
}

const TYPES = { '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp', '.svg': 'image/svg+xml' }

/** The body with each local picture (relative to `dir`) inlined as a data: URI, so the page opens on its own; a missing one is named. */
export function inlinePictures(body, dir, missing = []) {
  return body.replace(/<img src="([^"]+)"/g, (whole, src) => {
    const path = src.replaceAll('&amp;', '&').replaceAll('&quot;', '"')
    if (/^(?:[a-z][\w+.-]*:|\/\/|#|\{\{)/i.test(path)) return whole
    const file = isAbsolute(path) ? path : join(dir, decodeURI(path))
    const type = TYPES[extname(file).toLowerCase()]
    if (!type || !existsSync(file)) {
      missing.push(src)
      return whole
    }
    return `<img src="data:${type};base64,${readFileSync(file).toString('base64')}"`
  })
}

const readIf = (file) => (existsSync(file) ? readFileSync(file, 'utf8') : '')

export async function main(args) {
  const dir = option(args, '--dir')
  if (!dir || !existsSync(dir)) {
    console.error('Usage: review-page.mjs review --dir DIR [--git CHECKOUT] [--base REF] [--head REF] [--out PAGE.html] [--title T] [--pr N] [--no-archify]')
    return 2
  }
  const gitDir = resolve(option(args, '--git') ?? process.cwd())
  let request = {}
  try {
    request = JSON.parse(readIf(join(dir, 'request.json')) || '{}')
  } catch {
    request = {}
  }
  const base = option(args, '--base') ?? (readIf(join(dir, 'base.txt')).trim() || undefined)
  const head = option(args, '--head') ?? request.commit
  const out = option(args, '--out') ?? join(dir, 'index.html')
  let diff = null
  if (base && head) diff = prDiff(gitDir, base, head)
  else console.error('review-page: no --base and --head (nor base.txt and request.json), so the page has no diff panel')
  let headSha = option(args, '--commit') ?? null
  if (!headSha && head) {
    try {
      headSha = execFileSync('git', ['-C', gitDir, 'rev-parse', '--verify', `${head}^{commit}`], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim()
    } catch {
      headSha = /^[0-9a-f]{7,40}$/.test(head) ? head : null
    }
  }
  const ui = uiConfigOf(uiAtHead(gitDir, head ?? 'HEAD'))
  let screens = null
  try {
    screens = JSON.parse(readIf(join(dir, 'screens.json')) || 'null')
  } catch (error) {
    console.error(`warning (advisory): screens.json is not JSON (${error.message}), so the page has no Screens part`)
  }
  const draw = args.includes('--no-archify') ? () => null : drawGraph
  const highlight = await makeHighlighter(diff)
  const { html, counts, warnings } = reviewPage({
    title: option(args, '--title'),
    pr: option(args, '--pr') ?? request.pr ?? null,
    head: headSha,
    system: readIf(join(dir, 'system.md')),
    red: JSON.parse(readIf(join(dir, 'red.json')) || 'null'),
    screens,
    diff,
    isUi: (path) => Boolean(uiGlob(path, ui)),
    draw,
    dir,
    highlight,
  })
  for (const w of warnings) console.error(`warning (advisory): ${w}`)
  mkdirSync(dirname(resolve(out)), { recursive: true })
  writeFileSync(out, html)
  if (counts) console.log(`coverage: ${counts.nonUi} non-UI hunks, ${counts.claimed} claimed by a node, ${counts.other} in Other changes; ${counts.ui} UI hunks, see the screens (${counts.total} in all)`)
  console.log(`${out}: ${Math.round(Buffer.byteLength(html) / 1024)} KB`)
  return 0
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = await main(process.argv.slice(2))
