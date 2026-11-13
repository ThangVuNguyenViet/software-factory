import test from 'node:test';
import assert from 'node:assert/strict';
import { digestPrompt, digestContext, summary, SUMMARY_CHARS, MESSAGE_CHARS } from './report-digest.mjs';

// The shape AO delivered to software-factory-5 at 2026-11-12 06:35Z (ao session get --transcript), notes shortened.
const NOTE_43 = 'FIFO gate (PR 85, c4a1d2e, merge ec4032d) and critical-only memory wait (PR 102, d67c207, merge 910a3d5) both merged by the owner. Tests: test_ship_queue replays the old starvation, A-then-B under memory pressure, crashed and stale reaping, timeout, concurrency. Override SHIP_SYSCTL=true sent to sf-5 and sf-35.';
const NOTE_57 = 'PR #105 was already merged on GitHub at 13:31 Asia/Saigon. GitHub records ThangVuNguyenViet as the merger, merge commit 048f716f7af0792e4bac398447b0b4d57b3dbc5d, head 33b9144495c37a8bac8b6405701b7e468631652a. I did not merge it.';
const PROMPT = `\`Why Projects is smooth\` /skill:retro you can just read the Claude transcripts

<ao-worker-reports>
Reports since your previous turn:

[done] [bin/ship gate: FIFO queue, holder file, release lock while waiting on memory](ao://sessions/software-factory/software-factory-43)
${NOTE_43}
pr_created: https://github.com/ThangVuNguyenViet/software-factory/pull/85
pr_created: https://github.com/ThangVuNguyenViet/software-factory/pull/102

[checkpoint] [Let the orchestrator run pinned merges and gh reads](ao://sessions/software-factory/software-factory-57) (repeated 2 times)
${NOTE_57}
pr_created: https://github.com/ThangVuNguyenViet/software-factory/pull/105
</ao-worker-reports>`;

test('each report becomes one line: state, title, session link, first sentence, outputs', () => {
  const out = digestPrompt(PROMPT);
  const lines = out.slice(out.indexOf('Reports since')).split('\n');
  assert.equal(lines[0], 'Reports since your previous turn: (one line per report; the session link has the full text)');
  assert.equal(
    lines[1],
    '[done] bin/ship gate: FIFO queue, holder file, release lock while… ao://sessions/software-factory/software-factory-43: '
      + 'FIFO gate (PR 85, c4a1d2e, merge ec4032d) and critical-only memory wait (PR 102, d67c207, merge 910a3d5) both merged by the owner. '
      + 'https://github.com/ThangVuNguyenViet/software-factory/pull/85 https://github.com/ThangVuNguyenViet/software-factory/pull/102',
  );
  assert.match(lines[2], /^\[checkpoint x2\] Let the orchestrator .* ao:\/\/sessions\/software-factory\/software-factory-57: PR #105 was already merged on GitHub at 13:31 Asia\/Saigon\. https:\/\/github.com\/.*\/pull\/105$/u);
  assert.equal(lines[3], '</ao-worker-reports>');
  assert.equal(lines.length, 4);
  assert.doesNotMatch(out, /Tests: test_ship_queue|048f716f/u, 'the rest of each note stays in AO');
});

test('the owner\'s own words are never changed', () => {
  const out = digestPrompt(PROMPT);
  assert.ok(out.startsWith('`Why Projects is smooth` /skill:retro you can just read the Claude transcripts\n\n<ao-worker-reports>\n'));
  assert.equal(digestPrompt('Ship #111 when CLEAN. Here is a long note: ' + 'x'.repeat(3000)), 'Ship #111 when CLEAN. Here is a long note: ' + 'x'.repeat(3000));
});

test('a digested prompt is short whatever the notes say', () => {
  const huge = PROMPT.replace(NOTE_43, 'No sentence end here '.repeat(60));
  const out = digestPrompt(huge);
  for (const line of out.split('\n')) assert.ok(line.length < 60 + SUMMARY_CHARS + 260, line);
  assert.ok(out.length < 1200);
});

test('applying it twice changes nothing; a prompt without reports is returned as is', () => {
  const once = digestPrompt(PROMPT);
  assert.equal(digestPrompt(once), once);
  assert.equal(digestPrompt('hello'), 'hello');
});

test('a worker\'s [from ...] message is clipped with its session link', () => {
  process.env.AO_PROJECT_ID = 'software-factory';
  const out = digestPrompt(`[from software-factory-58] ${'detail '.repeat(200)}`);
  assert.ok(out.length < MESSAGE_CHARS + 150);
  assert.match(out, /\[message cut at 300 characters; full text in ao:\/\/sessions\/software-factory\/software-factory-58\]$/u);
  assert.equal(digestPrompt('[from software-factory-58] PR #111 pushed.'), '[from software-factory-58] PR #111 pushed.');
});

test('summary is the first sentence, capped', () => {
  assert.equal(summary('First one. Second one.'), 'First one.');
  assert.equal(summary('v1.2 shipped to 3.5% of users. Next.'), 'v1.2 shipped to 3.5% of users.');
  assert.equal(summary('x'.repeat(500)).length, SUMMARY_CHARS);
});

test('the context hook digests reports already in a restored history', () => {
  const messages = [
    { role: 'user', content: [{ type: 'text', text: PROMPT }] },
    { role: 'assistant', content: [{ type: 'text', text: PROMPT }] },
    { role: 'user', content: 'plain' },
  ];
  const result = digestContext(messages);
  assert.equal(result.messages[0].content[0].text, digestPrompt(PROMPT));
  assert.equal(result.messages[1], messages[1], 'assistant messages are left alone');
  assert.equal(result.messages[2], messages[2]);
  assert.equal(digestContext(result.messages), undefined, 'nothing left to change');
});
