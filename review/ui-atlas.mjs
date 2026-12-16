// The UI atlas of a PR: the Screens part of the review page. A graph whose nodes are real screenshots, coloured by what the PR did to them.
//
// Input: DIR/ui-atlas.json, written by each repo's own deterministic command (baron: `pnpm ui:review`; Flutter apps: from their golden
// tests). One generic shape, nothing repo-specific:
//
//   { "nodes": [ { "id": "screen:/", "parent": null, "kind": "screen", "label": "home", "detail": "/", "status": "changed",
//                  "before": "atlas/home.before.png", "after": "atlas/home.after.png" },
//                { "id": "state:/#booking", "parent": "screen:/", "kind": "state", "label": "booking", "status": "added", "after": "atlas/..." } ],
//     "edges": [ { "from": "screen:/", "to": "screen:/pairing", "label": "Pairing guide", "status": "same", "kind": "link" } ] }
//
// - node: id (unique), parent (id of the screen or component it belongs to; null = a top-level node), kind (screen | component | state),
//   label, detail (optional second line), status (added | removed | changed | same; missing = same), before and after (image paths relative
//   to DIR: the base's and the head's picture). An added node has after only, a removed one before only (its picture is the base's), a
//   changed one both, an unchanged one either. A screen's picture is its default state's.
// - edge: from, to, label, status (default: from the nodes), kind (link | transition | visit; visit = the order the tests visit, not a
//   declared transition: drawn dashed). Two top-level nodes: the app flow. Two nodes with the same parent: that parent's deep dive.
// - A parent whose own status is `same` but that has a non-same child is drawn `changed`, with a count of what changed inside.
//
// The page draws two levels: the app flow (every top-level node) and, on a click on a node that has children, its deep dive. A changed
// node, on a click, shows its before picture beside its after picture. Layout is dagre, run here at build time, so the page is static
// positions plus a few lines of script: offline, deterministic, no model, no CDN. Pictures are downscaled here (sharp) to WebP: a card
// thumbnail (the top of the page), and one longer picture per node for the panel. One page stays under BUDGET bytes of pictures.

import { existsSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const escape = (value) => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')

export const STATUSES = ['added', 'removed', 'changed', 'same']
export const NODE_W = 176
export const NODE_H = 148 // 176 x 112 picture and a 36 px caption
const THUMB_W = 352 // twice the card, for a sharp card on a retina screen
const THUMB_ASPECT = 112 / 176 // the card shows the top of the page: what a reader sees first
export const BUDGET = 7 * 1024 * 1024 // bytes of pictures in one page; the rest of the page is small

/**
 * The input read as the page needs it: nodes in order with their status, the edges between them, and warnings for what was dropped.
 * Returns null when there is nothing to draw. `raw` is the parsed ui-atlas.json.
 */
export function normalizeAtlas(raw, warnings = []) {
  if (!raw || typeof raw !== 'object' || !Array.isArray(raw.nodes)) return null
  const nodes = []
  const byId = new Map()
  for (const n of raw.nodes) {
    if (!n || typeof n.id !== 'string' || !n.id) { warnings.push('ui-atlas.json: a node without an id was dropped'); continue }
    if (byId.has(n.id)) { warnings.push(`ui-atlas.json: node ${n.id} appears twice; the first is kept`); continue }
    const status = STATUSES.includes(n.status) ? n.status : 'same'
    if (n.status && !STATUSES.includes(n.status)) warnings.push(`ui-atlas.json: node ${n.id} has status "${n.status}"; drawn as same`)
    const node = {
      id: n.id,
      parent: typeof n.parent === 'string' && n.parent ? n.parent : null,
      kind: typeof n.kind === 'string' && n.kind ? n.kind : n.parent ? 'state' : 'screen',
      label: String(n.label ?? n.id),
      detail: typeof n.detail === 'string' ? n.detail : '',
      status,
      before: typeof n.before === 'string' && n.before ? n.before : null,
      after: typeof n.after === 'string' && n.after ? n.after : null,
      children: [],
    }
    byId.set(node.id, node)
    nodes.push(node)
  }
  if (!nodes.length) return null
  for (const node of nodes) {
    if (node.parent && !byId.has(node.parent)) { warnings.push(`ui-atlas.json: ${node.id} names parent ${node.parent}, which is not a node; drawn at the top level`); node.parent = null }
    if (node.parent === node.id) node.parent = null
    if (node.parent) byId.get(node.parent).children.push(node.id)
  }
  // a parent loop would never reach the top: cut it
  for (const node of nodes) {
    const seen = new Set()
    for (let at = node; at?.parent; at = byId.get(at.parent)) {
      if (seen.has(at.id)) { at.parent = null; warnings.push(`ui-atlas.json: ${at.id} is its own ancestor; drawn at the top level`); break }
      seen.add(at.id)
    }
  }
  for (const node of nodes) node.children = nodes.filter((c) => c.parent === node.id).map((c) => c.id)
  // what changed inside a node, and so a same node with a changed child is changed
  const inside = (node) => {
    const count = { added: 0, removed: 0, changed: 0 }
    for (const id of node.children) {
      const child = byId.get(id)
      const deeper = inside(child)
      if (child.status !== 'same') count[child.status] += 1
      else if (deeper.added + deeper.removed + deeper.changed) count.changed += 1
    }
    node.inside = count
    return count
  }
  for (const node of nodes.filter((n) => !n.parent)) inside(node)
  for (const node of nodes) {
    if (node.status === 'same' && node.inside.added + node.inside.removed + node.inside.changed) node.status = 'changed'
  }
  const edges = []
  const seenEdge = new Set()
  for (const e of Array.isArray(raw.edges) ? raw.edges : []) {
    const from = byId.get(e?.from)
    const to = byId.get(e?.to)
    if (!from || !to) { warnings.push(`ui-atlas.json: an edge ${e?.from} -> ${e?.to} names a node that is not there; dropped`); continue }
    if (from === to) continue
    if (from.parent !== to.parent) { warnings.push(`ui-atlas.json: the edge ${from.id} -> ${to.id} crosses levels; dropped`); continue }
    const derived = from.status === 'added' || to.status === 'added' ? 'added' : from.status === 'removed' || to.status === 'removed' ? 'removed' : 'same'
    const status = STATUSES.includes(e.status) ? e.status : derived
    const key = `${from.id}\n${to.id}\n${e.label ?? ''}`
    if (seenEdge.has(key)) continue
    seenEdge.add(key)
    edges.push({ from: from.id, to: to.id, label: typeof e.label === 'string' ? e.label : '', status: status === 'changed' ? 'same' : status, kind: ['link', 'transition', 'visit'].includes(e.kind) ? e.kind : 'link', parent: from.parent })
  }
  return { nodes, edges }
}

/** What the card shows: a removed node its base picture, any other its head picture. */
export const shownPicture = (node) => (node.status === 'removed' ? node.before ?? node.after : node.after ?? node.before)
/** A changed node with two different pictures: the panel shows them side by side. */
export const comparable = (node) => node.status === 'changed' && node.before && node.after && node.before !== node.after

/** An edge label cut into at most two lines of about 18 characters, at word breaks. */
export function wrapLabel(text) {
  const words = String(text).split(/\s+/).filter(Boolean)
  const lines = ['']
  for (const w of words) {
    const at = lines.length - 1
    if (!lines[at] || (lines[at] + ' ' + w).length <= 18) lines[at] = lines[at] ? `${lines[at]} ${w}` : w
    else if (at === 0) lines.push(w)
    else lines[at] = `${lines[at]} ${w}`
  }
  return lines.map((l, i) => (i === 1 && l.length > 20 ? `${l.slice(0, 19)}…` : l))
}

/**
 * Positions for one level (the nodes with this parent and the edges between them), left to right, by dagre. Same input, same output.
 * Returns { width, height, nodes: { id: { x, y } } (top left), edges: [{ ..., points: [{x,y}], labelAt: {x,y}|null }] }.
 */
export function layoutLevel(dagre, nodes, edges) {
  const g = new dagre.graphlib.Graph({ multigraph: true })
  g.setGraph({ rankdir: 'LR', nodesep: 20, ranksep: 56, edgesep: 14, marginx: 16, marginy: 16, ranker: 'network-simplex' })
  g.setDefaultEdgeLabel(() => ({}))
  for (const n of nodes) g.setNode(n.id, { width: NODE_W, height: NODE_H })
  edges.forEach((e, i) => g.setEdge(e.from, e.to, { width: e.label ? Math.max(...wrapLabel(e.label).map((l) => l.length)) * 7 + 10 : 0, height: e.label ? wrapLabel(e.label).length * 15 + 2 : 0, labelpos: 'c' }, String(i)))
  dagre.layout(g)
  const placed = {}
  for (const n of nodes) {
    const p = g.node(n.id)
    placed[n.id] = { x: Math.round(p.x - NODE_W / 2), y: Math.round(p.y - NODE_H / 2) }
  }
  const drawn = edges.map((e, i) => {
    const l = g.edge(e.from, e.to, String(i))
    return { ...e, points: l.points.map((p) => ({ x: Math.round(p.x), y: Math.round(p.y) })), labelAt: e.label ? { x: Math.round(l.x), y: Math.round(l.y) } : null }
  })
  const size = g.graph()
  return { width: Math.ceil(size.width), height: Math.ceil(size.height), nodes: placed, edges: drawn }
}

/** The path of an edge: straight segments with rounded corners, and the arrowhead polygon at its end. */
export function edgePath(points) {
  if (points.length < 2) return { d: '', head: '' }
  const r = 14
  let d = `M${points[0].x} ${points[0].y}`
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i - 1], b = points[i], c = points[i + 1]
    const toward = (p, q) => { const len = Math.hypot(q.x - p.x, q.y - p.y) || 1; const k = Math.min(r, len / 2) / len; return { x: p.x + (q.x - p.x) * k, y: p.y + (q.y - p.y) * k } }
    const s = toward(b, a), e = toward(b, c)
    d += ` L${s.x.toFixed(1)} ${s.y.toFixed(1)} Q${b.x} ${b.y} ${e.x.toFixed(1)} ${e.y.toFixed(1)}`
  }
  const last = points[points.length - 1], prev = points[points.length - 2]
  d += ` L${last.x} ${last.y}`
  const len = Math.hypot(last.x - prev.x, last.y - prev.y) || 1
  const ux = (last.x - prev.x) / len, uy = (last.y - prev.y) / len
  const f = (x, y) => `${(last.x + x).toFixed(1)},${(last.y + y).toFixed(1)}`
  const back = 9, side = 4.5
  const head = `${f(0, 0)} ${f(-ux * back - uy * side, -uy * back + ux * side)} ${f(-ux * back + uy * side, -uy * back - ux * side)}`
  return { d, head }
}

