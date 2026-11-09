// Each layer kind reads a graph from what the code declares: a framework's own registry (Fastify's onRoute, drizzle-kit's snapshot,
// Terraform's graph), an import graph tool (dependency-cruiser, grimp), a YAML procedure, a deployment manifest, or a repository
// command that prints the graph. None of them guesses with a regex over source text. A graph is
// { nodes: [{ id, label?, file?, inferred?, ...fields }], edges: [{ from, to, kind? }] }; `file` is relative to the repository.
import { spawnSync } from 'node:child_process'
import { appendFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, dirname, join, relative } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import ts from 'typescript'
import { parse } from 'yaml'
import { edges as procedureEdges } from '../procedures/procedure.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
/** grimp is pinned here and run through uv, the way ship.json pins ruff, since software-factory has no Python project file. */
export const GRIMP = 'grimp==3.19'

const files = (root, patterns) => {
  const listed = spawnSync('git', ['-C', root, 'ls-files', '--cached', '--others', '--exclude-standard', '--', ...patterns], { encoding: 'utf8' })
  if (listed.status !== 0) throw new Error(listed.stderr.trim() || 'git ls-files failed')
  return listed.stdout.split('\n').filter(Boolean).sort()
}

const run = (command, args, options, name = `${basename(command)} ${args.filter((arg) => !arg.startsWith('-chdir=')).slice(0, 2).join(' ')}`) => {
  const done = spawnSync(command, args, { encoding: 'utf8', maxBuffer: 64 << 20, ...options })
  if (done.error) throw new Error(`${command}: ${done.error.code === 'ENOENT' ? 'not installed' : done.error.message}`)
  if (done.status !== 0) {
    const lines = (done.stderr || done.stdout).replace(/\u001b\[[0-9;]*m/g, '').split('\n').map((line) => line.replace(/^[│╷╵\s]+/, '').trim()).filter(Boolean)
    const at = lines.findIndex((line) => /^Error\b/.test(line))
    throw new Error(`${name} exited ${done.status ?? done.signal}: ${(at >= 0 ? lines.slice(at, at + 2) : lines.slice(-3)).join(' ')}`)
  }
  return done.stdout
}

const dedupe = (edges) => [...new Map(edges.map((edge) => [`${edge.kind ?? ''} ${edge.from} ${edge.to}`, edge])).values()]

/** A repository command prints the graph as JSON, or writes it to {out}. {root} is the checkout drawn. */
export function command(layer, { root }) {
  const scratch = mkdtempSync(join(tmpdir(), 'design-diff-'))
  try {
    const out = join(scratch, 'graph.json')
    const line = layer.run.replaceAll('{root}', root).replaceAll('{out}', out)
    const printed = run('sh', ['-c', line], { cwd: join(root, layer.cwd ?? '.'), timeout: (layer.timeout ?? 300) * 1000 }, 'the layer command')
    const graph = JSON.parse(layer.run.includes('{out}') ? readFileSync(out, 'utf8') : printed)
    return { nodes: graph.nodes ?? [], edges: graph.edges ?? [] }
  } finally {
    rmSync(scratch, { recursive: true, force: true })
  }
}

/**
 * TS/JS module imports from dependency-cruiser. Its TypeScript must be 5.x: 16.x silently finds no module under TypeScript 6, so
 * design/package.json pins both. Only modules inside `root` are nodes; packages and node built-ins are left out.
 */
export function importsTs(layer, { root }) {
  const dir = join(root, layer.root)
  if (!existsSync(dir)) return { nodes: [], edges: [] }
  const tsConfig = layer.tsconfig ?? ['tsconfig.json', '../tsconfig.json'].find((name) => existsSync(join(dir, name))) ?? '-'
  const graph = JSON.parse(run(process.execPath, [join(HERE, 'imports-ts.mjs'), dir, tsConfig, ...(layer.exclude ?? [])], { timeout: 300_000 }))
  if (!graph.nodes.length && files(dir, ['*.ts', '*.tsx', '*.js', '*.mjs']).length) throw new Error(`dependency-cruiser found no module in ${layer.root}, which has source files; check \`depcruise --info\``)
  return { nodes: graph.nodes.map((node) => ({ ...node, file: join(layer.root, node.id) })), edges: dedupe(graph.edges) }
}

/** Python module imports from grimp, read without importing anything: `package` is found in the layer's `root` folder. */
export function importsPy(layer, { root }) {
  const dir = join(root, layer.root ?? '.')
  if (!existsSync(join(dir, layer.package))) return { nodes: [], edges: [] }
  const printed = run(process.env.DESIGN_UV ?? 'uv', ['run', '--quiet', '--no-project', '--with', GRIMP, 'python', '-I', join(HERE, 'imports-py.py'), dir, layer.package], { timeout: 300_000 })
  const graph = JSON.parse(printed)
  const prefix = relative(root, dir)
  return { nodes: graph.nodes.map((node) => ({ ...node, file: join(prefix, node.file) })), edges: graph.edges }
}

/** Fastify's own route registry: the repository's command builds the app, and a preloaded hook records every route Fastify adds. */
export function fastifyRoutes(layer, { root }) {
  const cwd = join(root, layer.cwd ?? '.')
  if (!existsSync(cwd)) return { nodes: [], edges: [] }
  const scratch = mkdtempSync(join(tmpdir(), 'design-routes-'))
  try {
    const out = join(scratch, 'routes.jsonl')
    appendFileSync(out, '')
    const hook = `--import=${pathToFileURL(join(HERE, 'fastify-routes.mjs')).href}`
    const env = { ...process.env, DESIGN_ROUTES_OUT: out, NODE_OPTIONS: [process.env.NODE_OPTIONS, hook].filter(Boolean).join(' ') }
    run('sh', ['-c', layer.run.replaceAll('{root}', root)], { cwd, env, timeout: (layer.timeout ?? 300) * 1000 }, 'the layer command')
    const routes = readFileSync(out, 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line))
    if (!routes.length) throw new Error(`\`${layer.run}\` built no Fastify app with routes`)
    return routeGraph(routes)
  } finally {
    rmSync(scratch, { recursive: true, force: true })
  }
}

