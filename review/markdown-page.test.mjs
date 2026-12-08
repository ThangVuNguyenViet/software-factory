// The shared page builder (review/markdown-page.mjs) and the pages bin/ship review-page builds, as a reader sees them in headless Chrome:
// every Mermaid diagram sits in its own zoomable box and fits it (a state diagram included: standalone-26's sample blew it up until
// only the start dot showed), pictures open at full size on a tap, the page carries no Claude-artifact traces, and the browser
// reports no errors.

import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { after, before, test } from 'node:test'
import { fileURLToPath } from 'node:url'

import { drawWithArchify, markdownPage, renderMarkdown, writeMarkdownPage } from './markdown-page.mjs'
import { inside, inspectPage, withBrowser } from './page-browser.mjs'
import { build, check } from './review-page.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = join(HERE, '..')
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAgAAAAGCAIAAABxZ0isAAAAEklEQVR4nGNgYGD4z8DAwMDAAAAOAAHL0DbyAAAAAElFTkSuQmCC', 'base64')

const FLOW = `flowchart LR
  A[Worker] --> B[capture] --> C[page] --> D[PR draft]
  D --> E[gate queue] --> F{passed?}
  F -->|yes| G[ship/reviewed]
  F -->|no| H[fix]`
const STATES = `stateDiagram-v2
  [*] --> Draft
  Draft --> PageReady: page built
  PageReady --> Gated: gate passed
  PageReady --> Draft: gate failed
  Gated --> Merged: owner presses Merge
  Gated --> Draft: changes requested
  Merged --> [*]`
const NOTE = `# Ship review flow

The flow, then the PR's states, then the screen.

\`\`\`mermaid
${FLOW}
\`\`\`

\`\`\`mermaid
${STATES}
\`\`\`

![Browser panel](shots/panel.png)
`

let dir
let browser
let release
let noBrowser
before(async () => {
  dir = mkdtempSync(join(tmpdir(), 'markdown-page-'))
  execFileSync('mkdir', ['-p', join(dir, 'shots')])
  writeFileSync(join(dir, 'shots', 'panel.png'), PNG)
  // One Chrome for the file; withBrowser closes it when `release` resolves.
  // With no Chrome that launches, the tests that need one skip with the reason; they must never wait for it.
  await new Promise((ready) => {
    withBrowser((b) => {
      browser = b
      ready()
      return new Promise((done) => { release = done })
    }).catch((error) => {
      noBrowser = error.message.split('\n')[0]
      ready()
    })
  })
})
after(() => release?.())

const fits = (diagram) => diagram.drawn && inside(diagram.drawn, diagram.box)

