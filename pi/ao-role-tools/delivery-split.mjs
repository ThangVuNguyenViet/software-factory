// Orchestrator types another session's message (`ao send`) into the terminal as an <ao-session-delivery ...>...</ao-session-delivery>
// block. In a pi TUI session it lands at the cursor of whatever the owner is typing, and both go out as one prompt (ship-fixes
// item 15: pi's adapter has no terminal surface inspector, so Orchestrator's draft guard lets the delivery through).
// splitDelivery() takes the submitted text apart: the delivery blocks to send, and the owner's own text to put back in the editor.

const BLOCK = /<ao-session-delivery\b[^>]*>[\s\S]*?<\/ao-session-delivery>/g;
const LEADING_BREAKS = /^(?:\r?\n)+/;
const TRAILING_BREAKS = /(?:\r?\n)+$/;

/**
 * `{ deliveries, draft }` when `text` holds at least one delivery block and text of the owner's; null otherwise (nothing to split).
 * `deliveries` is every block, in order, one per paragraph. `draft` is the owner's text as typed: the block went in at the cursor,
 * so the text before and after it is put back together. Where line breaks touch the block on both sides, one side's are the
 * delivery's own and the other side's are the owner's, so the longer run is kept ("line one\n<block>\nline two" gives
 * "line one\nline two"). Line breaks between a block and the start or end of the draft are the delivery's, and are dropped.
 * Spaces and other text are kept exactly.
 */
export function splitDelivery(text) {
  if (typeof text !== 'string') return null;
  const blocks = text.match(BLOCK);
  if (!blocks) return null;
  const pieces = text.split(BLOCK);
  if (pieces.join('').trim() === '') return null;
  let draft = pieces[0];
  for (const next of pieces.slice(1)) {
    const before = draft.match(TRAILING_BREAKS)?.[0] ?? '';
    const after = next.match(LEADING_BREAKS)?.[0] ?? '';
    const head = draft.slice(0, draft.length - before.length);
    const tail = next.slice(after.length);
    // At the start or end of the draft the breaks are the delivery's; between owner text keep the owner's (the longer run).
    const breaks = head === '' || tail === '' ? '' : before.length >= after.length ? before : after;
    draft = head + breaks + tail;
  }
  return { deliveries: blocks.join('\n\n'), draft };
}
