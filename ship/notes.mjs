// What a ship script has to say about a PR, kept off GitHub (owner, 2026-11-17: no PR or issue comments from scripts; "I read messages
// through you"). One JSON line per note in the ship ledger's notes.jsonl, the file loop/scripts/ledger.py reads; the loop's
// needs-review.md lists the latest note per PR and kind. `text: null` clears the kind's note for that PR.
import { appendFileSync, mkdirSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';

export const notesPath = () => join(process.env.SHIP_LEDGER_DIR || join(homedir(), '.dsh', 'state', 'ship-ledger'), 'notes.jsonl');

/** Appends one note and returns it. */
export function addNote({ repo, pr, kind, head = null, text }) {
  const note = { at: new Date().toISOString().replace(/\.\d{3}Z$/, '+00:00'), repo, pr: Number(pr), kind, head, text: text ?? null };
  mkdirSync(dirname(notesPath()), { recursive: true });
  appendFileSync(notesPath(), `${JSON.stringify(note)}\n`);
  return note;
}
