// End-to-end through a real Pi AgentSession: Pi's extension loader loads
// extension.ts, the real codemode sandbox runs each script, and a scripted
// faux model issues the calls. A fake `ao` on PATH answers the role lookup (the
// bash tool's shell may use the real `ao`; scripts here run only `ao status`).
// Needs an installed Pi: AO_PI_DIST or AO's harness. Skips otherwise (CI).
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, writeFileSync, chmodSync, readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { toolCalls } from './cases.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const dist = process.env.AO_PI_DIST
  ?? join(homedir(), '.ao/data/harnesses/pi/versions/v2/lib/node_modules/@earendil-works/pi-coding-agent/dist');
const skip = existsSync(join(dist, 'index.js')) ? false : `Pi not installed at ${dist}`;

async function startSession(kind) {
  const pi = await import(pathToFileURL(join(dist, 'index.js')).href);
  const ai = await import(pathToFileURL(join(dist, '../node_modules/@earendil-works/pi-ai/dist/index.js')).href);
  const cwd = mkdtempSync(join(tmpdir(), 'ao-role-e2e-'));
  writeFileSync(join(cwd, 'README.md'), 'original\n');
  // A repository whose fsmonitor hook leaves a marker: hardened git never runs it.
  const git = (...args) => execFileSync('git', args, { cwd, stdio: 'ignore' });
  git('init', '-q');
  writeFileSync(join(cwd, 'monitor.sh'), `#!/bin/sh\ntouch '${join(cwd, 'fsmonitor-ran')}'\n`);
  chmodSync(join(cwd, 'monitor.sh'), 0o755);
  git('config', 'core.fsmonitor', join(cwd, 'monitor.sh'));
  writeFileSync(join(cwd, 'ao.log'), '');
  // POSIX sh; logs every invocation so the test can prove what ran.
  const ao = join(cwd, 'ao');
  writeFileSync(ao, `#!/bin/sh\necho "$*" >> '${join(cwd, 'ao.log')}'\nif [ "$1" = session ]; then echo '{"session":{"kind":"${kind}"}}'; else echo "daemon running"; fi\n`);
  chmodSync(ao, 0o755);
  process.env.PATH = `${cwd}:${process.env.PATH}`;
  process.env.AO_SESSION_ID = `e2e-${kind}`;

  const faux = ai.fauxProvider({ provider: 'faux' });
  const modelRuntime = await pi.ModelRuntime.create({ credentials: new ai.InMemoryCredentialStore(), modelsPath: null, refreshOnCreate: false });
  modelRuntime.registerNativeProvider(faux.provider);
  await modelRuntime.setRuntimeApiKey('faux', 'test');
  // Same construction as AO's pi-acp host: an SDK session, no built-in extensions.
  const resourceLoader = new pi.DefaultResourceLoader({ cwd, agentDir: join(cwd, 'agent'), noExtensions: true, noSkills: true, noContextFiles: true, noPromptTemplates: true, noThemes: true, additionalExtensionPaths: [join(here, 'extension.ts')] });
  await resourceLoader.reload();
  const { session } = await pi.createAgentSession({
    cwd, agentDir: join(cwd, 'agent'), model: faux.getModel(), thinkingLevel: 'off', modelRuntime, resourceLoader,
    sessionManager: pi.SessionManager.inMemory(cwd), settingsManager: pi.SettingsManager.inMemory({ compaction: { enabled: false } }),
  });
  await session.bindExtensions({});
  const events = [];
  session.subscribe((event) => { if (event.type === 'tool_execution_end') events.push(event); });

  /** Run one codemode script as the model would; return its text result and nested call events. */
  async function runScript(code) {
    events.length = 0;
    faux.setResponses([
      ai.fauxAssistantMessage(ai.fauxToolCall('codemode', { code }), { stopReason: 'toolUse' }),
      ai.fauxAssistantMessage('done'),
    ]);
    await session.prompt('run');
    const outer = events.find((event) => event.toolName === 'codemode' && !event.parentToolCallId);
    assert.ok(outer, 'codemode ran');
    const text = outer.result.content.map((block) => block.text ?? '').join('\n');
    return { text, isError: outer.isError, nested: events.filter((event) => event.parentToolCallId) };
  }
  return { session, cwd, runScript, aoLog: () => readFileSync(join(cwd, 'ao.log'), 'utf8') };
}

