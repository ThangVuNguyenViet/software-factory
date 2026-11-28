#!/usr/bin/env node
// A driver-tree recipe on Archify's `tree` type (owner, 2026-11-29): a metric split into the numbers that move it, each node showing its value and
// how it is made. The tree itself is drawn by Archify (`finalize tree`); this only turns a metric description into the candidate.
//
//   node archify-additions/driver-tree.mjs <in.json> <candidate.json>
//   in: {title, output, root: {label, value, formula?, children?: [...]}}      e.g. new buyers = reached × tried × bought
//
// A node's sublabel reads `<value> · <formula>`. A parent whose `formula` is `a × b` must have exactly those children, so a driver the tree
// leaves out is caught here, not on the page.
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

export function driverTree({ title, output = 'driver-tree.html', subtitle = 'Each number is made from the ones below it.', root }) {
  const nodes = [];
  const seen = new Set();
  const walk = (node, parent) => {
    const id = node.id || node.label.toLowerCase().replace(/[^a-z0-9]+/gu, '_').replace(/^_|_$/gu, '');
    if (seen.has(id)) throw new Error(`the driver ${node.label} is used twice (id ${id}); a driver belongs to one parent`);
    seen.add(id);
    const kids = node.children ?? [];
    if (node.formula && kids.length) {
      const parts = node.formula.split(/\s*[×x*+/-]\s*/u).map((p) => p.trim().toLowerCase());
      const names = kids.map((k) => k.label.toLowerCase());
      const missing = parts.filter((p) => !names.includes(p));
      if (missing.length) throw new Error(`${node.label} = ${node.formula}, but ${missing.join(', ')} is not one of its children (${names.join(', ')})`);
    }
    nodes.push({ id, label: node.label, ...(parent ? { parent } : {}), sublabel: [node.value, node.formula].filter(Boolean).join(' · ') });
    for (const kid of kids) walk(kid, id);
  };
  walk(root, undefined);
  return { schema_version: 1, diagram_type: 'tree', meta: { title, subtitle, output, quality_profile: 'showcase' }, nodes };
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [input, output] = process.argv.slice(2);
  if (!input || !output) { console.error('usage: node archify-additions/driver-tree.mjs <in.json> <candidate.json>'); process.exit(2); }
  try { writeFileSync(output, `${JSON.stringify(driverTree(JSON.parse(readFileSync(input, 'utf8'))), null, 1)}\n`); console.log(`driver-tree: wrote ${output}`); } catch (error) { console.error(`driver-tree: ${error.message}`); process.exit(1); }
}
