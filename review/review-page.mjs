#!/usr/bin/env node
// Builds review pages that follow the reader's light or dark theme, and fails any page or template that writes colours down.
//
//   node review/review-page.mjs build --title T --body body.html --pr N [--commit SHA] [--repo OWNER/NAME] [--out page.html] [--ship]
//       [--covers SALES-1.L03,...] [--base REF]   in a repository with a brief ledger, the Brief coverage block goes under the command
//       Wraps an HTML body fragment in the shared stylesheet (review-page.css) and Mermaid theme (review-theme.js), with the
//       terminal command that merges PR N at SHA (default HEAD) at the top and again at the foot, each with a copy button: the
//       same command `bin/ship publish --record` writes into the PR (ship/terminal-command.mjs). --no-ship-command leaves it out,
//       for a page that is not the review of a PR. --ship marks it a ship review page, which must also be few words and mostly
//       visual (below).
//   node review/review-page.mjs restyle <old-page.html> --pr N [--out page.html]   (the same --pr, --commit, --repo)
//       Rebuilds a hand-written page with the shared stylesheet: drops its <style> and Mermaid set-up, turns Mermaid
//       `style X fill:#...` lines into the shared good/bad/warn/context classes, and keeps the body as it was.
//   node review/review-page.mjs review --dir DIR [--git CHECKOUT] [--base REF] [--head REF] [--out PAGE.html] [--pr N ...]
//       THE review page of a PR (review/pr-page.mjs): review.md and system.md from DIR, the graphs on the left and, on a click on a
//       node, the hunks it covers on the right; every non-UI hunk of base..head is reachable from a node (```nodes blocks in
//       system.md, review/node-diff.mjs), the rest in "Other changes"; UI hunks are only counted.
//   node review/review-page.mjs markdown --in note.md --out page.html [--title T] [--ship]
//       The same page from Markdown and pictures (review/markdown-page.mjs): ```mermaid fences become zoomable diagrams.
//   node review/review-page.mjs mermaid [FILE ...]
//       Runs every Mermaid diagram in pages, Markdown and .mmd files through Mermaid's parser (see review/mermaid-check.mjs).
//   node review/review-page.mjs pr N
//       The same for the description of PR N, before the PR is marked ready.
//   node review/review-page.mjs check [--pr N --commit SHA] [FILE ...]
//       With --pr and --commit, also fails a page that shows no terminal command naming PR N and commit SHA.
//       Fails (exit 1) when a page or template has a colour of its own: a hex colour, rgb()/hsl()/oklch()..., or a named colour
//       in a colour property, in CSS, a style attribute, an SVG paint, a Mermaid source or a script; or when a page sets up
//       Mermaid itself instead of using review-theme.js. With no FILE it checks the page templates and every .html file in this
//       repository (ship.json runs it that way), so a PR cannot add a page that ignores the reader's theme.
//
// A ship review page is few words, mostly visual (owner, 2026-11-15: "less words, super more visual"). A page built with --ship, or
// stamped by ship/stamp.mjs, fails `check` when it has no diagram or picture (Mermaid, <img>, <svg>, <figure>), when more than
// ship.json review.leadWords (60) words of prose come before its first one, or when its prose runs over review.proseWords (300).
// Prose is what a reader reads as text: tables, code, Mermaid source, figures and their captions, and the head/ship block
// (<section data-ship-facts>, or an element of class ship, meta or head) do not count. bin/ship publish applies the same rule.
//
// review-page.css and review-theme.js are the only files allowed to hold colours. A built page carries them in
// <style data-review-shared> and <script data-review-theme>, which `check` accepts only when they match those files exactly.
// `build`, `restyle` and `check` also run each diagram on the page through Mermaid's parser, and `build` writes no page that fails.

import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DEFAULTS, shipConfig } from '../ship/config.mjs'
import { originRepo, shipCommandProblem, terminalCommand } from '../ship/terminal-command.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')
export const SHARED_CSS = readFileSync(join(HERE, 'review-page.css'), 'utf8')
export const THEME_JS = readFileSync(join(HERE, 'review-theme.js'), 'utf8')

