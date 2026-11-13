// End-to-end through a real Pi AgentSession: Pi's extension loader loads
// extension.ts, the real codemode sandbox runs worker scripts, and a scripted
// faux model issues the calls. The orchestrator half checks its bash-only
// loadout (policy.mjs), the reply cap on a streamed reply (reply.mjs) and the
// report digest (report-digest.mjs). A fake `ao` on PATH answers the role lookup (the
// bash tool's shell may use the real `ao`; scripts here run only `ao status`).
// Needs an installed Pi: AO_PI_DIST or AO's harness. Skips otherwise (CI).
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, writeFileSync, chmodSync, readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { tmpdir, homedir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const dist = process.env.AO_PI_DIST
  ?? join(homedir(), '.ao/data/harnesses/pi/versions/v2/lib/node_modules/@earendil-works/pi-coding-agent/dist');
const skip = existsSync(join(dist, 'index.js')) ? false : `Pi not installed at ${dist}`;

async function startSession(kind, { tokensPerSecond } = {}) {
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

  const faux = ai.fauxProvider({ provider: 'faux', ...(tokensPerSecond ? { tokensPerSecond, tokenSize: { min: 3, max: 5 } } : {}) });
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
  // What pi-acp would forward to AO: it subscribes after the extensions and sends each text_delta as it arrives.
  const streamed = [];
  session.subscribe((event) => {
    if (event.type === 'tool_execution_end') events.push(event);
    if (event.type === 'message_update' && event.assistantMessageEvent.type === 'text_delta') streamed.push(event.assistantMessageEvent.delta);
  });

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
  return { session, cwd, faux, ai, events, streamed, runScript, aoLog: () => readFileSync(join(cwd, 'ao.log'), 'utf8') };
}

test('real Pi session', { skip }, async (t) => {
  const saved = { PATH: process.env.PATH, AO_SESSION_ID: process.env.AO_SESSION_ID, SHIP_LEDGER_DIR: process.env.SHIP_LEDGER_DIR };
  // The report filter remembers shown reports in the ledger folder; a fresh one per run, so an earlier run's report is not "shown before".
  process.env.SHIP_LEDGER_DIR = mkdtempSync(join(tmpdir(), 'e2e-ledger-'));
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

    await t.test('orchestrator: bash only; read, grep, ls, codemode and write are refused even if another extension activates them', async () => {
      const { session, cwd, faux, ai, events, aoLog } = await startSession('orchestrator');
      assert.deepEqual(session.getActiveToolNames(), ['bash']);
      session.setActiveToolsByName(['bash', 'read', 'grep', 'ls', 'codemode', 'write']);
      faux.setResponses([
        ai.fauxAssistantMessage([
          ai.fauxToolCall('read', { path: 'README.md' }),
          ai.fauxToolCall('grep', { pattern: 'original' }),
          ai.fauxToolCall('ls', {}),
          ai.fauxToolCall('codemode', { code: "return (await tools.read({ path: 'README.md' }))" }),
          ai.fauxToolCall('write', { path: 'pwned.txt', content: 'x' }),
          ai.fauxToolCall('bash', { command: 'cat README.md' }),
          ai.fauxToolCall('bash', { command: 'git status --short' }),
          ai.fauxToolCall('bash', { command: 'ao status' }),
        ], { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('ok'),
      ]);
      await session.prompt('go');
      const ends = events.filter((event) => !event.parentToolCallId);
      const text = (event) => event.result.content.map((block) => block.text ?? '').join('');
      assert.deepEqual(ends.map((event) => [event.toolName, event.isError]), [
        ['read', true], ['grep', true], ['ls', true], ['codemode', true], ['write', true], ['bash', true], ['bash', true], ['bash', false],
      ]);
      // codemode is never registered for the orchestrator, so Pi refuses it before the guard; the rest are the guard's refusals.
      assert.match(text(ends[3]), /codemode/u);
      assert.ok([0, 1, 2, 4, 5, 6].every((i) => /^Blocked: /u.test(text(ends[i]))), ends.map(text).join('\n'));
      assert.equal(existsSync(join(cwd, 'pwned.txt')), false);
      assert.equal(existsSync(join(cwd, 'fsmonitor-ran')), false, 'git never ran');
      // The bash tool's login shell may find the real ao before the fake one; `ao status` is read-only either way.
      assert.equal(ends[7].isError, false, text(ends[7]));
      assert.ok(aoLog().trim().split('\n').every((line) => ['session get e2e-orchestrator --json', 'status'].includes(line)), aoLog());
      session.dispose();
    });

    await t.test('orchestrator: a long streamed reply reaches AO cut at the cap, and the model is asked again', async () => {
      const { session, faux, ai, streamed } = await startSession('orchestrator', { tokensPerSecond: 100000 });
      const long = `hackathon-121 ci_failed PR #708.\n\n## Why it failed\n${'The gate ran ruff first and then the tests. '.repeat(40)}`;
      faux.setResponses([ai.fauxAssistantMessage(long), ai.fauxAssistantMessage('hackathon-121 ci_failed PR #708. ao://sessions/hackathon/hackathon-121')]);
      await session.prompt('why did 121 fail?');
      const sent = streamed.join('');
      assert.ok(sent.startsWith('hackathon-121 ci_failed PR #708.'));
      assert.doesNotMatch(sent, /Why it failed|ruff/u, 'AO never received the explanation');
      assert.match(sent, /Reply cut: an explanation section/u);
      assert.match(sent, /ao:\/\/sessions\/hackathon\/hackathon-121$/u, 'the second, short reply followed in the same run');
      const assistants = session.messages.filter((m) => m.role === 'assistant').map((m) => m.content.map((b) => b.text ?? '').join(''));
      assert.equal(assistants.length, 2);
      assert.doesNotMatch(assistants[0], /ruff/u, 'the explanation is not in the orchestrator context either');
      const instruction = session.messages.find((m) => m.role === 'custom' && m.customType === 'ao-orchestrator-reply-limit');
      assert.match(instruction.content, /Reply again in at most 600 characters/u);
      session.dispose();
    });

    await t.test('orchestrator: worker reports enter the context as one line each', async () => {
      const { session, faux, ai } = await startSession('orchestrator');
      faux.setResponses([ai.fauxAssistantMessage('noted')]);
      const note = `PR #111 pushed at ${'a'.repeat(40)}. ${'Long detail. '.repeat(80)}`;
      await session.prompt(`<ao-worker-reports>\nReports since your previous turn:\n\n[checkpoint] [Status](ao://sessions/software-factory/software-factory-58)\n${note}\npr_created: https://github.com/o/r/pull/111\n</ao-worker-reports>`);
      const user = session.messages.find((m) => m.role === 'user');
      const text = typeof user.content === 'string' ? user.content : user.content.map((b) => b.text ?? '').join('');
      assert.match(text, /\[checkpoint\] Status ao:\/\/sessions\/software-factory\/software-factory-58: PR #111 pushed at a{40}\. https:\/\/github.com\/o\/r\/pull\/111/u);
      assert.doesNotMatch(text, /Long detail/u);
      session.dispose();
    });
  } finally {
    process.env.PATH = saved.PATH;
    if (saved.AO_SESSION_ID === undefined) delete process.env.AO_SESSION_ID;
    else process.env.AO_SESSION_ID = saved.AO_SESSION_ID;
    if (saved.SHIP_LEDGER_DIR === undefined) delete process.env.SHIP_LEDGER_DIR;
    else process.env.SHIP_LEDGER_DIR = saved.SHIP_LEDGER_DIR;
  }
});
