// The local review receipt libexec/ship-local writes (ship-local-receipt/1, agreed with software-factory-71's Merge button). It stands in
// for GitHub's ship/reviewed status and its Actions run, so a PR is judged on this machine even when GitHub Actions or its API cannot run.
//
//   ${SHIP_LEDGER_DIR:-~/.dsh/state/ship-ledger}/receipts/<owner>__<name>#<pr>@<head>.json
//   {"schema", "repo", "pr", "head", "base", "page", "pageSha256", "merge", "gate": {"state", "position", "commit", "steps"},
//    "session", "reported", "at", "sig"}
// sig = HMAC-SHA256 over the receipt without sig as JSON with sorted keys and no spaces (Python's json.dumps(sort_keys=True,
// separators=(',', ':'))), keyed by the trimmed text of SHIP_PAGE_KEY (default ~/.dsh/state/ship-page.key).
import { createHash, createHmac, timingSafeEqual } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

export const SCHEMA = 'ship-local-receipt/1';
const ledgerDir = () => process.env.SHIP_LEDGER_DIR || join(homedir(), '.dsh', 'state', 'ship-ledger');
const keyFile = () => process.env.SHIP_PAGE_KEY || join(homedir(), '.dsh', 'state', 'ship-page.key');

/** Where the receipt of `repo` PR `pr` at `head` lives. */
export const receiptFile = (repo, pr, head) => join(ledgerDir(), 'receipts', `${repo.replace('/', '__')}#${pr}@${head}.json`);

/** JSON with sorted keys and no spaces, as Python's json.dumps(sort_keys=True, separators=(',', ':')) writes it (ASCII escapes). */
export function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') return `{${Object.keys(value).sort().map((key) => `${canonical(key)}:${canonical(value[key])}`).join(',')}}`;
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`);
}

export const signature = (key, receipt) => {
  const { sig: _sig, ...rest } = receipt;
  return createHmac('sha256', key).update(canonical(rest)).digest('hex');
};

/**
 * Why the receipt for `repo` PR `pr` does not show `head` reviewed with a passed gate, or null when it does. Checks, in order: the file,
 * the schema, the key, the signature, repo/pr/head, gate.state passed on head, and the page bytes against pageSha256.
 */
export function receiptProblem(repo, pr, head, file = receiptFile(repo, pr, head)) {
  if (!existsSync(file)) return `no local receipt for ${String(head).slice(0, 9)} (${file}); run bin/ship --pr ${pr} --page FILE`;
  let receipt;
  try {
    receipt = JSON.parse(readFileSync(file, 'utf8'));
  } catch {
    return `${file} is not JSON`;
  }
  if (receipt.schema !== SCHEMA) return `${file} has schema ${JSON.stringify(receipt.schema)}, not ${SCHEMA}`;
  if (!existsSync(keyFile())) return `this machine has no page key at ${keyFile()}, so no receipt can be verified`;
  const expected = Buffer.from(signature(readFileSync(keyFile(), 'utf8').trim(), receipt), 'hex');
  const given = Buffer.from(String(receipt.sig ?? ''), 'hex');
  if (given.length !== expected.length || !timingSafeEqual(given, expected)) return `${file} is not signed by this machine`;
  if (receipt.repo !== repo || Number(receipt.pr) !== Number(pr) || receipt.head !== head) return `${file} is for ${receipt.repo}#${receipt.pr}@${String(receipt.head).slice(0, 9)}`;
  if (receipt.gate?.state !== 'passed') return `the gate is ${receipt.gate?.state ?? 'missing'}${receipt.gate?.position ? ` (position ${receipt.gate.position})` : ''} on ${String(head).slice(0, 9)}`;
  if (receipt.gate.commit !== head) return `the gate passed on ${String(receipt.gate.commit).slice(0, 9)}, not ${String(head).slice(0, 9)}`;
  if (!existsSync(receipt.page)) return `${receipt.page} is missing`;
  if (createHash('sha256').update(readFileSync(receipt.page)).digest('hex') !== receipt.pageSha256) return `${receipt.page} changed after its receipt was written`;
  return null;
}
