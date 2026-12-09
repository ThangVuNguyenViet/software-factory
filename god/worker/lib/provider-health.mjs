// Provider failover for implementor workers. A provider that hit a usage limit is cooled for a while;
// the next spawn takes the next model in the chain. Reviewers never fail over (they must stay Opus).
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const FILE = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'state', 'provider-health.json');
export const CHAIN = ['antigravity/gemini-4-hydrogen-high', 'anthropic/claude-sonnet-5-5', 'openai/gpt-6.2-sol'];
export const providerOf = (model) => String(model || '').split('/')[0];

const read = () => { try { return existsSync(FILE) ? JSON.parse(readFileSync(FILE, 'utf8')) : {}; } catch { return {}; } };
export const isCooled = (provider, now = Date.now()) => (read()[provider]?.until ?? 0) > now;
export function cool(provider, hours, reason = '') {
  const h = read();
  h[provider] = { until: Date.now() + hours * 3600_000, reason, at: new Date().toISOString() };
  writeFileSync(FILE, JSON.stringify(h, null, 1));
}
export function clear(provider) { const h = read(); delete h[provider]; writeFileSync(FILE, JSON.stringify(h, null, 1)); }
/** The model to launch: the requested one, or the first chain model whose provider is not cooled. */
export function pickModel(requested, now = Date.now()) {
  if (!requested || !isCooled(providerOf(requested), now)) return requested;
  return CHAIN.find((m) => !isCooled(providerOf(m), now)) ?? requested;
}
const LIMIT = /usage limit|rate.?limit|quota|exhausted|resource_exhausted|too many requests|\b429\b|subscription sharing/i;
/** Which provider a failure text names, or the one the worker ran on. */
export function providerFromFailure(text, model) {
  if (/chatgpt|openai/i.test(text)) return 'openai';
  if (/antigravity|gemini/i.test(text)) return 'antigravity';
  if (/anthropic|claude/i.test(text)) return 'anthropic';
  return model ? providerOf(model) : null;
}
/** Cools the provider when a worker failure text is a usage or rate limit. Returns what it did. */
export function noteFailure(text, model, hours = 5) {
  if (!LIMIT.test(text || '')) return null;
  const provider = providerFromFailure(text, model);
  if (!provider) return null;
  const names = provider === 'openai' ? ['openai', 'openai-codex'] : [provider];
  for (const n of names) cool(n, hours, String(text).slice(0, 120));
  return { provider: names, hours };
}
if (process.argv[1] && process.argv[1].endsWith('provider-health.mjs')) {
  const [cmd, p, hours, ...why] = process.argv.slice(2);
  if (cmd === 'cool') { cool(p, Number(hours || 5), why.join(' ')); }
  else if (cmd === 'clear') clear(p);
  else if (cmd === 'note-failure') { const r = noteFailure(process.argv[3], process.argv[4], Number(process.argv[5] || 5)); console.log(r ? 'COOLED ' + JSON.stringify(r) : 'NOT_A_LIMIT'); }
  console.log(JSON.stringify(read(), null, 1));
}