/** Routes as nodes under the scope prefix they were registered in; the HEAD routes Fastify adds by itself are left out. */
export function routeGraph(routes) {
  const nodes = new Map()
  const edges = []
  for (const route of routes) {
    const methods = [route.method].flat().filter((method) => method !== 'HEAD')
    if (!methods.length) continue
    const id = `${methods.join(',')} ${route.url}`
    nodes.set(id, { id, label: id })
    if (route.prefix) {
      nodes.set(`scope ${route.prefix}`, { id: `scope ${route.prefix}`, label: `${route.prefix} scope` })
      edges.push({ from: `scope ${route.prefix}`, to: id, kind: 'route' })
    }
  }
  return { nodes: [...nodes.values()], edges: dedupe(edges) }
}

const parseTs = (file) => ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true)

/** The calls of a builder chain such as `text('x').notNull().references(...)`, root first. */
function chain(node) {
  const calls = []
  let at = node
  while (ts.isCallExpression(at)) {
    const callee = at.expression
    if (ts.isPropertyAccessExpression(callee)) {
      calls.push({ name: callee.name.text, args: at.arguments })
      at = callee.expression
    } else {
      calls.push({ name: callee.getText(), args: at.arguments })
      break
    }
  }
  return calls.reverse()
}

/** Drizzle tables, from drizzle-kit's newest snapshot when the layer names its folder, else from the `pgTable` calls in the schema files. */
export function drizzle(layer, { root }) {
  if (layer.snapshots) {
    const meta = join(root, layer.snapshots, 'meta')
    if (!existsSync(join(meta, '_journal.json'))) return { nodes: [], edges: [] }
    const newest = JSON.parse(readFileSync(join(meta, '_journal.json'), 'utf8')).entries.at(-1)
    return drizzleSnapshot(JSON.parse(readFileSync(join(meta, `${String(newest.idx).padStart(4, '0')}_snapshot.json`), 'utf8')), join(layer.snapshots, 'meta'))
  }
  return drizzleAst(files(root, layer.files ?? ['*.ts']).map((file) => ({ file, source: parseTs(join(root, file)) })))
}

