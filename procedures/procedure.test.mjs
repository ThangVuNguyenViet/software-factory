import { test } from 'node:test'
import assert from 'node:assert/strict'
import { check, edges, graph, load } from './procedure.mjs'

const ship = () => load(new URL('./ship.procedure.yaml', import.meta.url).pathname)

test('the ship procedure is sound', () => assert.deepEqual(check(ship()), []))

test('the graph is the same on every run and lists every node and edge of the YAML', () => {
  const procedure = ship()
  const drawn = graph(procedure)
  assert.equal(drawn, graph(ship()))
  for (const node of procedure.nodes) assert.ok(drawn.includes(`  ${node.id}`), node.id)
  assert.equal(drawn.split('\n').filter((line) => /-->|-\.->/.test(line)).length, edges(procedure).length)
  assert.match(drawn, /changes: notes, at most 2x/)
})

test('an unbounded loop, a cycle, an unknown node and a second end are each refused', () => {
  const broken = (change) => { const p = ship(); change(p); return check(p).join('\n') }
  assert.match(broken((p) => { delete p.nodes.find((n) => n.id === 'owner').outcomes[1].max }), /needs max/)
  assert.match(broken((p) => { p.nodes.find((n) => n.id === 'gate').depends_on = ['merge'] }), /cycle without a bounded loop/)
  assert.match(broken((p) => { p.nodes.find((n) => n.id === 'merge').depends_on = ['nowhere'] }), /unknown node nowhere/)
  assert.match(broken((p) => { p.nodes.push({ id: 'again', kind: 'end', depends_on: ['merge'] }) }), /exactly one end node/)
})

test('the review is AO\'s and the merge goes through AO at the approved commit', () => {
  const nodes = Object.fromEntries(ship().nodes.map((node) => [node.id, node]))
  assert.match(nodes.review_trigger.run, /^ship review trigger /)
  assert.match(nodes.review_status.run, /^ship review status /)
  assert.match(nodes.merge.run, /^ship merge /)
  assert.match(graph(ship()), /runs in AO/)
})
