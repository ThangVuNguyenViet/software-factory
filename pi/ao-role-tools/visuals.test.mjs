// The one-tap visuals page (visuals.mjs), driven through the real role-tools extension as Pi drives it: an agent_before_settle event
// in a terminal session. Gate test of item 9: a reply with a flowchart, a state diagram and a picture path yields one registered page
// with an ao:// link, opened in the Browser panel; in headless Chrome the state diagram fits its box and the browser logs no errors.
// Chat sessions, replies without visuals and failed runs get nothing; a standalone session (no project) still gets its page.

import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { createAoRoleTools } from './role-tools.ts';
import { artifactLink, findVisuals, replyText } from './visuals.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const REVIEW = resolve(HERE, '..', '..', 'review');
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAgAAAAGCAIAAABxZ0isAAAAEklEQVR4nGNgYGD4z8DAwMDAAAAOAAHL0DbyAAAAAElFTkSuQmCC', 'base64');

const REPLY = `The ship flow as it runs now, and the states a PR moves through.

\`\`\`mermaid
flowchart LR
  A[Worker] --> B[capture] --> C[page] --> D[PR draft]
  D --> E[gate queue] --> F{passed?}
  F -->|yes| G[ship/reviewed]
  F -->|no| H[fix]
\`\`\`

\`\`\`mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> PageReady: page built
  PageReady --> Gated: gate passed
  PageReady --> Draft: gate failed
  Gated --> Merged: owner presses Merge
  Gated --> Draft: changes requested
  Merged --> [*]
\`\`\`

The Browser panel after the change: shots/panel.png`;

function workspace() {
  const root = mkdtempSync(join(tmpdir(), 'ao-visuals-'));
  const cwd = join(root, 'repo');
  mkdirSync(join(cwd, 'shots'), { recursive: true });
  writeFileSync(join(cwd, 'shots', 'panel.png'), PNG);
  return { root, cwd, data: join(root, 'ao-data') };
}

// The extension as Pi loads it, with `ao` answered by the harness. `project` is what `ao session get` would say.
function harness({ env, kind = 'worker', answer = () => ({ code: 0, stdout: '' }) }) {
  const handlers = {};
  const calls = [];
  const notices = [];
  const api = {
    on: (name, handler) => { handlers[name] = handler; },
    exec: async (cmd, args) => {
      calls.push([cmd, ...args]);
      if (args[0] === 'session') return { code: 0, stdout: JSON.stringify({ session: { kind, projectId: env.AO_PROJECT_ID ?? '' } }) };
      return answer(args);
    },
    getActiveTools: () => ['read', 'bash'],
    getAllTools: () => [{ name: 'read' }, { name: 'bash' }, { name: 'codemode' }],
    setActiveTools: () => {},
  };
  createAoRoleTools(() => {}, { env })(api);
  const settle = (text, { cwd, outcome = 'completed', ...rest } = {}) => {
    const mode = 'mode' in rest ? rest.mode : 'tui';
    return handlers.agent_before_settle(
      {
        type: 'agent_before_settle',
        outcome,
        entries: [],
        continue: false,
        context: { contextMessages: [{ role: 'user', content: 'Show me the flow' }, { role: 'assistant', content: [{ type: 'text', text }] }] },
      },
      { mode, cwd, hasUI: mode === 'tui', ui: { notify: (...args) => notices.push(args) } },
    );
  };
  return { handlers, calls, notices, settle };
}

const envFor = (data, extra) => ({ HOME: process.env.HOME, AO_DATA_DIR: data, AO_SESSION_ID: 'sf-9', AO_PROJECT_ID: 'software-factory', ...extra });

test('gate: a terminal reply with a flowchart, a state diagram and a picture becomes one registered page with an ao:// link', async () => {
  const { cwd, data } = workspace();
  const env = envFor(data);
  const h = harness({ env });
  const result = await h.settle(REPLY, { cwd });
  assert.ok(result, 'the reply got a page');
  const [entry, ...rest] = result.entries;
  assert.equal(rest.length, 0, 'one page');
  assert.equal(entry.type, 'custom_message');
  assert.equal(entry.display, true);
  assert.match(entry.content, /^Visuals \(2 diagrams, 1 picture\): ao:\/\/sessions\/software-factory\/sf-9\/artifacts\/visuals\/\d{14}-the-ship-flow-as-it-runs-now-and-the\.html$/);
  const page = entry.details.page;
  assert.equal(dirname(page), join(data, 'artifacts', 'sf-9', 'visuals'));
  assert.deepEqual(readdirSync(dirname(page)).filter((name) => name.endsWith('.html')), [page.split('/').pop()]);
  assert.deepEqual(h.calls.filter(([, verb]) => verb !== 'session'), [['ao', 'artifact', 'add', page], ['ao', 'preview', page]]);
  const html = readFileSync(page, 'utf8');
  assert.match(html, /<img src="[^"]+-files\/panel\.png" alt="panel\.png"/);

  // What the owner sees: both diagrams zoomable and inside their boxes (the state diagram is not blown up), the picture loaded.
  const { inside, inspectPage } = await import(pathToFileURL(join(REVIEW, 'page-browser.mjs')).href);
  const seen = await inspectPage(page);
  assert.deepEqual(seen.errors, [], 'no browser errors');
  assert.equal(seen.claudeMeta, 0);
  assert.deepEqual(seen.diagrams.map((d) => d.kind), ['flowchart', 'stateDiagram-v2']);
  for (const diagram of seen.diagrams) {
    assert.ok(diagram.zoomable, `${diagram.kind} zooms and pans`);
    assert.ok(diagram.drawn && inside(diagram.drawn, diagram.box), `${diagram.kind} fits its box: ${JSON.stringify(diagram)}`);
  }
  const states = seen.diagrams[1];
  assert.ok(states.drawn.height >= states.box.height * 0.5, `the state diagram is not a speck: ${JSON.stringify(states)}`);
  assert.ok(seen.images[0]?.loaded && seen.images[0].enlarge, 'the picture loads and opens full size on a tap');
});

