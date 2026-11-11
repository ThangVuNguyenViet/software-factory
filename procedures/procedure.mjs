#!/usr/bin/env node
// Procedures as YAML: `check` validates, `graph` prints Mermaid. The graph is derived from the YAML alone.
//   node procedure.mjs check|graph <file.procedure.yaml>
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { parse } from 'yaml'

const KINDS = ['command', 'agents', 'human', 'end']
const RUNNER = { command: 'bin/ship', agents: 'AO', human: 'owner', end: '' }

export const load = (path) => parse(readFileSync(path, 'utf8'))

/** Every edge: declared dependencies, and the labelled outcomes of a human step. `loop` edges go back and are bounded. */
export function edges(procedure) {
  return procedure.nodes.flatMap((node) => [
    ...(node.depends_on ?? []).map((from) => ({ from, to: node.id })),
    ...(node.outcomes ?? []).map((outcome) => ({ from: node.id, to: outcome.to, label: outcome.label, loop: !!outcome.loop, max: outcome.max })),
  ])
}

/** The problems of a procedure, as sentences; empty when it is sound. */
export function check(procedure) {
  const problems = []
  const ids = procedure.nodes.map((node) => node.id)
  for (const id of new Set(ids.filter((id, at) => ids.indexOf(id) !== at))) problems.push(`duplicate node id ${id}`)
  for (const node of procedure.nodes) if (!KINDS.includes(node.kind)) problems.push(`${node.id}: unknown kind ${node.kind}`)
  if (procedure.nodes.filter((node) => node.kind === 'end').length !== 1) problems.push('exactly one end node is required')
  const all = edges(procedure)
  for (const edge of all) for (const id of [edge.from, edge.to]) if (!ids.includes(id)) problems.push(`edge ${edge.from} -> ${edge.to}: unknown node ${id}`)
  for (const edge of all.filter((edge) => edge.loop)) if (!Number.isInteger(edge.max) || edge.max < 1) problems.push(`loop ${edge.from} -> ${edge.to} needs max, a positive number of rounds`)
  // The forward edges must form a DAG; loops are the only way back.
  const forward = all.filter((edge) => !edge.loop)
  const state = new Map()
  const visit = (id, path) => {
    if (state.get(id) === 'done') return
    if (state.get(id) === 'open') { problems.push(`cycle without a bounded loop: ${[...path, id].join(' -> ')}`); return }
    state.set(id, 'open')
    for (const edge of forward.filter((edge) => edge.from === id)) visit(edge.to, [...path, id])
    state.set(id, 'done')
  }
  for (const id of ids) visit(id, [])
  const reached = new Set(forward.map((edge) => edge.to))
  for (const node of procedure.nodes.slice(1)) if (!reached.has(node.id)) problems.push(`${node.id} is not reachable from any step`)
  return problems
}

/** Mermaid flowchart; each node says who runs it, and loops show their round limit. */
export function graph(procedure) {
  const shape = { command: ['[', ']'], agents: ['[[', ']]'], human: ['{', '}'], end: ['([', '])'] }
  const label = (node) => [node.title ?? node.id, RUNNER[node.kind] && `runs in ${RUNNER[node.kind]}`].filter(Boolean).join('<br/>')
  const lines = ['flowchart TD']
  for (const node of procedure.nodes) lines.push(`  ${node.id}${shape[node.kind][0]}"${label(node).replaceAll('"', "'")}"${shape[node.kind][1]}`)
  for (const edge of edges(procedure)) {
    const text = edge.label ? `${edge.label}${edge.loop ? `, at most ${edge.max}x` : ''}` : ''
    lines.push(`  ${edge.from} ${edge.loop ? '-.->' : '-->'}${text ? `|"${text}"|` : ''} ${edge.to}`)
  }
  lines.push('  classDef agents fill:#e8f1ff,stroke:#3b82f6', '  classDef human fill:#fff3cd,stroke:#d4a017')
  for (const kind of ['agents', 'human']) { const ids = procedure.nodes.filter((node) => node.kind === kind).map((node) => node.id); if (ids.length) lines.push(`  class ${ids.join(',')} ${kind}`) }
  return lines.join('\n')
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const [command, file] = process.argv.slice(2)
  if (!['check', 'graph'].includes(command) || !file) { console.error('usage: procedure.mjs check|graph <file.procedure.yaml>'); process.exit(2) }
  const procedure = load(file)
  const problems = check(procedure)
  if (problems.length) { console.error(problems.map((problem) => `- ${problem}`).join('\n')); process.exit(1) }
  if (command === 'check') console.log(`ok: ${procedure.nodes.length} nodes, ${edges(procedure).length} edges`)
  if (command === 'graph') console.log(graph(procedure))
}
