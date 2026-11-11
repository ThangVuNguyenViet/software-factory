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
  assert.match(drawn, /request changes or comment, at most 2x/)
  assert.match(drawn, /owner -->\|"Merge on GitHub"\| verify_merge/)
  assert.doesNotMatch(drawn, /\|"ship"\|/)
})

test('an unbounded loop, a cycle, an unknown node and a second end are each refused', () => {
  const broken = (change) => { const p = ship(); change(p); return check(p).join('\n') }
  assert.match(broken((p) => { delete p.nodes.find((n) => n.id === 'owner').outcomes[1].max }), /needs max/)
  assert.match(broken((p) => { p.nodes.find((n) => n.id === 'gate').depends_on = ['verify_merge'] }), /cycle without a bounded loop/)
  assert.match(broken((p) => { p.nodes.find((n) => n.id === 'verify_merge').depends_on = ['nowhere'] }), /unknown node nowhere/)
  assert.match(broken((p) => { p.nodes.push({ id: 'again', kind: 'end', depends_on: ['verify_merge'] }) }), /exactly one end node/)
})

test('the review is AO\'s, and the owner merges on GitHub while verify_merge checks the commit', () => {
  const nodes = Object.fromEntries(ship().nodes.map((node) => [node.id, node]))
  assert.match(nodes.review_trigger.run, /^ship review trigger /)
  assert.match(nodes.review_status.run, /^ship review status /)
  assert.match(nodes.verify_merge.run, /^ship verify-merge /)
  assert.equal(nodes.merge, undefined)
  assert.match(graph(ship()), /runs in AO/)
})