test('the CLI turns a note with a flowchart, a state diagram and a picture into one page with the picture beside it', () => {
  const out = join(dir, 'out', 'page.html')
  writeFileSync(join(dir, 'note.md'), NOTE)
  const printed = execFileSync('node', [join(HERE, 'markdown-page.mjs'), '--in', join(dir, 'note.md'), '--out', out], { encoding: 'utf8' })
  assert.match(printed, /Ship review flow, 1 picture in page-files\//)
  const html = readFileSync(out, 'utf8')
  const main = html.match(/<main>([\s\S]*)<\/main>/)[1]
  assert.equal((main.match(/<pre class="mermaid">/g) ?? []).length, 2)
  assert.match(html, /<img src="page-files\/panel\.png" alt="Browser panel"/)
  assert.ok(existsSync(join(dir, 'out', 'page-files', 'panel.png')))
  assert.deepEqual(check('page.html', html), [], 'the page takes its colours from the theme')
  // bin/ship review-page offers the same builder.
  const again = join(dir, 'again.html')
  execFileSync(join(ROOT, 'libexec', 'review-page'), ['markdown', '--in', join(dir, 'note.md'), '--out', again])
  assert.equal(readFileSync(again, 'utf8'), html.replace('page-files/', 'again-files/'))
})

test('the CLI warns about a diagram Mermaid cannot parse and writes the page anyway (advisory since 2026-12-03)', () => {
  writeFileSync(join(dir, 'broken.md'), '# Broken\n\n```mermaid\nstateDiagram-v2\n  A --> B: turn ends; sent as a new prompt\n```\n')
  const run = spawnSync('node', [join(HERE, 'markdown-page.mjs'), '--in', join(dir, 'broken.md'), '--out', join(dir, 'broken.html')], { encoding: 'utf8' })
  assert.equal(run.status, 0)
  assert.match(run.stderr, /stray states/)
  assert.equal(existsSync(join(dir, 'broken.html')), true)
})

test('Markdown renders headings, lists, tables, quotes, code and links, and escapes HTML', () => {
  const { title, body } = renderMarkdown(
    '# Title\n\nText with **bold**, *it*, `a<b>` and [a link](https://example.com) and <script>x</script>.\n\n- one\n  - nested\n- two\n\n1. first\n2. second\n\n| a | b |\n|---|--:|\n| 1 | 2 |\n\n> quoted\n\n```js\nconst x = 1 < 2\n```\n',
  )
  assert.equal(title, 'Title')
  assert.match(body, /<strong>bold<\/strong>, <em>it<\/em>, <code>a&lt;b&gt;<\/code> and <a href="https:\/\/example.com">a link<\/a> and &lt;script&gt;x&lt;\/script&gt;/)
  assert.match(body, /<ul><li>one<ul><li>nested<\/li><\/ul><\/li>\n<li>two<\/li><\/ul>/)
  assert.match(body, /<ol><li>first<\/li>\n<li>second<\/li><\/ol>/)
  assert.match(body, /<th>a<\/th><th style="text-align:right">b<\/th>/)
  assert.match(body, /<blockquote><p>quoted<\/p><\/blockquote>/)
  assert.match(body, /<pre><code class="language-js">const x = 1 &lt; 2<\/code><\/pre>/)
  assert.doesNotMatch(markdownPage({ markdown: '[x](javascript:alert(1))' }), /href="javascript/)
})

test('a picture that does not exist is left out and named', () => {
  const written = writeMarkdownPage({ markdown: '# Shots\n\n![gone](missing.png)\n\n![here](shots/panel.png)\n', out: join(dir, 'missing.html'), base: dir })
  assert.deepEqual(written.missing, ['missing.png'])
  assert.equal(written.images.length, 1)
  assert.doesNotMatch(written.html, /missing\.png/)
})

test('in the browser every diagram sits in a zoomable box it fits, the state diagram included, with no errors and no claude: meta', async (t) => {
  if (!browser) return t.skip(noBrowser)
  const out = join(dir, 'browser.html')
  writeMarkdownPage({ markdown: NOTE, out, base: dir })
  for (const colorScheme of ['light', 'dark']) {
    for (const width of [1100, 420]) {
      const seen = await inspectPage(out, { browser, colorScheme, width })
      assert.deepEqual(seen.errors, [], `${colorScheme} ${width}px`)
      assert.equal(seen.claudeMeta, 0)
      assert.deepEqual(seen.diagrams.map((d) => d.kind), ['flowchart', 'stateDiagram-v2'])
      for (const diagram of seen.diagrams) {
        assert.ok(diagram.zoomable, `${diagram.kind} sits in a zoomable box`)
        assert.ok(!diagram.failed, `${diagram.kind} drew`)
        assert.ok(fits(diagram), `${diagram.kind} fits its box at ${width}px: ${JSON.stringify(diagram)}`)
        // Not a speck either: the drawn diagram fills the box along one side.
        assert.ok(diagram.drawn.width >= diagram.box.width * 0.5 || diagram.drawn.height >= diagram.box.height * 0.5, `${diagram.kind} fills its box: ${JSON.stringify(diagram)}`)
      }
      const [image] = seen.images
      assert.ok(image.loaded && image.enlarge, 'the picture loaded and enlarges on a tap')
    }
  }
})

test('the wheel zooms, a drag pans, a double-click fits again, and a tap opens a picture full size', async (t) => {
  if (!browser) return t.skip(noBrowser)
  const out = join(dir, 'interact.html')
  writeMarkdownPage({ markdown: NOTE, out, base: dir })
  const seen = await inspectPage(out, {
    browser,
    act: async (page) => {
      const box = page.locator('.rp-diagram').nth(1)
      const scale = () => box.evaluate((host) => host.rpView.view.s)
      const offset = () => box.evaluate((host) => [host.rpView.view.x, host.rpView.view.y])
      const fitted = await scale()
      await box.scrollIntoViewIfNeeded()
      const rect = await box.boundingBox()
      await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2)
      await page.mouse.wheel(0, -400)
      const zoomed = await scale()
      const before = await offset()
      await page.mouse.down()
      await page.mouse.move(rect.x + rect.width / 2 + 60, rect.y + rect.height / 2 + 30, { steps: 4 })
      await page.mouse.up()
      const panned = await offset()
      await box.dblclick()
      const refit = await scale()
      await page.locator('main img').click()
      const lightbox = await page.evaluate(() => {
        const dialog = document.querySelector('dialog.rp-lightbox')
        return { open: Boolean(dialog?.open), src: dialog?.querySelector('img')?.getAttribute('src') ?? '' }
      })
      return { fitted, zoomed, before, panned, refit, lightbox }
    },
  })
  const { fitted, zoomed, before, panned, refit, lightbox } = seen.acted
  assert.ok(zoomed > fitted * 1.5, `the wheel zoomed in (${fitted} -> ${zoomed})`)
  assert.ok(Math.abs(panned[0] - before[0] - 60) < 2 && Math.abs(panned[1] - before[1] - 30) < 2, `a drag panned (${before} -> ${panned})`)
  assert.ok(Math.abs(refit - fitted) < 1e-6, 'a double-click fits again')
  assert.ok(lightbox.open && /panel\.png$/.test(lightbox.src), 'a tap opens the picture full size')
  assert.deepEqual(seen.errors, [])
})

test('the review page builder gives its pages the same zoomable diagrams', async (t) => {
  if (!browser) return t.skip(noBrowser)
  const out = join(dir, 'review.html')
  writeFileSync(out, build({ title: 'Review', body: `<h1>Review</h1>\n<pre class="mermaid">${STATES}</pre>\n` }))
  const seen = await inspectPage(out, { browser })
  assert.deepEqual(seen.errors, [])
  assert.equal(seen.claudeMeta, 0)
  assert.equal(seen.diagrams.length, 1)
  assert.ok(seen.diagrams[0].zoomable && fits(seen.diagrams[0]), JSON.stringify(seen.diagrams[0]))
})

test('two pictures with one file name get distinct copies', () => {
  // writeMarkdownPage copies a picture named twice from two folders under distinct names.
  execFileSync('mkdir', ['-p', join(dir, 'other')])
  copyFileSync(join(dir, 'shots', 'panel.png'), join(dir, 'other', 'panel.png'))
  const written = writeMarkdownPage({ markdown: '![a](shots/panel.png) ![b](other/panel.png) ![a again](shots/panel.png)', out: join(dir, 'twice.html'), base: dir })
  assert.deepEqual(written.images.map((image) => image.to.split('/').pop()), ['panel.png', 'panel-2.png'])
  assert.match(written.html, /src="twice-files\/panel\.png"[\s\S]*src="twice-files\/panel-2\.png"[\s\S]*src="twice-files\/panel\.png"/)
})

test('with --archify each Mermaid diagram is drawn by archify in a frame titled by its heading, and no Mermaid box is left', () => {
  // libexec/archify_graph.py is the drawer; a fake one shows the swap without archify on the machine.
  const drawer = join(dir, 'drawer.py')
  writeFileSync(drawer, 'import json, sys\ng = json.load(sys.stdin)\nif g["source"].startswith("sequenceDiagram"):\n    sys.exit(1)\nprint("<!doctype html><title>" + g["title"] + "</title>", end="")\n')
  const body = renderMarkdown(`# Note\n\n## The flow\n\n\`\`\`mermaid\n${FLOW}\n\`\`\`\n\n## Calls\n\n\`\`\`mermaid\nsequenceDiagram\n  A->>B: hi\n\`\`\`\n`).body
  const drawn = drawWithArchify(body, drawer)
  assert.match(drawn, /<figure class="archify"><iframe title="The flow" srcdoc="&lt;!doctype html&gt;&lt;title&gt;The flow/)
  assert.equal((drawn.match(/<pre class="mermaid">/g) ?? []).length, 1, 'a diagram the drawer refuses stays as it is')
})
