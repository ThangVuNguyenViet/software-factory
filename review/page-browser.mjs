// Opens a built page in headless Chrome and measures what the reader sees: each diagram's box and the drawn diagram inside it,
// the pictures, and every browser error. The tests of review/markdown-page.mjs and of the Pi visuals extension use it.
//
//   import { inspectPage } from './page-browser.mjs'
//   const seen = await inspectPage('/abs/page.html')   // { diagrams: [...], images: [...], claudeMeta, errors }
//
// Mermaid's CDN address (review-theme.js) is served from review/node_modules/mermaid, the version the parse check pins, so the
// measurement works offline and draws exactly what the parse check accepted.
// Chrome: $CHROME_PATH, else Google Chrome or Chromium where the system installs them, else Playwright's Chromium.

import { spawnSync } from 'node:child_process'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const CDN = 'https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/'
const LOCAL = join(HERE, 'node_modules', 'mermaid', 'dist')

/** On Linux, the shared libraries a Chrome binary needs and this machine lacks (a Playwright Chromium without its apt packages dies on launch); null when none or not Linux. */
function missingLibraries(path) {
  if (process.platform !== 'linux') return null
  const listed = spawnSync('ldd', [path], { encoding: 'utf8' })
  const missing = (listed.stdout ?? '').split('\n').filter((line) => line.includes('not found'))
  return missing.length ? missing.map((line) => line.trim().split(' ')[0]).join(', ') : null
}

export function chromePath() {
  const candidates = [
    process.env.CHROME_PATH,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  ]
  for (const cache of [join(homedir(), 'Library/Caches/ms-playwright'), join(homedir(), '.cache/ms-playwright')]) {
    if (!existsSync(cache)) continue
    for (const dir of readdirSync(cache).filter((name) => name.startsWith('chromium-')).sort().reverse()) {
      candidates.push(
        join(cache, dir, 'chrome-mac/Chromium.app/Contents/MacOS/Chromium'),
        join(cache, dir, 'chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium'),
        join(cache, dir, 'chrome-linux/chrome'),
        join(cache, dir, 'chrome-linux64/chrome'),
      )
    }
  }
  const found = candidates.find((path) => path && existsSync(path) && !missingLibraries(path))
  if (!found) throw new Error('No Chrome or Chromium found; set CHROME_PATH to one')
  return found
}

/** Launches headless Chrome; `run(browser)` gets a playwright-core Browser and the browser closes after it. */
export async function withBrowser(run) {
  const { chromium } = await import('playwright-core')
  const browser = await chromium.launch({ executablePath: chromePath(), headless: true })
  try {
    return await run(browser)
  } finally {
    await browser.close()
  }
}

/** What a reader sees on the page at `path` (a file path or a URL), in a `width` x `height` window. */
export async function inspectPage(path, { width = 1100, height = 900, colorScheme = 'light', browser, act } = {}) {
  const go = async (b) => {
    const page = await b.newPage({ viewport: { width, height }, colorScheme })
    const errors = []
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
    page.on('console', (message) => {
      if (message.type() === 'error' || (message.type() === 'warning' && /did not draw/.test(message.text()))) errors.push(`${message.type()}: ${message.text()}`)
    })
    page.on('requestfailed', (request) => errors.push(`requestfailed: ${request.url()} ${request.failure()?.errorText ?? ''}`))
    await page.route(`${CDN}**`, (route) => {
      const file = join(LOCAL, route.request().url().slice(CDN.length).split('?')[0])
      if (!existsSync(file)) return route.fulfill({ status: 404, body: 'not in review/node_modules/mermaid' })
      return route.fulfill({ status: 200, contentType: 'text/javascript', body: readFileSync(file) })
    })
    const url = /^[a-z]+:/i.test(path) ? path : pathToFileURL(path).href
    await page.goto(url)
    // review-theme.js marks the page once every diagram is drawn; a page without that marker is ready once each diagram holds an SVG.
    await page.waitForFunction(
      () => document.documentElement.dataset.rpDrawn !== undefined || [...document.querySelectorAll('.rp-diagram, pre.mermaid')].every((host) => host.querySelector('svg')),
      null,
      { timeout: 30_000 },
    )
    await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))
    await page.evaluate(() => Promise.all([...document.images].map((img) => (img.complete ? null : new Promise((done) => { img.onload = img.onerror = done })))))
    const measure = () =>
      page.evaluate(() => {
        const rect = (el) => {
          const r = el.getBoundingClientRect()
          return { x: r.x, y: r.y, width: r.width, height: r.height }
        }
        return {
          claudeMeta: [...document.querySelectorAll('meta')].filter((m) => /^claude:/i.test(m.getAttribute('name') ?? '') || /^claude:/i.test(m.getAttribute('property') ?? '')).length,
          diagrams: [...document.querySelectorAll('.rp-diagram')].map((host) => {
            const svg = host.querySelector('svg')
            const kind = (host.dataset.source.match(/^\s*(\S+)/) ?? [])[1]
            return {
              kind,
              zoomable: host.classList.contains('rp-zoom') && Boolean(host.querySelector('.rp-stage > svg')),
              failed: host.classList.contains('rp-failed'),
              box: rect(host),
              drawn: svg ? rect(svg) : null,
              viewBox: svg ? { width: svg.viewBox.baseVal.width, height: svg.viewBox.baseVal.height } : null,
              transform: host.querySelector('.rp-stage')?.style.transform ?? '',
            }
          }),
          images: [...document.querySelectorAll('main img')].map((img) => ({ src: img.getAttribute('src'), loaded: img.complete && img.naturalWidth > 0, enlarge: img.classList.contains('rp-enlarge') })),
        }
      })
    const seen = await measure()
    const acted = act ? await act(page, seen) : undefined
    await page.close()
    return { ...seen, errors, acted }
  }
  return browser ? go(browser) : withBrowser(go)
}

/** True when `inner` lies inside `outer`, give or take a pixel. */
export const inside = (inner, outer, slack = 1) =>
  inner.x >= outer.x - slack && inner.y >= outer.y - slack && inner.x + inner.width <= outer.x + outer.width + slack && inner.y + inner.height <= outer.y + outer.height + slack
