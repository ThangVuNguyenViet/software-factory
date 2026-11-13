// Worker reports reach the orchestrator as one line each, with the session link to the full text (owner, 2026-11-12).
//
// AO cannot do this itself (checked 2026-11-12 against AO's CLI and ao.db): `ao report` takes a note of up to 1000 characters,
// the report coordinator batches reports into the orchestrator's next prompt as
//   <ao-worker-reports>\nReports since your previous turn:\n\n[state] [title](ao://sessions/<project>/<session>)\n<note>\n<outputs>
// and no project setting or CLI flag asks for a summary instead. So the trim happens in Pi, before the text enters context:
// the `input` hook rewrites each new prompt, and the `context` hook rewrites prompts already in the history (a restored session).
// The ao://sessions link in each line opens the worker in Orchestrator, where the full report is.

export const SUMMARY_CHARS = 160;
export const MESSAGE_CHARS = 300;
const MAX_OUTPUTS = 3;

const BLOCK_START = 'Reports since your previous turn:';
const ENTRY = /^\[(information|checkpoint|needs_input|stuck|done)\] \[((?:\\.|[^\]])*)\]\((ao:\/\/sessions\/[^)\s]+)\)(?: \(repeated (\d+) times\))?$/u;
const OUTPUT = /^(pr_created|pr_reviewed|artifact): (\S+)$/u;
const FROM = /^\[from ([A-Za-z0-9._-]+)\] /u;
const DIGESTED = '(one line per report';

const clip = (text, n) => {
  const flat = text.replace(/\s+/gu, ' ').trim();
  return flat.length <= n ? flat : `${flat.slice(0, n - 1).trimEnd()}…`;
};

/** The first sentence of a note, at most SUMMARY_CHARS. */
export function summary(note, n = SUMMARY_CHARS) {
  const flat = note.replace(/\s+/gu, ' ').trim();
  const end = flat.search(/[.!?](?:\s|$)/u);
  return clip(end > 0 ? flat.slice(0, end + 1) : flat, n);
}

function digestBlock(block) {
  const lines = block.split('\n');
  const entries = [];
  for (const line of lines.slice(1)) {
    const match = ENTRY.exec(line);
    if (match) entries.push({ state: match[1], title: match[2], link: match[3], repeated: match[4], note: [], outputs: [] });
    else if (entries.length) {
      const output = OUTPUT.exec(line);
      if (output) entries.at(-1).outputs.push(output[2]);
      else if (line.trim()) entries.at(-1).note.push(line);
    }
  }
  if (!entries.length) return null;
  const out = [`${BLOCK_START} ${DIGESTED}; the session link has the full text)`];
  for (const entry of entries) {
    const outputs = entry.outputs.slice(0, MAX_OUTPUTS).join(' ') + (entry.outputs.length > MAX_OUTPUTS ? ` +${entry.outputs.length - MAX_OUTPUTS}` : '');
    const repeated = entry.repeated ? ` x${entry.repeated}` : '';
    out.push(`[${entry.state}${repeated}] ${clip(entry.title, 60)} ${entry.link}: ${summary(entry.note.join(' '))}${outputs ? ` ${outputs}` : ''}`);
  }
  return out.join('\n');
}

/** The prompt with its worker-report block reduced to one line per report, and a worker's own message clipped. Owner text outside
 * the block is never changed. Returns the same string when there is nothing to trim; applying it twice changes nothing. */
export function digestPrompt(text) {
  if (typeof text !== 'string') return text;
  let out = text;
  const from = FROM.exec(out);
  if (from && out.length - from[0].length > MESSAGE_CHARS) {
    out = `${from[0]}${out.slice(from[0].length, from[0].length + MESSAGE_CHARS).trimEnd()}… [message cut at ${MESSAGE_CHARS} characters; full text in ao://sessions/${process.env.AO_PROJECT_ID ?? '<project>'}/${from[1]}]`;
  }
  const start = out.indexOf(BLOCK_START);
  if (start < 0 || out.startsWith(DIGESTED, start + BLOCK_START.length + 1)) return out;
  const endTag = out.indexOf('</ao-worker-reports>', start);
  const end = endTag < 0 ? out.length : endTag;
  const digest = digestBlock(out.slice(start, end).replace(/\n+$/u, ''));
  if (!digest) return out;
  return out.slice(0, start) + digest + (endTag < 0 ? '' : `\n${out.slice(end)}`);
}

/** A `context` hook result that digests user prompts already in the history, or undefined. */
export function digestContext(messages) {
  let changed = false;
  const next = messages.map((message) => {
    if (message?.role !== 'user') return message;
    if (typeof message.content === 'string') {
      const text = digestPrompt(message.content);
      if (text === message.content) return message;
      changed = true;
      return { ...message, content: text };
    }
    if (!Array.isArray(message.content)) return message;
    let touched = false;
    const content = message.content.map((block) => {
      if (block?.type !== 'text') return block;
      const text = digestPrompt(block.text);
      if (text === block.text) return block;
      touched = true;
      return { ...block, text };
    });
    if (!touched) return message;
    changed = true;
    return { ...message, content };
  });
  return changed ? { messages: next } : undefined;
}
