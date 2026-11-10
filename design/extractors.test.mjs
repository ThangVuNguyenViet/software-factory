import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { command, drizzle, drizzleAst, fastifyRoutes, importsPy, importsTs, loopEvents, parseTerraformGraph, procedure, routeGraph, seams, terraform } from './extractors.mjs'
import { read } from './design-diff.mjs'

const FIXTURES = fileURLToPath(new URL('../tests/fixtures/design/', import.meta.url))
const at = (name) => ({ root: join(FIXTURES, name) })
const ids = (graph) => graph.nodes.map((node) => node.id).sort()
const links = (graph) => graph.edges.map((edge) => `${edge.from} -${edge.kind ?? ''}-> ${edge.to}`).sort()
const hasUv = spawnSync('uv', ['--version']).status === 0

test('imports-ts reads the modules inside the root and their imports from dependency-cruiser, without packages or built-ins', () => {
  const graph = importsTs({ root: 'src', tsconfig: '../tsconfig.json' }, at('imports-ts'))
  assert.deepEqual(ids(graph), ['app.ts', 'lazy.ts', 'routes.ts', 'shape.ts'])
  assert.deepEqual(links(graph), ['app.ts -import-> routes.ts', 'app.ts -import-> shape.ts', 'routes.ts -dynamic import-> lazy.ts'])
  assert.equal(graph.nodes.find((node) => node.id === 'app.ts').file, 'src/app.ts')
})

test('imports-ts draws nothing for a root the commit does not have', () => {
  assert.deepEqual(importsTs({ root: 'absent' }, at('imports-ts')), { nodes: [], edges: [] })
})

test('imports-py reads the package import graph with grimp', { skip: !hasUv && 'uv is not installed' }, () => {
  const graph = importsPy({ root: 'imports-py', package: 'pkg' }, { root: FIXTURES })
  assert.deepEqual(ids(graph), ['pkg', 'pkg.a', 'pkg.b', 'pkg.sub', 'pkg.sub.c'])
  assert.deepEqual(links(graph), ['pkg.a -import-> pkg.b', 'pkg.b -import-> pkg.sub.c'])
  assert.equal(graph.nodes.find((node) => node.id === 'pkg.sub').file, 'imports-py/pkg/sub/__init__.py')
})

test('fastify-routes records the routes Fastify announces, including those of prefixed scopes', () => {
  // A stand-in for Fastify: it announces each instance on the diagnostics channel and calls the onRoute hooks, as Fastify does.
  const scratch = mkdtempSync(join(tmpdir(), 'design-test-'))
  try {
    writeFileSync(join(scratch, 'app.mjs'), `import { channel } from 'node:diagnostics_channel'
const hooks = []
const fastify = { addHook: (name, hook) => name === 'onRoute' && hooks.push(hook) }
channel('fastify.initialization').publish({ fastify })
for (const route of [{ method: 'GET', url: '/health', prefix: '' }, { method: 'HEAD', url: '/health', prefix: '' }, { method: ['POST'], url: '/v1/conversations/', prefix: '/v1/conversations' }]) for (const hook of hooks) hook(route)
`)
    const graph = fastifyRoutes({ run: `node ${join(scratch, 'app.mjs')}` }, { root: scratch })
    assert.deepEqual(ids(graph), ['GET /health', 'POST /v1/conversations/', 'scope /v1/conversations'])
    assert.deepEqual(links(graph), ['scope /v1/conversations -route-> POST /v1/conversations/'])
    assert.throws(() => fastifyRoutes({ run: 'true' }, { root: scratch }), /built no Fastify app with routes/)
  } finally {
    rmSync(scratch, { recursive: true, force: true })
  }
})

test('routeGraph leaves out the HEAD routes Fastify adds by itself', () => {
  assert.deepEqual(ids(routeGraph([{ method: ['GET', 'HEAD'], url: '/a' }, { method: 'HEAD', url: '/a' }])), ['GET /a'])
})

test('drizzle reads tables, columns and foreign keys from the pgTable syntax tree', () => {
  const graph = drizzle({ files: ['schema.ts'] }, at('drizzle'))
  assert.deepEqual(ids(graph), ['conversations', 'messages'])
  assert.deepEqual(links(graph), ['messages -references-> conversations'])
  const messages = graph.nodes.find((node) => node.id === 'messages')
  assert.equal(messages['column conversation_id'], 'uuid not null')
  assert.equal(messages['column id'], 'uuid primary key')
  assert.equal(drizzleAst([]).nodes.length, 0)
})

