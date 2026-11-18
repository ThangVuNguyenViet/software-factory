// The orchestrator's report filter with its memory: which reports were shown, kept in a file per session so a /reload or a restarted
// Pi still knows them, and factory-status's last answer read from the shared ledger folder (bin/loop factory-status writes it).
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
  constructor({ sessionId, dir = ledger(), now = Date.now }) {
    this.statusFile = join(dir, 'factory-status.json');
    this.seenFile = sessionId ? join(dir, 'reports-seen', `${sessionId.replace(/[^\w.-]/gu, '_')}.json`) : null;
    this.now = now;
    this.seen = new Set(this.seenFile ? readJson(this.seenFile, []) : []);
  }

  /** The prompt with repeats folded and out-of-date reports marked. */
  filter(text) {
    const before = this.seen.size;
    const { text: out } = filterPrompt(text, { seen: this.seen, status: readJson(this.statusFile, null), now: this.now() });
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
