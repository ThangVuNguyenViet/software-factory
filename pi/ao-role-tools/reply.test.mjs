import test from 'node:test';
import assert from 'node:assert/strict';
import { ReplyGuard, replyConfig, violation, DEFAULT_LIMIT, MAX_RETRIES, CUSTOM_TYPE } from './reply.mjs';

const config = { limit: 600, tableRows: 6 };

/** Streams `text` in `size`-character deltas through the guard, as Pi does; returns what AO would receive and the final message. */
function stream(guard, text, size = 7) {
  const message = { role: 'assistant', content: [{ type: 'text', text: '' }], stopReason: 'stop' };
  guard.onStart({ type: 'message_start', message: structuredClone(message) });
  let forwarded = '';
  for (let i = 0; i < text.length; i += size) {
    const delta = text.slice(i, i + size);
    message.content[0].text += delta;
    const ame = { type: 'text_delta', contentIndex: 0, delta };
    // Like Pi: every update carries a fresh snapshot of the partial message.
    guard.onUpdate({ type: 'message_update', message: structuredClone(message), assistantMessageEvent: ame });
    forwarded += ame.delta;
  }
  const replaced = guard.onEnd({ type: 'message_end', message });
  return { forwarded, final: replaced?.message ?? message, replaced: Boolean(replaced) };
}

const STATUS = 'hackathon-121 ci_failed, PR #708@15e5300. software-factory-58 working, PR #111 CLEAN. ao://sessions/hackathon/hackathon-121';

test('configuration: 600 characters and 6 table lines by default, from the environment otherwise', () => {
  assert.equal(DEFAULT_LIMIT, 600);
  assert.deepEqual(replyConfig({}), { limit: 600, tableRows: 6 });
  assert.deepEqual(replyConfig({ AO_ORCHESTRATOR_REPLY_LIMIT: '900', AO_ORCHESTRATOR_TABLE_ROWS: '3' }), { limit: 900, tableRows: 3 });
  assert.deepEqual(replyConfig({ AO_ORCHESTRATOR_REPLY_LIMIT: 'lots', AO_ORCHESTRATOR_TABLE_ROWS: '-1' }), { limit: 600, tableRows: 6 });
});

test('status lines and links pass untouched', () => {
  const guard = new ReplyGuard(config);
  const { forwarded, replaced } = stream(guard, STATUS);
  assert.equal(forwarded, STATUS);
  assert.equal(replaced, false);
  assert.equal(guard.onTurnEnd({ outcome: 'completed', toolResults: [], entries: [] }), undefined);
});

test('what counts as an explanation', () => {
  assert.equal(violation(STATUS, config), null);
  assert.equal(violation('| a | b |\n|---|---|\n| 1 | 2 |', config), null, 'a small table is a status table');
  assert.match(violation('## Why it failed\nThe merge', config), /explanation section/u);
  assert.match(violation('**Root cause:**\nThe merge', config), /explanation section/u);
  assert.equal(violation('PR **#708** is **CLEAN**', config), null, 'bold inside a line is not a section label');
  assert.match(violation(Array.from({ length: 8 }, (_, i) => `| ${i} | x |`).join('\n'), config), /table over 6 lines/u);
  assert.match(violation('x'.repeat(601), config), /more than 600 characters/u);
});

test('a long reply: AO receives the first 600 characters and one marker, then nothing', () => {
  const guard = new ReplyGuard(config);
  const long = 'All five PRs are waiting. '.repeat(100);
  const { forwarded, final } = stream(guard, long);
  assert.ok(forwarded.startsWith(long.slice(0, 600)));
  assert.equal(forwarded.indexOf(long.slice(0, 601)), -1, 'not one character past the cap');
  assert.match(forwarded, /\[Reply cut: more than 600 characters\. .*Long explanations go to a worker that builds a page\.\]$/u);
  assert.equal(forwarded.match(/Reply cut/gu).length, 1);
  assert.equal(final.content[0].text, `${long.slice(0, 600).trimEnd()}${forwarded.slice(forwarded.indexOf('\n[Reply cut'))}`, 'context keeps what the owner saw');
});

test('an explanation heading: AO receives only the status lines before it', () => {
  const guard = new ReplyGuard(config);
  const { forwarded, final } = stream(guard, `${STATUS}\n\n## Why the gate failed\nThe ship gate ran ruff first and`, 5);
  assert.ok(forwarded.startsWith(`${STATUS}\n\n`));
  assert.doesNotMatch(forwarded, /Why the gate/u);
  assert.match(forwarded, /Reply cut: an explanation section/u);
  assert.doesNotMatch(final.content[0].text, /Why the gate/u);
});

