// Screenshots for the Screens part when the repo has no atlas command of its own: each screen at desktop and phone width, on the
// base build and the head build, compared pixel by pixel, written as DIR/ui-atlas.json for `review-page.mjs review`.
//
//   node shoot.mjs --config screens.json --dir DIR
//
// screens.json:
//   { "head": "http://localhost:5174", "base": "http://localhost:5173",     // base is optional: without it every screen is "added"
//     "widths": { "desktop": 1440, "phone": 390 },                          // optional, these are the defaults
//     "screens": [ { "id": "home", "label": "Home", "path": "/" },
//                  { "id": "settings", "label": "Settings", "path": "/settings", "click": ["text=Billing"] } ],
//     "links": [ ["home", "settings", "Settings"] ] }                       // optional: the app flow between screens
//
// A screen's phone shot is a child state of its desktop node, so the page shows the desktop flow with the phone picture one click in.

import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { createRequire } from 'node:module'
import sharp from 'sharp'

const require = createRequire(import.meta.url)

function arg(args, name) {
  const at = args.indexOf(name)
  return at === -1 ? undefined : args[at + 1]
}

async function browser() {
  try {
    return await require('playwright').chromium.launch()
  } catch {
    const { chromium } = await import('playwright-core')
    return chromium.launch({ executablePath: process.env.CHROME_PATH ?? '/opt/pw-browsers/chromium', args: ['--headless', '--no-sandbox'] })
  }
}

async function shot(page, url, screen, file) {
  const response = await page.goto(url, { waitUntil: 'networkidle' }).catch(() => null)
  if (!response || response.status() >= 400) return false
  for (const selector of screen.click ?? []) await page.click(selector)
  await page.waitForTimeout(screen.waitMs ?? 300)
  await page.screenshot({ path: file, fullPage: true })
  return true
}

export async function samePixels(a, b) {
  const [x, y] = await Promise.all([a, b].map((file) => sharp(file).raw().toBuffer({ resolveWithObject: true })))
  return x.info.width === y.info.width && x.info.height === y.info.height && x.data.equals(y.data)
}

export function status(before, after, same) {
  if (before && after) return same ? 'same' : 'changed'
  return after ? 'added' : 'removed'
}

async function main(args) {
  const config = JSON.parse(readFileSync(arg(args, '--config'), 'utf8'))
  const dir = resolve(arg(args, '--dir'))
  mkdirSync(join(dir, 'atlas'), { recursive: true })
  const widths = config.widths ?? { desktop: 1440, phone: 390 }
  const chrome = await browser()
  const nodes = []
  for (const screen of config.screens) {
    for (const [view, width] of Object.entries(widths)) {
      const page = await chrome.newPage({ viewport: { width, height: 900 } })
      const files = {}
      for (const side of ['before', 'after']) {
        const root = side === 'before' ? config.base : config.head
        const file = `atlas/${screen.id}-${view}.${side}.png`
        if (root && (await shot(page, new URL(screen.path, root).href, screen, join(dir, file)))) files[side] = file
      }
      await page.close()
      const same = files.before && files.after && (await samePixels(join(dir, files.before), join(dir, files.after)))
      const top = view === Object.keys(widths)[0]
      nodes.push({
        id: top ? `screen:${screen.id}` : `state:${screen.id}#${view}`,
        parent: top ? null : `screen:${screen.id}`,
        kind: top ? 'screen' : 'state',
        label: top ? screen.label : `${screen.label} (${view})`,
        detail: `${screen.path} at ${width}px`,
        status: status(files.before, files.after, same),
        ...files,
      })
    }
  }
  await chrome.close()
  const edges = (config.links ?? []).map(([from, to, label]) => ({ from: `screen:${from}`, to: `screen:${to}`, label, kind: 'link' }))
  writeFileSync(join(dir, 'ui-atlas.json'), JSON.stringify({ nodes, edges }, null, 2))
  const counts = nodes.reduce((all, node) => ({ ...all, [node.status]: (all[node.status] ?? 0) + 1 }), {})
  console.log(`ui-atlas.json: ${nodes.length} pictures`, counts)
}

if (process.argv[1] && resolve(process.argv[1]) === resolve(new URL(import.meta.url).pathname)) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
}