// ---- pictures -------------------------------------------------------------------------------------------------------------------------

/** sharp, or null with one warning: without it the cards are drawn with no picture. */
async function loadSharp(warnings) {
  try {
    return (await import('sharp')).default
  } catch {
    warnings.push('sharp is not installed in review/ (pnpm install), so the atlas has no pictures')
    return null
  }
}

const dataUri = (buffer) => `data:image/webp;base64,${buffer.toString('base64')}`

/** { thumb, full } data URIs of one picture file: the card (top of the page) and the panel (the whole page, `width` wide). */
async function pictures(sharp, file, width) {
  const meta = await sharp(file, { limitInputPixels: false }).metadata()
  if (!meta.width || !meta.height) throw new Error('not an image')
  const top = Math.min(meta.height, Math.round(meta.width * THUMB_ASPECT))
  const thumb = await sharp(file, { limitInputPixels: false }).extract({ left: 0, top: 0, width: meta.width, height: top }).resize({ width: Math.min(THUMB_W, meta.width) }).webp({ quality: 70 }).toBuffer()
  const w = Math.min(width, meta.width)
  // WebP is at most 16383 px a side: a very long page is cut at the bottom
  const rows = Math.min(meta.height, Math.floor((16383 * meta.width) / w))
  const full = await sharp(file, { limitInputPixels: false }).extract({ left: 0, top: 0, width: meta.width, height: rows }).resize({ width: w }).webp({ quality: 62 }).toBuffer()
  return { thumb: dataUri(thumb), full: dataUri(full), bytes: thumb.length + full.length }
}

/**
 * The atlas model for the page: normalized nodes and edges with their pictures embedded as data URIs (`thumb` on every node that has a
 * picture; `images` holds the panel's pictures by key). Async because sharp is. Returns null when ui-atlas.json is absent or has no node.
 * Under `budget` (BUDGET) bytes of pictures: the panel pictures narrow until they fit (changed nodes first keep their width).
 */
