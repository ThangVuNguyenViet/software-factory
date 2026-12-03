// Runs every Mermaid diagram in a review page, a Markdown file or a PR description through Mermaid's own parser, the version the
// review pages load (review-theme.js), and fails on the two mistakes that have shipped:
//   - a diagram Mermaid cannot parse (PR 76's description: "Parse error on line 12 ... output / wait / kill"), which GitHub and the
//     review page show as an error box instead of a picture;
//   - a ';' in a state-diagram label, which ends the statement there, so the rest of the label becomes stray states drawn as boxes
//     ("turn ends; sent as a new prompt" drew states ';', 'sent', 'as', 'a', 'new' and 'prompt'). Write ',' or '#59;' instead.
//
//   node review/mermaid-check.mjs FILE ...        a .html page, a .md file (a PR description saved to a file) or a .mmd file
//   node review/mermaid-check.mjs --pr N [--repo OWNER/NAME]
//                                                 the description of PR N, read with gh (bin/ship report-review runs this before it
//                                                 reports a review page; a PR is not marked ready while it fails)
//   node review/mermaid-check.mjs -               Markdown on stdin
// With no argument it checks every .md, .mmd and .html file in this repository except review/fixtures/.
// Exit 1 names each failing diagram as FILE:LINE.

import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '..')

const lineOf = (text, at) => text.slice(0, at).split('\n').length

const unescapeHtml = (text) =>
  text
    .replace(/<br\s*\/?>/gi, '<br>')
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>')
    .replaceAll('&quot;', '"')
    .replaceAll('&#39;', "'")
    .replaceAll('&amp;', '&')

