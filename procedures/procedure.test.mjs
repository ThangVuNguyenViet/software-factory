import { test } from 'node:test'
import assert from 'node:assert/strict'
import { capsule, check, edges, graph, load } from './procedure.mjs'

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

test('the capsule runs one read-only reviewer over the standards and every ticket, and no other agent', async () => {
  const built = capsule(ship(), 'review')
  assert.equal(built.manifest.name, 'ship-review')
  assert.equal(built.manifest.readOnly, true)
  assert.equal(built.manifest.maxAgents, 1)
  const calls = []
  const wf = { phase: async (_name, body) => await body(), runAgent: async (request) => { calls.push(request); return { finalText: 'Blocking: none' } } }
  const run = new Function(`${built.source}; return run`)()
  const result = await run(wf, { reportDir: '/r', standards: ['AGENTS.md'], tickets: ['docs/t/12-a.md', 'docs/t/13-b.md'] })
  assert.equal(calls.length, 1)
  assert.ok(calls[0].readOnly)
  for (const part of ['/r/review-diff.patch', 'AGENTS.md', 'docs/t/12-a.md', 'docs/t/13-b.md', 'class', 'security']) assert.ok(calls[0].prompt.includes(part), part)
  assert.equal(result, 'Blocking: none')
})