export async function prepareAtlas(dir, warnings = [], { budget = BUDGET } = {}) {
  const file = join(dir, 'ui-atlas.json')
  if (!existsSync(file)) return null
  let raw
  try {
    raw = JSON.parse(readFileSync(file, 'utf8'))
  } catch (error) {
    warnings.push(`ui-atlas.json is not JSON (${error.message}), so the page has no atlas`)
    return null
  }
  const atlas = normalizeAtlas(raw, warnings)
  if (!atlas) return null
  try {
    atlas.layouts = layoutAtlas((await import('@dagrejs/dagre')).default, atlas)
  } catch (error) {
    warnings.push(`the atlas could not be laid out (${error.message}; pnpm install in review/), so the page has no atlas`)
    return null
  }
  const sharp = await loadSharp(warnings)
  atlas.images = {}
  if (!sharp) return atlas
  const said = new Set()
  const warn = (message) => { if (!said.has(message)) { said.add(message); warnings.push(message) } }
  const want = (path) => {
    if (!path) return null
    const abs = resolve(dir, path)
    if (!existsSync(abs)) { warn(`atlas picture ${path} is not in ${dir}; the card has no picture`); return null }
    return abs
  }
  const level = (node) => (comparable(node) || node.status !== 'same' ? 1 : 0.66)
  const cache = new Map()
  for (const scale of [1, 0.8, 0.62, 0.45]) {
    let total = 0
    const ensure = async (abs, width) => {
      const key = `${abs}@${width}`
      if (!cache.has(key)) {
        try {
          cache.set(key, await pictures(sharp, abs, width))
        } catch (error) {
          warn(`atlas picture ${abs} could not be read (${error.message}); the card has no picture`)
          cache.set(key, null)
        }
      }
      return cache.get(key)
    }
    atlas.images = {}
    for (const node of atlas.nodes) {
      delete node.thumb
      const width = Math.round(640 * scale * level(node))
      const sides = comparable(node) ? ['before', 'after'] : [node.status === 'removed' ? 'before' : 'after']
      for (const side of sides) {
        const abs = want(node[side] ?? shownPicture(node))
        if (!abs) continue
        const got = await ensure(abs, width)
        if (!got) continue
        atlas.images[`${node.id}|${side}`] = got.full
        if (side === sides[sides.length - 1]) node.thumb = got.thumb
      }
    }
    for (const value of Object.values(atlas.images)) total += value.length
    for (const node of atlas.nodes) total += node.thumb?.length ?? 0
    if (total <= budget) break
    if (scale === 0.45) warn(`atlas pictures are ${Math.round(total / 1048576)} MB at the smallest size; the page is over its ${Math.round(budget / 1048576)} MB picture budget`)
  }
  return atlas
}

// ---- the page -------------------------------------------------------------------------------------------------------------------------

const TAG = { added: 'added', removed: 'removed', changed: 'changed', same: '' }
const TAG_CLASS = { added: 'good', removed: 'bad', changed: 'warn' }

function inlineCounts(node) {
  const c = node.inside
  if (!c) return ''
  return [c.added ? `${c.added} added` : '', c.removed ? `${c.removed} removed` : '', c.changed ? `${c.changed} changed` : ''].filter(Boolean).join(', ')
}

/** A node opens a deep dive when it holds more than one node: a screen with its one state is that state. */
const deepCount = (node) => (node.children.length > 1 ? node.children.length : 0)

function cardHtml(node, pos) {
  const tag = TAG[node.status]
  const deep = deepCount(node)
  const inner = inlineCounts(node)
  const picture = node.thumb ? `<span class="ua-thumb" style="background-image:url(${node.thumb})"></span>` : '<span class="ua-thumb ua-blank"></span>'
  const note = [deep ? `${deep} ${deep === 1 ? 'state' : 'states'}` : '', node.status === 'changed' && inner ? inner : ''].filter(Boolean).join(' · ')
  return `<button type="button" class="ua-node ua-${node.status}${deep ? ' ua-has-deep' : ''}" data-ua-node="${escape(node.id)}" aria-pressed="false" style="left:${pos.x}px;top:${pos.y}px;width:${NODE_W}px;height:${NODE_H}px" title="${escape([node.label, node.detail, tag, note].filter(Boolean).join(' · '))}">` +
    `${picture}<span class="ua-cap"><span class="ua-name">${escape(node.label)}</span>${tag ? `<span class="ua-tag">${tag}</span>` : ''}</span>` +
    `${deep ? `<span class="ua-deep">${deep}</span>` : ''}</button>`
}

