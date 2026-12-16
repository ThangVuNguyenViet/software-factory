// The UI atlas (review/ui-atlas.mjs): the input is read as the page needs it, laid out the same way every time, and its pictures are
// downscaled under a budget. The click behaviour is tested in the browser in pr-page.test.mjs.

import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { after, before, test } from 'node:test'

import dagre from '@dagrejs/dagre'
import sharp from 'sharp'

import { NODE_H, NODE_W, atlasPart, comparable, edgePath, layoutAtlas, layoutLevel, normalizeAtlas, prepareAtlas, shownPicture, wrapLabel } from './ui-atlas.mjs'

let dir
before(() => { dir = mkdtempSync(join(tmpdir(), 'ui-atlas-')) })
after(() => rmSync(dir, { recursive: true, force: true }))

const n = (id, extra = {}) => ({ id, label: id, ...extra })

test('a node with no status is same, a state with a parent is a state, and a parent with a changed child is changed with the count', () => {
  const warnings = []
  const { nodes } = normalizeAtlas({ nodes: [n('s'), n('a', { parent: 's' }), n('b', { parent: 's', status: 'added' }), n('c', { parent: 's', status: 'removed' }), n('d', { parent: 's', status: 'changed' })] }, warnings)
  const by = Object.fromEntries(nodes.map((x) => [x.id, x]))
  assert.equal(by.a.status, 'same')
  assert.equal(by.a.kind, 'state')
  assert.equal(by.s.kind, 'screen')
  assert.equal(by.s.status, 'changed')
  assert.deepEqual(by.s.inside, { added: 1, removed: 1, changed: 1 })
  assert.deepEqual(warnings, [])
})

test('a screen that is added or removed keeps its own status; a same grandparent of a changed state is changed', () => {
  const { nodes } = normalizeAtlas({ nodes: [n('s', { status: 'added' }), n('a', { parent: 's', status: 'added' }), n('g'), n('p', { parent: 'g' }), n('q', { parent: 'p', status: 'changed' })] })
  const by = Object.fromEntries(nodes.map((x) => [x.id, x]))
  assert.equal(by.s.status, 'added')
  assert.equal(by.p.status, 'changed')
  assert.equal(by.g.status, 'changed')
})

test('bad input is dropped with a warning and never throws', () => {
  const warnings = []
  const atlas = normalizeAtlas({ nodes: [n('a'), n('a'), { label: 'no id' }, n('b', { parent: 'nowhere', status: 'weird' }), n('x', { parent: 'y' }), n('y', { parent: 'x' })], edges: [{ from: 'a', to: 'zzz' }, { from: 'a', to: 'a' }, { from: 'a', to: 'x' }, { from: 'a', to: 'b' }] }, warnings)
  assert.deepEqual(atlas.nodes.map((x) => x.id), ['a', 'b', 'x', 'y'])
  assert.equal(atlas.nodes.find((x) => x.id === 'b').status, 'same')
  assert.deepEqual(atlas.edges.map((e) => `${e.from}>${e.to}`), ['a>x', 'a>b'], 'a missing end and a self loop are dropped; a parent loop is cut, so x is at the top')
  assert.ok(warnings.length >= 5)
  assert.equal(normalizeAtlas({ nodes: [n('a'), n('b', { parent: 'a' })], edges: [{ from: 'a', to: 'b' }] }).edges.length, 0, 'an edge across levels is dropped')
  assert.equal(normalizeAtlas(null), null)
  assert.equal(normalizeAtlas({ nodes: [] }), null)
  assert.equal(normalizeAtlas({ nodes: 'x' }), null)
})

test('an edge to an added node is added, to a removed node removed, unless it says so itself', () => {
  const { edges } = normalizeAtlas({ nodes: [n('a'), n('b', { status: 'added' }), n('c', { status: 'removed' }), n('d')], edges: [{ from: 'a', to: 'b' }, { from: 'a', to: 'c' }, { from: 'a', to: 'd' }, { from: 'd', to: 'b', status: 'same' }] })
  assert.deepEqual(edges.map((e) => e.status), ['added', 'removed', 'same', 'same'])
})

