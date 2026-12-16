// A design graph is { nodes: [{ id, label?, file?, inferred?, ...fields }], edges: [{ from, to, kind? }] }, the shape braise's
// review_graph System Graph uses. This file diffs two of them and draws the difference as Mermaid, with no model.

/** Fields that say where a node is drawn, not what it is: a change to them is not a design change. */
const PLACEMENT = new Set(['label', 'file', 'inferred'])

const edgeKey = (edge) => `${edge.kind ?? ''} ${edge.from} → ${edge.to}`

function fieldChanges(before, after) {
  const fields = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter((field) => !PLACEMENT.has(field)).sort()
  const text = (value) => (value === undefined ? '–' : Array.isArray(value) ? value.join(', ') : typeof value === 'object' ? JSON.stringify(value) : String(value))
  return fields.filter((field) => JSON.stringify(before[field]) !== JSON.stringify(after[field])).map((field) => `${field}: ${text(before[field])} → ${text(after[field])}`)
}

/** Nodes matched by id and edges by kind and ends, as braise's GraphDelta does: added, removed, and nodes whose fields differ. */
export function diff(base, head) {
  const baseNodes = new Map(base.nodes.map((node) => [node.id, node]))
  const headNodes = new Map(head.nodes.map((node) => [node.id, node]))
  const baseEdges = new Map(base.edges.map((edge) => [edgeKey(edge), edge]))
  const headEdges = new Map(head.edges.map((edge) => [edgeKey(edge), edge]))
  return {
    nodes: {
      added: head.nodes.filter((node) => !baseNodes.has(node.id)),
      removed: base.nodes.filter((node) => !headNodes.has(node.id)),
      changed: head.nodes.filter((node) => baseNodes.has(node.id)).map((node) => ({ node, changes: fieldChanges(baseNodes.get(node.id), node) })).filter((item) => item.changes.length),
    },
    edges: {
      added: head.edges.filter((edge) => !baseEdges.has(edgeKey(edge))),
      removed: base.edges.filter((edge) => !headEdges.has(edgeKey(edge))),
    },
  }
}

export const isEmpty = (delta) => !delta.nodes.added.length && !delta.nodes.removed.length && !delta.nodes.changed.length && !delta.edges.added.length && !delta.edges.removed.length

/**
 * The part of the graph worth drawing. Measured on hackathon PR 381: the touched files plus one hop gave 66 nodes, because a hub
 * like app.ts pulls in everything; added and removed nodes plus the ends of added and removed edges gave 7. So the default view
 * is the second, and every other changed file is only counted. `changedFiles` marks a node amber when its file changed.
 */
export function cut(base, head, delta, changedFiles = new Set(), { max = 40 } = {}) {
  const byId = new Map([...base.nodes, ...head.nodes].map((node) => [node.id, node]))
  const status = new Map()
  for (const node of delta.nodes.added) status.set(node.id, 'added')
  for (const node of delta.nodes.removed) status.set(node.id, 'removed')
  for (const { node } of delta.nodes.changed) status.set(node.id, 'changed')
  const shown = new Set(status.keys())
  for (const edge of [...delta.edges.added, ...delta.edges.removed]) { shown.add(edge.from); shown.add(edge.to) }
  for (const id of shown) if (!status.has(id)) status.set(id, byId.get(id)?.file && changedFiles.has(byId.get(id).file) ? 'changed' : 'context')
  const rank = { added: 0, removed: 1, changed: 2, context: 3 }
  const ordered = [...shown].filter((id) => byId.has(id)).sort((a, b) => rank[status.get(a)] - rank[status.get(b)] || a.localeCompare(b))
  const kept = new Set(ordered.slice(0, max))
  // Changed files none of whose parts is drawn: a file with a drawn part is already on the picture.
  const drawnFiles = new Set([...kept].map((id) => byId.get(id).file).filter(Boolean))
  const others = new Set(head.nodes.filter((node) => node.file && changedFiles.has(node.file) && !drawnFiles.has(node.file)).map((node) => node.file)).size
  return {
    nodes: [...kept].map((id) => ({ ...byId.get(id), status: status.get(id) })),
    edges: [...delta.edges.added.map((edge) => ({ ...edge, status: 'added' })), ...delta.edges.removed.map((edge) => ({ ...edge, status: 'removed' }))].filter((edge) => kept.has(edge.from) && kept.has(edge.to)),
    hidden: ordered.length - kept.size,
    otherChanged: others,
  }
}

/** The view above with every unchanged neighbour of its nodes in the head graph, for the expandable section. */
export function oneHop(head, view, { max = 60 } = {}) {
  const shown = new Set(view.nodes.map((node) => node.id))
  const byId = new Map(head.nodes.map((node) => [node.id, node]))
  const near = head.edges.filter((edge) => shown.has(edge.from) !== shown.has(edge.to)).map((edge) => (shown.has(edge.from) ? edge.to : edge.from)).filter((id) => byId.has(id))
  const extra = [...new Set(near)].sort().slice(0, Math.max(0, max - shown.size))
  if (!extra.length) return null
  const all = new Set([...shown, ...extra])
  const changedEdges = new Set(view.edges.map(edgeKey))
  return {
    nodes: [...view.nodes, ...extra.map((id) => ({ ...byId.get(id), status: 'context' }))],
    edges: [...view.edges, ...head.edges.filter((edge) => all.has(edge.from) && all.has(edge.to) && !changedEdges.has(edgeKey(edge))).map((edge) => ({ ...edge, status: 'context' }))],
    hidden: new Set(near).size - extra.length,
  }
}

