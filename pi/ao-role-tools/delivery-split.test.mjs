// Ship-fixes item 15: another session's message typed into the owner's half-written prompt in a pi TUI session. One test per rule.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createAoRoleTools } from './role-tools.ts';
import { splitDelivery } from './delivery-split.mjs';

const block = (id, body = '[from software-factory-74] Status?') => `<ao-session-delivery id="session-send:${id}" kind="message">\n${body}\n</ao-session-delivery>`;
const A = block('a1');
const B = block('b2', '[from software-factory-5] Second message\nwith two lines.');

/** The extension's input hook, with an editor that records what is put back. */
function hook(mode = 'tui') {
  const handlers = {};
  createAoRoleTools(() => {})({ on: (name, fn) => { (handlers[name] ??= []).push(fn); }, getAllTools: () => [], getActiveTools: () => [], setActiveTools() {}, exec: async () => ({ code: 1 }) });
  const editor = [];
  // Like Pi: every input handler runs in order, each on the text the one before returned.
  const run = (text, source = 'interactive') => {
    let result;
    for (const handler of handlers.input ?? []) {
      const out = handler({ type: 'input', text: result?.text ?? text, source }, { mode, ui: { setEditorText: (value) => editor.push(value) } });
      if (out) result = out;
    }
    return result;
  };
  return { run, editor };
}

test('draft before the block: only the block is sent, the draft goes back to the editor', () => {
  const h = hook();
  const result = h.run(`please check the gate log ${A}`);
  assert.deepEqual(result, { action: 'transform', text: A });
  assert.deepEqual(h.editor, ['please check the gate log ']);
});

test('draft after the block: only the block is sent, the draft goes back to the editor', () => {
  const h = hook();
  const result = h.run(`${A}\nand then rebase`);
  assert.deepEqual(result, { action: 'transform', text: A });
  assert.deepEqual(h.editor, ['and then rebase']);
});

test('draft on both sides: joined with the owner spacing, restored exactly', () => {
  const h = hook();
  // The block went in at the cursor, between "fix the  " and "flaky test\nin the queue".
  const result = h.run(`fix the  ${A}flaky test\nin the queue`);
  assert.deepEqual(result, { action: 'transform', text: A });
  assert.deepEqual(h.editor, ['fix the  flaky test\nin the queue']);
  // The owner's own line break where the block went in survives (review of 31f363b: it was lost).
  assert.deepEqual(splitDelivery(`line one\n${A}\nline two`), { deliveries: A, draft: 'line one\nline two' });
  assert.deepEqual(splitDelivery(`line one\n\n${A}\nline two`), { deliveries: A, draft: 'line one\n\nline two' });
  assert.deepEqual(splitDelivery(`line one\n\n${A}\n\nline two`), { deliveries: A, draft: 'line one\n\nline two' });
  assert.deepEqual(splitDelivery(`line one ${A}\nline two`), { deliveries: A, draft: 'line one \nline two' });
});

test('a delivery with no draft passes through unchanged', () => {
  const h = hook();
  assert.equal(h.run(A), undefined);
  assert.equal(h.run(`\n${A}\n`), undefined);
  assert.deepEqual(h.editor, []);
});

test('input with no delivery is untouched', () => {
  const h = hook();
  assert.equal(h.run('rebase #129 onto main'), undefined);
  assert.equal(h.run('mentions <ao-session-delivery but no block'), undefined);
  assert.deepEqual(h.editor, []);
});

test('two blocks plus a draft: both blocks are sent, only the owner text goes back', () => {
  const h = hook();
  const result = h.run(`run the ${A}gate ${B}again`);
  assert.deepEqual(result, { action: 'transform', text: `${A}\n\n${B}` });
  assert.deepEqual(h.editor, ['run the gate again']);
});

test('outside the terminal UI (RPC chat) the input is left alone', () => {
  const h = hook('rpc');
  assert.equal(h.run(`draft ${A}`), undefined);
  assert.deepEqual(h.editor, []);
});

test('text an extension sends is left alone: only typed input holds an owner draft', () => {
  const h = hook();
  assert.equal(h.run(`draft ${A}`, 'extension'), undefined);
  assert.equal(h.run(`draft ${A}`, 'rpc'), undefined);
  assert.deepEqual(h.editor, []);
});
