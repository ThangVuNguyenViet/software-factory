#!/usr/bin/env node
// The design diff of a change, drawn from the code with no model: each layer a repository declares in ship.json (`design.layers`)
// is read at the base and at the head commit, the two graphs are diffed, and the difference is drawn as Mermaid in design.md, a
// "Design diff" section that bin/ship puts in the approval page and the PR description, and as archify architectures in
// design-graphs.json, which the review page draws with archify (libexec/review_graphs.py).
//
//   node design/design-diff.mjs --repo <checkout> --base <ref> [--head <ref>] [--config <ship.json>] --report <dir>
//                                                       writes <dir>/design.md and <dir>/design.json
//   node design/design-diff.mjs --repo <checkout> [--config <ship.json>] [--head <ref>] --draw <layer name>
//                                                       prints the whole graph of one layer at a commit, such as the plugs and sockets
//
// A layer: { "name": "...", "kind": "<a key of KINDS in extractors.mjs>", "watch": ["path/", ...], "link": ["dir/node_modules"],
// "ignore": ["size"], "max": 40, plus the kind's own keys. A layer is read only when the change touches a path in `watch` (default: every path). Both commits are
// read from throwaway detached checkouts, removed afterwards; `link` names folders of the repository's own checkout (installed
// packages) that they borrow, since a fresh checkout has none. A layer that cannot be read at one commit says so in a note and is
// never diffed against an empty graph, which would show everything as added; the generator never fails the gate for it.
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { KINDS, REGISTRY } from './extractors.mjs'
import { archify, caption, cut, diff, isEmpty, mermaid, oneHop } from './graph.mjs'

const git = (repo, ...args) => {
  const done = spawnSync('git', ['-C', repo, ...args], { encoding: 'utf8' })
  if (done.status !== 0) throw new Error(`git ${args.join(' ')}: ${done.stderr.trim()}`)
  return done.stdout.trim()
}

export function layersOf(config) {
  if (!existsSync(config)) return []
  const layers = JSON.parse(readFileSync(config, 'utf8')).design?.layers ?? []
  if (!Array.isArray(layers)) throw new Error(`${config}: design.layers must be a list`)
  for (const layer of layers) if (!layer?.name || !layer?.kind) throw new Error(`${config}: every design layer needs a name and a kind`)
  return layers
}

const touches = (layer, changed) => (layer.watch ?? ['']).some((prefix) => changed.some((file) => file.startsWith(prefix)))

/** The graph of one layer at one checkout, or the reason it could not be read. */
export async function read(layer, checkout, extractors = KINDS) {
  const extract = extractors[layer.kind]
  if (!extract) return { error: `unknown layer kind ${layer.kind}` }
  try {
    const graph = await extract(layer, checkout)
    if (!Array.isArray(graph?.nodes) || !Array.isArray(graph?.edges)) return { error: 'the extractor returned no {nodes, edges} graph' }
    // `ignore` names node fields that are measurements, not design (a file's size, its coverage), so a change to them is not drawn.
    const ignore = new Set(layer.ignore ?? [])
    return { graph: ignore.size ? { ...graph, nodes: graph.nodes.map((node) => Object.fromEntries(Object.entries(node).filter(([field]) => !ignore.has(field)))) } : graph }
  } catch (error) {
    return { error: String(error?.message ?? error).split('\n')[0] }
  }
}

/** One layer's section of design.md, and its record for design.json. */
export function layerSection(layer, base, head, changed) {
  if (base.error || head.error) {
    const where = [base.error && `at base: ${base.error}`, head.error && `at head: ${head.error}`].filter(Boolean).join('; ')
    return { text: `### ${layer.name}\n\nNot drawn, because the layer could not be read ${where}.`, record: { name: layer.name, error: where } }
  }
  const delta = diff(base.graph, head.graph)
  if (isEmpty(delta)) return { text: '', record: { name: layer.name, unchanged: true, nodes: head.graph.nodes.length } }
  const view = cut(base.graph, head.graph, delta, new Set(changed), { max: layer.max ?? 40 })
  const wide = oneHop(head.graph, view)
  const source = REGISTRY[layer.kind] ? ` Read from ${REGISTRY[layer.kind]}.` : ''
  const sections = [`### ${layer.name}\n\n${caption(delta, view)}${source}\n\n\`\`\`mermaid\n${mermaid(view)}\n\`\`\``]
  if (wide) sections.push(`<details><summary>${layer.name}, one hop around the change</summary>\n\nEvery unchanged part linked to the parts above${wide.hidden ? `, less ${wide.hidden} not drawn` : ''}.\n\n\`\`\`mermaid\n${mermaid(wide)}\n\`\`\`\n\n</details>`)
  return { text: sections.join('\n\n'), archify: archify(view, layer.name), record: { name: layer.name, kind: layer.kind, shown: view.nodes.length, otherChanged: view.otherChanged, nodes: { base: base.graph.nodes.length, head: head.graph.nodes.length }, delta } }
}

/** A detached checkout of `commit` that borrows the repository's installed folders; the returned function removes it. */
function checkout(repo, commit, at, links) {
  git(repo, 'worktree', 'add', '--detach', at, commit)
  for (const link of links) {
    const from = join(repo, link)
    const to = join(at, link)
    if (!existsSync(from) || existsSync(to)) continue
    mkdirSync(dirname(to), { recursive: true })
    symlinkSync(from, to)
  }
  return () => {
    const removed = spawnSync('git', ['-C', repo, 'worktree', 'remove', '--force', at], { encoding: 'utf8' })
    if (removed.status !== 0) {
      rmSync(at, { recursive: true, force: true })
      spawnSync('git', ['-C', repo, 'worktree', 'prune'])
    }
  }
}

