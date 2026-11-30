// Reading an Orca Item's JSON (orca bot item show <n> --json). Pure.

// PR refs linked to the Item in Orca: { kind: 'pr', ref } or { pr: { ref } } links, or a GitHub pull URL anywhere in a link.
export function linkedPrs(itemJson) {
  const found = new Set();
  const walk = (v, inLinks) => {
    if (Array.isArray(v)) { for (const x of v) walk(x, inLinks); return; }
    if (v && typeof v === 'object') {
      if (v.kind === 'pr' && typeof v.ref === 'string') found.add(v.ref);
      if (v.pr && typeof v.pr === 'object' && typeof v.pr.ref === 'string') found.add(v.pr.ref);
      for (const [k, x] of Object.entries(v)) walk(x, inLinks || k === 'links');
      return;
    }
    if (inLinks && typeof v === 'string') for (const m of v.matchAll(/github\.com\/([\w.-]+\/[\w.-]+)\/pull\/(\d+)/g)) found.add(`${m[1]}#${m[2]}`);
  };
  walk(itemJson, false);
  return [...found];
}