const column = (fields) => [fields.type, fields.primaryKey && 'primary key', fields.notNull && 'not null', fields.unique && 'unique'].filter(Boolean).join(' ')

export function drizzleSnapshot(snapshot, file) {
  const nodes = []
  const edges = []
  for (const table of Object.values(snapshot.tables ?? {})) {
    const fields = Object.fromEntries(Object.values(table.columns ?? {}).map((col) => [`column ${col.name}`, column(col)]))
    nodes.push({ id: table.name, label: table.name, file, ...fields })
    for (const key of Object.values(table.foreignKeys ?? {})) edges.push({ from: table.name, to: key.tableTo, kind: 'references' })
  }
  return { nodes, edges: dedupe(edges) }
}

export function drizzleAst(sources) {
  const tables = []
  for (const { file, source } of sources) {
    const visit = (node) => {
      if (ts.isVariableDeclaration(node) && node.initializer && ts.isCallExpression(node.initializer) && node.initializer.expression.getText() === 'pgTable') {
        const [name, shape] = node.initializer.arguments
        if (name && ts.isStringLiteral(name) && shape && ts.isObjectLiteralExpression(shape)) tables.push({ variable: node.name.getText(), name: name.text, shape, file })
      }
      ts.forEachChild(node, visit)
    }
    visit(source)
  }
  const byVariable = new Map(tables.map((table) => [table.variable, table.name]))
  const nodes = []
  const edges = []
  for (const table of tables) {
    const fields = {}
    for (const property of table.shape.properties.filter(ts.isPropertyAssignment)) {
      const calls = chain(property.initializer)
      const named = calls[0]?.args[0]
      const has = (name) => calls.some((call) => call.name === name)
      fields[`column ${named && ts.isStringLiteral(named) ? named.text : property.name.getText()}`] = column({ type: calls[0]?.name, primaryKey: has('primaryKey'), notNull: has('notNull'), unique: has('unique') })
      for (const reference of calls.filter((call) => call.name === 'references')) {
        const target = reference.args[0]
        const body = target && ts.isArrowFunction(target) ? target.body : null
        const variable = body && ts.isPropertyAccessExpression(body) ? body.expression.getText() : null
        if (variable && byVariable.has(variable)) edges.push({ from: table.name, to: byVariable.get(variable), kind: 'references' })
      }
    }
    nodes.push({ id: table.name, label: table.name, file: table.file, ...fields })
  }
  return { nodes, edges: dedupe(edges) }
}

/** Procedures as YAML (software-factory's procedure format): each step is a node, `depends_on` and outcomes are edges. */
export function procedure(layer, { root }) {
  const nodes = []
  const edges = []
  for (const file of files(root, layer.files)) {
    const doc = parse(readFileSync(join(root, file), 'utf8'))
    const at = (id) => `${doc.name ?? file}:${id}`
    for (const node of doc.nodes ?? []) nodes.push({ id: at(node.id), label: `${doc.name ?? file}: ${node.title ?? node.id}`, file, kind: node.kind, run: node.run })
    for (const edge of procedureEdges(doc)) edges.push({ from: at(edge.from), to: at(edge.to), kind: edge.label ?? 'then' })
  }
  return { nodes, edges: dedupe(edges) }
}

/** The ticket loop's events (loop.yaml `events: {event: [step, ...]}`): each event runs its steps in order. */
export function loopEvents(layer, { root }) {
  const nodes = new Map()
  const edges = []
  for (const file of files(root, layer.files)) {
    const doc = parse(readFileSync(join(root, file), 'utf8'))
    for (const [event, steps] of Object.entries(doc.events ?? {})) {
      nodes.set(`event:${event}`, { id: `event:${event}`, label: `on ${event}`, file })
      let from = `event:${event}`
      for (const step of steps) {
        nodes.set(`step:${step}`, { id: `step:${step}`, label: step, file, script: doc.run?.[step]?.script })
        edges.push({ from, to: `step:${step}`, kind: 'then' })
        from = `step:${step}`
      }
    }
  }
  return { nodes: [...nodes.values()], edges: dedupe(edges) }
}

