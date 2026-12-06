// The PR review page (review/pr-page.mjs) from system.md, screens.json and a real git diff: the ```nodes block is read and hidden, the coverage
// numbers come from the diff, and in headless Chrome, with every network request refused, clicking a graph node shows its hunks in the
// panel (an archify node inside its iframe, else the Mermaid box's node). Checked by the DOM, never by a picture of the graph.

import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { after, before, test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'

import { chromePath, withBrowser } from './page-browser.mjs'
import { drawGraph, main, reviewPage, splitSystem } from './pr-page.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const MERMAID_CDN = 'https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/'
const MERMAID_LOCAL = join(HERE, 'node_modules', 'mermaid', 'dist')

const SYSTEM = `# Where the pin is read

The pin moves into recsys.json.

\`\`\`mermaid
flowchart LR
  pin["recsys.json pins the release"]:::changed --> fetch["fetch script"]:::changed
  fetch --> build["build"]:::context
\`\`\`

\`\`\`nodes
pin: recsys.json
fetch: scripts/fetch.mjs:1-3
\`\`\`
`

let dir
let repo
let base
let head
const git = (...args) => execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8', env: { ...process.env, GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@t', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@t' } }).trim()
const put = (file, text) => {
  mkdirSync(dirname(join(repo, file)), { recursive: true })
  writeFileSync(join(repo, file), text)
}

before(() => {
  dir = mkdtempSync(join(tmpdir(), 'pr-page-'))
  repo = join(dir, 'repo')
  mkdirSync(repo)
  git('init', '-q', '-b', 'main')
  put('scripts/fetch.mjs', 'one\ntwo\nthree\n')
  put('notes.txt', 'old note\n')
  put('web/src/App.tsx', 'export const A = 1\n')
  put('ship.json', JSON.stringify({ ui: { globs: ['web/src/**/*.tsx'] } }))
  git('add', '-A')
  git('commit', '-qm', 'base')
  base = git('rev-parse', 'HEAD')
  put('recsys.json', '{"tag": "v0.1.0"}\n')
  put('scripts/fetch.mjs', 'one\nTWO\nthree\n')
  put('notes.txt', 'new note\n')
  put('web/src/App.tsx', 'export const A = 2\n')
  git('add', '-A')
  git('commit', '-qm', 'head')
  head = git('rev-parse', 'HEAD')
  mkdirSync(join(dir, 'review'))
  writeFileSync(join(dir, 'review', 'system.md'), SYSTEM)
})

after(() => rmSync(dir, { recursive: true, force: true }))

test('the nodes block is read with its graph and taken out of the page text', () => {
  const { markdown, graphs } = splitSystem(SYSTEM)
  assert.equal(graphs.length, 1)
  assert.deepEqual(Object.keys(graphs[0].map), ['pin', 'fetch'])
  assert.deepEqual(graphs[0].map.fetch, [{ glob: 'scripts/fetch.mjs', from: 1, to: 3 }])
  assert.equal(graphs[0].nodes.pin, 'recsys.json pins the release')
  assert.doesNotMatch(markdown, /```nodes/)
  assert.match(markdown, /```mermaid/)
})

test('without a diff the page has no panel, only the graphs as drawn', () => {
  const { html, counts } = reviewPage({ system: SYSTEM, draw: () => null })
  assert.equal(counts, null)
  assert.doesNotMatch(html, /id="nd-panel"|```nodes|pin: recsys/)
  assert.match(html, /<pre class="mermaid">/)
})

test('the CLI prints the coverage: the UI hunk counted apart, the unclaimed hunk in Other changes', async () => {
  const out = join(dir, 'plain.html')
  const logged = []
  const log = console.log
  console.log = (line) => logged.push(line)
  try {
    assert.equal(await main(['--dir', join(dir, 'review'), '--git', repo, '--base', base, '--head', head, '--out', out, '--no-archify']), 0)
  } finally {
    console.log = log
  }
  assert.match(logged.join('\n'), /coverage: 3 non-UI hunks, 2 claimed by a node, 1 in Other changes; 1 UI hunks, see the screens \(4 in all\)/)
  const html = readFileSync(out, 'utf8')
  const data = JSON.parse(html.match(/<script type="application\/json" id="nd-data">([\s\S]*?)<\/script>/)[1].replaceAll('<\\/', '</'))
  assert.ok(!Object.values(data.units).some((u) => u.path.startsWith('web/')), 'no UI hunk is carried to the panel')
  assert.deepEqual(data.other.map((id) => data.units[id].path), ['notes.txt'])
})

// The click, in headless Chrome with the network refused (Mermaid's CDN served from review/node_modules for the fallback page only).
async function clickNode(browser, page, colorScheme, clickIn) {
  const context = await browser.newContext({ colorScheme, viewport: { width: 1280, height: 900 } })
  const refused = []
  await context.route(/^https?:/, (route) => {
    const url = route.request().url()
    if (url.startsWith(MERMAID_CDN)) return route.fulfill({ status: 200, contentType: 'text/javascript', body: readFileSync(join(MERMAID_LOCAL, url.slice(MERMAID_CDN.length))) })
    refused.push(url)
    return route.abort()
  })
  const tab = await context.newPage()
  const errors = []
  tab.on('pageerror', (error) => errors.push(error.message))
  await tab.goto(pathToFileURL(page).href)
  const panel = tab.locator('#nd-panel')
  assert.match(await panel.innerText(), /Click a node/)
  await clickIn(tab, 'pin')
  await tab.waitForFunction(() => document.getElementById('nd-panel').dataset.ndShown === 'g0:pin')
  const pin = await panel.innerText()
  assert.match(pin, /recsys\.json pins the release · 1 hunk/)
  assert.match(pin, /added\s+recsys\.json\s+lines 1-1/)
  assert.match(pin, /\+\{"tag": "v0\.1\.0"\}/)
  await clickIn(tab, 'fetch')
  await tab.waitForFunction(() => document.getElementById('nd-panel').dataset.ndShown === 'g0:fetch')
  assert.match(await panel.innerText(), /scripts\/fetch\.mjs\s+lines 2-2[\s\S]*-two[\s\S]*\+TWO/)
  await clickIn(tab, 'fetch')
  await tab.waitForFunction(() => !document.getElementById('nd-panel').dataset.ndShown)
  await tab.locator('[data-nd-node="other"]').click()
  assert.match(await panel.innerText(), /Other changes · 1 hunk[\s\S]*notes\.txt/)
  assert.doesNotMatch(await tab.locator('body').innerText(), /App\.tsx/)
  assert.match(await tab.locator('[data-nd-coverage]').innerText(), /1\s+UI hunks, see the screens/)
  const background = await tab.evaluate(() => getComputedStyle(document.body).backgroundColor)
  await context.close()
  return { background, errors, refused }
}

const chrome = (() => {
  try {
    return chromePath()
  } catch {
    return null
  }
})()
const archify = spawnSync('python3', ['-c', 'import sys; sys.path.insert(0, sys.argv[1]); import archify_graph; sys.exit(0 if archify_graph.find() else 1)', join(HERE, '..', 'libexec')]).status === 0

test('clicking an archify node shows its hunks on the right, offline, in light and dark', { skip: !chrome ? 'no Chrome' : !archify ? 'archify is not installed' : false, timeout: 600_000 }, async () => {
  const { html } = reviewPage({ system: SYSTEM, diff: execFileSync('git', ['-C', repo, 'diff', '-M', '-U3', `${base}..${head}`], { encoding: 'utf8' }), isUi: (p) => p.startsWith('web/'), draw: drawGraph })
  const page = join(dir, 'archify.html')
  writeFileSync(page, html)
  assert.match(html, /<iframe data-nd-frame/)
  const clickIn = async (tab, node) => {
    const frame = tab.frameLocator('iframe[data-nd-frame]').first()
    await frame.locator(`svg g[data-node-id]`).first().waitFor()
    const id = await tab.evaluate((wanted) => Object.entries(JSON.parse(document.getElementById('nd-data').textContent).ids[0]).find(([, m]) => m === wanted)[0], node)
    await frame.locator(`svg g[data-node-id="${id}"]`).click()
  }
  await withBrowser(async (browser) => {
    const light = await clickNode(browser, page, 'light', clickIn)
    const dark = await clickNode(browser, page, 'dark', clickIn)
    assert.notEqual(light.background, dark.background)
    assert.deepEqual([...light.errors, ...dark.errors], [])
    assert.deepEqual([...light.refused, ...dark.refused], [], 'the page asks the network for nothing')
  })
})

test('without archify, a node of the Mermaid box clicks the same way', { skip: !chrome ? 'no Chrome' : !existsSync(MERMAID_LOCAL) ? 'review/node_modules is not installed' : false, timeout: 120_000 }, async () => {
  const { html } = reviewPage({ system: SYSTEM, diff: execFileSync('git', ['-C', repo, 'diff', '-M', '-U3', `${base}..${head}`], { encoding: 'utf8' }), isUi: (p) => p.startsWith('web/'), draw: () => null })
  const page = join(dir, 'mermaid.html')
  writeFileSync(page, html)
  const clickIn = async (tab, node) => {
    const target = tab.locator(`.nd-graph g.node[id*="-${node}-"]`)
    await target.first().waitFor()
    await target.first().click()
  }
  await withBrowser(async (browser) => {
    const light = await clickNode(browser, page, 'light', clickIn)
    assert.deepEqual(light.errors, [])
  })
})

// A sequence diagram: its participants are the nodes, named in the nodes block like a flowchart's.
const SEQUENCE = `# Who builds the page

The fetch script reads the pin.

\`\`\`mermaid
sequenceDiagram
  participant fetch as fetch script
  participant pin as recsys.json pins the release
  fetch->>pin: read the tag
  pin-->>fetch: v0.1.0
\`\`\`

\`\`\`nodes
pin: recsys.json
fetch: scripts/fetch.mjs:1-3
\`\`\`
`

test('a sequence diagram maps its participants to nodes', () => {
  const { graphs } = splitSystem(SEQUENCE)
  assert.deepEqual(graphs[0].nodes, { fetch: 'fetch script', pin: 'recsys.json pins the release' })
})

test('clicking a participant of an archify sequence shows its hunks', { skip: !chrome ? 'no Chrome' : !archify ? 'archify is not installed' : false, timeout: 600_000 }, async () => {
  const { html, warnings } = reviewPage({ system: SEQUENCE, diff: execFileSync('git', ['-C', repo, 'diff', '-M', '-U3', `${base}..${head}`], { encoding: 'utf8' }), isUi: (p) => p.startsWith('web/'), draw: drawGraph })
  assert.deepEqual(warnings, [])
  const page = join(dir, 'archify-sequence.html')
  writeFileSync(page, html)
  const clickIn = async (tab, node) => {
    const frame = tab.frameLocator('iframe[data-nd-frame]').first()
    await frame.locator(`svg g[data-node-id]`).first().waitFor()
    const id = await tab.evaluate((wanted) => Object.entries(JSON.parse(document.getElementById('nd-data').textContent).ids[0]).find(([, m]) => m === wanted)[0], node)
    assert.match(id, /^p\d+$/)
    await frame.locator(`svg g[data-node-id="${id}"]`).click()
  }
  await withBrowser(async (browser) => {
    const light = await clickNode(browser, page, 'light', clickIn)
    assert.deepEqual(light.errors, [])
    assert.deepEqual(light.refused, [])
  })
})

test('without archify, a participant of the Mermaid sequence clicks the same way', { skip: !chrome ? 'no Chrome' : !existsSync(MERMAID_LOCAL) ? 'review/node_modules is not installed' : false, timeout: 120_000 }, async () => {
  const { html } = reviewPage({ system: SEQUENCE, diff: execFileSync('git', ['-C', repo, 'diff', '-M', '-U3', `${base}..${head}`], { encoding: 'utf8' }), isUi: (p) => p.startsWith('web/'), draw: () => null })
  const page = join(dir, 'mermaid-sequence.html')
  writeFileSync(page, html)
  const clickIn = async (tab, node) => {
    // The label is what a reader hits: it lies over the participant's box.
    const target = tab.locator(`.nd-graph g:has(> rect.actor-top[name="${node}"]) > text`)
    await target.waitFor()
    await target.click()
  }
  await withBrowser(async (browser) => {
    const light = await clickNode(browser, page, 'light', clickIn)
    assert.deepEqual(light.errors, [])
  })
})

// The two parts and nothing else (owner, 2026-12-04).
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64')
const diffOf = () => execFileSync('git', ['-C', repo, 'diff', '-M', '-U3', `${base}..${head}`], { encoding: 'utf8' })
const REMOVED = /ship from a terminal|data-copy|class="shipcmd"|Review: none|data-ship-facts|verdict|Approve|Must-Fix|<table|nd-stat/i
const withScreens = () => {
  const shots = join(dir, 'review', 'shots')
  mkdirSync(shots, { recursive: true })
  writeFileSync(join(shots, 'home.before.png'), PNG)
  writeFileSync(join(shots, 'home.after.png'), PNG)
  return { pairs: [{ scenario: 'Home', viewport: 'desktop', before: 'shots/home.before.png', after: 'shots/home.after.png' }], flow: 'flowchart LR\n  home["Home"] --> cart["Cart"]' }
}
// What a reader sees: the page without its stylesheet, theme script and data.
const visible = (html) => html.replace(/<(style|script)\b[\s\S]*?<\/\1>/g, '').replace(/<meta[^>]*>/g, '')
const parts = (html) => [...html.matchAll(/data-part="(\w+)"/g)].map((m) => m[1])

test('no screen captures: the page has the System part only, a title line and the invisible head stamp', () => {
  const { html } = reviewPage({ title: 'Pin the module', pr: '12', head: head, system: SYSTEM, diff: diffOf(), isUi: (p) => p.startsWith('web/'), draw: () => null })
  assert.deepEqual(parts(html), ['system'])
  assert.match(html, new RegExp(`<h1 class="rp-title">#12 Pin the module <code class="sha">${head.slice(0, 9)}</code></h1>`))
  assert.match(html, new RegExp(`<meta name="pr-head" content="${head}">`))
  assert.doesNotMatch(visible(html), REMOVED)
  assert.equal((html.match(/data-nd-coverage/g) ?? []).length, 1, 'one coverage caption')
  assert.match(html, /3 non-UI hunks, 2 claimed by a node, 1 in Other changes, 1 UI hunks, see the screens/)
})

test('with screen captures: Screens comes first, with a slider per scenario and viewport, the UI caption and the flow graph', () => {
  const { html, warnings } = reviewPage({ title: 'T', pr: '12', head, system: SYSTEM, screens: withScreens(), diff: diffOf(), isUi: (p) => p.startsWith('web/'), draw: () => null, dir: join(dir, 'review') })
  assert.deepEqual(parts(html), ['screens', 'system'])
  assert.match(html, /<figure class="rp-compare" data-scenario="Home" data-viewport="desktop">/)
  assert.match(html, /<input type="range"[^>]*aria-label="Drag to compare before and after: Home · desktop"/)
  assert.equal((html.match(/<img src="data:image\/png;base64,[^"]*" class="rp-(?:before|after)"/g) ?? []).length, 2, 'both pictures are inlined')
  assert.match(html, /<p class="nd-coverage small">1 UI hunks, see the screens<\/p>/)
  assert.match(html, /data-screen-flow/)
  assert.doesNotMatch(visible(html), REMOVED)
  assert.deepEqual(warnings.filter((w) => /picture/.test(w)), [])
})

test('a screens.json with no pairs and no flow draws no Screens part', () => {
  const { html } = reviewPage({ title: 'T', system: SYSTEM, screens: { pairs: [], flow: '' }, diff: diffOf(), draw: () => null })
  assert.deepEqual(parts(html), ['system'])
})

test('a change with no graph in system.md still shows a one-node System graph that claims every non-UI file', () => {
  const { html, counts } = reviewPage({ title: 'T', system: '', diff: diffOf(), isUi: (p) => p.startsWith('web/'), draw: () => null })
  assert.deepEqual(parts(html), ['system'])
  assert.match(html, /3 files changed/)
  assert.deepEqual({ nonUi: counts.nonUi, claimed: counts.claimed, other: counts.other }, { nonUi: 3, claimed: 3, other: 0 })
  assert.match(html, /data-nd-node="g0:all"/)
})

test('the System part has a clickable node and the slider moves, in the browser', { skip: !chrome ? 'no Chrome' : false }, async () => {
  const { html } = reviewPage({ title: 'T', head, system: SYSTEM, screens: withScreens(), diff: diffOf(), isUi: (p) => p.startsWith('web/'), draw: () => null, dir: join(dir, 'review') })
  const file = join(dir, 'two-parts.html')
  writeFileSync(file, html)
  await withBrowser(async (browser) => {
    const tab = await (await browser.newContext()).newPage()
    await tab.goto(pathToFileURL(file).href)
    await tab.locator('[data-nd-node="g0:pin"]').click()
    assert.match(await tab.locator('#nd-panel').innerText(), /recsys\.json/)
    await tab.locator('.rp-slider input[type=range]').evaluate((el) => { el.value = '20'; el.dispatchEvent(new Event('input', { bubbles: true })) })
    assert.equal(await tab.locator('.rp-slider').evaluate((el) => el.style.getPropertyValue('--rp-pos')), '20%')
    assert.doesNotMatch(await tab.locator('body').innerText(), /ship from a terminal|Copy/)
  })
})

const RED = {
  slices: [{ test: 'tests/test_calc.py::AddTest::test_adds', file: 'tests/test_calc.py', commit: 'c0ffee1234567890'.padEnd(40, '0'), red: 'AssertionError: 0 != 5', green: 'passes at head' }],
  evidence: [['verification', 'drove checkout with the repo verify skill']],
  no_test: ['UI copy'],
}

test('the Red panel shows each slice: the test, the failing line at its commit, then passing at head, inside the System part', () => {
  const { html } = reviewPage({ system: SYSTEM, red: RED, draw: () => null })
  const system = html.slice(html.indexOf('data-part="system"'))
  assert.match(system, /data-red/)
  assert.match(system, /tests\/test_calc\.py::AddTest::test_adds/)
  assert.match(system, /AssertionError: 0 != 5/)
  assert.match(system, /c0ffee123/)
  assert.match(system, /passes at head/)
  assert.match(system, /drove checkout with the repo verify skill/)
  assert.match(system, /No test: UI copy/)
})

test('a page with no red evidence has no Red panel, and the panel escapes what a test printed', () => {
  assert.doesNotMatch(reviewPage({ system: SYSTEM, draw: () => null }).html, /data-red/)
  const { html } = reviewPage({ system: SYSTEM, red: { slices: [{ test: 'a::b', file: 'a', commit: 'abc', red: '<script>x</script>', green: 'passes at head' }] }, draw: () => null })
  assert.doesNotMatch(html, /<script>x<\/script>/)
})