test("drizzle prefers drizzle-kit's newest snapshot when the layer names its folder", () => {
  const graph = drizzle({ snapshots: 'drizzle' }, at('drizzle'))
  assert.deepEqual(ids(graph), ['conversations', 'users'])
  assert.deepEqual(links(graph), ['users -references-> conversations'])
  assert.equal(graph.nodes.find((node) => node.id === 'users').file, 'drizzle/meta')
})

test('procedure and loop-events draw the steps and their order', () => {
  const steps = procedure({ files: ['*.procedure.yaml'] }, at('procedures'))
  assert.deepEqual(ids(steps), ['review:done', 'review:owner', 'review:start'])
  assert.deepEqual(links(steps), ['review:owner -changes-> review:start', 'review:owner -ship-> review:done', 'review:start -then-> review:owner'])
  const loop = loopEvents({ files: ['loop.yaml'] }, at('procedures'))
  assert.deepEqual(ids(loop), ['event:merge', 'event:ship', 'step:housekeep', 'step:sweep'])
  assert.equal(loop.edges.filter((edge) => edge.from === 'step:housekeep').length, 1)
  assert.equal(loop.nodes.find((node) => node.id === 'step:sweep').script, 'scripts/sweep.py')
})

test('terraform reads resources and modules from the DOT text of terraform graph', () => {
  const graph = parseTerraformGraph(readFileSync(join(FIXTURES, 'terraform-graph.dot'), 'utf8'), 'infra/app')
  assert.deepEqual(ids(graph), ['aws_s3_bucket.state', 'aws_iam_role.task', 'module.network'].sort())
  assert.deepEqual(links(graph), ['aws_iam_role.task --> aws_s3_bucket.state', 'module.network --> aws_iam_role.task'])
})

test('terraform that cannot run becomes a note, never a failure', async () => {
  const before = process.env.DESIGN_TERRAFORM
  process.env.DESIGN_TERRAFORM = '/nonexistent/terraform'
  try {
    const result = await read({ name: 'Infra', kind: 'terraform', dir: '.' }, { root: FIXTURES })
    assert.match(result.error, /not installed/)
  } finally {
    if (before === undefined) delete process.env.DESIGN_TERRAFORM
    else process.env.DESIGN_TERRAFORM = before
  }
  assert.deepEqual(terraform({ dir: 'absent' }, { root: FIXTURES }), { nodes: [], edges: [] })
})

test('seams draws only what is declared: sockets, the plugs that fill them, and the plug each manifest picks', () => {
  const graph = seams({ registry: 'studio/seams.ts', plugs: 'studio', manifests: ['tenants/*/*.json'] }, at('seams'))
  assert.deepEqual(ids(graph), ['manifest:tenants/acme/staging.json', 'plug:job-records-postgres-module', 'plug:workspace-s3-module', 'socket:jobRecords', 'socket:workspace'])
  assert.deepEqual(links(graph), ['manifest:tenants/acme/staging.json -workspace-> plug:workspace-s3-module', 'plug:job-records-postgres-module -fills-> socket:jobRecords', 'plug:workspace-s3-module -fills-> socket:workspace'])
  const node = (id) => graph.nodes.find((candidate) => candidate.id === id)
  // Where a plug can run is declared nowhere, so an AWS SDK import (workspace-s3-module loads one through cloud.ts) adds nothing.
  assert.deepEqual(node('plug:workspace-s3-module'), { id: 'plug:workspace-s3-module', label: 'workspace-s3-module', file: 'studio/workspace-s3-module.ts' })
  assert.equal(node('socket:workspace').label, 'socket workspace')
  assert.equal(node('socket:jobRecords').label, 'socket jobRecords · no plug chosen')
  assert.ok(graph.nodes.every((candidate) => !candidate.inferred && !('gap' in candidate) && !('runs' in candidate)))
  assert.match(node('manifest:tenants/acme/staging.json').label, /no plug in: jobRecords/)
  assert.equal(node('manifest:tenants/acme/staging.json')['settings workspace'], '{"bucket":"acme"}')
})

test('command reads the graph a repository command prints or writes to {out}', () => {
  assert.deepEqual(command({ run: `echo '{"nodes":[{"id":"a"}],"edges":[]}'` }, { root: FIXTURES }), { nodes: [{ id: 'a' }], edges: [] })
  assert.deepEqual(command({ run: `printf '{"nodes":[],"edges":[{"from":"a","to":"b"}]}' > {out}` }, { root: FIXTURES }).edges, [{ from: 'a', to: 'b' }])
  assert.throws(() => command({ run: 'exit 3' }, { root: FIXTURES }), /exited 3/)
})
