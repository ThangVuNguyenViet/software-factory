import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { designDiff, draw, layersOf, parseArgs } from './design-diff.mjs'

const SCRIPT = fileURLToPath(new URL('./design-diff.mjs', import.meta.url))
let scratch, repo, report
const env = { ...process.env, GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@t', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@t' }
const git = (...args) => execFileSync('git', ['-C', repo, ...args], { env, encoding: 'utf8' }).trim()
const write = (file, text) => {
  mkdirSync(join(repo, file, '..'), { recursive: true })
  writeFileSync(join(repo, file), text)
}
const commit = (message) => {
  git('add', '-A')
  git('commit', '-qm', message)
}
const STEPS = (extra = '') => `name: release
nodes:
  - { id: gate, kind: command, title: Gate }
${extra}  - { id: done, kind: end, depends_on: [gate] }
`

beforeEach(() => {
  scratch = mkdtempSync(join(tmpdir(), 'design-diff-test-'))
  repo = join(scratch, 'repo')
  report = join(scratch, 'report')
  mkdirSync(repo)
  git('init', '-q', '-b', 'main')
  write('ship.json', JSON.stringify({
    design: {
      layers: [
        { name: 'Procedures', kind: 'procedure', files: ['*.procedure.yaml'], watch: ['flows/'] },
        { name: 'Broken', kind: 'command', run: 'echo nope >&2; exit 4', watch: ['flows/'] },
        { name: 'Infra', kind: 'procedure', files: ['infra/*.procedure.yaml'], watch: ['infra/'] },
      ],
    },
  }))
  write('flows/release.procedure.yaml', STEPS())
  commit('base')
  git('switch', '-qc', 'work')
  write('flows/release.procedure.yaml', STEPS('  - { id: review, kind: human, title: Review, depends_on: [gate] }\n'))
  commit('head')
})

afterEach(() => rmSync(scratch, { recursive: true, force: true }))

test('designDiff draws each touched layer at base and head, notes the one it cannot read, and removes its checkouts', async () => {
  const done = await designDiff({ repo, base: 'main', report })
  assert.equal(done.drawn, 2)
  const page = readFileSync(join(report, 'design.md'), 'utf8')
  assert.match(page, /^## Design diff/)
  assert.match(page, /### Procedures\n\n1 part added, 1 link added\./)
  assert.match(page, /\["release: Review"\]:::added/)
  assert.match(page, /\["release: Gate"\]:::changed/)
  assert.match(page, /### Broken\n\nNot drawn, because the layer could not be read at base: the layer command exited 4: nope; at head: the layer command exited 4: nope\./)
  assert.match(page, /Not touched by this change: Infra\./)
  const record = JSON.parse(readFileSync(join(report, 'design.json'), 'utf8'))
  assert.equal(record.head, git('rev-parse', 'HEAD'))
  assert.deepEqual(record.layers.map((layer) => [layer.name, layer.shown ?? layer.error]), [['Procedures', 2], ['Broken', 'at base: the layer command exited 4: nope; at head: the layer command exited 4: nope']])
  assert.equal(git('worktree', 'list').split('\n').length, 1)
})

test('designDiff reads another config and head, and says when a layer has no design change', async () => {
  const config = join(scratch, 'other.json')
  writeFileSync(config, JSON.stringify({ design: { layers: [{ name: 'Procedures', kind: 'procedure', files: ['*.procedure.yaml'] }] } }))
  write('flows/notes.txt', 'not a procedure\n')
  commit('notes')
  await designDiff({ repo, base: 'HEAD~1', head: 'HEAD', report, config })
  assert.match(readFileSync(join(report, 'design.md'), 'utf8'), /No design change in: Procedures\./)
})

test('a repository without design layers gets no design diff', async () => {
  write('ship.json', JSON.stringify({ steps: [] }))
  commit('no layers')
  assert.equal(await designDiff({ repo, base: 'main', report }), null)
  assert.deepEqual(layersOf(join(repo, 'missing.json')), [])
  assert.throws(() => layersOf((write('bad.json', '{"design":{"layers":[{"kind":"procedure"}]}}'), join(repo, 'bad.json'))), /needs a name and a kind/)
})

test('draw prints the whole head graph of one layer, for a page such as the plugs and sockets', async () => {
  write('flows/release.procedure.yaml', STEPS('  - { id: uncommitted, kind: command, title: Uncommitted, depends_on: [gate] }\n'))
  const text = await draw(repo, 'Procedures')
  assert.match(text, /\["release: Review"\]:::context/)
  // It reads the commit from a throwaway checkout: neither the uncommitted edit nor any file the extractor writes reaches the repository.
  assert.doesNotMatch(text, /Uncommitted/)
  assert.equal(git('status', '--porcelain'), 'M flows/release.procedure.yaml')
  assert.equal(git('worktree', 'list').split('\n').length, 1)
  await assert.rejects(draw(repo, 'Missing'), /no design layer named Missing/)
})

test('the command line writes design.md and exits 0 even when a layer fails, and 2 on bad usage', () => {
  const ran = spawnSync(process.execPath, [SCRIPT, '--repo', repo, '--base', 'main', '--report', report], { encoding: 'utf8' })
  assert.equal(ran.status, 0, ran.stderr)
  assert.match(ran.stdout, /design.md: 2 layers drawn/)
  assert.equal(spawnSync(process.execPath, [SCRIPT, '--repo'], { encoding: 'utf8' }).status, 2)
  assert.throws(() => parseArgs(['stray']), /unexpected argument/)
})