test('a chat session gets nothing', async () => {
  const { cwd, data } = workspace();
  const h = harness({ env: envFor(data) });
  for (const mode of ['rpc', 'json', 'print', undefined]) assert.equal(await h.settle(REPLY, { cwd, mode }), undefined, String(mode));
  assert.deepEqual(h.calls, []);
});

test('a reply with no visuals gets nothing', async () => {
  const { cwd, data } = workspace();
  const h = harness({ env: envFor(data) });
  for (const text of ['Done. The gate passed.', '```js\nconst shot = "shots/panel.png"\n```', 'The old screenshot shots/missing.png is gone.', 'See https://example.com/a.png']) {
    assert.equal(await h.settle(text, { cwd }), undefined, text);
  }
  assert.deepEqual(h.calls, []);
});

test('a failed or aborted run, or a session outside Orchestrator, gets nothing', async () => {
  const { cwd, data } = workspace();
  const h = harness({ env: envFor(data) });
  for (const outcome of ['error', 'aborted']) assert.equal(await h.settle(REPLY, { cwd, outcome }), undefined);
  const outside = harness({ env: { HOME: process.env.HOME, AO_DATA_DIR: data } });
  assert.equal(await outside.settle(REPLY, { cwd }), undefined);
  assert.deepEqual([...h.calls, ...outside.calls], []);
});

test('a standalone session (no project) still registers and opens the page and names where it is', async () => {
  const { cwd, data } = workspace();
  const env = envFor(data, { AO_PROJECT_ID: '' });
  const h = harness({ env });
  const result = await h.settle('```mermaid\nflowchart LR\n  A --> B\n```', { cwd });
  const [entry] = result.entries;
  assert.equal(entry.details.link, undefined);
  assert.match(entry.content, /^Visuals \(1 diagram\): \/.+\/artifacts\/sf-9\/visuals\/\d{14}-reply\.html\nSaved as this session's artifact visuals\/\d{14}-reply\.html and opened in the Browser panel\.$/);
  assert.deepEqual(h.calls.map(([, verb]) => verb), ['artifact', 'preview']);
});

test('an ao command that fails is named in the note, and the link still comes', async () => {
  const { cwd, data } = workspace();
  const h = harness({ env: envFor(data), answer: (args) => (args[0] === 'preview' ? { code: 1, stderr: 'PREVIEW_UNAVAILABLE: the desktop app is not running\n' } : { code: 0, stdout: '' }) });
  const result = await h.settle('```mermaid\nflowchart LR\n  A --> B\n```', { cwd });
  assert.match(result.entries[0].content, /^Visuals \(1 diagram\): ao:\/\/sessions\/software-factory\/sf-9\/artifacts\/visuals\/.+\nao preview .+: PREVIEW_UNAVAILABLE: the desktop app is not running$/);
});

test('findVisuals: Mermaid fences, Markdown pictures and bare paths that exist; code and URLs do not count', () => {
  const { cwd } = workspace();
  writeFileSync(join(cwd, 'a b.png'), PNG);
  assert.deepEqual(findVisuals('nothing here', { cwd }).any, false);
  assert.equal(findVisuals('~~~mermaid\ngraph TD\n A-->B\n~~~', { cwd }).diagrams, 1);
  const found = findVisuals('![shot](shots/panel.png) and again `shots/panel.png`, plus ./shots/panel.png.', { cwd });
  assert.equal(found.embedded.length, 1);
  assert.deepEqual(found.named, [], 'a picture already embedded is not listed twice');
  assert.deepEqual(findVisuals(`Saved ${join(cwd, 'shots', 'panel.png')}.`, { cwd }).named, [join(cwd, 'shots', 'panel.png')]);
  assert.deepEqual(findVisuals('see https://x.test/shots/panel.png', { cwd }).named, []);
});

test('replyText takes the assistant messages after the last user message', () => {
  assert.equal(replyText([
    { role: 'user', content: 'old' }, { role: 'assistant', content: 'old reply' },
    { role: 'user', content: [{ type: 'text', text: 'new' }] },
    { role: 'assistant', content: [{ type: 'text', text: 'one' }, { type: 'toolCall', name: 'bash' }] },
    { role: 'toolResult', content: [{ type: 'text', text: 'tool output' }] },
    { role: 'assistant', content: [{ type: 'text', text: 'two' }] },
  ]), 'one\n\ntwo');
  assert.equal(artifactLink('my project', 's/1', 'visuals/a b.html'), 'ao://sessions/my%20project/s%2F1/artifacts/visuals/a%20b.html');
});
