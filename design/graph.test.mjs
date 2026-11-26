import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { archify, caption, cut, diff, isEmpty, mermaid, oneHop } from './graph.mjs'

const FIXTURES = fileURLToPath(new URL('../tests/fixtures/design/', import.meta.url))
const hub = JSON.parse(readFileSync(join(FIXTURES, 'cut', 'hub-change.json'), 'utf8'))

test('diff matches nodes by id and edges by kind and ends, and finds changed fields', () => {
  const base = { nodes: [{ id: 'a', label: 'A', size: 1 }, { id: 'b' }], edges: [{ from: 'a', to: 'b', kind: 'import' }] }
  const head = { nodes: [{ id: 'a', label: 'renamed', size: 2 }, { id: 'c' }], edges: [{ from: 'a', to: 'c', kind: 'import' }] }
  const delta = diff(base, head)
  assert.deepEqual(delta.nodes.added.map((node) => node.id), ['c'])
  assert.deepEqual(delta.nodes.removed.map((node) => node.id), ['b'])
  assert.deepEqual(delta.nodes.changed.map(({ node, changes }) => [node.id, changes]), [['a', ['size: 1 → 2']]])
  assert.deepEqual(delta.edges.added, [{ from: 'a', to: 'c', kind: 'import' }])
  assert.deepEqual(delta.edges.removed, [{ from: 'a', to: 'b', kind: 'import' }])
  assert.equal(isEmpty(diff(base, base)), true)
})

test('the cut rule draws added and removed nodes and the ends of added and removed edges, and only counts other changed files', () => {
  const delta = diff(hub.base, hub.head)
  const view = cut(hub.base, hub.head, delta, new Set(hub.changedFiles))
  const drawn = Object.fromEntries(view.nodes.map((node) => [node.id, node.status]))
  assert.deepEqual(drawn, { 'server-chat.ts': 'added', 'app.ts': 'changed', 'main.ts': 'changed', 'contracts.ts': 'context', 'store.ts': 'context' })
  // The five leaf modules changed without a design change: they are a count, not boxes; the hub's thirty neighbours are not drawn.
  assert.equal(view.otherChanged, 5)
  assert.equal(view.edges.length, 4)
  assert.ok(view.edges.every((edge) => edge.status === 'added'))
  // Touched files plus one hop, the rule this replaces, would have drawn the hub's whole neighbourhood.
  const touched = new Set(hub.head.nodes.filter((node) => hub.changedFiles.includes(node.file)).map((node) => node.id))
  const hop = new Set([...touched, ...hub.head.edges.filter((edge) => touched.has(edge.from) || touched.has(edge.to)).flatMap((edge) => [edge.from, edge.to])])
  assert.ok(hop.size > 30 && view.nodes.length === 5)
})

test('the cut keeps at most `max` nodes, added first, and says how many it left out', () => {
  const head = { nodes: Array.from({ length: 6 }, (_, at) => ({ id: `n${at}` })), edges: [] }
  const view = cut({ nodes: [], edges: [] }, head, diff({ nodes: [], edges: [] }, head), new Set(), { max: 4 })
  assert.equal(view.nodes.length, 4)
  assert.equal(view.hidden, 2)
  assert.match(caption(diff({ nodes: [], edges: [] }, head), view), /6 parts added\. 2 more parts not drawn/)
})

test('one hop adds the unchanged neighbours of the drawn nodes as context', () => {
  const delta = diff(hub.base, hub.head)
  const wide = oneHop(hub.head, cut(hub.base, hub.head, delta, new Set(hub.changedFiles)), { max: 10 })
  assert.equal(wide.nodes.length, 10)
  assert.ok(wide.hidden > 0)
  assert.ok(wide.nodes.slice(5).every((node) => node.status === 'context'))
})

test('mermaid colours each status, dashes removed edges and marks inferred parts', () => {
  const text = mermaid({
    nodes: [{ id: 'a', status: 'added' }, { id: 'b', status: 'removed', label: 'B "quoted"' }, { id: 'c', status: 'changed', inferred: true }, { id: 'd', status: 'context' }],
    edges: [{ from: 'a', to: 'd', status: 'added', kind: 'import' }, { from: 'b', to: 'd', status: 'removed', kind: 'references' }],
  })
  assert.match(text, /n0\["a"\]:::added/)
  assert.match(text, /n1\["B #quot;quoted#quot;"\]:::removed/)
  assert.match(text, /n2\["c \(inferred\)"\]:::changed/)
  assert.match(text, /n0 --> n3/)
  assert.match(text, /n1 -.->\|"references"\| n3/)
  assert.match(text, /linkStyle 0 stroke:#2b8a3e/)
  assert.match(text, /linkStyle 1 stroke:#c92a2a,stroke-width:2px,stroke-dasharray/)
  assert.match(text, /classDef removed .*stroke-dasharray/)
})

test('a view is also an archify architecture: one tagged component per node, one connection per edge', () => {
  const view = { nodes: [{ id: 'a.ts', label: 'a.ts', status: 'added' }, { id: 'b.ts', status: 'context' }, { id: 'c.ts', status: 'removed' }],
    edges: [{ from: 'a.ts', to: 'b.ts', kind: 'import', status: 'added' }, { from: 'b.ts', to: 'c.ts', kind: 'calls', status: 'removed' }] }
  const found = archify(view, 'Script imports')
  assert.equal(found.diagram_type, 'architecture')
  assert.deepEqual(found.components.map((c) => [c.label, c.tag]), [['a.ts', 'added'], ['b.ts', undefined], ['c.ts', 'removed']])
  assert.deepEqual(found.connections.map((c) => [c.from, c.to, c.label, c.variant]), [['n0', 'n1', undefined, 'emphasis'], ['n1', 'n2', 'calls', 'dashed']])
  const cells = new Set(found.components.map((c) => `${c.row},${c.col}`))
  assert.equal(cells.size, 3, 'no two components share a grid cell')
})
