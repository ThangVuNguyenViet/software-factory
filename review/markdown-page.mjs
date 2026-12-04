#!/usr/bin/env node
// Markdown and images in, one page out: the shared page builder for review pages, notes and the pictures in an agent's reply.
//
//   node review/markdown-page.mjs --in note.md --out page.html [--title T] [--ship] [--pr N [--commit SHA] [--repo OWNER/NAME]]
//       --ship makes it a ship review page, held to review-page.mjs's prose budget: few words, mostly visual.
//       --pr puts the terminal merge command for PR N at the top and foot, as `bin/ship review-page build` does.
//       --archify draws each Mermaid diagram with archify (libexec/archify_graph.py) in a frame; pane/readable.py passes it when
//       archify is installed, so a page opened for the person shows no Mermaid box then.
//
// The page is review/review-page.mjs's: the shared stylesheet (review-page.css, the reader's light or dark theme) and
// review-theme.js, which draws every ```mermaid fence (flowchart, stateDiagram-v2, ...) in a box of its own that zooms with the wheel,
// pans with a drag and fits again on a double-click, and opens every picture at full size on a tap.
// Local pictures (![alt](shot.png), relative to the note) are copied beside the page in <page>-files/, so the page works on its own
// wherever it is served from, an artifact folder included. A picture that does not exist is left out and named on stderr.
// Like `bin/ship review-page build`, the CLI writes no page whose colours are its own or whose diagrams Mermaid cannot parse.
//
// From JavaScript (no dependencies, so a Pi extension can import it from a checkout without node_modules):
//   import { markdownPage, renderMarkdown, writeMarkdownPage } from '<software-factory>/review/markdown-page.mjs'
//   markdownPage({ markdown, title, ship, command }) -> the page's HTML
//   writeMarkdownPage({ markdown, out, base, ship, command }) -> { out, title, images, missing }: the page written, its pictures copied

import { spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { basename, dirname, extname, isAbsolute, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

import { build } from './review-page.mjs'

const escapeHtml = (text) => String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')

const SAFE_HREF = /^(?:https?:|mailto:|ao:|#|\.{0,2}\/|[\w%~-][\w%.~/-]*(?:[#?].*)?$)/i

/** One line of Markdown text as HTML: code, pictures, links, bare URLs, bold, italics, strikethrough. */
export function inline(text) {
  const held = []
  const hold = (html) => `\u0000${held.push(html) - 1}\u0000`
  let out = String(text)
    .replace(/`([^`]+)`/g, (_, code) => hold(`<code>${escapeHtml(code)}</code>`))
    .replace(/!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"([^"]*)")?\s*\)/g, (_, alt, src, title) =>
      hold(`<img src="${escapeHtml(src)}" alt="${escapeHtml(alt)}"${title ? ` title="${escapeHtml(title)}"` : ''} loading="lazy">`),
    )
    .replace(/\[([^\]]+)\]\(\s*<?([^)\s>]+)>?\s*\)/g, (whole, label, href) =>
      SAFE_HREF.test(href) && !/^javascript:/i.test(href) ? hold(`<a href="${escapeHtml(href)}">${inline(label)}</a>`) : whole,
    )
    .replace(/(^|[\s(])((?:https?|ao):\/\/[^\s<>)]+[^\s<>).,;:!?'"])/g, (_, lead, url) => `${lead}${hold(`<a href="${escapeHtml(url)}">${escapeHtml(url)}</a>`)}`)
  out = escapeHtml(out)
    .replace(/\*\*(?=\S)(.+?)(?<=\S)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])/g, '$1<em>$2</em>')
    .replace(/(^|[^\w_])_(?=\S)([^_]+?)(?<=\S)_(?![\w_])/g, '$1<em>$2</em>')
    .replace(/~~(?=\S)(.+?)(?<=\S)~~/g, '<del>$1</del>')
  return out.replace(/\u0000(\d+)\u0000/g, (_, at) => held[Number(at)])
}

const cells = (line) => line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/).map((cell) => cell.trim().replaceAll('\\|', '|'))
const LIST_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const FENCE = /^(\s*)(`{3,}|~{3,})\s*([\w+-]*)[^\n]*$/

/** Markdown as an HTML body fragment, with its first level-one heading as the title. */
export function renderMarkdown(markdown) {
  const lines = String(markdown).replace(/\r\n?/g, '\n').split('\n')
  const out = []
  let title = ''
  let at = 0
  const paragraph = []
  const flush = () => {
    if (paragraph.length) out.push(`<p>${paragraph.map(inline).join('<br>\n')}</p>`)
    paragraph.length = 0
  }
  // A paragraph line ending in two spaces breaks there; other lines join with a space.
  const pushText = (line) => {
    if (paragraph.length && !/ {2}$/.test(lines[at - 1] ?? '')) paragraph[paragraph.length - 1] += ` ${line.trim()}`
    else paragraph.push(line.trim())
  }
  while (at < lines.length) {
    const line = lines[at]
    const fence = line.match(FENCE)
    if (fence) {
      flush()
      const [, indent, marker, language] = fence
      const body = []
      for (at += 1; at < lines.length && !new RegExp(`^${indent}${marker[0]}{${marker.length},}\\s*$`).test(lines[at]); at += 1) body.push(lines[at].slice(indent.length))
      at += 1
      const source = escapeHtml(body.join('\n'))
      out.push(language.toLowerCase() === 'mermaid' ? `<pre class="mermaid">${source}</pre>` : `<pre><code${language ? ` class="language-${escapeHtml(language)}"` : ''}>${source}</code></pre>`)
      continue
    }
    const heading = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/)
    if (heading) {
      flush()
      const level = heading[1].length
      if (level === 1 && !title) title = heading[2].replace(/[*_`]/g, '')
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`)
      at += 1
      continue
    }
    if (/^\s*(?:[-*_]\s*){3,}$/.test(line)) {
      flush()
      out.push('<hr>')
      at += 1
      continue
    }
    if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[at + 1] ?? '')) {
      flush()
      const align = cells(lines[at + 1]).map((cell) => (/^:-+:$/.test(cell) ? 'center' : /-:$/.test(cell) ? 'right' : ''))
      const cell = (tag, text, i) => `<${tag}${align[i] ? ` style="text-align:${align[i]}"` : ''}>${inline(text)}</${tag}>`
      const head = cells(line).map((text, i) => cell('th', text, i)).join('')
      const rows = []
      for (at += 2; at < lines.length && /^\s*\|.*\|\s*$/.test(lines[at]); at += 1) rows.push(`<tr>${cells(lines[at]).map((text, i) => cell('td', text, i)).join('')}</tr>`)
      out.push(`<div class="scroll"><table><thead><tr>${head}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`)
      continue
    }
    if (/^\s*>/.test(line)) {
      flush()
      const quoted = []
      for (; at < lines.length && /^\s*>/.test(lines[at]); at += 1) quoted.push(lines[at].replace(/^\s*>\s?/, ''))
      out.push(`<blockquote>${renderMarkdown(quoted.join('\n')).body}</blockquote>`)
      continue
    }
    if (LIST_ITEM.test(line)) {
      flush()
      const [list, next] = renderList(lines, at)
      out.push(list)
      at = next
      continue
    }
    if (!line.trim()) {
      flush()
      at += 1
      continue
    }
    at += 1
    pushText(line)
  }
  flush()
  return { title, body: out.join('\n') }
}