test('a heading that arrives in one delta with status text before it keeps that text', () => {
  const guard = new ReplyGuard(config);
  const { forwarded } = stream(guard, 'PR #7 CLEAN.\n# Analysis\nlong', 200);
  assert.ok(forwarded.startsWith('PR #7 CLEAN.\n'));
  assert.doesNotMatch(forwarded, /Analysis/u);
});

test('a big table: AO receives at most its first 7 lines, then the marker; context keeps none of it', () => {
  const guard = new ReplyGuard(config);
  const table = Array.from({ length: 30 }, (_, i) => `| hackathon-${i} | idle |`).join('\n');
  const { forwarded, final } = stream(guard, `Workers:\n${table}`);
  // A table is known to be too long only when its 7th line ends; the 6 before it were already streamed.
  assert.ok(forwarded.startsWith('Workers:\n| hackathon-0 | idle |'));
  assert.doesNotMatch(forwarded, /hackathon-7/u);
  assert.match(forwarded, /a table over 6 lines/u);
  assert.equal(final.content[0].text.split('\n')[0], 'Workers:');
  assert.doesNotMatch(final.content[0].text, /hackathon-0/u, 'the orchestrator\'s own context is cut where the table starts');
});

test('tool calls and thinking in a cut message are kept', () => {
  const guard = new ReplyGuard(config);
  const call = { type: 'toolCall', id: 'c1', name: 'bash', arguments: { command: 'ao status' } };
  const message = { role: 'assistant', content: [{ type: 'thinking', thinking: 't' }, { type: 'text', text: 'x'.repeat(700) }, call] };
  const { message: out } = guard.onEnd({ message });
  assert.deepEqual(out.content[0], { type: 'thinking', thinking: 't' });
  assert.deepEqual(out.content[2], call);
  assert.ok(out.content[1].text.length < 900);
});

test('a cut reply that ended the turn gets a hidden instruction and one more request', () => {
  const guard = new ReplyGuard(config);
  stream(guard, 'x'.repeat(700));
  const result = guard.onTurnEnd({ outcome: 'completed', toolResults: [], entries: [] });
  assert.equal(result.continue, true);
  const [entry] = result.entries;
  assert.equal(entry.type, 'custom_message');
  assert.equal(entry.customType, CUSTOM_TYPE);
  assert.equal(entry.display, false);
  assert.match(entry.content, /Reply again in at most 600 characters.*ao spawn.*ao:\/\/sessions link/su);
});

test('a cut reply with tool calls gets the instruction but no extra request (the tool results already continue)', () => {
  const guard = new ReplyGuard(config);
  stream(guard, 'x'.repeat(700));
  const result = guard.onTurnEnd({ outcome: 'completed', toolResults: [{ role: 'toolResult' }], entries: [{ type: 'custom', customType: 'other' }] });
  assert.equal(result.continue, undefined);
  assert.equal(result.entries.length, 2, 'earlier handlers\' entries are kept');
});

test(`at most ${MAX_RETRIES} retries per run, so a model that keeps explaining cannot loop`, () => {
  const guard = new ReplyGuard(config);
  for (let i = 0; i < MAX_RETRIES; i++) {
    stream(guard, 'x'.repeat(700));
    assert.equal(guard.onTurnEnd({ outcome: 'completed', toolResults: [], entries: [] }).continue, true);
  }
  stream(guard, 'x'.repeat(700));
  assert.equal(guard.onTurnEnd({ outcome: 'completed', toolResults: [], entries: [] }), undefined);
  guard.onAgentStart();
  stream(guard, 'x'.repeat(700));
  assert.equal(guard.onTurnEnd({ outcome: 'completed', toolResults: [], entries: [] }).continue, true, 'a new run starts a new count');
});

test('user and tool-result messages are never touched', () => {
  const guard = new ReplyGuard(config);
  assert.equal(guard.onEnd({ message: { role: 'user', content: [{ type: 'text', text: 'x'.repeat(5000) }] } }), undefined);
  assert.equal(guard.onEnd({ message: { role: 'toolResult', content: [{ type: 'text', text: '# x\n'.repeat(500) }] } }), undefined);
});