test('a card shows the head picture, a removed one the base picture; only a changed node with two pictures compares', () => {
  const { nodes } = normalizeAtlas({ nodes: [n('a', { status: 'removed', before: 'b.png' }), n('b', { status: 'changed', before: 'b.png', after: 'a.png' }), n('c', { status: 'same', after: 'a.png' }), n('d', { status: 'changed', before: 'a.png', after: 'a.png' })] })
  assert.deepEqual(nodes.map(shownPicture), ['b.png', 'a.png', 'a.png', 'a.png'])
  assert.deepEqual(nodes.map(comparable).map(Boolean), [false, true, false, false])
})

test('the layout is the same every time, nodes never overlap, and every edge ends at its nodes', () => {
  const atlas = normalizeAtlas({
    nodes: ['a', 'b', 'c', 'd', 'e', 'f', 'g'].map((id) => n(id)),
    edges: [['a', 'b'], ['a', 'c'], ['a', 'd'], ['b', 'e'], ['c', 'e'], ['d', 'f'], ['e', 'g'], ['f', 'g'], ['g', 'a']].map(([from, to]) => ({ from, to, label: 'Open the thing' })),
  })
  const first = layoutLevel(dagre, atlas.nodes, atlas.edges)
  assert.deepEqual(layoutLevel(dagre, atlas.nodes, atlas.edges), first)
  const boxes = Object.values(first.nodes)
  for (const [i, p] of boxes.entries()) {
    assert.ok(p.x >= 0 && p.y >= 0 && p.x + NODE_W <= first.width && p.y + NODE_H <= first.height, 'inside the stage')
    for (const q of boxes.slice(i + 1)) assert.ok(p.x + NODE_W <= q.x || q.x + NODE_W <= p.x || p.y + NODE_H <= q.y || q.y + NODE_H <= p.y, 'no overlap')
  }
  assert.equal(first.edges.length, 9)
  assert.ok(first.edges.every((e) => e.points.length >= 2 && e.labelAt))
})

test('two edges between the same nodes are both drawn, and a level of one node has a size', () => {
  const two = normalizeAtlas({ nodes: [n('a'), n('b')], edges: [{ from: 'a', to: 'b', label: 'one' }, { from: 'a', to: 'b', label: 'two' }] })
  assert.equal(layoutLevel(dagre, two.nodes, two.edges).edges.length, 2)
  const one = layoutLevel(dagre, [n('a', { children: [] })], [])
  assert.ok(one.width >= NODE_W && one.height >= NODE_H)
})

test('an edge path ends in an arrowhead at its last point', () => {
  const { d, head } = edgePath([{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 50, y: 40 }])
  assert.match(d, /^M0 0 L.* Q50 0 .* L50 40$/)
  assert.equal(head.split(' ')[0], '50.0,40.0')
  assert.equal(edgePath([{ x: 1, y: 1 }]).d, '')
})

test('edge labels wrap to two short lines', () => {
  assert.deepEqual(wrapLabel('Send a group booking ask'), ['Send a group', 'booking ask'])
  assert.deepEqual(wrapLabel('Pairing guide'), ['Pairing guide'])
  assert.equal(wrapLabel('x'.repeat(60)).length <= 2, true)
})

const png = (name, width, height, noise = false) => {
  const file = join(dir, name)
  mkdirSync(dir, { recursive: true })
  return (noise
    ? sharp(randomBytes(width * height * 3), { raw: { width, height, channels: 3 } })
    : sharp({ create: { width, height, channels: 3, background: { r: 30, g: 90, b: 160 } } })).png().toFile(file).then(() => name)
}