function levelHtml(id, nodes, lay) {
  const paths = lay.edges.map((e) => {
    const { d, head } = edgePath(e.points)
    const cls = `ua-edge ua-${e.status}${e.kind === 'visit' ? ' ua-visit' : ''}`
    return { d, head, cls, e }
  })
  const svg = `<svg class="ua-edges" width="${lay.width}" height="${lay.height}" viewBox="0 0 ${lay.width} ${lay.height}" aria-hidden="true">` +
    paths.map(({ d, head, cls }) => `<g class="${cls}"><path class="ua-line" d="${d}"/><polygon class="ua-arrow" points="${head}"/></g>`).join('') +
    paths.map(({ e }) => {
      if (!e.label) return ''
      const lines = wrapLabel(e.label)
      const tspans = lines.map((l, i) => `<tspan x="${e.labelAt.x}" dy="${i === 0 ? `${-(lines.length - 1) * 0.55}em` : '1.1em'}">${escape(l)}</tspan>`).join('')
      return `<text class="ua-edge-label ua-${e.status}" x="${e.labelAt.x}" y="${e.labelAt.y}" text-anchor="middle" dominant-baseline="central"><title>${escape(e.label)}</title>${tspans}</text>`
    }).join('') +
    '</svg>'
  const cards = nodes.map((n) => cardHtml(n, lay.nodes[n.id])).join('')
  return `<div class="ua-level" data-ua-level="${escape(id)}"${id === 'app' ? '' : ' hidden'}><div class="ua-fit"><div class="ua-stage" data-w="${lay.width}" data-h="${lay.height}" style="width:${lay.width}px;height:${lay.height}px">${svg}${cards}</div></div></div>`
}

const SCRIPT = `(function(){
var root=document.querySelector('[data-ui-atlas]');if(!root)return;
var data=JSON.parse(document.getElementById('ua-data').textContent);
var panel=document.getElementById('ua-panel');var crumbs=root.querySelector('.ua-crumbs');
var level='app';var picked=null;
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function fit(){root.querySelectorAll('.ua-level:not([hidden])').forEach(function(l){
  var fitBox=l.querySelector('.ua-fit');var stage=l.querySelector('.ua-stage');var w=+stage.getAttribute('data-w'),h=+stage.getAttribute('data-h');
  var s=Math.min(1,Math.max(0.3,fitBox.clientWidth/w));stage.style.transform='scale('+s+')';fitBox.style.height=Math.ceil(h*s)+'px'})}
function lightbox(src,alt){var d=document.createElement('dialog');d.className='rp-lightbox';var i=document.createElement('img');i.src=src;i.alt=alt;d.appendChild(i);
  d.addEventListener('click',function(){d.close()});d.addEventListener('close',function(){d.remove()});document.body.appendChild(d);d.showModal()}
function shot(key,caption,alt){var box=el('figure','ua-figure');box.appendChild(el('figcaption',null,caption));var s=el('div','ua-shot');
  var src=data.images[key];if(src){var i=el('img');i.src=src;i.alt=alt;i.className='ua-big';i.addEventListener('click',function(){lightbox(src,alt)});s.appendChild(i)}
  box.appendChild(s);return box}
function show(id){
  picked=id;
  root.querySelectorAll('[data-ua-node]').forEach(function(b){b.setAttribute('aria-pressed',b.getAttribute('data-ua-node')===id?'true':'false')});
  panel.textContent='';
  var n=id&&data.nodes[id];
  if(!n){panel.appendChild(el('p','nd-empty','Click a screen to open its states; click any card to see it larger.'));return}
  var head=el('div','ua-panel-head');head.appendChild(el('h3','nd-title',n.label));
  if(n.tag){head.appendChild(el('span','tag '+n.tagClass,n.tag))}
  panel.appendChild(head);
  var meta=[n.kind,n.detail,n.inside].filter(Boolean).join(' \\u00b7 ');if(meta)panel.appendChild(el('p','small',meta));
  if(n.compare){var g=el('div','ua-compare');g.appendChild(shot(id+'|before','Before',n.label+' before'));g.appendChild(shot(id+'|after','After',n.label+' after'));panel.appendChild(g);
    var shots=g.querySelectorAll('.ua-shot');var lock=false;shots.forEach(function(s,k){s.addEventListener('scroll',function(){if(lock)return;lock=true;shots[1-k].scrollTop=s.scrollTop;lock=false})})}
  else{var key=id+'|'+(n.status==='removed'?'before':'after');panel.appendChild(shot(key,n.status==='removed'?'Before (removed)':n.status==='added'?'After (added)':'',n.label))}
  if(n.children&&level==='app'){var b=el('button','nd-chip','Open its '+n.children+(n.children===1?' state':' states'));b.type='button';b.addEventListener('click',function(){open(id)});panel.appendChild(b)}
}
function open(id){
  level=id;
  root.querySelectorAll('.ua-level').forEach(function(l){l.hidden=l.getAttribute('data-ua-level')!==id});
  crumbs.textContent='';var a=el('button','nd-chip','App flow');a.type='button';a.setAttribute('aria-pressed',id==='app'?'true':'false');a.addEventListener('click',function(){open('app')});crumbs.appendChild(a);
  if(id!=='app'){crumbs.appendChild(el('span','ua-sep','\\u203a'));var c=el('button','nd-chip',data.nodes[id].label);c.type='button';c.setAttribute('aria-pressed','true');crumbs.appendChild(c)}
  fit();show(id==='app'?null:id);
}
root.addEventListener('click',function(e){var b=e.target.closest('[data-ua-node]');if(!b)return;var id=b.getAttribute('data-ua-node');
  if(level==='app'&&data.nodes[id].children)open(id);else show(id)});
document.addEventListener('keydown',function(e){if(e.key==='Escape'&&level!=='app'&&!document.querySelector('dialog[open]'))open('app')});
window.addEventListener('resize',fit);
open('app');
})()`

