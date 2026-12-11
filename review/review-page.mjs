#!/usr/bin/env node
// Builds review pages that follow the reader's light or dark theme, and fails any page or template that writes colours down.
//
//   node review/review-page.mjs review --dir DIR [--git CHECKOUT] [--base REF] [--head REF] [--out PAGE.html] [--pr N ...]
//       THE review page of a PR (review/pr-page.mjs): two parts, Screens (the UI atlas, screenshots as graph nodes, only with
//       DIR/ui-atlas.json) and System (graphs, and on a click on a node the hunks it covers; every non-UI hunk of base..head is reachable
//       from a node or "Other changes"; UI hunks are only counted).
//   node review/review-page.mjs atlas --dir DIR [--out PAGE.html] [--title T]
//       The UI atlas alone, from DIR/ui-atlas.json, with no PR diff: a grill round's prototype screens (batch-grill-visual).
//   node review/review-page.mjs markdown --in note.md --out page.html [--title T]
//       The same page from Markdown and pictures (review/markdown-page.mjs): ```mermaid fences become zoomable diagrams.
//   node review/review-page.mjs mermaid [FILE ...]
//       Runs every Mermaid diagram in pages, Markdown and .mmd files through Mermaid's parser (see review/mermaid-check.mjs).
//   node review/review-page.mjs pr N
//       The same for the description of PR N, before the PR is marked ready.
//   node review/review-page.mjs check [FILE ...]
//       Warns (exit 0) when a page or template has a colour of its own: a hex colour, rgb()/hsl()/oklch()..., or a named colour
//       in a colour property, in CSS, a style attribute, an SVG paint, a Mermaid source or a script; or when a page sets up
//       Mermaid itself instead of using review-theme.js. With no FILE it checks the page templates and every .html file in this
//       repository (ship.json runs it that way), so a PR cannot add a page that ignores the reader's theme.
//
// review-page.css and review-theme.js are the only files allowed to hold colours. A built page carries them in
// <style data-review-shared> and <script data-review-theme>, which `check` accepts only when they match those files exactly.
// `check` also runs each diagram on the page through Mermaid's parser.

import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
// grill.css is grill-with-ui's stylesheet, the one style of every owner page (owner, 5 Dec 2026). review/grill.css is the copy this
// repo carries; tests/test_one_style.py fails when it differs from the skill's. review-page.css adds layout only.
export const GRILL_CSS = readFileSync(join(HERE, 'grill.css'), 'utf8')
export const SHARED_CSS = GRILL_CSS.trim() + '\n' + readFileSync(join(HERE, 'review-page.css'), 'utf8')
export const THEME_JS = readFileSync(join(HERE, 'review-theme.js'), 'utf8')

// The repository's review page templates that `check` reads with no arguments. review-page.css and review-theme.js are the shared
// source and are not listed. design/graph.mjs is not a page: its Mermaid classDefs go to GitHub's PR description, and
// review-theme.js redraws those classes in the page's theme.
export const TEMPLATES = ['explainer/explainer.css', 'explainer/render-explainer.mjs', 'review/review-page.mjs', 'review/markdown-page.mjs']

/** The templates, and every HTML page committed to the repository except the dated handoffs and reviews in docs/, test fixtures, plugin panels, the fixtures that show what the check fails and the reference examples a skill ships (a skill's references folder). */
export function defaultFiles(root = ROOT) {
  let pages = []
  try {
    pages = execFileSync('git', ['ls-files', '-co', '--exclude-standard', '*.html', '*.htm'], { cwd: root, encoding: 'utf8' }).split('\n')
  } catch (err) {
    // never silent: a missing import here once made the check read only the templates for weeks (sf issue 614)
    console.error(`review-page check: could not list the repository's pages (${err.message}); checking the templates only`)
    pages = []
  }
  return [...TEMPLATES, ...pages.filter((file) => file && !file.startsWith('review/fixtures/') && !file.includes('/references/') && !['docs/', 'tests/fixtures/', 'plugins/'].some((folder) => file.startsWith(folder)) && file !== 'explainer/panel.html')].map((file) => join(root, file))
}

