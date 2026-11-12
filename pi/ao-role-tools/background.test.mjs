// Unit tests for the pieces that need no Pi install: orphan repair, the job
// registry and the inbox. background.e2e.test.mjs runs them inside real Pi.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { INTERRUPTED, repairOrphanToolCalls } from './repair.mjs';
import { JobRegistry, processStart } from './jobs.mjs';
import { Inbox, describeWaiting, queuedAoMessages } from './inbox.mjs';

const user = (text) => ({ role: 'user', content: [{ type: 'text', text }], timestamp: 1 });
const call = (...ids) => ({ role: 'assistant', stopReason: 'toolUse', timestamp: 2, content: ids.map((id) => ({ type: 'toolCall', id, name: 'bash', arguments: { command: 'sleep 600' } })) });
const result = (id) => ({ role: 'toolResult', toolCallId: id, toolName: 'bash', content: [{ type: 'text', text: 'ok' }], isError: false, timestamp: 3 });
const reply = (text) => ({ role: 'assistant', stopReason: 'stop', content: [{ type: 'text', text }], timestamp: 4 });
const shape = (messages) => messages.map((m) => (m.role === 'toolResult' ? `result:${m.toolCallId}${m.isError ? '!' : ''}` : m.role === 'assistant' ? `assistant:${m.content.filter((b) => b.type === 'toolCall').map((b) => b.id).join(',')}` : m.role));
const alive = (pid) => processStart(pid) !== undefined;
const until = async (check, ms = 5000) => { const end = Date.now() + ms; while (!check() && Date.now() < end) await new Promise((r) => setTimeout(r, 50)); return check(); };

test('orphan tool call repair', async (t) => {
  await t.test('nothing missing: the same array comes back', () => {
    const messages = [user('go'), call('a'), result('a'), reply('done')];
    assert.equal(repairOrphanToolCalls(messages), messages);
  });

  await t.test('orphan at the end (killed mid-call, as software-factory-31 entry 80): one interrupted result', () => {
    const messages = [user('go'), call('a'), result('a'), call('toolu_0143XNe93Mye9UMMWZAtRGmP')];
    const fixed = repairOrphanToolCalls(messages);
    assert.deepEqual(shape(fixed), ['user', 'assistant:a', 'result:a', 'assistant:toolu_0143XNe93Mye9UMMWZAtRGmP', 'result:toolu_0143XNe93Mye9UMMWZAtRGmP!']);
    assert.equal(fixed.at(-1).content[0].text, INTERRUPTED);
    assert.equal(messages.length, 4, 'input is not changed');
  });

  await t.test('orphan in the middle, followed by the restored prompts', () => {
    const messages = [user('go'), call('x'), user('Restored after the daemon restart'), reply('error'), user('?')];
    assert.deepEqual(shape(repairOrphanToolCalls(messages)), ['user', 'assistant:x', 'result:x!', 'user', 'assistant:', 'user']);
  });

  await t.test('a partly answered batch keeps its real result and gets the missing one after it', () => {
    const messages = [call('a', 'b'), result('a'), user('next')];
    const fixed = repairOrphanToolCalls(messages);
    assert.deepEqual(shape(fixed), ['assistant:a,b', 'result:a', 'result:b!', 'user']);
    assert.equal(fixed[1], messages[1], 'the real result is the same object');
  });

  await t.test('idempotent', () => {
    const once = repairOrphanToolCalls([call('a'), user('u'), call('b', 'c'), result('c')]);
    const twice = repairOrphanToolCalls(once);
    assert.equal(twice, once);
    assert.deepEqual(shape(twice), ['assistant:a', 'result:a!', 'user', 'assistant:b,c', 'result:c', 'result:b!']);
  });

  await t.test('a result that arrives later in the transcript counts; errored and aborted turns are not answered', () => {
    const late = [call('a'), user('steer'), result('a')];
    assert.equal(repairOrphanToolCalls(late), late);
    const dropped = [{ ...call('e'), stopReason: 'error' }, { ...call('f'), stopReason: 'aborted' }, user('u')];
    assert.equal(repairOrphanToolCalls(dropped), dropped);
  });

  await t.test('a note names the job that still runs', () => {
    const fixed = repairOrphanToolCalls([call('a')], (id) => (id === 'a' ? 'Its command still runs as job job-1' : undefined));
    assert.match(fixed[1].content[0].text, /Interrupted[\s\S]*still runs as job job-1/u);
  });
});