// The repository's review page templates that `check` reads with no arguments. review-page.css and review-theme.js are the shared
// source and are not listed. design/graph.mjs is not a page: its Mermaid classDefs go to GitHub's PR description, and
// review-theme.js redraws those classes in the page's theme.
export const TEMPLATES = ['explainer/explainer.css', 'explainer/render-explainer.mjs', 'review/review-page.mjs', 'review/markdown-page.mjs']

/** The templates, and every HTML page committed to the repository except the fixtures that show what the check fails and the reference examples a skill ships (a skill's references folder). */
export function defaultFiles(root = ROOT) {
  let pages = []
  try {
    pages = execFileSync('git', ['ls-files', '-co', '--exclude-standard', '*.html', '*.htm'], { cwd: root, encoding: 'utf8' }).split('\n')
  } catch {
    pages = []
  }
  return [...TEMPLATES, ...pages.filter((file) => file && !file.startsWith('review/fixtures/') && !file.includes('/references/') && file !== 'explainer/panel.html')].map((file) => join(root, file))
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

/** Whether `html` is a ship review page: built with --ship, or stamped for a head by ship/stamp.mjs. */
export const isShipPage = (html) => /<meta\s+name=["']review-page["']\s+content=["']ship review["']/i.test(html) || /<section\s+data-ship-facts\b/i.test(html) || /<meta\s+name=["']ship-review["']/i.test(html)

const VISUAL = /<(?:pre|div)\b[^>]*\bclass=["']?[^"'>]*\bmermaid\b|<img\b|<svg\b|<figure\b|<iframe\b[^>]*\bsrcdoc=/i
// Elements whose words are not prose: tables, code, figures and captions, the head/ship block, and what a reader never sees as text.
const NOT_PROSE_TAGS = new Set(['head', 'script', 'style', 'title', 'template', 'table', 'pre', 'code', 'kbd', 'samp', 'figure', 'figcaption', 'caption', 'svg'])
const NOT_PROSE_CLASSES = /(?:^|\s)(?:ship|shipcmd|meta|head|sha|gate)(?:\s|$)/
const notProse = (tag, attributes) => NOT_PROSE_TAGS.has(tag) || /\bdata-ship(?:-facts)?\b/.test(attributes) || NOT_PROSE_CLASSES.test((attributes.match(/\bclass=(?:"([^"]*)"|'([^']*)'|([^\s>]+))/) ?? []).slice(1).join(' '))

/** The [start, end) of each element in `html` that `test(tag, attributes)` picks, outermost only, matched to its closing tag. */
function elementSpans(html, test) {
  const spans = []
  const opening = /<([a-zA-Z][\w-]*)\b([^>]*)>/g
  for (let open = opening.exec(html); open; open = opening.exec(html)) {
    const tag = open[1].toLowerCase()
    if (!test(tag, open[2]) || open[2].trim().endsWith('/')) continue
    const tags = new RegExp(`<(/?)${tag}\\b[^>]*>`, 'gi')
    tags.lastIndex = opening.lastIndex
    let depth = 1
    let end = html.length
    for (let next = tags.exec(html); next; next = tags.exec(html)) {
      depth += next[1] ? -1 : 1
      if (!depth) {
        end = tags.lastIndex
        break
      }
    }
    spans.push([open.index, end])
    opening.lastIndex = end
  }
  return spans
}

// Spaces in place of every character but a newline, so offsets and line numbers stay those of the page.
const blankOut = (text, spans) => spans.reduceRight((out, [from, to]) => out.slice(0, from) + out.slice(from, to).replace(/[^\n]/g, ' ') + out.slice(to), text)
const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' }
const textOf = (html) => html.replace(/<[^>]*>/g, ' ').replace(/&(#\d+|#x[0-9a-f]+|\w+);/gi, (whole, name) => ENTITIES[name.toLowerCase()] ?? (name[0] === '#' ? ' ' : whole))
const wordsIn = (html) => textOf(html).split(/\s+/).filter((word) => /[\p{L}\p{N}]/u.test(word)).length

/** How much prose a page carries: { words, lead (words before the first visual), visualAt (offset or -1), blocks, prose }. */
export function proseOf(html) {
  const unseen = blankOut(html.replace(/<!--[\s\S]*?-->/g, (c) => c.replace(/[^\n]/g, ' ')), elementSpans(html, (tag) => ['head', 'script', 'style', 'template'].includes(tag)))
  const prose = blankOut(unseen, elementSpans(unseen, notProse))
  const visual = unseen.search(VISUAL)
  const blocks = [...prose.matchAll(/<(p|li|blockquote|dd|h[1-6])\b[^>]*>([\s\S]*?)<\/\1>/gi)]
    .map((block) => ({ tag: block[1].toLowerCase(), line: lineOf(html, block.index), words: wordsIn(block[2]) }))
    .filter((block) => block.words)
  return { words: wordsIn(prose), lead: visual === -1 ? wordsIn(prose) : wordsIn(prose.slice(0, visual)), visualAt: visual, blocks, prose }
}

/** Why a ship review page is not few words and mostly visual, as "file:line: what" problems; [] when it is. */
export function proseProblems(name, html, { proseWords = DEFAULTS.proseWords, leadWords = DEFAULTS.leadWords } = {}) {
  const { words, lead, visualAt, blocks } = proseOf(html)
  const problems = []
  if (visualAt === -1) {
    problems.push(`${name}:1: a ship review page shows, it does not tell, and this one has no diagram or picture: lead with an archify graph of what changed (libexec/review_graphs.py, in a <figure>), and show the result in screenshots or before/after images (<img>, <figure>, <svg>)`)
  } else if (lead > leadWords) {
    problems.push(`${name}:${lineOf(html, visualAt)}: ${lead} words of prose come before the first diagram or picture, more than ${leadWords} (ship.json review.leadWords): put the diagram of what changed first and move the summary under it`)
  }
  if (words > proseWords) {
    const longest = [...blocks].sort((a, b) => b.words - a.words).slice(0, 3).map((block) => `<${block.tag}> at line ${block.line} (${block.words} words)`).join(', ')
    problems.push(`${name}:1: ${words} words of prose, over the budget of ${proseWords} (ship.json review.proseWords): keep captions and a short summary, cut at least ${words - proseWords} words, put numbers in a table and show the rest as a diagram or picture${longest ? `; the longest are ${longest}` : ''}`)
  }
  return problems
}

/** The prose budget of the repository at `root` (its ship.json review block, else the defaults). */
export function proseBudget(root = process.cwd()) {
  let top = root
  try {
    top = execFileSync('git', ['rev-parse', '--show-toplevel'], { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim() || root
  } catch {
    top = root
  }
  const { proseWords, leadWords } = shipConfig(top)
  return { proseWords, leadWords }
}

/**
 * What is wrong with one file: a review page (.html) or a template (.css, .js, .mjs). Each problem is "file:line: what".
 * A ship review page (isShipPage) is also held to `budget` ({ proseWords, leadWords }, the defaults when omitted).
 */
export function check(name, text, budget) {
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
  if (isShipPage(text)) problems.push(...proseProblems(name, text, budget))
  return problems
}

const escape = (value) => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')

const COPY_SCRIPT = `document.addEventListener('click',function(e){var b=e.target.closest('[data-copy]');if(!b)return;
var c=b.parentElement.querySelector('code.command');var done=function(){var t=b.textContent;b.textContent='Copied';setTimeout(function(){b.textContent=t},1500)};
var select=function(){var r=document.createRange();r.selectNodeContents(c);var s=getSelection();s.removeAllRanges();s.addRange(r);try{if(document.execCommand('copy'))done()}catch(_){}};
if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(c.textContent).then(done,select);else select()})`

/** The terminal-command box of a page: `command` is {pr, commit, command}; `end` is the foot's line. */
function shipBox({ pr, commit, command }, end) {
  const short = escape(commit.slice(0, 9))
  const code = `<code class="command">${escape(command)}</code> <button type="button" data-copy>Copy</button>`
  return end
    ? `<footer class="shipcmd end"><div><b>Terminal:</b> ${code}</div><p class="small">Merges only commit <code class="sha">${escape(commit)}</code> of PR #${escape(pr)}.</p></footer>`
    : `<div class="shipcmd"><b>Or ship from a terminal on the Mac:</b> ${code}<p class="small">It merges only commit <code class="sha">${short}</code> of PR #${escape(pr)}, and says so if the PR moved on after this page.</p></div>`
}

/**
 * A whole page around an HTML body fragment, with the shared stylesheet and Mermaid theme inlined so it works as one file.
 * `ship` marks it a ship review page, which `check` holds to the prose budget. `command` ({pr, commit, command}) puts the
 * terminal merge command at the top and foot of the page.
 */
export function build({ title, body, ship = false, command = null, coverage = null }) {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="generator" content="software-factory review/review-page.mjs">
<meta name="review-page" content="${ship ? 'ship review' : 'owner review'}">
<title>${escape(title)}</title>
<style data-review-shared>
${SHARED_CSS.trim()}
</style>
</head>
<body>
<main>
${command ? `${shipBox(command)}\n` : ''}${coverage ? `${coverage.trim()}\n` : ''}${body.trim()}${command ? `\n${shipBox(command, true)}` : ''}
</main>${command ? `\n<script data-review-copy>\n${COPY_SCRIPT}\n</script>` : ''}
<script data-review-theme>
${THEME_JS.trim()}
</script>
</body>
</html>
`
}

// The shared classes a Mermaid `style X fill:#...` line becomes, by the hue of its fill (or stroke).
function semanticClass(style) {
  // The stroke carries the hue; a fill is often a wash too pale to tell green from grey.
  const colour = (style.match(/stroke\s*:\s*(#[0-9a-fA-F]{3,8})/) ?? style.match(/fill\s*:\s*(#[0-9a-fA-F]{3,8})/) ?? [])[1]
  if (!colour) return 'context'
  let hex = colour.slice(1)
  if (hex.length <= 4) hex = [...hex.slice(0, 3)].map((c) => c + c).join('')
  const [r, g, b] = [0, 2, 4].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
  const max = Math.max(r, g, b)
  const spread = max - Math.min(r, g, b)
  if (spread < 0.06) return 'context'
  const hue = max === r ? ((g - b) / spread + 6) % 6 : max === g ? (b - r) / spread + 2 : (r - g) / spread + 4
  const degrees = hue * 60
  if (degrees < 25 || degrees >= 330) return 'bad'
  if (degrees < 70) return 'warn'
  if (degrees < 170) return 'good'
  return 'context'
}

/** Mermaid source with every hard-coded colour turned into one of the shared classes. */
export function restyleMermaid(source) {
  const flow = /^\s*(?:flowchart|graph)\b/m.test(source)
  return source
    .split('\n')
    .flatMap((line) => {
      const style = line.match(/^(\s*)style\s+(\S+)\s+(.*)$/)
      if (style) return [`${style[1]}class ${style[2]} ${semanticClass(style[3])}`]
      const def = line.match(/^(\s*)classDef\s+(\S+)\s+(.*)$/)
      if (def && /#[0-9a-fA-F]{3}|rgb|hsl/.test(def[3])) return [`${def[1]}classDef ${def[2]} ${def[3].split(',').filter((part) => !/(fill|stroke|color)\s*:/.test(part) || /stroke-(width|dasharray)/.test(part)).join(',') || 'stroke-width:1px'}`]
      if (flow && /^\s*linkStyle\b/.test(line)) return [line.replace(/(\s|,)(?:stroke|color|fill)\s*:\s*#[0-9a-fA-F]{3,8},?/g, '$1').replace(/[\s,]+$/, '').replace(/linkStyle\s+(\S+)$/, 'linkStyle $1 stroke-width:2px')]
      return [line]
    })
    .join('\n')
}

/** A hand-written page rebuilt with the shared stylesheet: its body and diagrams stay, its own colours go. */
export function restyle(html, command) {
  const title = (html.match(/<title>([\s\S]*?)<\/title>/i) ?? [])[1]?.trim() ?? 'Review'
  let body = (html.match(/<body\b[^>]*>([\s\S]*?)<\/body>/i) ?? [])[1] ?? html.replace(/^[\s\S]*?<\/head>/i, '')
  body = body
    .replace(/<script\b[\s\S]*?<\/script>/gi, '')
    .replace(/<style\b[\s\S]*?<\/style>/gi, '')
    .replace(/^\s*<main\b[^>]*>([\s\S]*)<\/main>\s*$/i, '$1')
    .replace(/<(pre|div)\b[^>]*class=["'][^"']*\bmermaid\b[^>]*>([\s\S]*?)<\/\1>/gi, (_, tag, source) => `<pre class="mermaid">${restyleMermaid(source)}</pre>`)
    .replace(/\s(fill|stroke|stop-color|color|bgcolor)\s*=\s*"([^"]*)"/gi, (whole, name, value) => (coloursIn(`${name}:${value}`).length ? ` ${name}="currentColor"` : whole))
    .replace(/\sstyle\s*=\s*"([^"]*)"/gi, (whole, css) => {
      const kept = css.split(';').filter((part) => part.trim() && coloursIn(part).length === 0).join(';')
      return kept ? ` style="${kept}"` : ''
    })
  return build({ title: title.replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>'), body, ship: isShipPage(html), command })
}

function option(args, name) {
  const at = args.indexOf(name)
  return at === -1 ? undefined : args[at + 1]
}

const gitOut = (args, cwd) => execFileSync('git', args, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim()

/**
 * The {pr, commit, command} a page shows, from --pr N [--commit SHA] [--repo OWNER/NAME], or null with --no-ship-command. The command
 * is ship/terminal-command.mjs's, the one `bin/ship publish --record` writes into the PR. Throws when --pr is missing.
 */
export function shipFromArgs(args, { cwd = process.cwd(), env = process.env } = {}) {
  if (args.includes('--no-ship-command')) return null
  const pr = option(args, '--pr')
  if (!/^\d+$/.test(String(pr))) throw new Error('name the PR this page reviews with --pr N (--commit SHA defaults to HEAD), or --no-ship-command for a page that is not a PR review')
  const top = gitOut(['rev-parse', '--show-toplevel'], cwd)
  const commit = option(args, '--commit') ?? gitOut(['rev-parse', 'HEAD'], cwd)
  if (!/^[0-9a-f]{40}$/.test(commit)) throw new Error(`--commit must be the full 40-character sha, not ${commit}`)
  const repo = option(args, '--repo') ?? originRepo(top)
  if (!repo) throw new Error('name the repository with --repo OWNER/NAME: the origin remote is not on GitHub.')
  return { pr, commit, command: terminalCommand({ top, pr, commit, repo, env }) }
}

/**
 * The Brief coverage block (sf#206) for a page in a repository that keeps a brief ledger (requirements/<case>.json): libexec/brief-ledger
 * coverage's HTML for --covers and --base, or null when the repository keeps none. It goes at the top, next to the ship command.
 */
export function coverageFromArgs(args, { cwd = process.cwd(), run = execFileSync } = {}) {
  let top
  try {
    top = gitOut(['rev-parse', '--show-toplevel'], cwd)
  } catch {
    return null
  }
  if (!existsSync(join(top, 'requirements'))) return null
  const ledger = join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'brief-ledger')
  const extra = [...(option(args, '--covers') ? ['--covers', option(args, '--covers')] : []), ...(option(args, '--base') ? ['--base', option(args, '--base')] : [])]
  return run('python3', [ledger, 'coverage', '--html', '--dir', 'requirements', ...extra], { cwd: top, encoding: 'utf8' })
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
  // A page whose colours do not come from the theme, or whose diagram does not parse, is reported; it is still written.
  const write = async (html) => {
    const out = option(args, '--out')
    const name = out ?? 'page.html'
    const problems = [...check(name, html, proseBudget()), ...(await checkText(name, html))]
    // Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): the problems are printed, the page is written.
    if (problems.length) console.error(`${problems.join('\n')}\n\nwarning (advisory): the page is written anyway.`)
    if (out) writeFileSync(out, html)
    else process.stdout.write(html)
    return 0
  }
  if (command === 'build') {
    const title = option(args, '--title')
    const body = option(args, '--body')
    if (!title || !body) {
      console.error('Usage: review-page.mjs build --title TITLE --body BODY.html --pr N [--commit SHA] [--repo OWNER/NAME] [--out PAGE.html] [--ship]')
      return 2
    }
    const command = shipFromArgs(args)
    return write(build({ title, body: readFileSync(body, 'utf8'), ship: args.includes('--ship'), command, coverage: command ? coverageFromArgs(args) : null }))
  }
  if (command === 'restyle') {
    const input = args.find((arg, at) => !arg.startsWith('--') && !['--out', '--pr', '--commit', '--repo'].includes(args[at - 1]))
    if (!input) {
      console.error('Usage: review-page.mjs restyle OLD.html --pr N [--out PAGE.html]')
      return 2
    }
    return write(restyle(readFileSync(input, 'utf8'), shipFromArgs(args)))
  }
  if (command === 'review') {
    const { main: reviewMain } = await import('./pr-page.mjs')
    return reviewMain(args)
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
    const pr = option(args, '--pr')
    const commit = option(args, '--commit')
    if (Boolean(pr) !== Boolean(commit)) {
      console.error('Usage: review-page.mjs check [--pr N --commit SHA] [FILE ...]: --pr and --commit go together')
      return 2
    }
    const named = args.filter((arg, at) => !arg.startsWith('--') && !['--pr', '--commit'].includes(args[at - 1]))
    const files = named.length ? named : defaultFiles()
    const budget = proseBudget()
    const problems = []
    for (const file of files) {
      if (!existsSync(file)) {
        problems.push(`${file}: no such file`)
        continue
      }
      const name = relative(process.cwd(), file) || file
      const text = readFileSync(file, 'utf8')
      problems.push(...check(name, text, budget))
      if (/\.html?$/i.test(file)) problems.push(...(await checkText(name, text)))
      if (pr && /\.html?$/i.test(file)) {
        const missing = shipCommandProblem(text, pr, commit)
        if (missing) problems.push(`${name}:1: ${missing}`)
      }
    }
    if (problems.length) {
      console.error(
        `${problems.join('\n')}\n\nwarning (advisory since 2026-12-03), ${problems.length} problem${problems.length === 1 ? '' : 's'}: a review page takes its colours from review/review-page.css, so it reads in light and dark mode, and every diagram on it should parse; a ship review page is few words and mostly visual.`,
      )
      return 0
    }
    console.log(`review pages: ${files.length === 1 ? 'the file takes its' : `all ${files.length} files take their`} colours from the theme, and every diagram parses`)
    return 0
  }
  console.error('Usage: review-page.mjs review|build|markdown|restyle|check|mermaid|pr ... (see the top of review/review-page.mjs)')
  return 2
}

// No top-level await: `markdown` imports markdown-page.mjs, which imports this module, and a cycle through a pending await never settles.
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main(process.argv.slice(2)).then((code) => { process.exitCode = code })