export const STYLES = {
  added: 'fill:#d3f9d8,stroke:#2b8a3e,color:#1a1a1a',
  removed: 'fill:#ffe3e3,stroke:#c92a2a,stroke-dasharray:4 3,color:#1a1a1a',
  changed: 'stroke-width:3px,fill:#fff4cc,stroke:#b8860b,color:#1a1a1a',
  context: 'fill:#f2f2f2,stroke:#999,stroke-dasharray:4 3,color:#1a1a1a',
}
const LINK = { added: 'stroke:#2b8a3e,stroke-width:2px', removed: 'stroke:#c92a2a,stroke-width:2px,stroke-dasharray:4 3' }

const quote = (text) => String(text).replaceAll('"', '#quot;').replaceAll('<', '#lt;').replaceAll('>', '#gt;')

/** Mermaid for a view; the classes added, removed, changed and context are the review page's colours. */
export function mermaid(view) {
  const ids = new Map(view.nodes.map((node, at) => [node.id, `n${at}`]))
  const lines = ['flowchart LR']
  for (const node of view.nodes) lines.push(`  ${ids.get(node.id)}["${quote(node.label ?? node.id)}${node.inferred ? ' (inferred)' : ''}"]:::${node.status}`)
  view.edges.forEach((edge) => lines.push(`  ${ids.get(edge.from)} ${edge.status === 'removed' ? '-.->' : '-->'}${edge.kind && edge.kind !== 'import' ? `|"${quote(edge.kind)}"|` : ''} ${ids.get(edge.to)}`))
  for (const status of ['added', 'removed']) {
    const at = view.edges.flatMap((edge, index) => (edge.status === status ? [index] : []))
    if (at.length) lines.push(`  linkStyle ${at.join(',')} ${LINK[status]}`)
  }
  for (const [name, style] of Object.entries(STYLES)) lines.push(`  classDef ${name} ${style}`)
  return lines.join('\n')
}

const ARCHIFY_TAG = { added: 'added', removed: 'removed', changed: 'changed' }
const ARCHIFY_VARIANT = { added: 'emphasis', removed: 'dashed' }

/**
 * The archify architecture candidate of a view (owner, 2026-11-27: anything drawn as Mermaid is drawn with archify): one component
 * per node on a grid, tagged added, removed or changed, and one connection per edge, an added one emphasised and a removed one dashed.
 * `archify finalize architecture` draws it; `mermaid(view)` stays for GitHub's PR description, which cannot run archify's page.
 */
export function archify(view, title = 'Design diff') {
  const ids = new Map(view.nodes.map((node, at) => [node.id, `n${at}`]))
  const cols = Math.min(4, Math.max(1, Math.ceil(Math.sqrt(view.nodes.length))))
  const label = (node) => `${node.label ?? node.id}${node.inferred ? ' (inferred)' : ''}`
  const width = Math.max(140, ...view.nodes.map((node) => label(node).length * 7 + 40))
  return {
    schema_version: 1,
    diagram_type: 'architecture',
    meta: { title, output: 'graph.html', quality_profile: 'showcase' },
    layout: { mode: 'grid', cols, cellW: width, cellH: 56, gapX: 80, gapY: 70 },
    components: view.nodes.map((node, at) => ({
      id: ids.get(node.id), type: 'backend', label: label(node), row: Math.floor(at / cols), col: at % cols, size: [width, 56],
      ...(ARCHIFY_TAG[node.status] ? { tag: ARCHIFY_TAG[node.status] } : {}),
    })),
    connections: view.edges.map((edge, at) => ({
      id: `e${at}`, from: ids.get(edge.from), to: ids.get(edge.to),
      ...(edge.kind && edge.kind !== 'import' ? { label: edge.kind } : {}),
      ...(ARCHIFY_VARIANT[edge.status] ? { variant: ARCHIFY_VARIANT[edge.status] } : {}),
    })),
  }
}

const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** One sentence per layer saying what the picture shows, and what it leaves out. */
export function caption(delta, view) {
  const parts = []
  const n = delta.nodes
  const e = delta.edges
  const said = [n.added.length && `${count(n.added.length, 'part')} added`, n.removed.length && `${count(n.removed.length, 'part')} removed`, n.changed.length && `${count(n.changed.length, 'part')} changed`, e.added.length && `${count(e.added.length, 'link')} added`, e.removed.length && `${count(e.removed.length, 'link')} removed`].filter(Boolean)
  parts.push(`${said.join(', ')}.`)
  if (view.otherChanged) parts.push(`${count(view.otherChanged, 'other changed file')} keep${view.otherChanged === 1 ? 's' : ''} ${view.otherChanged === 1 ? 'its' : 'their'} links and ${view.otherChanged === 1 ? 'is' : 'are'} not drawn.`)
  if (view.hidden) parts.push(`${count(view.hidden, 'more part')} not drawn, to keep the picture readable.`)
  for (const { node, changes } of n.changed.slice(0, 8)) parts.push(`${node.label ?? node.id}: ${changes.join('; ')}.`)
  if (n.changed.length > 8) parts.push(`${n.changed.length - 8} more changed parts are in design.json.`)
  return parts.join(' ')
}
