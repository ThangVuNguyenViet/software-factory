// The In/Out click panel (owner, 2026-11-29; closes sf#291): a script step that adds to a finished Archify dataflow page a side panel. Clicking a box
// shows what it does, who owns it, a real-or-stand-in badge, and an In table and an Out table of example data; clicking an arrow shows what travels
// along it with one example; `#focus=<box id>` opens a box. No model call: the data is the examples file the agent wrote.
//
//   injectPanel(html, examples, hint) -> html
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const PANEL = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'panel.html'), 'utf8');

/** Badges appear on the boxes too: each box's tag gets ` · real` or ` · stand-in`, so the page reads before anything is clicked. */
export function badgeTags(candidate, examples) {
  const out = structuredClone(candidate);
  for (const n of out.nodes) {
    const badge = examples.nodes?.[n.id]?.badge;
    if (badge) n.tag = n.tag ? `${n.tag} · ${badge}` : badge;
  }
  return out;
}

export function injectPanel(html, examples, hint) {
  const panel = PANEL.replace('__HINT__', () => hint).replace('__EX__', () => JSON.stringify(examples).replace(/<\//gu, '<\\/'));
  const i = html.lastIndexOf('</body>');
  if (i < 0) throw new Error('the Archify page has no </body> to put the panel before');
  return html.slice(0, i) + panel + html.slice(i);
}