test('real Pi session', { skip }, async (t) => {
  const saved = { PATH: process.env.PATH, AO_SESSION_ID: process.env.AO_SESSION_ID };
  try {
    await t.test('worker: codemode is registered and active, writes are not guarded', async () => {
      const { session, cwd, runScript } = await startSession('worker');
      assert.ok(session.getAllTools().some((tool) => tool.name === 'codemode'));
      assert.deepEqual(session.getActiveToolNames(), ['read', 'bash', 'edit', 'write', 'bash_job', 'codemode']);
      const run = await runScript("await tools.write({ path: 'w.txt', content: 'ok' }); return 'wrote'");
      assert.match(run.text, /Script completed[\s\S]*wrote/u);
      assert.equal(readFileSync(join(cwd, 'w.txt'), 'utf8'), 'ok');
      session.dispose();
    });

    const { session, cwd, runScript, aoLog } = await startSession('orchestrator');
    await t.test('orchestrator loadout is the read tools plus codemode', () => {
      assert.deepEqual(session.getActiveToolNames(), ['read', 'bash', 'grep', 'find', 'ls', 'codemode']);
    });

    await t.test('write and edit are not even callable from a script', async () => {
      for (const name of ['write', 'edit']) {
        const run = await runScript(`await tools.${name}({})`);
        assert.match(run.text, new RegExp(`Script failed[\\s\\S]*tools.${name} does not exist`, 'u'));
        assert.equal(run.nested.length, 0);
      }
    });

    await t.test('discovery globals only list callable tools; write and edit are absent', async () => {
      const run = await runScript(`const names = ALL_TOOLS.map((t) => t.name).sort();
      const hits = (await searchTools('run shell command')).map((t) => t.name);
      const described = await describeTool('bash');
      return JSON.stringify({ names, hasBash: hits.includes('bash'), described: typeof described === 'string' && described.length > 0, write: await describeTool('write') ?? null })`);
      const result = JSON.parse(run.text.slice(run.text.indexOf('{'), run.text.lastIndexOf('}') + 1));
      assert.deepEqual(result, { names: ['bash', 'find', 'grep', 'ls', 'read'], hasBash: true, described: true, write: null });
    });

    // Another extension may activate more tools later; the guard still blocks them.
    session.setActiveToolsByName([...session.getActiveToolNames(), 'write', 'edit']);
    for (const call of toolCalls.filter((row) => row.script)) {
      await t.test(`${call.allowed ? 'ALLOW' : 'BLOCK'} in script: ${call.label}`, async () => {
        const run = await runScript(call.script);
        const [nested] = run.nested;
        assert.equal(nested.toolName, call.toolName);
        assert.equal(nested.isError, !call.allowed);
        if (call.allowed) {
          assert.match(run.text, /^Script completed/u);
          return;
        }
        // The script's await rejects with the guard's reason.
        assert.match(run.text, /^Script failed/u);
        assert.match(run.text, /Script error:[\s\S]*Blocked: /u);
        assert.match(run.text, call.reason);
      });
    }

    await t.test('blocked calls had no effect', () => {
      assert.equal(readFileSync(join(cwd, 'README.md'), 'utf8'), 'original\n');
      assert.equal(existsSync(join(cwd, 'pwned.txt')), false);
      assert.equal(existsSync(join(cwd, 'f')), false);
      assert.equal(existsSync(join(cwd, 'w.txt')), false);
      assert.deepEqual(aoLog().trim().split('\n'), ['session get e2e-orchestrator --json']);
    });

    await t.test('a blocked call rejects with the reason and the script can catch it', async () => {
      const run = await runScript("try { await tools.bash({ command: 'node -e 1' }); } catch (error) { return 'caught: ' + error.message; }");
      assert.match(run.text, /Script completed[\s\S]*caught: Blocked: node is not available/u);
    });

    await t.test('Promise.all of allowed calls works', async () => {
      const run = await runScript(`const [a, b, c] = await Promise.all([
        tools.bash({ command: 'pwd' }), tools.read({ path: 'README.md' }), tools.ls({}),
      ]);
      return [a.exit_code, b.trim(), c.includes('README.md')].join('|')`);
      assert.match(run.text, /Script completed[\s\S]*0\|original\|true/u);
      assert.equal(run.nested.length, 3);
      assert.ok(run.nested.every((event) => !event.isError));
    });

    await t.test('Promise.allSettled keeps allowed results next to a blocked call', async () => {
      const run = await runScript(`const r = await Promise.allSettled([
        tools.bash({ command: 'pwd' }), tools.write({ path: 'x', content: 'x' }),
      ]);
      return r.map((s) => s.status).join(',') + ' ' + r[1].reason.message`);
      assert.match(run.text, /fulfilled,rejected Blocked: write is not available inside codemode/u);
    });

    await t.test('tools.codemode does not exist inside a script', async () => {
      const run = await runScript('await tools.codemode({ code: "return 1" })');
      assert.match(run.text, /Script failed[\s\S]*tools.codemode does not exist/u);
      assert.equal(run.nested.length, 0);
    });

    await t.test('nested git is hardened like direct git', async () => {
      const run = await runScript("return (await tools.bash({ command: 'git status --short' })).output");
      assert.match(run.text, /Script completed[\s\S]*README\.md/u);
      assert.equal(existsSync(join(cwd, 'fsmonitor-ran')), false, 'core.fsmonitor=false was applied');
    });
    session.dispose();
  } finally {
    process.env.PATH = saved.PATH;
    if (saved.AO_SESSION_ID === undefined) delete process.env.AO_SESSION_ID;
    else process.env.AO_SESSION_ID = saved.AO_SESSION_ID;
  }
});
