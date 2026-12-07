// Item 172 (3 Dec): how queue.mjs starts a worker on another Orca server (target brother-vm).
// `worker-start --item` can't be combined with `--on`, so a remote start leaves --item out and links the item after the start
// (`orca bot item link <item> dispatch:<ctx>`). `--on` also refuses a `branch:` selector (it needs an exact remote selector,
// new-child or new-top-level), so a remote job on a branch starts as new-child of its repo from origin/<branch>, and the spec
// says how to push back to that branch.

export const isRemote = (job) => Boolean(job.target && job.target !== 'local');

// lib/launch.mjs (4 Dec) runs first in queue.mjs and rebuilds a selector the target cannot take; this only builds the args.
// Returns { args, linkItem, problem, note }: args for `orca orchestration worker-start` (model, effort and spec added by the
// caller), the item to link after the start (remote only), a reason the job can't start as given, and a line for the spec.
export function startPlan(job) {
  const remote = isRemote(job);
  let worktree = job.worktree || 'new-child';
  let baseBranch = null;
  let note = job.note || null; // set by lib/launch.mjs when it rebuilt a remote branch job
  if (remote && worktree.startsWith('branch:')) {
    const branch = worktree.slice('branch:'.length);
    if (!job.repo) return { problem: `target ${job.target} needs --repo for worktree ${worktree} (--on takes no branch: selector)` };
    worktree = 'new-child';
    baseBranch = `origin/${branch}`;
    note = `You run on ${job.target}. Your worktree starts from origin/${branch} on its own branch; push fixes with \`git push origin HEAD:${branch}\`.`;
  }
  const args = ['orchestration', 'worker-start'];
  if (job.item && !remote) args.push('--item', job.item);
  args.push('--worktree', worktree, '--agent', job.agent || 'pi');
  if (job.repo && (worktree === 'new-child' || worktree === 'new-top-level')) args.push('--repo', job.repo);
  // A job's own --base-branch (a critic starts from its PR branch, owner 4 Dec) applies to a new worktree only.
  if (!baseBranch && job.baseBranch && (worktree === 'new-child' || worktree === 'new-top-level')) baseBranch = job.baseBranch;
  if (baseBranch) args.push('--base-branch', baseBranch);
  if (job.name && (worktree === 'new-child' || worktree === 'new-top-level')) args.push('--name', job.name);
  if (job.from) args.push('--from', job.from);
  if (remote) args.push('--on', job.target);
  return { args, linkItem: remote && job.item ? String(job.item) : null, note };
}
