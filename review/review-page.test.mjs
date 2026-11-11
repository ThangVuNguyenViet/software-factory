import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { SHARED_CSS, THEME_JS, build, check, coloursIn, restyle, restyleMermaid } from './review-page.mjs'

const HERE = fileURLToPath(new URL('.', import.meta.url))
const fixture = (name) => readFileSync(join(HERE, 'fixtures', name), 'utf8')
const cli = (...args) => spawnSync(process.execPath, [join(HERE, 'review-page.mjs'), ...args], { encoding: 'utf8' })

test('the light-only fixture fails, naming every kind of colour it writes down', () => {
  const problems = check('light-only.html', fixture('light-only.html')).join('\n')
  for (const found of ['#1d1d1f', '#fff', '#000', 'rgb(232, 232, 232)', 'color:green', 'background:white', 'hsl(0 70% 40%)', 'fill="#c92a2a"', '#e6f4ea']) {
    assert.ok(problems.includes(found), `expected a problem naming ${found}:\n${problems}`)
  }
  assert.match(problems, /light-only\.html:5: a <style> block/)
  assert.match(problems, /sets up Mermaid itself \(mermaid\.initialize\)/)
  assert.match(problems, /loads Mermaid itself/)
})

test('check exits 1 on the fixture and 0 on the templates in this repository', () => {
  const bad = cli('check', join(HERE, 'fixtures', 'light-only.html'))
  assert.equal(bad.status, 1)
  assert.match(bad.stderr, /colour problems: a review page takes its colours from review\/review-page\.css/)
  const repo = cli('check')
  assert.equal(repo.status, 0, repo.stderr)
})

test('a built page carries the shared stylesheet and theme script and passes', () => {
  const page = build({ title: 'Steering <reaches> Pi', body: fixture('body.html') })
  assert.deepEqual(check('page.html', page), [])
  assert.ok(page.includes(SHARED_CSS.trim()))
  assert.ok(page.includes(THEME_JS.trim()))
  assert.match(page, /<title>Steering &lt;reaches&gt; Pi<\/title>/)
  assert.match(page, /<meta name="color-scheme" content="light dark">/)
})

test('a built page whose shared stylesheet was edited by hand fails', () => {
  const page = build({ title: 'T', body: '<p>x</p>' }).replace('--rp-fb-bg:#ffffff', '--rp-fb-bg:#fafafa')
  assert.match(check('page.html', page).join('\n'), /shared stylesheet differs from review\/review-page\.css/)
})

test('a page with no shared stylesheet fails even when it writes no colour', () => {
  assert.match(check('page.html', '<!doctype html><title>T</title><p>plain</p>').join('\n'), /does not carry review\/review-page\.css/)
})

test('the shared stylesheet takes every colour from AO theme variables, with a fallback for each', () => {
  for (const variable of ['--background', '--foreground', '--muted', '--muted-foreground', '--card', '--border', '--success', '--destructive', '--code', '--link', '--chart-1', '--chart-6', '--font-sans', '--font-mono']) {
    assert.match(SHARED_CSS, new RegExp(`var\\(${variable},`), `${variable} is not used with a fallback`)
  }
  assert.match(SHARED_CSS, /@media \(prefers-color-scheme:dark\)/)
  // No rule outside the :root token blocks names a colour.
  const rules = SHARED_CSS.replace(/\/\*[\s\S]*?\*\//g, '').replace(/:root\{[^}]*\}/g, '').replace(/@media \(prefers-color-scheme:dark\)\{\}/g, '')
  assert.deepEqual(coloursIn(rules), [])
})

test('Mermaid is themed from the variables, redrawn on a scheme change, and never on a white panel', () => {
  assert.match(THEME_JS, /theme: 'base'/)
  assert.match(THEME_JS, /themeVariables/)
  assert.match(THEME_JS, /matchMedia\('\(prefers-color-scheme: dark\)'\)\.addEventListener\('change', draw\)/)
  assert.match(THEME_JS, /MutationObserver\(draw\)/)
  assert.match(SHARED_CSS, /\.rp-diagram,pre\.mermaid\{background:transparent/)
  assert.match(SHARED_CSS, /foreignObject\{overflow:visible\}/)
})

test('restyle turns Mermaid style lines into the shared classes by hue', () => {
  const source = ['flowchart TD', '  A --> B', '  style A fill:#fdecea,stroke:#b3261e', '  style B fill:#e6f4ea,stroke:#1b6e20', '  style C fill:#fff6dd,stroke:#9a6700', '  style D fill:#f2f2f2,stroke:#999', '  linkStyle 0 stroke:#2b8a3e,stroke-width:2px'].join('\n')
  const out = restyleMermaid(source)
  assert.match(out, /class A bad/)
  assert.match(out, /class B good/)
  assert.match(out, /class C warn/)
  assert.match(out, /class D context/)
  assert.match(out, /linkStyle 0 stroke-width:2px/)
  assert.deepEqual(coloursIn(out), [])
})

test('restyle rebuilds a hand-written page so it passes, keeping its words and diagrams', () => {
  const page = restyle(fixture('light-only.html'))
  assert.deepEqual(check('page.html', page), [])
  assert.match(page, /<h1>What changes<\/h1>/)
  assert.match(page, /<pre class="mermaid">\nflowchart LR\n {2}A --> B\n {2}class B good\n<\/pre>/)
  assert.doesNotMatch(page, /startOnLoad: true|mermaid@11\/dist/)
})

test('the explainer renderer writes a page that passes the check', async () => {
  const { renderPage } = await import('../explainer/render-explainer.mjs')
  const page = renderPage(JSON.parse(readFileSync(join(HERE, '..', 'explainer', 'examples', 'sc-4.json'), 'utf8')))
  assert.deepEqual(check('explainer.html', page), [])
})

test('build writes the page and fails when the body brings its own colour', () => {
  const dir = mkdtempSync(join(tmpdir(), 'review-page-'))
  try {
    writeFileSync(join(dir, 'body.html'), '<p style="color:#b3261e">Before</p>')
    const run = cli('build', '--title', 'T', '--body', join(dir, 'body.html'), '--out', join(dir, 'page.html'))
    assert.equal(run.status, 1)
    assert.match(run.stderr, /a style attribute writes a colour down \(#b3261e\)/)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})
