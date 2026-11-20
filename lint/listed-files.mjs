// The files a lint reads under root: what git tracks plus untracked files it does not ignore, so a `__pycache__/*.pyc`, a build
// folder or anything else .gitignore names never fails a check (software-factory#303). A root that is not a git checkout has nothing
// ignored, so every file under it is read.
import { existsSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { spawnSync } from 'node:child_process';

function walk(path) {
  if (!existsSync(path)) return [];
  if (!statSync(path).isDirectory()) return [path];
  return readdirSync(path).flatMap((name) => walk(join(path, name)));
}

const isFile = (path) => {
  try {
    return statSync(path).isFile();
  } catch {
    return false;
  }
};

/** Every file under root's `paths` a lint should read, as paths relative to root. */
export function listedFiles(root, paths) {
  const inGit = spawnSync('git', ['-C', root, 'rev-parse', '--is-inside-work-tree'], { encoding: 'utf8' });
  if (inGit.status !== 0) return paths.flatMap((path) => walk(join(root, path))).map((file) => relative(root, file));
  const listed = spawnSync('git', ['-C', root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', ...paths],
    { encoding: 'utf8', maxBuffer: 64 << 20 });
  if (listed.status !== 0) throw new Error(`git ls-files failed in ${root}: ${listed.stderr}`);
  // --cached still lists a tracked file deleted from the worktree, and a submodule shows as its folder: read only files that exist.
  return [...new Set(listed.stdout.split('\0').filter(Boolean))].filter((path) => isFile(join(root, path)));
}
