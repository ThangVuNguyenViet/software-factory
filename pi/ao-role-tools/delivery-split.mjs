// Orchestrator types another session's message (`ao send`) into the terminal as an <ao-session-delivery ...>...</ao-session-delivery>
// block. In a pi TUI session it lands at the cursor of whatever the owner is typing, and both go out as one prompt (ship-fixes
// item 15: pi's adapter has no terminal surface inspector, so Orchestrator's draft guard lets the delivery through).
// splitDelivery() takes the submitted text apart: the delivery blocks to send, and the owner's own text to put back in the editor.

const BLOCK = /<ao-session-delivery\b[^>]*>[\s\S]*?<\/ao-session-delivery>/g;

/**
 * `{ deliveries, draft }` when `text` holds at least one delivery block and text of the owner's; null otherwise (nothing to split).
 * `deliveries` is every block, in order, one per paragraph. `draft` is the owner's text as typed: the block went in at the cursor,
 * so the text before and after it is put back together with the owner's own spacing. Only one line break right next to a block is
 * dropped, the one a delivery brings with it.
 */
export function splitDelivery(text) {
  if (typeof text !== 'string') return null;
  const blocks = text.match(BLOCK);
  if (!blocks) return null;
  const pieces = text.split(BLOCK).map((piece, i, all) => {
    let out = piece;
    if (i > 0) out = out.replace(/^\r?\n/, '');
    if (i < all.length - 1) out = out.replace(/\r?\n$/, '');
    return out;
  });
  const draft = pieces.join('');
  if (draft.trim() === '') return null;
  return { deliveries: blocks.join('\n\n'), draft };
}
