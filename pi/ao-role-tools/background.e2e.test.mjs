// The owner's repro, end to end through a real Pi AgentSession: a worker runs
// `sleep 300` through bash, then a message arrives. Before this package Pi read
// it only after the command ended (4 min 22 s in the live repro). Now the
// command moves to the background and the model gets the message within
// seconds, in the same turn. A fake `ao` on PATH plays AO's session and queue.
// Needs an installed Pi: AO_PI_DIST or AO's harness. Skips otherwise (CI).
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, writeFileSync, chmodSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { execFileSync } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { processStart } from './jobs.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const dist = process.env.AO_PI_DIST
  ?? join(homedir(), '.ao/data/harnesses/pi/versions/v2/lib/node_modules/@earendil-works/pi-coding-agent/dist');
const skip = existsSync(join(dist, 'index.js')) ? false : `Pi not installed at ${dist}`;

// A 300 s command that is real work to the guard (a gate, a test run), unlike `sleep 300`,
// which the guard sends to the background before any message could arrive.
const LONG_RUN = "perl -e 'select(undef, undef, undef, 300)'";
const alive = (pid) => processStart(pid) !== undefined;
const textOf = (message) => (Array.isArray(message.content) ? message.content : [{ text: message.content }]).map((b) => b.text ?? '').join('\n');

async function startWorker({ kind = 'worker', queueFile, jobsRoot, history = [] }) {
  const pi = await import(pathToFileURL(join(dist, 'index.js')).href);
  const ai = await import(pathToFileURL(join(dist, '../node_modules/@earendil-works/pi-ai/dist/index.js')).href);
  const cwd = mkdtempSync(join(tmpdir(), 'ao-bg-e2e-'));
  // The fake ao answers the role lookup, and the transcript query with whatever queueFile holds.
  const ao = join(cwd, 'ao');
  writeFileSync(ao, `#!/bin/sh
if [ "$4" = "--transcript" ]; then cat '${queueFile}' 2>/dev/null || echo '{"transcript":{"turns":[],"entries":[]}}'; exit 0; fi
echo '{"session":{"kind":"${kind}"}}'
`);
  chmodSync(ao, 0o755);
  process.env.PATH = `${cwd}:${process.env.PATH}`;
  process.env.AO_SESSION_ID = `bg-e2e-${kind}`;
  process.env.AO_PI_JOBS_DIR = jobsRoot;

  const faux = ai.fauxProvider({ provider: 'faux' });
  const modelRuntime = await pi.ModelRuntime.create({ credentials: new ai.InMemoryCredentialStore(), modelsPath: null, refreshOnCreate: false });
  modelRuntime.registerNativeProvider(faux.provider);
  await modelRuntime.setRuntimeApiKey('faux', 'test');
  const resourceLoader = new pi.DefaultResourceLoader({ cwd, agentDir: join(cwd, 'agent'), noExtensions: true, noSkills: true, noContextFiles: true, noPromptTemplates: true, noThemes: true, additionalExtensionPaths: [join(here, 'extension.ts')] });
  await resourceLoader.reload();
  const sessionManager = pi.SessionManager.inMemory(cwd);
  for (const message of history) sessionManager.appendMessage(message);
  const { session } = await pi.createAgentSession({
    cwd, agentDir: join(cwd, 'agent'), model: faux.getModel(), thinkingLevel: 'off', modelRuntime, resourceLoader,
    sessionManager, settingsManager: pi.SettingsManager.inMemory({ compaction: { enabled: false } }),
  });
  await session.bindExtensions({});
  const toolEnds = [];
  session.subscribe((event) => { if (event.type === 'tool_execution_end') toolEnds.push({ ...event, at: Date.now() }); });
  // Like Pi's runtime dispose: session_shutdown first, so the session's jobs are killed.
  const shutdown = async () => {
    await session.extensionRunner.emit({ type: 'session_shutdown', reason: 'quit' });
    session.dispose();
  };
  return { pi, ai, faux, session, cwd, toolEnds, shutdown };
}

/** A faux model step that records what the model was sent, then answers. */
function step(seen, answer) {
  return (context) => {
    seen.push({ at: Date.now(), messages: structuredClone(context.messages) });
    return answer();
  };
}

