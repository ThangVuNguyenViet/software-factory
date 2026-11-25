// The orchestrator's report filter with its memory: which reports were shown, kept in a file per session so a /reload or a restarted
// Pi still knows them.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { filterPrompt } from './reports.mjs';

const KEEP = 2000;
const ledger = () => process.env.SHIP_LEDGER_DIR || join(homedir(), '.dsh', 'state', 'ship-ledger');

function readJson(file, fallback) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch {
    return fallback;
  }
}

export class ReportFilter {
  constructor({ sessionId, dir = ledger() }) {
    this.seenFile = sessionId ? join(dir, 'reports-seen', `${sessionId.replace(/[^\w.-]/gu, '_')}.json`) : null;
    this.seen = new Set(this.seenFile ? readJson(this.seenFile, []) : []);
  }

  /** The prompt with repeats folded. */
  filter(text) {
    const before = this.seen.size;
    const { text: out } = filterPrompt(text, { seen: this.seen });
    if (this.seenFile && this.seen.size !== before) this.save();
    return out;
  }

  save() {
    const keys = [...this.seen].slice(-KEEP);
    this.seen = new Set(keys);
    mkdirSync(dirname(this.seenFile), { recursive: true });
    const tmp = `${this.seenFile}.${process.pid}.tmp`;
    writeFileSync(tmp, JSON.stringify(keys));
    renameSync(tmp, this.seenFile);
  }
}
