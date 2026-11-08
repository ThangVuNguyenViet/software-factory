#!/usr/bin/env node
// Procedures as YAML: `check` validates, `graph` prints Mermaid, `capsule` compiles the agent steps into a dsh_workflow capsule.
// The graph is derived from the YAML alone, so it cannot differ from what the compiler emits.
//   node procedure.mjs check|graph|capsule <file.procedure.yaml>
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { parse } from 'yaml'

const KINDS = ['command', 'agents', 'human', 'end']
const RUNNER = { command: 'bin/ship', agents: 'dsh_workflow', human: 'owner', end: '' }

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

/** The dsh_workflow capsule of an `agents` node: one read-only reviewer, the cheapest review that still has fresh eyes. */
export function capsule(procedure, nodeId) {
  const node = procedure.nodes.find((candidate) => candidate.id === nodeId && candidate.kind === 'agents')
  if (!node) throw new Error(`no agents node ${nodeId}`)
  const source = `async function run(wf, args) {
  const prompt = ${JSON.stringify(node.reviewer)}.replaceAll("{standards}", (args.standards ?? []).join(", ") || "the repository's documented standards").replaceAll("{tickets}", (args.tickets ?? []).join(", ") || "the ticket");
  const where = "Read " + args.reportDir + "/review-diff.patch, which ship review start wrote: the whole change in round 1, only what changed since the last round after that. Read only the other files you need in the working directory.";
  const shape = "Answer with a JSON list of findings, each {class, kind, summary, where}. class names the whole class of mistake, so every instance is fixed at once; where lists every file:line of it with the quote that proves it. kind is bug or security (these block), decision (a choice for the owner) or style (dropped: the linters own style). Evidence-backed findings only.";
  const review = await wf.phase("review", async () => await wf.runAgent({ name: "reviewer", prompt: prompt + "\\n" + where + "\\n" + shape, readOnly: true }));
  return review ? review.finalText : "The review failed.";
}`
  return {
    format: 'dsh.workflow', version: 1, workflowApiVersion: 1, minDshVersion: '0.0.1-rc.2',
    manifest: { name: `${procedure.name}-${nodeId}`, description: node.title ?? nodeId, phases: ['review'], readOnly: true,
      plannedAgents: 1, maxAgents: 1, maxConcurrency: 1, mayUseWorktree: false, patterns: ['classify-and-act'],
      inputSchema: { type: 'object', additionalProperties: false, properties: { reportDir: { type: 'string' }, standards: { type: 'array', items: { type: 'string' } }, tickets: { type: 'array', items: { type: 'string' } } }, required: ['reportDir', 'standards', 'tickets'] } },
    source,
    intent: { taskClass: 'code-review', patterns: ['classify-and-act'], reusableFor: [procedure.description], notFor: ['merging'] },
    inputs: { description: 'Report folder from `ship diff`, the standards files, and the ticket files in the diff.', examples: [{ reportDir: '/report', standards: ['AGENTS.md'], tickets: ['docs/tickets/1.md'] }] },
    requires: { environment: ['git-repo'], modelTiers: ['balanced'] },
    provenance: { createdAt: new Date().toISOString(), dshVersion: '0.2.1-rc.5', pluginVersion: '0.1.2' },
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const [command, file] = process.argv.slice(2)
  if (!['check', 'graph', 'capsule'].includes(command) || !file) { console.error('usage: procedure.mjs check|graph|capsule <file.procedure.yaml>'); process.exit(2) }
  const procedure = load(file)
  const problems = check(procedure)
  if (problems.length) { console.error(problems.map((problem) => `- ${problem}`).join('\n')); process.exit(1) }
  if (command === 'check') console.log(`ok: ${procedure.nodes.length} nodes, ${edges(procedure).length} edges`)
  if (command === 'graph') console.log(graph(procedure))
  if (command === 'capsule') for (const node of procedure.nodes.filter((candidate) => candidate.kind === 'agents')) console.log(JSON.stringify(capsule(procedure, node.id), null, 1))
}
