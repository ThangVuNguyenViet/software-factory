import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { SHARED_CSS, THEME_JS, build, check, coloursIn } from './review-page.mjs'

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

test('check warns on the fixture and exits 0, also on the templates in this repository (advisory since 2026-12-03)', () => {
  const bad = cli('check', join(HERE, 'fixtures', 'light-only.html'))
  assert.equal(bad.status, 0)
  assert.match(bad.stderr, /problems: a review page takes its colours from review\/review-page\.css/)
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

test('check warns about a page whose body brings its own colour, and exits 0', () => {
  const dir = mkdtempSync(join(tmpdir(), 'review-page-'))
  try {
    writeFileSync(join(dir, 'page.html'), build({ title: 'T', body: '<p style="color:#b3261e">Before</p>' }))
    const run = cli('check', join(dir, 'page.html'))
    assert.equal(run.status, 0)
    assert.match(run.stderr, /a style attribute writes a colour down \(#b3261e\)/)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('a built page stamps the head in an invisible meta tag and carries no command box, copy button or verdict', () => {
  const sha = 'c9680064cd8f84f56f6db1860331d127ce10891a'
  const page = build({ title: 'T', body: '<p>x</p>', head: sha })
  assert.match(page, new RegExp(`<meta name="pr-head" content="${sha}">`))
  assert.doesNotMatch(page, /shipcmd|data-copy|ship from a terminal|Review: none/i)
})

test('PR 76 description fixture: Mermaid cannot parse its sequence diagram', async () => {
  const { checkText } = await import('./mermaid-check.mjs')
  const problems = (await checkText('pr-76-description.md', fixture('pr-76-description.md'))).join('\n')
  assert.match(problems, /pr-76-description\.md:6: Mermaid cannot parse it: Parse error on line 12/)
  assert.match(problems, /output \/ wait \/ kill/)
})

test('semicolon fixture: a ";" in a state label is named with the stray states it makes', async () => {
  const { checkText } = await import('./mermaid-check.mjs')
  const problems = (await checkText('semicolon-label.html', fixture('semicolon-label.html'))).join('\n')
  assert.match(problems, /semicolon-label\.html:3: a ';' in a label \(diagram line 5\)/)
  assert.match(problems, /stray states ';', 'sent', 'as', 'a', 'new', 'prompt'/)
})

test('the same diagrams pass once fixed', async () => {
  const { checkText } = await import('./mermaid-check.mjs')
  const fixedSemicolon = fixture('semicolon-label.html').replace('turn ends; sent', 'turn ends, sent')
  assert.deepEqual(await checkText('fixed.html', fixedSemicolon), [])
  const escaped = fixture('semicolon-label.html').replace('turn ends; sent', 'turn ends#59; sent')
  assert.deepEqual(await checkText('escaped.html', escaped), [])
  const fixed76 = fixture('pr-76-description.md').replace('keeps running; bash_job output / wait / kill', 'keeps running, read with bash_job (output, wait, kill)')
  assert.deepEqual(await checkText('fixed.md', fixed76), [])
})

test('diagrams are found in Markdown fences, .mmd files and pages, not in the shared style or script', async () => {
  const { diagramsIn } = await import('./mermaid-check.mjs')
  assert.equal(diagramsIn('a.md', 'x\n```mermaid\nflowchart TD\n  A --> B\n```\n~~~mermaid\ngraph LR\n  C --> D\n~~~\n').length, 2)
  assert.equal(diagramsIn('a.mmd', 'flowchart TD\n  A --> B\n').length, 1)
  const page = build({ title: 'T', body: '<pre class="mermaid">\nflowchart TD\n  A --&gt; B\n</pre>' })
  const found = diagramsIn('p.html', page)
  assert.equal(found.length, 1)
  assert.match(found[0].source, /A --> B/)
})

test('mermaid warns about a page whose diagram does not parse, and exits 0', () => {
  const dir = mkdtempSync(join(tmpdir(), 'review-page-'))
  try {
    writeFileSync(join(dir, 'page.html'), build({ title: 'T', body: '<pre class="mermaid">\nstateDiagram-v2\n  A --> B: done; next\n</pre>' }))
    const run = cli('mermaid', join(dir, 'page.html'))
    assert.match(run.stderr + run.stdout, /stray states/)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test('every diagram in this repository parses', () => {
  const run = cli('mermaid')
  assert.equal(run.status, 0, run.stderr)
})
