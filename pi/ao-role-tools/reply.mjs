// The orchestrator's replies are status lines and links, never explanations (owner, 2026-11-12). Enforced in three Pi hooks:
//
// - message_start / message_update: pi-acp forwards each text_delta to AO as it streams (agent_message_chunk), so the owner sees text before any
//   later hook runs. Pi hands extensions the same assistantMessageEvent object it then gives pi-acp, so a handler that rewrites
//   `delta` changes what AO receives. Text past the cap, or from the first explanation heading or oversized table on, is dropped
//   here and one cut marker is sent in its place.
// - message_end: the finished message is replaced by what the owner saw plus the marker, so the long text never enters the
//   orchestrator's own context either.
// - turn_end: a cut reply that ended the turn gets a hidden instruction and one more model request in the same run: reply again,
//   short, or delegate the explanation to a worker that builds a page. At most MAX_RETRIES per run, so it cannot loop.
//
// Configuration: AO_ORCHESTRATOR_REPLY_LIMIT (characters, default 600), AO_ORCHESTRATOR_TABLE_ROWS (table lines, default 6).

export const DEFAULT_LIMIT = 600;
export const DEFAULT_TABLE_ROWS = 6;
export const MAX_RETRIES = 2;
export const CUSTOM_TYPE = 'ao-orchestrator-reply-limit';

const positive = (value, fallback) => {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 ? n : fallback;
};

export function replyConfig(env = process.env) {
  return { limit: positive(env.AO_ORCHESTRATOR_REPLY_LIMIT, DEFAULT_LIMIT), tableRows: positive(env.AO_ORCHESTRATOR_TABLE_ROWS, DEFAULT_TABLE_ROWS) };
}

// An explanation section: a Markdown heading, or a line that is only a bold label ("**Why it failed**", "**Root cause:**").
const HEADING = /^[ \t]{0,3}#{1,6}[ \t]+\S/mu;
const BOLD_LABEL = /^[ \t]*\*\*[^*\n]{2,80}\*\*:?[ \t]*$/mu;
const TABLE_LINE = /^[ \t]*\|.*\|[ \t]*$/u;

/** Why `text` is not a status reply, or null. Checked on the text streamed so far and on the finished message. */
export function violation(text, { limit, tableRows }) {
  if (HEADING.test(text) || BOLD_LABEL.test(text)) return 'an explanation section (a heading or a bold label line)';
  let run = 0;
  for (const line of text.split('\n')) {
    run = TABLE_LINE.test(line) ? run + 1 : 0;
    if (run > tableRows) return `a table over ${tableRows} lines`;
  }
  if (text.length > limit) return `more than ${limit} characters`;
  return null;
}

/** Where the shown text stops for a reply with this problem: the cap, or the start of the offending heading, label or table. */
function cutPoint(text, { limit, tableRows }) {
  let cut = Math.min(text.length, limit);
  for (const pattern of [HEADING, BOLD_LABEL]) {
    const match = pattern.exec(text);
    if (match) cut = Math.min(cut, match.index);
  }
  let offset = 0;
  let start = -1;
  let run = 0;
  for (const line of text.split('\n')) {
    if (TABLE_LINE.test(line)) {
      if (run === 0) start = offset;
      run++;
      if (run > tableRows) { cut = Math.min(cut, start); break; }
    } else {
      run = 0;
    }
    offset += line.length + 1;
  }
  return cut;
}

export const marker = (reason, { limit }) =>
  `\n[Reply cut: ${reason}. The orchestrator shows status lines and links only, at most ${limit} characters. Long explanations go to a worker that builds a page.]`;

export function instruction(reason, { limit }) {
  return [
    `Your last reply was cut before the owner saw all of it: it had ${reason}.`,
    `Reply again in at most ${limit} characters: status lines (session, state, PR number and head, age) and links only. No headings, no bold section labels, no tables, no explanation.`,
    'If the owner asked for an explanation, analysis or comparison, do not write it here: start a worker with ao spawn (or ao send to the worker that owns it) asking for a review page, and reply with that session\'s ao://sessions link.',
  ].join(' ');
}

const textOf = (message) => (Array.isArray(message?.content) ? message.content : [])
  .filter((block) => block?.type === 'text').map((block) => block.text ?? '').join('');

/**
 * One orchestrator's reply discipline. `onStart`, `onUpdate`, `onEnd` and `onTurnEnd` are the message_start, message_update,
 * message_end and turn_end handlers; `onAgentStart` resets the retry count.
 */
export class ReplyGuard {
  constructor(config = replyConfig()) {
    this.config = config;
    // Pi hands message_update a fresh snapshot of the partial message on every delta, so the reply being streamed is tracked
    // from its message_start, not by object identity.
    this.current = { shown: 0, cut: null };
    this.retries = 0;
    this.pending = null;
  }

  /** message_start of an assistant reply: a new reply starts with nothing shown. */
  onStart(event) {
    if (event?.message?.role === 'assistant') this.current = { shown: 0, cut: null };
  }

  /** Rewrites the streamed delta in place: AO receives only text inside the cap, then one marker. */
  onUpdate(event) {
    const ame = event.assistantMessageEvent;
    if (ame?.type !== 'text_delta' || typeof ame.delta !== 'string' || !event.message) return;
    const state = this.current;
    if (state.cut) {
      ame.delta = '';
      return;
    }
    const text = textOf(event.message);
    const reason = violation(text, this.config);
    if (!reason) {
      state.shown += ame.delta.length;
      return;
    }
    // Text before this delta was already forwarded; let through only what is still inside the cut point.
    const kept = ame.delta.slice(0, Math.max(0, cutPoint(text, this.config) - state.shown));
    state.cut = reason;
    state.shown += kept.length;
    ame.delta = kept + marker(reason, this.config);
  }

  /** The replacement message for a reply that breaks the rule, or undefined. Tool calls and thinking are kept as they are. */
  onEnd(event) {
    const message = event.message;
    if (message?.role !== 'assistant') return undefined;
    const text = textOf(message);
    const reason = this.current.cut ?? violation(text, this.config);
    this.current = { shown: 0, cut: null };
    if (!reason) return undefined;
    const kept = text.slice(0, cutPoint(text, this.config)).trimEnd() + marker(reason, this.config);
    const content = [];
    let placed = false;
    for (const block of message.content ?? []) {
      if (block?.type !== 'text') content.push(block);
      else if (!placed) { content.push({ ...block, text: kept }); placed = true; }
    }
    this.pending = reason;
    return { message: { ...message, content } };
  }

  /** The turn_end result for a cut reply: a hidden instruction, and one more request when the reply ended the turn. */
  onTurnEnd(event) {
    const reason = this.pending;
    this.pending = null;
    if (!reason || this.retries >= MAX_RETRIES) return undefined;
    this.retries++;
    const entries = [...(event.entries ?? []), { type: 'custom_message', customType: CUSTOM_TYPE, content: instruction(reason, this.config), display: false }];
    const endedTurn = event.outcome === 'completed' && !(event.toolResults?.length);
    return endedTurn ? { entries, continue: true } : { entries };
  }

  onAgentStart() {
    this.retries = 0;
    this.pending = null;
  }
}