const NAMED = [
  'aliceblue', 'antiquewhite', 'aqua', 'aquamarine', 'azure', 'beige', 'bisque', 'black', 'blanchedalmond', 'blue', 'blueviolet', 'brown',
  'burlywood', 'cadetblue', 'chartreuse', 'chocolate', 'coral', 'cornflowerblue', 'cornsilk', 'crimson', 'cyan', 'darkblue', 'darkcyan',
  'darkgoldenrod', 'darkgray', 'darkgreen', 'darkgrey', 'darkkhaki', 'darkmagenta', 'darkolivegreen', 'darkorange', 'darkorchid', 'darkred',
  'darksalmon', 'darkseagreen', 'darkslateblue', 'darkslategray', 'darkslategrey', 'darkturquoise', 'darkviolet', 'deeppink', 'deepskyblue',
  'dimgray', 'dimgrey', 'dodgerblue', 'firebrick', 'floralwhite', 'forestgreen', 'fuchsia', 'gainsboro', 'ghostwhite', 'gold', 'goldenrod',
  'gray', 'green', 'greenyellow', 'grey', 'honeydew', 'hotpink', 'indianred', 'indigo', 'ivory', 'khaki', 'lavender', 'lavenderblush',
  'lawngreen', 'lemonchiffon', 'lightblue', 'lightcoral', 'lightcyan', 'lightgoldenrodyellow', 'lightgray', 'lightgreen', 'lightgrey',
  'lightpink', 'lightsalmon', 'lightseagreen', 'lightskyblue', 'lightslategray', 'lightslategrey', 'lightsteelblue', 'lightyellow', 'lime',
  'limegreen', 'linen', 'magenta', 'maroon', 'mediumaquamarine', 'mediumblue', 'mediumorchid', 'mediumpurple', 'mediumseagreen',
  'mediumslateblue', 'mediumspringgreen', 'mediumturquoise', 'mediumvioletred', 'midnightblue', 'mintcream', 'mistyrose', 'moccasin',
  'navajowhite', 'navy', 'oldlace', 'olive', 'olivedrab', 'orange', 'orangered', 'orchid', 'palegoldenrod', 'palegreen', 'paleturquoise',
  'palevioletred', 'papayawhip', 'peachpuff', 'peru', 'pink', 'plum', 'powderblue', 'purple', 'rebeccapurple', 'red', 'rosybrown',
  'royalblue', 'saddlebrown', 'salmon', 'sandybrown', 'seagreen', 'seashell', 'sienna', 'silver', 'skyblue', 'slateblue', 'slategray',
  'slategrey', 'snow', 'springgreen', 'steelblue', 'tan', 'teal', 'thistle', 'tomato', 'turquoise', 'violet', 'wheat', 'white', 'whitesmoke',
  'yellow', 'yellowgreen',
]
const HEX = /(?<![&\w])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])/g
const FUNCTION = /\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(\s*[-+.\d][^)]*\)/g
const COLOUR_PROPERTY = '(?:color|background(?:-color)?|fill|stroke|border(?:-(?:top|right|bottom|left|block|inline))?(?:-color)?|outline(?:-color)?|box-shadow|text-shadow|text-decoration-color|caret-color|accent-color|column-rule(?:-color)?|stop-color|flood-color|lighting-color)'
const NAMED_IN_PROPERTY = new RegExp(`(?<![\\w-])${COLOUR_PROPERTY}\\s*[:=]\\s*["']?[^;"'{}\\n]*?(?<![\\w-])(${NAMED.join('|')})(?![\\w-])`, 'gi')
const MERMAID_THEME = /\b(?:mermaid\.initialize|mermaid\.run|mermaid\.init)\b|['"]?theme['"]?\s*:\s*['"](?:default|dark|neutral|forest)['"]/g

const lineOf = (text, at) => text.slice(0, at).split('\n').length

/** Every colour written down in `text`, as { line, found }; `offset` is the text's line in its file, less one. */
export function coloursIn(text, offset = 0) {
  const found = []
  for (const pattern of [HEX, FUNCTION, NAMED_IN_PROPERTY]) {
    for (const match of text.matchAll(pattern)) {
      if (pattern === HEX && /(?:href=["']?|url\(\s*)$/.test(text.slice(Math.max(0, match.index - 8), match.index))) continue
      found.push({ line: offset + lineOf(text, match.index), found: (pattern === NAMED_IN_PROPERTY ? match[0].trim() : match[0]).slice(0, 80) })
    }
  }
  return found.sort((a, b) => a.line - b.line)
}

const blocks = (html, tag) => [...html.matchAll(new RegExp(`<${tag}\\b([^>]*)>([\\s\\S]*?)</${tag}>`, 'gi'))]

/**
 * What is wrong with one file: a review page (.html) or a template (.css, .js, .mjs). Each problem is "file:line: what".
 */
export function check(name, text) {
  const problems = []
  const say = (line, what) => problems.push(`${name}:${line}: ${what}`)
  const colours = (part, at, where) => {
    for (const { line, found } of coloursIn(part, lineOf(text, at) - 1)) say(line, `${where} writes a colour down (${found}); use the theme variables from review/review-page.css`)
  }
  if (!/\.html?$/i.test(name)) {
    colours(text, 0, 'the template')
    return problems
  }
  const shared = new Set()
  // The rest of the page, with the shared blocks blanked line for line: their comments mention <pre class="mermaid"> as text.
  let rest = text
  const blank = (match) => {
    rest = rest.slice(0, match.index) + match[0].replace(/[^\n]/g, ' ') + rest.slice(match.index + match[0].length)
  }
  for (const match of blocks(text, 'style')) {
    if (/\bdata-review-shared\b/.test(match[1])) {
      if (match[2].trim() !== SHARED_CSS.trim()) say(lineOf(text, match.index), 'its shared stylesheet differs from review/review-page.css; rebuild the page with review/review-page.mjs')
      shared.add(match.index)
      blank(match)
      continue
    }
    colours(match[0], match.index, 'a <style> block')
  }
  for (const match of blocks(text, 'script')) {
    if (/\bdata-review-theme\b/.test(match[1])) {
      if (match[2].trim() !== THEME_JS.trim()) say(lineOf(text, match.index), 'its Mermaid theme differs from review/review-theme.js; rebuild the page with review/review-page.mjs')
      shared.add(match.index)
      blank(match)
      continue
    }
    colours(match[2], match.index + match[0].indexOf('>') + 1, 'a script')
    for (const hit of match[0].matchAll(MERMAID_THEME)) say(lineOf(text, match.index + hit.index), `the page sets up Mermaid itself (${hit[0]}); leave <pre class="mermaid"> to review/review-theme.js`)
  }
  for (const match of rest.matchAll(/<script\b[^>]*\bsrc=["'][^"']*mermaid[^"']*["'][^>]*>/gi)) say(lineOf(text, match.index), 'the page loads Mermaid itself; leave <pre class="mermaid"> to review/review-theme.js')
  for (const match of rest.matchAll(/<link\b[^>]*rel=["']?stylesheet[^>]*>/gi)) {
    if (!/fonts\.googleapis\.com/.test(match[0])) say(lineOf(text, match.index), 'the page links a stylesheet; review pages carry only review/review-page.css')
  }
  for (const match of rest.matchAll(/\sstyle\s*=\s*("([^"]*)"|'([^']*)')/gi)) colours(match[1], match.index, 'a style attribute')
  for (const match of rest.matchAll(/\s(?:fill|stroke|color|bgcolor|stop-color)\s*=\s*("[^"]*"|'[^']*')/gi)) {
    if (!/var\(|none|currentColor|transparent|inherit|url\(/i.test(match[1])) say(lineOf(text, match.index), `an attribute writes a colour down (${match[0].trim()}); use a class from review/review-page.css`)
  }
  for (const match of [...blocks(rest, 'pre'), ...blocks(rest, 'div')]) {
    if (/class=["'][^"']*\bmermaid\b/.test(match[1])) colours(match[2], match.index, 'a Mermaid diagram')
  }
  const hasMermaid = /<(?:pre|div)\b[^>]*class=["'][^"']*\bmermaid\b/i.test(rest)
  if (!shared.size && !problems.length) say(1, 'the page does not carry review/review-page.css; build it with review/review-page.mjs')
  else if (hasMermaid && ![...blocks(text, 'script')].some((m) => /\bdata-review-theme\b/.test(m[1]))) say(1, 'the page has Mermaid but not review/review-theme.js; build it with review/review-page.mjs')
  return problems
}

const escape = (value) => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')

/**
 * A whole page around an HTML body fragment, with the shared stylesheet and Mermaid theme inlined so it works as one file.
 * `head` (a commit sha) is stamped as the invisible <meta name="pr-head">, which the review page reads.
 */
export function build({ title, body, head = null }) {
  return `<!doctype html>
<html lang="en" class="grill-base">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="generator" content="software-factory review/review-page.mjs">
<meta name="review-page" content="owner review">
${head ? `<meta name="pr-head" content="${escape(head)}">\n` : ''}<title>${escape(title)}</title>
<style data-review-shared>
${SHARED_CSS.trim()}
</style>
</head>
<body>
<main>
${body.trim()}
</main>
<script data-review-theme>
${THEME_JS.trim()}
</script>
</body>
</html>
`
}

function option(args, name) {
  const at = args.indexOf(name)
  return at === -1 ? undefined : args[at + 1]
}

async function main(argv) {
  try {
    return await run(argv)
  } catch (error) {
    console.error(`review-page: ${error.message}`)
    return 2
  }
}

async function run(argv) {
  const [command, ...args] = argv
  const { checkText } = await import('./mermaid-check.mjs')
  if (command === 'review') {
    const { main: reviewMain } = await import('./pr-page.mjs')
    return reviewMain(args)
  }
  if (command === 'atlas') {
    const { atlasMain } = await import('./pr-page.mjs')
    return atlasMain(args)
  }
  if (command === 'markdown') {
    const { main: markdownMain } = await import('./markdown-page.mjs')
    return markdownMain(args)
  }
  if (command === 'mermaid' || command === 'pr') {
    // `mermaid FILE...` checks diagrams in pages and Markdown; `pr N` checks a PR description before it is marked ready.
    const { main: mermaidMain } = await import('./mermaid-check.mjs')
    return mermaidMain(command === 'pr' ? ['--pr', ...args] : args)
  }
  if (command === 'check') {
    const files = args.length ? args : defaultFiles()
    const problems = []
    for (const file of files) {
      if (!existsSync(file)) {
        problems.push(`${file}: no such file`)
        continue
      }
      const name = relative(process.cwd(), file) || file
      const text = readFileSync(file, 'utf8')
      problems.push(...check(name, text))
      if (/\.html?$/i.test(file)) problems.push(...(await checkText(name, text)))
    }
    if (problems.length) {
      console.error(
        `${problems.join('\n')}\n\nwarning (advisory since 2026-12-03), ${problems.length} problem${problems.length === 1 ? '' : 's'}: a review page takes its colours from review/review-page.css, so it reads in light and dark mode, and every diagram on it should parse.`,
      )
      return 0
    }
    console.log(`review pages: ${files.length === 1 ? 'the file takes its' : `all ${files.length} files take their`} colours from the theme, and every diagram parses`)
    return 0
  }
  console.error('Usage: review-page.mjs review|markdown|check|mermaid|pr ... (see the top of review/review-page.mjs)')
  return 2
}

// No top-level await: `markdown` imports markdown-page.mjs, which imports this module, and a cycle through a pending await never settles.
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main(process.argv.slice(2)).then((code) => { process.exitCode = code })