/** The layout of every level of a normalized atlas: { app, <node id with children>: layoutLevel(...) }. */
export function layoutAtlas(dagre, atlas) {
  const layouts = { app: layoutLevel(dagre, atlas.nodes.filter((n) => !n.parent), atlas.edges.filter((e) => e.parent === null)) }
  for (const node of atlas.nodes.filter((n) => deepCount(n))) {
    layouts[node.id] = layoutLevel(dagre, atlas.nodes.filter((n) => n.parent === node.id), atlas.edges.filter((e) => e.parent === node.id))
  }
  return layouts
}

/**
 * The Screens part: the atlas. `atlas` is prepareAtlas's model (normalized nodes, layouts, pictures). Returns '' when there is nothing to draw.
 */
export function atlasPart(atlas, uiHunks) {
  if (!atlas?.nodes?.length || !atlas.layouts) return ''
  const top = atlas.nodes.filter((n) => !n.parent)
  const levels = [levelHtml('app', top, atlas.layouts.app)]
  for (const node of atlas.nodes.filter((n) => deepCount(n))) levels.push(levelHtml(node.id, atlas.nodes.filter((n) => n.parent === node.id), atlas.layouts[node.id]))
  const counts = { added: 0, removed: 0, changed: 0, same: 0 }
  const byId = new Map(atlas.nodes.map((n) => [n.id, n]))
  for (const n of atlas.nodes) if (!n.parent || deepCount(byId.get(n.parent))) counts[n.status] += 1   // the cards drawn
  const legend = ['added', 'removed', 'changed', 'same'].map((s) => `<li class="ua-key ua-${s}"><span class="ua-swatch"></span>${s === 'same' ? 'unchanged' : s} <span class="nd-count">${counts[s]}</span></li>`).join('')
  const nodes = {}
  for (const n of atlas.nodes) {
    nodes[n.id] = {
      label: n.label, kind: n.kind, detail: n.detail, status: n.status, tag: TAG[n.status], tagClass: TAG_CLASS[n.status] ?? '',
      inside: n.status === 'changed' ? inlineCounts(n) : '', children: deepCount(n), compare: Boolean(comparable(n) && atlas.images?.[`${n.id}|before`] && atlas.images?.[`${n.id}|after`]),
    }
  }
  const data = { nodes, images: atlas.images ?? {} }
  return `<section class="rp-part" data-part="screens"><h2>Screens</h2>
${uiHunks == null ? '' : `<p class="nd-coverage small">${uiHunks} UI hunks, see the screens</p>\n`}<div class="ua" data-ui-atlas>
<div class="ua-bar"><nav class="ua-crumbs" aria-label="Atlas level"></nav><ul class="ua-legend">${legend}</ul></div>
<div class="ua-split">
<div class="ua-levels">${levels.join('\n')}</div>
<aside class="nd-panel ua-panel" id="ua-panel" aria-live="polite"></aside>
</div>
</div>
</section>
<script type="application/json" id="ua-data">${JSON.stringify(data).replaceAll('</', '<\\/')}</script>
<script data-ui-atlas-script>${SCRIPT}</script>`
}