test('job registry', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'ao-jobs-unit-'));

  await t.test('a job runs detached, logs output and records its exit code', async () => {
    const jobs = new JobRegistry(dir);
    const job = jobs.start({ command: 'echo hello; echo oops >&2; exit 7', cwd: dir, env: process.env });
    await job.exited;
    assert.equal(job.state, 'exited');
    assert.equal(job.exitCode, 7);
    assert.equal(readFileSync(job.log, 'utf8'), 'hello\noops\n');
    assert.equal(readFileSync(job.exitFile, 'utf8'), '7');
    assert.equal(JSON.parse(readFileSync(join(dir, `${job.id}.json`), 'utf8')).exitCode, 7);
  });

  await t.test('kill stops the whole process group, children included', async () => {
    const jobs = new JobRegistry(dir);
    const job = jobs.start({ command: 'sleep 300 & echo $! > child.pid; wait', cwd: dir, env: process.env });
    assert.ok(await until(() => existsSync(join(dir, 'child.pid')) && readFileSync(join(dir, 'child.pid'), 'utf8').trim()));
    const child = Number(readFileSync(join(dir, 'child.pid'), 'utf8'));
    assert.ok(alive(child));
    await jobs.kill(job.id);
    assert.equal(job.state, 'killed');
    assert.ok(await until(() => !alive(child)), 'the background child died with the job');
  });

  await t.test('after a restart: a running job whose pid and start time match is adopted, then killed on shutdown', async () => {
    const before = new JobRegistry(dir);
    const job = before.start({ command: 'sleep 300', cwd: dir, env: process.env });
    // A new Pi process: no child handles, only the records on disk.
    const after = new JobRegistry(dir);
    const adopted = after.adopt();
    assert.deepEqual(adopted.map((j) => j.id), [job.id]);
    assert.equal(after.get(job.id).state, 'running');
    await after.killAll();
    assert.ok(await until(() => !alive(job.pid)));
    assert.equal(after.get(job.id).state, 'killed');
  });

  await t.test('a record whose pid now belongs to another process is not adopted, and that process is never signalled', async () => {
    const other = new JobRegistry(join(dir, 'other'));
    const stranger = other.start({ command: 'sleep 300', cwd: dir, env: process.env });
    const stale = { id: 'job-stale', pid: stranger.pid, procStart: 'Mon Jan  1 00:00:00 2001', command: 'sleep 1', cwd: dir, log: join(dir, 'stale.log'), exitFile: join(dir, 'stale.exit'), startedAt: '2001-01-01T00:00:00Z', state: 'running' };
    writeFileSync(join(dir, 'job-stale.json'), JSON.stringify(stale));
    const after = new JobRegistry(dir);
    assert.deepEqual(after.adopt().map((j) => j.id).filter((id) => id === 'job-stale'), []);
    assert.equal(after.get('job-stale').state, 'lost');
    await after.killAll();
    await after.kill('job-stale');
    assert.ok(alive(stranger.pid), 'the unrelated process survived');
    await other.killAll();
  });

  await t.test('a job that ended while Pi was down reports its exit code from the exit file', async () => {
    const before = new JobRegistry(join(dir, 'ended'));
    const job = before.start({ command: 'exit 4', cwd: dir, env: process.env });
    await job.exited;
    const record = JSON.parse(readFileSync(join(before.dir, `${job.id}.json`), 'utf8'));
    writeFileSync(join(before.dir, `${job.id}.json`), JSON.stringify({ ...record, state: 'running', exitCode: undefined }));
    const after = new JobRegistry(before.dir);
    assert.deepEqual(after.adopt(), []);
    assert.equal(after.get(job.id).state, 'exited');
    assert.equal(after.get(job.id).exitCode, 4);
  });
});

test('inbox', async (t) => {
  const queued = { transcript: {
    turns: [{ id: 't1', state: 'running' }, { id: 't2', state: 'queued' }, { id: 't3', state: 'queued' }],
    entries: [
      { kind: 'message', role: 'user', turnId: 't2', senderDisplayName: 'software-factory orchestrator', createdAt: '2026-11-12T02:33:39Z', text: 'token ALPHA-7' },
      { kind: 'activity', turnId: 't3' },
    ],
  } };

  await t.test('reads queued AO turns and their text', () => {
    assert.deepEqual(queuedAoMessages(queued), [
      { id: 't2', from: 'software-factory orchestrator', text: 'token ALPHA-7', at: '2026-11-12T02:33:39Z' },
      { id: 't3', from: undefined, text: undefined, at: undefined },
    ]);
    assert.deepEqual(queuedAoMessages({}), []);
    assert.deepEqual(queuedAoMessages({ transcript: { turns: [{ id: 'a', state: 'running' }] } }), []);
  });

  await t.test('at most one local ao call per second, never more than one at a time, and no GitHub', async () => {
    let clock = 0;
    const calls = [];
    const inbox = new Inbox({ sessionId: 'w-1', now: () => clock, exec: async (cmd, args) => { calls.push([cmd, ...args]); return { code: 0, stdout: JSON.stringify(queued) }; } });
    await Promise.all([inbox.check(), inbox.check(), inbox.check()]);
    clock = 999;
    await inbox.check();
    assert.equal(calls.length, 1);
    clock = 1000;
    await inbox.check();
    assert.equal(calls.length, 2);
    assert.ok(calls.every(([cmd, sub]) => cmd === 'ao' && sub === 'session'));
    assert.deepEqual(calls[0].slice(0, 4), ['ao', 'session', 'get', 'w-1']);
  });

  await t.test('a message interrupts once: announced turns are not reported again', async () => {
    const inbox = new Inbox({ sessionId: 'w-1', minIntervalMs: 0, exec: async () => ({ code: 0, stdout: JSON.stringify(queued) }) });
    const waiting = await inbox.check();
    assert.deepEqual(waiting.ao.map((m) => m.id), ['t2', 't3']);
    inbox.markAnnounced(waiting);
    assert.equal(await inbox.check(), undefined);
  });

  await t.test('a Pi steer counts until the turn boundary; AO errors are quiet', async () => {
    const inbox = new Inbox({ sessionId: 'w-1', minIntervalMs: 0, exec: async () => { throw new Error('daemon down'); } });
    assert.equal(await inbox.check(), undefined);
    inbox.noteSteer();
    assert.deepEqual(await inbox.check(), { steer: true, ao: [] });
    inbox.endTurn();
    assert.equal(await inbox.check(), undefined);
    const noAo = new Inbox({ sessionId: undefined, exec: async () => assert.fail('no AO id: no call') });
    assert.equal(await noAo.check(), undefined);
  });

  await t.test('the model is told what to do with the message', () => {
    const text = describeWaiting({ steer: true, ao: queuedAoMessages(queued) });
    assert.match(text, /queued in Pi/u);
    assert.match(text, /from software-factory orchestrator \(sent 2026-11-12T02:33:39Z\), queued in AO:\ntoken ALPHA-7/u);
    assert.match(text, /do not redo work/u);
  });
});
