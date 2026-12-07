#!/usr/bin/env node
// Read-only inventory of every Orca worktree: what would be lost if it were deleted.
import { readFileSync, existsSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
const list = JSON.parse(readFileSync(process.argv[2] || '/tmp/wt-list.json', 'utf8'));
const wts = list.result?.worktrees ?? list.worktrees ?? list;
const git = (p, ...a) => { try { return execFileSync('git', ['--no-optional-locks', '-C', p, ...a], { encoding: 'utf8', maxBuffer: 64e6, timeout: 60000 }).replace(/\n+$/, ''); } catch { return null; } };
const SENS = /(^|\/)(\.env(\..*)?|.*credentials.*|.*secret.*|.*\.pem|.*\.key|id_rsa.*|.*token.*)$/i;
const rows = [];
for (const w of wts) {
  if (w.isMainWorktree || !w.path || !existsSync(w.path)) continue;
  const status = git(w.path, 'status', '--porcelain=v1', '--untracked-files=all');
  if (status === null) { rows.push({ path: w.path, error: 'not a readable git checkout' }); continue; }
  const lines = status ? status.split('\n') : [];
  const files = lines.map((l) => l.slice(3));
  const unpushed = git(w.path, 'log', '--oneline', 'HEAD', '--not', '--remotes') ?? '';
  const branch = git(w.path, 'rev-parse', '--abbrev-ref', 'HEAD');
  const sens = files.filter((f) => SENS.test(f));
  let big = [];
  for (const f of files) { try { const s = execFileSync('stat', ['-f', '%z', `${w.path}/${f}`], { encoding: 'utf8' }); if (+s > 5e6) big.push(`${f} ${Math.round(+s / 1e6)}MB`); } catch {} }
  rows.push({ project: w.projectId, id: w.id, path: w.path, name: w.displayName, branch, pr: w.linkedPR?.number ?? null, status: w.workspaceStatus,
    dirty: lines.length, unpushed: unpushed ? unpushed.split('\n').length : 0, sensitive: sens, big, lastActivity: w.lastActivityAt, sample: files.slice(0, 4) });
}
console.log(JSON.stringify(rows, null, 1));
