#!/usr/bin/env node
// Plan only. Never changes a checkout. Classify every non-main Orca worktree.
import { readFileSync, existsSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
const inv = JSON.parse(readFileSync('/tmp/wt-inv.json', 'utf8'));
const ps = JSON.parse(readFileSync('/tmp/wt-ps.json', 'utf8')).result.worktrees;
const live = new Map(ps.map((w) => [w.path, (w.liveTerminalCount || 0) + (w.unverifiableTerminalCount || 0) + (w.hasAttachedPty ? 1 : 0)]));
const git = (p, ...a) => { try { return execFileSync('git', ['--no-optional-locks', '-C', p, ...a], { encoding: 'utf8', maxBuffer: 64e6, timeout: 60000 }).replace(/\n+$/, ''); } catch { return null; } };
const remoteRefs = new Map();
function refsFor(p) {
  const url = git(p, 'remote', 'get-url', 'origin'); if (!url) return null;
  if (!remoteRefs.has(url)) { let out = null; try { out = execFileSync('git', ['-C', p, 'ls-remote', 'origin'], { encoding: 'utf8', timeout: 90000, env: { ...process.env, GIT_TERMINAL_PROMPT: '0' } }); } catch {} remoteRefs.set(url, out ? new Set(out.split('\n').map((l) => l.split('\t')[0]).filter(Boolean)) : null); }
  return { url, set: remoteRefs.get(url) };
}
const plan = [];
for (const r of inv) {
  if (r.error) { plan.push({ path: r.path, action: 'skip', why: r.error }); continue; }
  const head = git(r.path, 'rev-parse', 'HEAD'); const rr = refsFor(r.path);
  const headOnGithub = !!(rr?.set && rr.set.has(head)) || !!(git(r.path, 'branch', '-r', '--contains', head) || '');
  const detached = r.branch === 'HEAD'; const liveN = live.get(r.path) || 0;
  const unique = r.dirty > 0 || (!headOnGithub);
  let action, why = [];
  if (liveN) { action = 'keep'; why.push(`${liveN} live terminal(s)`); }
  else if (!detached && (r.dirty > 0 || !headOnGithub)) { action = 'wip-push'; if (!headOnGithub) why.push('commits not on GitHub'); if (r.dirty) why.push(`${r.dirty} uncommitted files`); }
  else if (detached && !headOnGithub) { action = 'review'; why.push('detached HEAD not on GitHub'); }
  else if (r.dirty > 0) { action = 'archive+prune'; why.push('detached/clean-HEAD, only scratch files'); }
  else { action = 'prune-clean'; }
  plan.push({ path: r.path, branch: r.branch, head: head?.slice(0, 8), action, why: why.join('; '), dirty: r.dirty, headOnGithub, sens: r.sensitive.length, big: r.big.length, remote: rr?.url });
}
console.log(JSON.stringify(plan, null, 1));