/**
 * Terraform's own dependency graph of a root (`terraform graph`), with no credentials. `init -backend=false` is not enough: graph
 * refuses to run while a declared remote backend (s3, gcs) is uninitialised. So, in the throwaway checkout only, an override file
 * swaps the backend for a local one in a scratch folder, and `init` downloads the providers into a shared plugin cache. No remote
 * state is read, no cloud credential is passed (they are removed from the environment), and `plan` is never run, because it needs
 * credentials, which stay with the owner. The layer's `binary` or DESIGN_TERRAFORM names another terraform, for a root whose
 * required_version the installed one does not meet.
 */
export function terraform(layer, { root, scratch }) {
  const dir = join(root, layer.dir)
  if (!existsSync(dir)) return { nodes: [], edges: [] }
  const binary = layer.binary?.replace(/^~/, process.env.HOME) ?? process.env.DESIGN_TERRAFORM ?? 'terraform'
  const data = mkdtempSync(join(scratch ?? tmpdir(), 'tf-data-'))
  const cache = join(scratch ?? tmpdir(), 'tf-plugin-cache')
  mkdirSync(cache, { recursive: true })
  const secret = /^(AWS_|AZURE_|ARM_|GOOGLE_|GCLOUD_|CLOUDSDK_|TF_VAR_|TF_TOKEN_)/
  const env = { ...Object.fromEntries(Object.entries(process.env).filter(([name]) => !secret.test(name))), TF_DATA_DIR: data, TF_PLUGIN_CACHE_DIR: cache, TF_IN_AUTOMATION: '1', TF_INPUT: '0' }
  writeFileSync(join(dir, 'design_diff_override.tf'), `terraform {\n  backend "local" {\n    path = ${JSON.stringify(join(data, 'terraform.tfstate'))}\n  }\n}\n`)
  try {
    run(binary, [`-chdir=${dir}`, 'init', '-input=false', '-no-color'], { env, timeout: 600_000 })
    return parseTerraformGraph(run(binary, [`-chdir=${dir}`, 'graph'], { env, timeout: 120_000 }), layer.dir)
  } finally {
    rmSync(join(dir, 'design_diff_override.tf'), { force: true })
    rmSync(data, { recursive: true, force: true })
  }
}

const SKIP = /^(provider|var|local|output|meta|root|module\.[^.]+\.(var|local|output))\b/

/** Resources and modules of a `terraform graph` DOT text, in the old (`[root] x (expand)`) and the 1.7+ form. */
export function parseTerraformGraph(dot, dir = '') {
  const clean = (name) => name.replace(/^\[root\] /, '').replace(/ \((expand|close)\)$/, '')
  const keep = (raw) => !raw.includes('(close)') && !SKIP.test(clean(raw)) && clean(raw) !== 'root'
  const nodes = new Map()
  const edges = []
  for (const line of dot.split('\n')) {
    const edge = line.match(/^\s*"([^"]+)"\s*->\s*"([^"]+)"/)
    const node = line.match(/^\s*"([^"]+)"\s*\[/)
    if (edge) {
      for (const raw of [edge[1], edge[2]]) if (keep(raw)) nodes.set(clean(raw), { id: clean(raw), label: clean(raw), file: dir })
      if (keep(edge[1]) && keep(edge[2]) && clean(edge[1]) !== clean(edge[2])) edges.push({ from: clean(edge[1]), to: clean(edge[2]) })
    } else if (node && keep(node[1])) nodes.set(clean(node[1]), { id: clean(node[1]), label: clean(node[1]), file: dir })
  }
  return { nodes: [...nodes.values()], edges: dedupe(edges) }
}