// A list and the lists nested in it, from lines[start]; returns [html, the first line after it].
function renderList(lines, start) {
  const [, indent, marker] = lines[start].match(LIST_ITEM)
  const ordered = /\d/.test(marker)
  const first = ordered ? Number.parseInt(marker, 10) : 1
  const items = []
  let at = start
  while (at < lines.length) {
    const item = lines[at].match(LIST_ITEM)
    if (!item || item[1].length !== indent.length || /\d/.test(item[2]) !== ordered) break
    const parts = [item[3]]
    const nested = []
    for (at += 1; at < lines.length; ) {
      const line = lines[at]
      const child = line.match(LIST_ITEM)
      if (child && child[1].length > indent.length) {
        const [html, next] = renderList(lines, at)
        nested.push(html)
        at = next
        continue
      }
      if (!line.trim() || child || !/^\s+/.test(line)) break
      parts.push(line.trim())
      at += 1
    }
    const task = parts[0].match(/^\[([ xX])\]\s+(.*)$/)
    const text = task ? `<input type="checkbox" disabled${task[1] === ' ' ? '' : ' checked'}> ${inline([task[2], ...parts.slice(1)].join(' '))}` : inline(parts.join(' '))
    items.push(`<li>${text}${nested.join('')}</li>`)
    if (at < lines.length && !lines[at].trim() && LIST_ITEM.test(lines[at + 1] ?? '') && lines[at + 1].match(LIST_ITEM)[1].length === indent.length) at += 1
  }
  const tag = ordered ? 'ol' : 'ul'
  return [`<${tag}${ordered && first !== 1 ? ` start="${first}"` : ''}>${items.join('\n')}</${tag}>`, at]
}

const DRAWER = join(dirname(fileURLToPath(import.meta.url)), '..', 'libexec', 'archify_graph.py')
const unescapeHtml = (text) => text.replaceAll('&quot;', '"').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')

/**
 * The body with each Mermaid diagram drawn by archify (libexec/archify_graph.py: a sequenceDiagram an archify sequence, a flowchart or
 * stateDiagram a lifecycle), each in a frame titled by the heading above it. A diagram archify cannot draw stays as it is.
 */
