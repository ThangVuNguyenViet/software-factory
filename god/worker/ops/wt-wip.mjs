#!/usr/bin/env node
// Snapshot every worktree's unique work to a GitHub wip branch WITHOUT touching the checkout
// (temporary index + commit-tree), and archive scratch/sensitive/big files locally.
// Usage: wt-wip.mjs [--apply] [--only <substring>]
import { readFileSync, mkdirSync, existsSync, writeFileSync, rmSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join, basename } from 'node:path';
const apply = process.argv.includes('--apply');
const only = process.argv.includes('--only') ? process.argv[process.argv.indexOf('--only') + 1] : null;
const plan = JSON.parse(readFileSync('/tmp/wt-plan.json', 'utf8'));
const inv = new Map(JSON.parse(readFileSync('/tmp/wt-inv.json', 'utf8')).map((r) => [r.path, r]));
const STAMP = '20261130';
const ARCH = `${process.env.HOME}/review-staging/archive-worktrees-${STAMP}`;
const SCRATCH = /^(\.archify\/|\.?review[^/]*\/|\.review-scratch\/|\.review323\/|evidence\/|review-manifest\.json$|.*tsbuildinfo$)/;
const SENS = /(^|\/)(\.env(\..*)?|.*credentials.*|.*secret.*|.*\.pem|.*\.key|id_rsa.*|.*token.*)$/i;
const run = (p, env, ...a) => execFileSync('git', ['--no-optional-locks', '-C', p, ...a], { encoding: 'utf8', maxBuffer: 256e6, env: { ...process.env, ...env, GIT_TERMINAL_PROMPT: '0' }, timeout: 180000 }).replace(/\n+$/, '');
const out = [];
for (const w of plan) {
  if (!['wip-push', 'review', 'keep', 'archive+prune'].includes(w.action)) continue;
  if (only && !w.path.includes(only)) continue;
  const r = inv.get(w.path); const name = basename(w.path); const repo = basename(join(w.path, '..'));
  const files = [...(r.sampleAll || [])];
  const status = execFileSync('git', ['--no-optional-locks', '-C', w.path, 'status', '--porcelain=v1', '--untracked-files=all'], { encoding: 'utf8', maxBuffer: 256e6 }).replace(/\n+$/, '');
  const changed = status ? status.split('\n').map((l) => l.slice(3).replace(/^.* -> /, '').replace(/^"|"$/g, '')) : [];
  const toGit = [], toArchive = [];
  for (const f of changed) { let big = false; try { big = +execFileSync('stat', ['-f', '%z', join(w.path, f)], { encoding: 'utf8' }) > 5e6; } catch {} (SCRATCH.test(f) || SENS.test(f) || big || /pgdata\//.test(f) ? toArchive : toGit).push(f); }
  const rec = { repo, name, path: w.path, action: w.action, git: toGit.length, archive: toArchive.length, headOnGithub: w.headOnGithub };
  const needPush = toGit.length > 0 || !w.headOnGithub;
  if (apply && toArchive.length) {
    mkdirSync(ARCH, { recursive: true });
    const list = join(tmpdir(), `arch-${repo}-${name}.txt`); writeFileSync(list, toArchive.join('\n') + '\n');
    execFileSync('tar', ['-czf', join(ARCH, `${repo}-${name}.tgz`), '-C', w.path, '-T', list]);
    rec.archivePath = join(ARCH, `${repo}-${name}.tgz`);
  }
  if (needPush) {
    const ref = `wip/${name}-${STAMP}`; rec.ref = ref;
    if (apply) {
      const idx = join(tmpdir(), `wip-index-${repo}-${name}`); rmSync(idx, { force: true });
      const env = { GIT_INDEX_FILE: idx };
      run(w.path, env, 'read-tree', 'HEAD');
      if (toGit.length) { const lst = join(tmpdir(), `wip-files-${repo}-${name}.txt`); writeFileSync(lst, toGit.join('\0')); run(w.path, env, 'add', '-A', '--pathspec-from-file=' + lst, '--pathspec-file-nul'); }
      const tree = run(w.path, env, 'write-tree');
      const commit = run(w.path, { ...env, GIT_AUTHOR_NAME: 'GOD wip snapshot', GIT_AUTHOR_EMAIL: 'god@orca.local', GIT_COMMITTER_NAME: 'GOD wip snapshot', GIT_COMMITTER_EMAIL: 'god@orca.local' }, 'commit-tree', tree, '-p', 'HEAD', '-m', `wip: snapshot of ${repo}/${name} (${w.branch}) before worktree cleanup, ${STAMP}`);
      run(w.path, {}, 'push', 'origin', `${commit}:refs/heads/${ref}`);
      const seen = run(w.path, {}, 'ls-remote', 'origin', `refs/heads/${ref}`).split('\t')[0];
      rec.commit = commit.slice(0, 10); rec.verified = seen === commit; rmSync(idx, { force: true });
    }
  }
  out.push(rec);
}
console.log(JSON.stringify(out, null, 1));