/** The packages a module imports and the names it exports, read from its syntax tree. */
function moduleFacts(file) {
  const source = parseTs(file)
  const imports = []
  const exports = new Set()
  for (const statement of source.statements) {
    if ((ts.isImportDeclaration(statement) || ts.isExportDeclaration(statement)) && statement.moduleSpecifier && ts.isStringLiteral(statement.moduleSpecifier)) {
      const typeOnly = ts.isImportDeclaration(statement) ? !!statement.importClause?.isTypeOnly : statement.isTypeOnly
      if (!typeOnly) imports.push(statement.moduleSpecifier.text)
    }
    if (ts.isExportDeclaration(statement) && statement.exportClause && ts.isNamedExports(statement.exportClause)) for (const element of statement.exportClause.elements) exports.add(element.name.text)
    if (!(ts.canHaveModifiers(statement) && ts.getModifiers(statement)?.some((modifier) => modifier.kind === ts.SyntaxKind.ExportKeyword))) continue
    if (ts.isVariableStatement(statement)) for (const declaration of statement.declarationList.declarations) exports.add(declaration.name.getText())
    else if (statement.name) exports.add(statement.name.getText())
  }
  return { source, imports, exports }
}

/** The packages a module reaches through its own value imports and those of the local modules it imports, transitively. */
function packagesReached(file, seen = new Set()) {
  if (seen.has(file) || !existsSync(file)) return []
  seen.add(file)
  return moduleFacts(file).imports.flatMap((specifier) => {
    if (!specifier.startsWith('.')) return [specifier]
    const target = join(dirname(file), specifier)
    const candidates = [target, target.replace(/\.js$/, '.ts'), target.replace(/\.mjs$/, '.mts'), `${target}.ts`, join(target, 'index.ts')]
    return packagesReached(candidates.find((candidate) => existsSync(candidate) && statSync(candidate).isFile()) ?? target, seen)
  })
}