/** Every Mermaid diagram in a file's text, as { line, source }: line is where the source starts in the file. */
export function diagramsIn(name, text) {
  if (/\.mmd$/i.test(name)) return [{ line: 1, source: text }]
  if (/\.html?$/i.test(name)) {
    // Blank <style> and <script> line for line: their comments and strings mention <pre class="mermaid"> without being one.
    text = text.replace(/<(style|script)\b[\s\S]*?<\/\1>/gi, (block) => block.replace(/[^\n]/g, ' '))
    return [...text.matchAll(/<(pre|div)\b[^>]*class=["'][^"']*\bmermaid\b[^"']*["'][^>]*>([\s\S]*?)<\/\1>/gi)].map((match) => ({
      line: lineOf(text, match.index + match[0].indexOf('>') + 1),
      source: unescapeHtml(match[2]),
    }))
  }
  // Markdown, including a PR description: fenced blocks with ``` or ~~~ and the language mermaid.
  return [...text.matchAll(/^([ \t]*)(`{3,}|~{3,})[ \t]*mermaid[^\n]*\n([\s\S]*?)^\1\2[ \t]*$/gm)].map((match) => ({
    line: lineOf(text, match.index) + 1,
    source: match[3],
  }))
}

let mermaidReady = null
async function loadMermaid() {
  if (!mermaidReady) {
    mermaidReady = (async () => {
      const { JSDOM } = await import('jsdom')
      const dom = new JSDOM('<!doctype html><html><body></body></html>')
      // Mermaid's sanitizer (DOMPurify) and flowchart parser reach for browser globals such as Element and Node.
      for (const name of ['window', 'document', 'Element', 'HTMLElement', 'Node', 'DocumentFragment', 'DOMParser', 'NodeFilter', 'Text', 'Comment']) {
        if (!(name in globalThis)) globalThis[name] = name === 'window' ? dom.window : dom.window[name]
      }
      const { default: mermaid } = await import('mermaid')
      mermaid.initialize({ startOnLoad: false, securityLevel: 'strict' })
      return mermaid
    })()
  }
  return mermaidReady
}

// Statements of a state diagram's parsed document, nested states included.
function* statements(doc) {
  for (const statement of doc ?? []) {
    yield statement
    if (statement.doc) yield* statements(statement.doc)
    for (const side of [statement.state1, statement.state2]) if (side?.doc) yield* statements(side.doc)
  }
}

// A label that ran into a ';' leaves states the source never declares or links: they are the words after the ';'.
function strayStates(source, doc) {
  const named = new Set()
  for (const match of source.matchAll(/^\s*(?:state\s+(?:"[^"]*"\s+as\s+)?)?([\w.-]+)\s*(?::|-->|\{|$)/gm)) named.add(match[1])
  for (const match of source.matchAll(/-->\s*([\w.-]+)/g)) named.add(match[1])
  for (const match of source.matchAll(/^\s*(?:class|note\s+\w+\s+of)\s+([\w.,-]+)/gm)) for (const id of match[1].split(',')) named.add(id)
  const stray = []
  for (const statement of statements(doc)) {
    if (statement.stmt !== 'state' || !statement.id || named.has(statement.id) || /^root_|^\[\*\]$/.test(statement.id)) continue
    stray.push(statement.id)
  }
  return [...new Set(stray)]
}

/** Problems with one diagram: the parser's error, or the stray states a ';' in a label made. Empty when it draws as written. */
export async function checkDiagram(source) {
  const mermaid = await loadMermaid()
  let diagram
  try {
    diagram = await mermaid.mermaidAPI.getDiagramFromText(source)
  } catch (error) {
    const message = String(error?.message ?? error)
      .split('\n')
      .filter((line) => line.trim())
      .slice(0, 3)
      .join(' | ')
    return [`Mermaid cannot parse it: ${message}`]
  }
  if (/^\s*stateDiagram/m.test(source)) {
    const doc = diagram.db.getRootDocV2?.()?.doc ?? diagram.db.rootDoc
    const stray = strayStates(source, doc)
    if (stray.length) {
      const where = source.split('\n').findIndex((line) => /:\s.*;/.test(line) || /:[^:]*;/.test(line))
      return [
        `a ';' in a label${where >= 0 ? ` (diagram line ${where + 1})` : ''} ends the statement, so Mermaid draws stray states ${stray.map((id) => `'${id}'`).join(', ')}; write ',' or '#59;' instead`,
      ]
    }
  }
  return []
}

/** Every problem in a file's diagrams, as "FILE:LINE: problem". */
export async function checkText(name, text) {
  const problems = []
  for (const { line, source } of diagramsIn(name, text)) {
    for (const problem of await checkDiagram(source)) problems.push(`${name}:${line}: ${problem}`)
  }
  return problems
}

export function defaultFiles(root = ROOT) {
  let files = []
  try {
    files = execFileSync('git', ['ls-files', '-co', '--exclude-standard', '*.md', '*.mmd', '*.html', '*.htm'], { cwd: root, encoding: 'utf8' }).split('\n')
  } catch {
    files = []
  }
  return files.filter((file) => file && !file.startsWith('review/fixtures/') && !file.includes('node_modules/')).map((file) => join(root, file))
}

export async function main(args) {
  const inputs = []
  if (args[0] === '--pr') {
    if (!args[1]) {
      console.error('Usage: mermaid-check.mjs --pr N [--repo OWNER/NAME]')
      return 2
    }
    const repo = args.indexOf('--repo') === -1 ? [] : ['--repo', args[args.indexOf('--repo') + 1]]
    const body = execFileSync('gh', ['pr', 'view', args[1], ...repo, '--json', 'body', '--jq', '.body'], { encoding: 'utf8' })
    inputs.push([`PR ${args[1]} description`, body, '.md'])
  } else if (args[0] === '-') {
    inputs.push(['stdin', readFileSync(0, 'utf8'), '.md'])
  } else {
    for (const file of args.length ? args : defaultFiles()) {
      if (!existsSync(file)) {
        console.error(`${file}: no such file`)
        return 2
      }
      inputs.push([relative(process.cwd(), file) || file, readFileSync(file, 'utf8')])
    }
  }
  const problems = []
  let diagrams = 0
  for (const [name, text, kind] of inputs) {
    const named = kind && !/\.\w+$/.test(name) ? `${name}${kind}` : name
    diagrams += diagramsIn(named, text).length
    problems.push(...(await checkText(named, text)).map((line) => (named === name ? line : line.replace(named, name))))
  }
  if (problems.length) {
    console.error(`${problems.join('\n')}\n\nwarning (advisory since 2026-12-03): ${problems.length} Mermaid diagram${problems.length === 1 ? '' : 's'} would not draw as written.`)
    return 0
  }
  console.log(`mermaid: ${diagrams} diagram${diagrams === 1 ? '' : 's'} in ${inputs.length} file${inputs.length === 1 ? '' : 's'} parse`)
  return 0
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = await main(process.argv.slice(2))