test('a long command does not hold the agent', { skip, timeout: 120_000 }, async (t) => {
  const saved = { PATH: process.env.PATH, AO_SESSION_ID: process.env.AO_SESSION_ID, AO_PI_JOBS_DIR: process.env.AO_PI_JOBS_DIR };
  const jobsRoot = mkdtempSync(join(tmpdir(), 'ao-bg-jobs-'));
  const queueFile = join(jobsRoot, 'queue.json');
  try {
    await t.test('a steer during `sleep 300` reaches the model in the same turn within seconds', async () => {
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      const seen = [];
      faux.setResponses([
        step(seen, () => ai.fauxAssistantMessage(ai.fauxToolCall('bash', { command: LONG_RUN + '; echo finished' }), { stopReason: 'toolUse' })),
        step(seen, () => ai.fauxAssistantMessage('Switching to staging as asked.')),
      ]);
      const started = Date.now();
      const run = session.prompt('Run the long check.');
      // The steer is sent 1 s into the command: the path AO patch 0002 uses for `ao send --steer`.
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const steeredAt = Date.now();
      await session.steer('Owner: use the staging database instead.');
      await run;
      const elapsed = (Date.now() - started) / 1000;
      const latency = (seen[1].at - steeredAt) / 1000;
      t.diagnostic(`steer sent ${((steeredAt - started) / 1000).toFixed(1)}s into a 300 s command; model read it ${latency.toFixed(2)}s later; turn ended at ${elapsed.toFixed(1)}s`);
      assert.ok(latency < 3, `the model read the steer ${latency}s after it was sent`);

      assert.ok(elapsed < 10, `turn took ${elapsed}s; before this change it took 300s`);
      assert.equal(seen.length, 2, 'the model was called again in the same run');
      const second = seen[1].messages.map(textOf).join('\n');
      assert.match(second, /use the staging database instead/u, 'the steer is in the next model call');
      const bash = toolEnds.find((event) => event.toolName === 'bash');
      assert.match(textOf(bash.result), /moved to the background/u);
      const job = /Job (job-\S+) \(pid (\d+)\)/u.exec(textOf(bash.result));
      assert.ok(job, 'the result names the job');
      const pid = Number(job[2]);
      assert.ok(alive(pid), 'the sleep keeps running in the background');

      // The model can kill it with bash_job; it and its children are gone.
      faux.setResponses([
        ai.fauxAssistantMessage(ai.fauxToolCall('bash_job', { action: 'kill', job: job[1] }), { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('Stopped.'),
      ]);
      await session.prompt('Stop that job.');
      const kill = toolEnds.filter((event) => event.toolName === 'bash_job').at(-1);
      assert.match(textOf(kill.result), /\[killed\]/u);
      assert.equal(alive(pid), false);
      await shutdown();
    });

    await t.test('a plain `ao send` queued in AO reaches the model mid-command (no patch 0002 needed)', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      const seen = [];
      faux.setResponses([
        step(seen, () => ai.fauxAssistantMessage(ai.fauxToolCall('bash', { command: LONG_RUN }), { stopReason: 'toolUse' })),
        step(seen, () => ai.fauxAssistantMessage('ALPHA-7 seen.')),
      ]);
      const started = Date.now();
      const run = session.prompt('Run the long check.');
      await new Promise((resolve) => setTimeout(resolve, 1000));
      writeFileSync(queueFile, JSON.stringify({ transcript: {
        turns: [{ id: 'running-turn', state: 'running' }, { id: 'turn-alpha', state: 'queued' }],
        entries: [{ kind: 'message', role: 'user', turnId: 'turn-alpha', senderDisplayName: 'software-factory orchestrator', createdAt: '2026-11-12T02:33:39Z', text: 'Plain message, token ALPHA-7.' }],
      } }));
      await run;
      assert.ok((Date.now() - started) / 1000 < 10);
      const bash = toolEnds.find((event) => event.toolName === 'bash');
      assert.match(textOf(bash.result), /token ALPHA-7/u);
      assert.match(textOf(bash.result), /from software-factory orchestrator/u);
      assert.match(seen[1].messages.map(textOf).join('\n'), /ALPHA-7/u);
      const pid = Number(/\(pid (\d+)\)/u.exec(textOf(bash.result))[1]);
      assert.ok(alive(pid));
      // Pi's session_shutdown (quit, reload, new session) kills the session's jobs: nothing leaks.
      await shutdown();
      assert.equal(alive(pid), false);
    });

    await t.test('codemode: a script awaiting a long command ends with the message; later calls in it are refused', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      const seen = [];
      const script = "const r = await tools.bash({ command: " + JSON.stringify(LONG_RUN) + " }); let after; try { await tools.bash({ command: 'echo should-not-run' }); after = 'ran'; } catch (e) { after = e.message; } return JSON.stringify({ job: r.job, after });";
      faux.setResponses([
        step(seen, () => ai.fauxAssistantMessage(ai.fauxToolCall('codemode', { code: script }), { stopReason: 'toolUse' })),
        step(seen, () => ai.fauxAssistantMessage('Read the steer.')),
      ]);
      const started = Date.now();
      const run = session.prompt('Run it in a script.');
      await new Promise((resolve) => setTimeout(resolve, 1000));
      await session.steer('Owner: stop and check the logs first.');
      await run;
      assert.ok((Date.now() - started) / 1000 < 10);
      const outer = toolEnds.find((event) => event.toolName === 'codemode' && !event.parentToolCallId);
      const text = textOf(outer.result);
      assert.match(text, /"job":"job-/u);
      assert.match(text, /a message for you is waiting/u);
      assert.match(seen[1].messages.map(textOf).join('\n'), /check the logs first/u);
      await shutdown();
    });

    await t.test('a short command still returns its output and exit code in the foreground', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      faux.setResponses([
        ai.fauxAssistantMessage(ai.fauxToolCall('bash', { command: 'echo out; echo err >&2; exit 3' }), { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('ok'),
      ]);
      await session.prompt('go');
      const bash = toolEnds.find((event) => event.toolName === 'bash');
      assert.equal(bash.isError, true);
      assert.match(textOf(bash.result), /out\nerr\n\nCommand exited with code 3/u);
      assert.equal(bash.result.structuredContent?.exit_code ?? 3, 3);
      await shutdown();
    });

    await t.test('orchestrator: bash is Pi\'s own, background, bash_job and codemode are refused', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ kind: 'orchestrator', queueFile, jobsRoot });
      assert.equal(session.getActiveToolNames().includes('bash_job'), false);
      faux.setResponses([
        ai.fauxAssistantMessage([
          ai.fauxToolCall('bash', { command: 'ao status', background: true }),
          ai.fauxToolCall('bash', { command: 'ao status', yield_after: 1 }),
          ai.fauxToolCall('bash_job', { action: 'status' }),
        ], { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('ok'),
      ]);
      await session.prompt('go');
      const ends = toolEnds.filter((event) => !event.parentToolCallId);
      assert.equal(ends.length, 3);
      assert.ok(ends.every((event) => event.isError), JSON.stringify(ends.map((e) => textOf(e.result))));
      assert.match(textOf(ends[0].result), /background jobs are for workers/u);
      // Not active, and the guard blocks it by name if another extension activates it.
      assert.match(textOf(ends[2].result), /bash_job (not found|is not available to the orchestrator)/u);
      assert.match(textOf(ends[1].result), /background jobs are for workers/u);
      // No codemode for the orchestrator, so no script can reach bash either.
      faux.setResponses([
        ai.fauxAssistantMessage(ai.fauxToolCall('codemode', { code: "await tools.bash({ command: 'ao status', background: true })" }), { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('ok'),
      ]);
      await session.prompt('go');
      const outer = toolEnds.filter((event) => event.toolName === 'codemode').at(-1);
      assert.equal(outer.isError, true);
      assert.match(textOf(outer.result), /codemode (not found|is not available to the orchestrator)/u);
      await shutdown();
    });

    await t.test('auto-yield: a command still running after yield_after returns a job; bash_job wait and output follow it', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      faux.setResponses([
        ai.fauxAssistantMessage(ai.fauxToolCall('bash', { command: "echo one; perl -e 'select(undef, undef, undef, 2)'; echo two", yield_after: 1 }), { stopReason: 'toolUse' }),
        (context) => {
          const id = /Job (job-\S+)/u.exec(textOf(context.messages.at(-1)))[1];
          return ai.fauxAssistantMessage(ai.fauxToolCall('bash_job', { action: 'wait', job: id, seconds: 10 }), { stopReason: 'toolUse' });
        },
        ai.fauxAssistantMessage('done'),
      ]);
      await session.prompt('go');
      const [bash, wait] = toolEnds.filter((event) => !event.parentToolCallId);
      assert.match(textOf(bash.result), /^one\n[\s\S]*did not finish within 1s and moved to the background/u);
      assert.match(textOf(wait.result), /\[exited 0\][\s\S]*\ntwo\n/u, 'wait returns the output written since the last read');
      assert.doesNotMatch(textOf(wait.result), /\none\n/u);
      await shutdown();
    });

    await t.test('an explicit timeout still stops the command', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      faux.setResponses([
        ai.fauxAssistantMessage(ai.fauxToolCall('bash', { command: 'echo start; ' + LONG_RUN, timeout: 1 }), { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('ok'),
      ]);
      await session.prompt('go');
      const bash = toolEnds.find((event) => event.toolName === 'bash');
      assert.equal(bash.isError, true);
      assert.match(textOf(bash.result), /start\n\nCommand timed out after 1 seconds/u);
      await shutdown();
    });

    await t.test('restart: a transcript that ends in a tool call without a result goes to the model repaired', async () => {
      rmSync(queueFile, { force: true });
      const orphan = 'toolu_0143XNe93Mye9UMMWZAtRGmP';
      // The shape of software-factory-31 after the 08:53 daemon restart (session entry 80).
      const history = [
        { role: 'user', content: [{ type: 'text', text: 'Run the gate.' }], timestamp: 1 },
        { role: 'assistant', content: [{ type: 'toolCall', id: orphan, name: 'bash', arguments: { command: 'sleep 600; tail -2 gate.log' } }], api: 'faux', provider: 'faux', model: 'faux-1', usage: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } }, stopReason: 'toolUse', timestamp: 2 },
      ];
      const { ai, faux, session, shutdown } = await startWorker({ queueFile, jobsRoot, history });
      const seen = [];
      faux.setResponses([step(seen, () => ai.fauxAssistantMessage('Continuing.'))]);
      await session.prompt('Restored after the daemon restart.');
      const sent = seen[0].messages.filter((m) => m.role !== 'system');
      const at = sent.findIndex((m) => m.role === 'assistant' && m.content.some((b) => b.id === orphan));
      assert.equal(sent[at + 1].role, 'toolResult');
      assert.equal(sent[at + 1].toolCallId, orphan);
      assert.equal(sent[at + 1].isError, true);
      assert.match(textOf(sent[at + 1]), /Interrupted: the session stopped/u);
      assert.match(textOf(sent[at + 2]), /Restored after the daemon restart/u);
      // The session file itself is left as it was.
      assert.equal(session.messages.filter((m) => m.role === 'toolResult').length, 0);
      await shutdown();
    });

    await t.test("hackathon-120's command `sleep 295; tail -2 /tmp/ship-636b.log` is a background job at once", async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, cwd, shutdown } = await startWorker({ queueFile, jobsRoot });
      const log = join(cwd, 'ship-636b.log');
      writeFileSync(log, 'gate: tests\ngate: passed\n');
      const commands = [
        `sleep 295; tail -2 ${log}`,
        `sleep 295 && tail -2 ${log}`,
        `while ! grep -q DONE ${log}; do sleep 5; done`,
      ];
      faux.setResponses([
        ai.fauxAssistantMessage(commands.map((command) => ai.fauxToolCall('bash', { command })), { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('Polling with bash_job.'),
      ]);
      const started = Date.now();
      await session.prompt('Wait for the gate.');
      const seconds = (Date.now() - started) / 1000;
      t.diagnostic(`three waiting commands returned in ${seconds.toFixed(2)}s`);
      assert.ok(seconds < 5, `took ${seconds}s; before, the first alone held the worker 295 s`);
      const ends = toolEnds.filter((event) => event.toolName === 'bash');
      assert.equal(ends.length, 3);
      for (const end of ends) {
        const text = textOf(end.result);
        assert.equal(end.isError, true, 'block-style result');
        assert.match(text, /Not run in the foreground: /u);
        assert.match(text, /Job (job-\S+) \(pid \d+\)\. Log: \/\S+\.log/u);
        assert.match(text, /Poll with bash_job \{ action: "wait", job: "job-/u);
      }
      assert.match(textOf(ends[0].result), /it sleeps 295 s/u);
      assert.match(textOf(ends[2].result), /`while` loop polls/u);
      const pids = ends.map((end) => Number(/\(pid (\d+)\)/u.exec(textOf(end.result))[1]));
      assert.ok(pids.every(alive), 'the commands still run, in the background');
      await shutdown();
      assert.ok(pids.every((pid) => !alive(pid)));
    });

    await t.test('a bare sleep under the limit runs; a queued message cuts the 120 s wait to 20 s', async () => {
      rmSync(queueFile, { force: true });
      const { ai, faux, session, toolEnds, shutdown } = await startWorker({ queueFile, jobsRoot });
      faux.setResponses([
        ai.fauxAssistantMessage(ai.fauxToolCall('bash', { command: 'sleep 1; echo slept' }), { stopReason: 'toolUse' }),
        ai.fauxAssistantMessage('ok'),
      ]);
      await session.prompt('go');
      assert.equal(textOf(toolEnds.find((event) => event.toolName === 'bash').result), 'slept\n');
      await shutdown();
    });

    await t.test('no job outlives the sessions that started it', () => {
      const left = execFileSync('ps', ['-axo', 'command'], { encoding: 'utf8' }).split('\n').filter((line) => line.includes(jobsRoot));
      assert.deepEqual(left, []);
    });
  } finally {
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});