test('pictures are embedded as small WebP data URIs: a card is the top of the page, the panel the whole page; no file is left in the page by address', async () => {
  const tall = await png('tall.png', 1440, 6000)
  writeFileSync(join(dir, 'ui-atlas.json'), JSON.stringify({ nodes: [n('a', { after: tall }), n('b', { status: 'added', after: tall }), n('c', { after: 'missing.png' })] }))
  const warnings = []
  const atlas = await prepareAtlas(dir, warnings)
  assert.match(atlas.nodes[0].thumb, /^data:image\/webp;base64,/)
  const thumb = await sharp(Buffer.from(atlas.nodes[0].thumb.split(',')[1], 'base64')).metadata()
  assert.equal(thumb.width, 352)
  assert.ok(thumb.height <= 352 * (112 / 176) + 1, 'the top of the page only')
  const full = await sharp(Buffer.from(atlas.images['b|after'].split(',')[1], 'base64')).metadata()
  assert.equal(full.width, 640)
  assert.ok(full.height > 2000, 'the whole page')
  assert.ok(Math.abs(full.width / full.height - 1440 / 6000) < 0.01)
  const narrower = await sharp(Buffer.from(atlas.images['a|after'].split(',')[1], 'base64')).metadata()
  assert.ok(narrower.width < full.width, 'an unchanged screen is kept smaller than a changed one')
  assert.equal(atlas.nodes[2].thumb, undefined)
  assert.deepEqual(warnings, ['atlas picture missing.png is not in ' + dir + '; the card has no picture'])
  assert.doesNotMatch(atlasPart(atlas, 0), /atlas\/|\.png/)
})

test('the pictures of a page stay under the budget: the panel pictures narrow until they fit', async () => {
  const noise = await png('noise.png', 900, 2400, true)
  const nodes = Array.from({ length: 8 }, (_, i) => n(`s${i}`, { status: 'added', after: noise }))
  writeFileSync(join(dir, 'ui-atlas.json'), JSON.stringify({ nodes }))
  const size = (a) => Object.values(a.images).reduce((t, v) => t + v.length, 0) + a.nodes.reduce((t, x) => t + (x.thumb?.length ?? 0), 0)
  const roomy = await prepareAtlas(dir, [], { budget: 1 << 30 })
  const budget = Math.round(size(roomy) * 0.55)
  const warnings = []
  const tight = await prepareAtlas(dir, warnings, { budget })
  assert.ok(size(tight) <= budget, `${size(tight)} <= ${budget}`)
  assert.deepEqual(warnings, [])
  const impossible = []
  await prepareAtlas(dir, impossible, { budget: 1000 })
  assert.match(impossible.join(), /over its/)
})

test('no ui-atlas.json, or one that is not JSON, gives no atlas and never throws', async () => {
  const empty = mkdtempSync(join(tmpdir(), 'ui-atlas-empty-'))
  assert.equal(await prepareAtlas(empty, []), null)
  writeFileSync(join(empty, 'ui-atlas.json'), '{nope')
  const warnings = []
  assert.equal(await prepareAtlas(empty, warnings), null)
  assert.match(warnings[0], /not JSON/)
  rmSync(empty, { recursive: true })
})

test('the page part has one card per drawn node, a level per node with more than one child, and escapes labels', () => {
  const atlas = normalizeAtlas({ nodes: [n('s', { label: '<b>"x"</b>' }), n('a', { parent: 's' }), n('b', { parent: 's' }), n('t'), n('only', { parent: 't' })], edges: [{ from: 'a', to: 'b', label: '<i>go</i>' }] })
  atlas.layouts = layoutAtlas(dagre, atlas)
  const html = atlasPart(atlas, 3)
  assert.equal((html.match(/data-ua-level="/g) ?? []).length, 2, 'the app flow and the deep dive of s; t has one child')
  assert.equal((html.match(/data-ua-node="/g) ?? []).length, 4, 's and t, then a and b')
  assert.doesNotMatch(html.replace(/<script\b[\s\S]*?<\/script>/g, ''), /<b>|<i>go/, 'labels are escaped (the JSON in a script is not markup)')
  assert.match(html, /3 UI hunks, see the screens/)
  assert.equal(atlasPart(null, 0), '')
})
