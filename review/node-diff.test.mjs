// The node-to-diff map (review/node-diff.mjs) on a real git diff: hunks parsed from added, deleted, renamed, binary and UI files, claimed
// by nodes (twice, by none, in part), and every non-UI hunk no node claims counted in Other changes.

import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { after, before, test } from 'node:test'

import { uiConfigOf, uiGlob } from '../ui/references.mjs'
import { claim, parseDiff, parseNodeMap, prDiff, unitsOf } from './node-diff.mjs'

const lines = (n, word) => Array.from({ length: n }, (_, i) => `${word} ${i + 1}`).join('\n') + '\n'
let repo
let units
let base
let head

const git = (...args) => execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8', env: { ...process.env, GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@t', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@t' } }).trim()
const put = (file, text) => {
  mkdirSync(dirname(join(repo, file)), { recursive: true })
  writeFileSync(join(repo, file), text)
}

before(() => {
  repo = mkdtempSync(join(tmpdir(), 'node-diff-'))
  git('init', '-q', '-b', 'main')
  put('src/a.ts', lines(60, 'a'))
  put('src/gone.ts', lines(5, 'gone'))
  put('src/old-name.ts', lines(30, 'moved'))
  put('web/src/App.tsx', lines(10, 'ui'))
  put('ship.json', JSON.stringify({ ui: { globs: ['web/src/**/*.tsx'] } }))
  git('add', '-A')
  git('commit', '-qm', 'base')
  base = git('rev-parse', 'HEAD')
  // a.ts: two hunks far apart (lines 5 and 50); gone.ts deleted; old-name.ts renamed unchanged; a new file; a binary; a UI change.
  put('src/a.ts', lines(60, 'a').replace('a 5\n', 'a five\n').replace('a 50\n', 'a fifty\n'))
  rmSync(join(repo, 'src/gone.ts'))
  git('mv', 'src/old-name.ts', 'src/new-name.ts')
  put('src/added.ts', lines(3, 'new'))
  writeFileSync(join(repo, 'logo.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47, 0, 1, 2, 0, 255]))
  put('web/src/App.tsx', lines(10, 'ui').replace('ui 3\n', 'ui three\n'))
  git('add', '-A')
  git('commit', '-qm', 'head')
  head = git('rev-parse', 'HEAD')
  units = unitsOf(parseDiff(prDiff(repo, base, head)))
})

after(() => rmSync(repo, { recursive: true, force: true }))

const unit = (path, at) => units.find((u) => u.path === path && (at === undefined || (u.span && u.span[0] <= at && at <= u.span[1])))

test('hunks are parsed per file with their changed lines, a deleted file on its old side', () => {
  assert.deepEqual(units.filter((u) => u.path === 'src/a.ts').map((u) => u.span), [[5, 5], [50, 50]])
  const gone = unit('src/gone.ts')
  assert.equal(gone.status, 'D')
  assert.deepEqual(gone.oldSpan, [1, 5])
  assert.match(gone.label, /deleted/)
  assert.equal(unit('src/added.ts').status, 'A')
})

test('a pure rename and a binary file are one unit each, with no lines', () => {
  const moved = unit('src/new-name.ts')
  assert.equal(moved.kind, 'file')
  assert.equal(moved.status, 'R')
  assert.equal(moved.oldPath, 'src/old-name.ts')
  assert.equal(moved.why, 'pure rename')
  const logo = unit('logo.png')
  assert.equal(logo.kind, 'file')
  assert.equal(logo.why, 'binary')
})

test('a hunk claimed twice counts once; a file claimed in part leaves its other hunk to Other changes', () => {
  const map = parseNodeMap('first: src/a.ts:1-10\nsecond: src/a.ts:5 # the same hunk again\n')
  const result = claim(units, Object.entries(map).map(([node, claims]) => ({ key: node, claims })))
  const five = unit('src/a.ts', 5).id
  const fifty = unit('src/a.ts', 50).id
  assert.deepEqual(result.byNode.first, [five])
  assert.deepEqual(result.byNode.second, [five])
  assert.ok(result.other.includes(fifty))
  assert.equal(result.counts.claimed, 1)
  assert.equal(result.counts.claimed + result.counts.other, result.counts.nonUi)
})

test('a hunk no node claims goes to Other changes, so every non-UI hunk is reachable', () => {
  const result = claim(units, [])
  assert.equal(result.other.length, units.length)
  assert.deepEqual(result.counts, { total: units.length, nonUi: units.length, claimed: 0, other: units.length, ui: 0 })
})

test('a deleted file, a rename (by its old path) and a binary are claimed by path or glob', () => {
  const map = parseNodeMap('gone: src/gone.ts\nmove: src/old-name.ts\nart: *.png\nall: src/**\n')
  const result = claim(units, Object.entries(map).map(([node, claims]) => ({ key: node, claims })))
  assert.deepEqual(result.byNode.gone, [unit('src/gone.ts').id])
  assert.deepEqual(result.byNode.move, [unit('src/new-name.ts').id])
  assert.deepEqual(result.byNode.art, [unit('logo.png').id])
  assert.equal(result.byNode.all.length, 5)
})

test('a range on a deleted file reads the base lines', () => {
  const map = parseNodeMap('gone: src/gone.ts:2-3\nmiss: src/gone.ts:9-12\n')
  const result = claim(units, Object.entries(map).map(([node, claims]) => ({ key: node, claims })))
  assert.deepEqual(result.byNode.gone, [unit('src/gone.ts').id])
  assert.deepEqual(result.byNode.miss, [])
})

test('UI hunks (the project ship.json ui globs, ui/references.mjs) are counted apart, never claimed or in Other changes', () => {
  const ui = uiConfigOf({ globs: ['web/src/**/*.tsx'] })
  const map = parseNodeMap('web: web/src/App.tsx\n')
  const result = claim(units, [{ key: 'web', claims: map.web }], (path) => Boolean(uiGlob(path, ui)))
  const app = unit('web/src/App.tsx').id
  assert.deepEqual(result.ui, [app])
  assert.deepEqual(result.byNode.web, [])
  assert.ok(!result.other.includes(app))
  assert.equal(result.counts.ui, 1)
  assert.equal(result.counts.nonUi, units.length - 1)
})
