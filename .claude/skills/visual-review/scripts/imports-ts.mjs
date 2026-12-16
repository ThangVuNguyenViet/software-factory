#!/usr/bin/env node
// Prints the TS/JS import graph of one folder as design-diff JSON, read by dependency-cruiser. It runs in its own process for each
// checkout, because dependency-cruiser caches what it read by path relative to the working folder, and the base and head checkouts
// share those paths. Its TypeScript must be 5.x: dependency-cruiser 16 silently finds no module under TypeScript 6.
//   node imports-ts.mjs <folder> <tsconfig, relative to the folder, or "-"> [<excluded path pattern> ...]
import { cruise } from 'dependency-cruiser'

const [dir, tsConfig, ...exclude] = process.argv.slice(2)
process.chdir(dir)
const result = await cruise(
  ['.'],
  { tsPreCompilationDeps: true, doNotFollow: { path: 'node_modules' }, exclude: { path: ['node_modules', ...exclude] } },
  {},
  tsConfig && tsConfig !== '-' ? { tsConfig: { fileName: tsConfig } } : {},
)
const inside = (path) => !path.includes('node_modules') && !path.startsWith('..')
const modules = result.output.modules.filter((module) => !module.coreModule && !module.couldNotResolve && inside(module.source))
const nodes = modules.map((module) => ({ id: module.source, label: module.source }))
const edges = modules.flatMap((module) =>
  module.dependencies
    .filter((dependency) => !dependency.coreModule && !dependency.couldNotResolve && inside(dependency.resolved))
    .map((dependency) => ({ from: module.source, to: dependency.resolved, kind: dependency.dynamic ? 'dynamic import' : 'import' })),
)
process.stdout.write(JSON.stringify({ nodes, edges }))