export function drawWithArchify(body, drawer = DRAWER) {
  let heading = ''
  return body.replace(/<h[1-6]>([\s\S]*?)<\/h[1-6]>|<pre class="mermaid">([\s\S]*?)<\/pre>/g, (whole, title, source) => {
    if (title !== undefined) {
      heading = title.replace(/<[^>]*>/g, '')
      return whole
    }
    const done = spawnSync('python3', [drawer], { input: JSON.stringify({ title: unescapeHtml(heading) || 'Graph', source: unescapeHtml(source) }), encoding: 'utf8', maxBuffer: 64 << 20, timeout: 300_000 })
    if (done.status !== 0 || !done.stdout) return whole
    return `<figure class="archify"><iframe title="${escapeHtml(unescapeHtml(heading) || 'Graph')}" srcdoc="${escapeHtml(done.stdout)}" loading="lazy"></iframe></figure>`
  })
}

/** The page for a Markdown note: its title is `title`, else the note's first level-one heading, else "Notes". */
export function markdownPage({ markdown, title, ship = false, command = null }) {
  const rendered = renderMarkdown(markdown)
  return build({ title: title || rendered.title || 'Notes', body: rendered.body, ship, command })
}

const isLocal = (src) => !/^(?:[a-z][\w+.-]*:|\/\/|#)/i.test(src)
const unescapeAttr = (value) => value.replaceAll('&quot;', '"').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')

/**
 * Writes the page for `markdown` to `out` and copies its local pictures (relative to `base`, or absolute) into `<out stem>-files/`.
 * A picture that does not exist is dropped from the page and listed in `missing`.
 */
export function writeMarkdownPage({ markdown, out, base = process.cwd(), title, ship = false, command = null, archify = false }) {
  const rendered = renderMarkdown(markdown)
  if (archify) rendered.body = drawWithArchify(rendered.body)
  const folderName = `${basename(out, extname(out))}-files`
  const folder = join(dirname(out), folderName)
  const images = []
  const missing = []
  const taken = new Map()
  let body = rendered.body.replace(/<img src="([^"]+)"[^>]*>/g, (tag, src) => {
    if (!isLocal(src)) return tag
    const path = decodeURI(unescapeAttr(src).replace(/[?#].*$/, ''))
    const from = isAbsolute(path) ? path : resolve(base, path)
    if (!existsSync(from) || !statSync(from).isFile()) {
      missing.push(src)
      return ''
    }
    let name = taken.get(from)
    if (!name) {
      name = basename(from)
      for (let n = 2; [...taken.values()].includes(name); n += 1) name = `${basename(from, extname(from))}-${n}${extname(from)}`
      taken.set(from, name)
      mkdirSync(folder, { recursive: true })
      copyFileSync(from, join(folder, name))
      images.push({ from, to: join(folder, name) })
    }
    return tag.replace(`src="${src}"`, `src="${escapeHtml(encodeURI(`${folderName}/${name}`))}"`)
  })
  // A paragraph left with only the break between two pictures that were dropped.
  body = body.replace(/<p>(?:\s|<br>)*<\/p>\n?/g, '')
  const html = build({ title: title || rendered.title || 'Notes', body, ship, command })
  mkdirSync(dirname(resolve(out)), { recursive: true })
  writeFileSync(out, html)
  return { out, title: title || rendered.title || 'Notes', html, images, missing }
}

function option(args, name) {
  const at = args.indexOf(name)
  return at === -1 ? undefined : args[at + 1]
}

export async function main(args) {
  const input = option(args, '--in')
  const out = option(args, '--out')
  if (!input || !out) {
    console.error('Usage: markdown-page.mjs --in NOTE.md --out PAGE.html [--title TITLE] [--ship] [--archify] [--pr N [--commit SHA] [--repo OWNER/NAME]]')
    return 2
  }
  if (!existsSync(input)) {
    console.error(`${input}: no such file`)
    return 2
  }
  const markdown = readFileSync(input, 'utf8')
  const { check, proseBudget, shipFromArgs } = await import('./review-page.mjs')
  const ship = args.includes('--ship')
  // A note is not always the review of a PR: the terminal command goes on it only when it names --pr N.
  const command = args.includes('--pr') ? shipFromArgs(args) : null
  const archify = args.includes('--archify')
  const html = markdownPage({ markdown, title: option(args, '--title'), ship, command })
  const { checkText } = await import('./mermaid-check.mjs')
  const problems = [...check(out, html, proseBudget()), ...(await checkText(out, html))]
  // Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): the problems are printed, the page is written.
  if (problems.length) console.error(`${problems.join('\n')}\n\nwarning (advisory): the page is written anyway.`)
  const written = writeMarkdownPage({ markdown, out, base: dirname(resolve(input)), title: option(args, '--title'), ship, command, archify })
  for (const src of written.missing) console.error(`${input}: picture ${src} does not exist; the page leaves it out`)
  console.log(`${out}: ${written.title}${written.images.length ? `, ${written.images.length} picture${written.images.length === 1 ? '' : 's'} in ${basename(out, extname(out))}-files/` : ''}`)
  return 0
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = await main(process.argv.slice(2))
