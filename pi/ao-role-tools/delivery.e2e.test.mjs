// Ship-fixes item 15, end to end: a real Pi AgentSession loads extension.ts, is bound as a terminal (TUI) session, and gets the
// owner's half-typed text with another session's delivery typed into it. The model must see only the delivery; the owner's text
// must be back in the editor. Needs an installed Pi: AO_PI_DIST or AO's harness. Skips otherwise (CI).
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, writeFileSync, chmodSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const dist = process.env.AO_PI_DIST
  ?? join(homedir(), '.ao/data/harnesses/pi/versions/v2/lib/node_modules/@earendil-works/pi-coding-agent/dist');
const skip = existsSync(join(dist, 'index.js')) ? false : `Pi not installed at ${dist}`;

const delivery = '<ao-session-delivery id="session-send:e2e" kind="message">\n[from software-factory-74] Is the gate done?\n</ao-session-delivery>';

async function startSession(mode) {
  const pi = await import(pathToFileURL(join(dist, 'index.js')).href);
  const ai = await import(pathToFileURL(join(dist, '../node_modules/@earendil-works/pi-ai/dist/index.js')).href);
  const cwd = mkdtempSync(join(tmpdir(), 'ao-delivery-e2e-'));
  // A worker session, so the extension runs as it does under Orchestrator.
  const ao = join(cwd, 'ao');
  writeFileSync(ao, `#!/bin/sh\nif [ "$1" = session ]; then echo '{"session":{"kind":"worker"}}'; fi\n`);
  chmodSync(ao, 0o755);
  process.env.PATH = `${cwd}:${process.env.PATH}`;
  process.env.AO_SESSION_ID = 'e2e-delivery';

  const faux = ai.fauxProvider({ provider: 'faux' });
  const modelRuntime = await pi.ModelRuntime.create({ credentials: new ai.InMemoryCredentialStore(), modelsPath: null, refreshOnCreate: false });
  modelRuntime.registerNativeProvider(faux.provider);
  await modelRuntime.setRuntimeApiKey('faux', 'test');
  const resourceLoader = new pi.DefaultResourceLoader({ cwd, agentDir: join(cwd, 'agent'), noExtensions: true, noSkills: true, noContextFiles: true, noPromptTemplates: true, noThemes: true, additionalExtensionPaths: [join(here, 'extension.ts')] });
  await resourceLoader.reload();
  const { session } = await pi.createAgentSession({
    cwd, agentDir: join(cwd, 'agent'), model: faux.getModel(), thinkingLevel: 'off', modelRuntime, resourceLoader,
    sessionManager: pi.SessionManager.inMemory(cwd), settingsManager: pi.SettingsManager.inMemory({ compaction: { enabled: false } }),
  });
  const editor = [];
  // Only what the input hook and session start touch; every other UI call is a no-op.
  const uiContext = new Proxy({ setEditorText: (text) => editor.push(text), getEditorText: () => editor.at(-1) ?? '' }, {
    get: (target, name) => target[name] ?? (() => undefined),
  });
  await session.bindExtensions({ uiContext, mode });
  const sent = async (text) => {
    faux.setResponses([ai.fauxAssistantMessage('ok')]);
    await session.prompt(text);
    const users = session.messages.filter((message) => message.role === 'user');
    const last = users.at(-1);
    return typeof last.content === 'string' ? last.content : last.content.map((block) => block.text ?? '').join('');
  };
  return { session, sent, editor };
}

test('a delivery typed into the owner draft, through a real Pi session', { skip }, async (t) => {
  const saved = { PATH: process.env.PATH, AO_SESSION_ID: process.env.AO_SESSION_ID };
  try {
    await t.test('TUI: the model gets only the delivery and the draft is back in the editor', async () => {
      const { session, sent, editor } = await startSession('tui');
      assert.equal(await sent(`please rebase ${delivery}#129 now`), delivery);
      assert.deepEqual(editor, ['please rebase #129 now']);
      assert.equal(await sent(delivery), delivery, 'a delivery alone passes through');
      assert.equal(await sent('plain owner prompt'), 'plain owner prompt');
      assert.equal(editor.length, 1);
      session.dispose();
    });
    await t.test('RPC (chat): the input is left as it is', async () => {
      const { session, sent, editor } = await startSession('rpc');
      assert.equal(await sent(`draft ${delivery}`), `draft ${delivery}`);
      assert.deepEqual(editor, []);
      session.dispose();
    });
  } finally {
    process.env.PATH = saved.PATH;
    if (saved.AO_SESSION_ID === undefined) delete process.env.AO_SESSION_ID;
    else process.env.AO_SESSION_ID = saved.AO_SESSION_ID;
  }
});