export async function designDiff({ repo, base, head = 'HEAD', report, config = join(repo, 'ship.json'), extractors = KINDS }) {
  const layers = layersOf(config)
  if (!layers.length) return null
  const baseCommit = git(repo, 'rev-parse', `${base}^{commit}`)
  const headCommit = git(repo, 'rev-parse', `${head}^{commit}`)
  const changed = git(repo, 'diff', '--name-only', `${baseCommit}...${headCommit}`).split('\n').filter(Boolean)
  const touched = layers.filter((layer) => touches(layer, changed))
  const untouched = layers.filter((layer) => !touched.includes(layer)).map((layer) => layer.name)
  const records = []
  const graphs = []
  const texts = []
  if (touched.length) {
    const scratch = mkdtempSync(join(tmpdir(), 'design-diff-'))
    const links = [...new Set(touched.flatMap((layer) => layer.link ?? []))]
    const removals = []
    try {
      const at = {}
      for (const [side, commit] of [['base', baseCommit], ['head', headCommit]]) {
        removals.push(checkout(repo, commit, join(scratch, side), links))
        at[side] = { root: join(scratch, side), scratch }
      }
      for (const layer of touched) {
        const { text, record, archify: drawn } = layerSection(layer, await read(layer, at.base, extractors), await read(layer, at.head, extractors), changed)
        records.push(record)
        if (text) texts.push(text)
        if (drawn) graphs.push({ type: 'architecture', title: layer.name, candidate: drawn })
      }
    } finally {
      for (const remove of removals) remove()
      rmSync(scratch, { recursive: true, force: true })
    }
  }
  const same = records.filter((record) => record.unchanged).map((record) => record.name)
  const intro = [
    `Drawn from the code at base \`${baseCommit.slice(0, 9)}\` and head \`${headCommit.slice(0, 9)}\` by software-factory's design/design-diff.mjs, with no model. Green is added, red and dashed is removed, amber is changed, grey is unchanged and shown for context. A part marked "inferred" is not declared by a registry.`,
    same.length && `No design change in: ${same.join(', ')}.`,
    untouched.length && `Not touched by this change: ${untouched.join(', ')}.`,
  ].filter(Boolean).join(' ')
  const text = `## Design diff\n\n${intro}\n\n${texts.join('\n\n')}`.trimEnd() + '\n'
  mkdirSync(report, { recursive: true })
  writeFileSync(join(report, 'design.md'), text)
  writeFileSync(join(report, 'design.json'), JSON.stringify({ base: baseCommit, head: headCommit, layers: records }, null, 2) + '\n')
  // The same layers as archify architectures (libexec/review_graphs.py draws them on the review page; design.md keeps Mermaid for GitHub).
  writeFileSync(join(report, 'design-graphs.json'), JSON.stringify({ graphs }, null, 2) + '\n')
  return { drawn: texts.length, records }
}

/**
 * The whole graph of one layer at a commit, for a page that shows the system as it is, such as the plugs and sockets. It is read from
 * a throwaway checkout too, so an extractor never writes into the repository's own (terraform init would).
 */
export async function draw(repo, name, config = join(repo, 'ship.json'), extractors = KINDS, ref = 'HEAD') {
  const layer = layersOf(config).find((candidate) => candidate.name === name)
  if (!layer) throw new Error(`${config} has no design layer named ${name}`)
  const scratch = mkdtempSync(join(tmpdir(), 'design-draw-'))
  const remove = checkout(repo, git(repo, 'rev-parse', `${ref}^{commit}`), join(scratch, 'head'), layer.link ?? [])
  try {
    const { graph, error } = await read(layer, { root: join(scratch, 'head'), scratch }, extractors)
    if (error) throw new Error(error)
    return mermaid({ nodes: graph.nodes.map((node) => ({ ...node, status: 'context' })), edges: graph.edges.map((edge) => ({ ...edge, status: 'context' })) })
  } finally {
    remove()
    rmSync(scratch, { recursive: true, force: true })
  }
}

export function parseArgs(words) {
  const args = {}
  for (let at = 0; at < words.length; at++) {
    if (!words[at].startsWith('--')) throw new Error(`unexpected argument ${words[at]}`)
    const value = words[at + 1]
    if (value === undefined || value.startsWith('--')) throw new Error(`${words[at]} needs a value`)
    args[words[at].slice(2)] = value
    at++
  }
  return args
}

const USAGE = 'usage: design-diff.mjs --repo <dir> --base <ref> [--head <ref>] [--config <ship.json>] --report <dir> | --repo <dir> [--config <ship.json>] [--head <ref>] --draw <layer>'

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  let args
  try {
    args = parseArgs(process.argv.slice(2))
  } catch (error) {
    console.error(`design-diff: ${error.message}\n${USAGE}`)
    process.exit(2)
  }
  const repo = resolve(args.repo ?? '.')
  const config = resolve(args.config ?? join(repo, 'ship.json'))
  try {
    if (args.draw) console.log(await draw(repo, args.draw, config, KINDS, args.head ?? 'HEAD'))
    else if (args.base && args.report) {
      const done = await designDiff({ repo, base: args.base, head: args.head, report: resolve(args.report), config })
      console.log(done ? `design.md: ${done.drawn} layer${done.drawn === 1 ? '' : 's'} drawn` : 'design.md: ship.json declares no design layers')
    } else {
      console.error(USAGE)
      process.exit(2)
    }
  } catch (error) {
    console.error(`design-diff: ${error.message}`)
    process.exit(1)
  }
}