/** The registry object `name` (`export const SEAM_SOURCES = { seam: 'exportName', ... } as const`): each socket and the export that fills it. */
function registryObject(file, name) {
  const { source } = moduleFacts(file)
  let found = null
  const visit = (node) => {
    if (!found && ts.isVariableDeclaration(node) && node.name.getText() === name && node.initializer) {
      let init = node.initializer
      while (ts.isAsExpression(init) || ts.isSatisfiesExpression(init) || ts.isParenthesizedExpression(init)) init = init.expression
      if (ts.isObjectLiteralExpression(init)) found = Object.fromEntries(init.properties.filter((p) => ts.isPropertyAssignment(p) && ts.isStringLiteral(p.initializer)).map((p) => [p.name.getText().replace(/^['"]|['"]$/g, ''), p.initializer.text]))
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  if (!found) throw new Error(`${name} not found in ${basename(file)}`)
  return found
}

/**
 * Plugs and sockets of a deployment. The sockets are the keys of the registry object (`registry` file, `object` name); the plugs are
 * the modules in `plugs` that export a socket's source and a settingsSchema; each manifest (`manifests` globs) picks one plug per
 * socket under its `seams` key. Whether a plug is bound to one cloud is not declared by the registry: it is read from the packages
 * the plug loads through its static value imports, followed through local modules (`cloud`: {"AWS": "@aws-sdk/"}), and labelled
 * inferred. A socket whose every plug loads a cloud SDK is marked a gap.
 */
export function seams(layer, { root }) {
  const registryFile = join(root, layer.registry)
  if (!existsSync(registryFile)) return { nodes: [], edges: [] }
  const sources = registryObject(registryFile, layer.object ?? 'SEAM_SOURCES')
  const sockets = Object.keys(sources)
  const cloud = Object.entries(layer.cloud ?? {})
  const plugsDir = join(root, layer.plugs)
  const plugs = []
  for (const name of readdirSync(plugsDir).filter((entry) => /\.(ts|mjs|js)$/.test(entry) && !entry.endsWith('.d.ts') && statSync(join(plugsDir, entry)).isFile()).sort()) {
    const facts = moduleFacts(join(plugsDir, name))
    const fills = sockets.filter((socket) => facts.exports.has(sources[socket]))
    if (!fills.length || !facts.exports.has('settingsSchema')) continue
    const reached = cloud.length ? packagesReached(join(plugsDir, name)) : []
    const only = cloud.filter(([, prefix]) => reached.some((specifier) => specifier.startsWith(prefix))).map(([provider]) => provider)
    plugs.push({ name: name.replace(/\.(ts|mjs|js)$/, ''), file: join(layer.plugs, name), fills, clouds: only })
  }
  const nodes = new Map()
  const edges = []
  for (const socket of sockets) {
    const gap = !plugs.some((plug) => plug.fills.includes(socket) && !plug.clouds.length)
    nodes.set(`socket:${socket}`, { id: `socket:${socket}`, label: `socket ${socket}${gap && cloud.length ? ' · gap: every plug needs a cloud SDK' : ''}`, file: layer.registry, gap: gap && cloud.length > 0 })
  }
  for (const plug of plugs) {
    const runs = plug.clouds.length ? `needs ${plug.clouds.join(', ')} SDK` : 'no cloud SDK'
    nodes.set(`plug:${plug.name}`, { id: `plug:${plug.name}`, label: cloud.length ? `${plug.name} · ${runs} (inferred)` : plug.name, file: plug.file, ...(cloud.length ? { runs } : {}) })
    for (const socket of plug.fills) edges.push({ from: `plug:${plug.name}`, to: `socket:${socket}`, kind: 'fills' })
  }
  for (const file of files(root, layer.manifests)) {
    let manifest
    try {
      manifest = JSON.parse(readFileSync(join(root, file), 'utf8'))
    } catch {
      continue
    }
    if (!manifest?.seams || typeof manifest.seams !== 'object') continue
    const empty = sockets.filter((socket) => manifest.seams[socket] == null)
    const settings = Object.fromEntries(Object.entries(manifest.seams).filter(([, entry]) => entry).map(([socket, entry]) => [`settings ${socket}`, JSON.stringify(entry.settings ?? {})]))
    // The empty sockets are in the label only: a socket added to the registry would otherwise mark every manifest as changed.
    nodes.set(`manifest:${file}`, { id: `manifest:${file}`, label: `${file}${empty.length ? ` · no plug in: ${empty.join(', ')}` : ''}`, file, ...settings })
    for (const [socket, entry] of Object.entries(manifest.seams)) {
      if (!entry?.implementation) continue
      const plug = `plug:${entry.implementation}`
      if (!nodes.has(plug)) nodes.set(plug, { id: plug, label: `${entry.implementation} · kept outside ${layer.plugs}`, inferred: true })
      edges.push({ from: `manifest:${file}`, to: plug, kind: socket })
    }
  }
  return { nodes: [...nodes.values()], edges: dedupe(edges) }
}

/** Where each layer kind's nodes and edges come from. The design diff prints it under each picture, so a reader knows how exact it is. */
export const REGISTRY = {
  'imports-ts': 'dependency-cruiser 16 with TypeScript 5',
  'imports-py': `grimp (${GRIMP})`,
  'fastify-routes': "Fastify's onRoute hook while the repository's command builds its app",
  drizzle: "drizzle-kit's newest snapshot, else the pgTable calls in the schema's syntax tree",
  procedure: 'the steps and outcomes of *.procedure.yaml',
  'loop-events': 'the events and steps of loop.yaml',
  terraform: '`terraform graph`, initialised with a local backend in a throwaway checkout and no credentials',
  seams: 'the seam registry, the plug modules that export a seam source, and the deployment manifests',
  command: "the repository's own command",
}

export const KINDS = { command, 'imports-ts': importsTs, 'imports-py': importsPy, 'fastify-routes': fastifyRoutes, drizzle, procedure, 'loop-events': loopEvents, terraform, seams }
