// Launch selector built from the target (items 187 and 205, owner 4 Dec). queue.mjs runs this on every job right before
// `orca orchestration worker-start`, so spawn_worker and a hand-made enqueue get the same fix. It only adds: a selector that
// already resolves on the job's server passes through unchanged (100% parity with worker-start); one that cannot is rebuilt,
// with a warning. Nothing here refuses: a job that has no way to start gets a `problem`, which queue.mjs reports once.
//
//   Remote target (--on <server>): only --repo id:<that server's repo id> with new-child / new-top-level, or an id: selector from
//   that server's own `orca worktree list --environment <server>`. Never a Mac path, never a branch: selector.
//   Folder project (kind folder, such as ~): its own workspace (id:<repo-id>::<path>), never new-child.
//
// lookup(target) returns { repos: [{ id, name, path, kind }], worktrees: [{ id, repoId, path, branch, isMainWorktree, displayName }] }
// for that server (local = this Mac). Injected so tests and the drill run on stub data.

const NEW = ['new-child', 'new-top-level'];
const stripRef = (b) => String(b || '').replace(/^refs\/heads\//, '');
const isMacPath = (p) => /^\/Users\//.test(String(p || ''));

// name:X, id:X, path:P or a bare name -> the repo on the given list.
export function findRepo(sel, repos) {
  if (!sel) return null;
  const s = String(sel);
  if (s.startsWith('id:')) return repos.find((r) => r.id === s.slice(3)) || null;
  if (s.startsWith('path:')) return repos.find((r) => r.path === s.slice(5)) || null;
  const name = s.startsWith('name:') ? s.slice(5) : s;
  return repos.find((r) => r.name === name) || null;
}

// The worktree a selector names on a list: id:, path:, branch:, name:. Returns all matches (0, 1 or several).
export function matchWorktrees(sel, worktrees) {
  const s = String(sel || '');
  if (s.startsWith('id:')) return worktrees.filter((w) => w.id === s.slice(3));
  if (s.startsWith('path:')) return worktrees.filter((w) => w.path === s.slice(5));
  if (s.startsWith('branch:')) return worktrees.filter((w) => stripRef(w.branch) === s.slice(7));
  if (s.startsWith('name:')) return worktrees.filter((w) => w.displayName === s.slice(5));
  return [];
}

const mainOf = (repo, worktrees) => worktrees.find((w) => w.repoId === repo.id && w.isMainWorktree) || worktrees.find((w) => w.repoId === repo.id && w.path === repo.path) || null;

// The repo a job means, by name, from its --repo or its worktree selector, looked up on the Mac list (job specs are written there).
function repoNameOf(job, local) {
  const r = findRepo(job.repo, local.repos);
  if (r) return r.name;
  if (job.repo && !String(job.repo).startsWith('id:') && !String(job.repo).startsWith('path:')) return String(job.repo).replace(/^name:/, '');
  const wt = String(job.worktree || '');
  const m = matchWorktrees(wt, local.worktrees);
  // A branch name shared by several projects (one small PR per repo) names none of them.
  if (m.length && new Set(m.map((w) => w.repoId)).size === 1) return local.repos.find((x) => x.id === m[0].repoId)?.name || null;
  if (m.length) return null;
  if (wt.startsWith('id:')) { const rid = wt.slice(3).split('::')[0]; return local.repos.find((x) => x.id === rid)?.name || null; }
  if (wt.startsWith('path:')) { const p = wt.slice(5); return local.repos.find((x) => p === x.path || p.startsWith(`${x.path}/`))?.name || null; }
  return null;
}
// The branch a job's worktree selector means (branch:B, or the branch of the Mac worktree it names).
function branchOf(job, local) {
  const wt = String(job.worktree || '');
  if (wt.startsWith('branch:')) return wt.slice(7);
  const m = matchWorktrees(wt, local.worktrees);
  return m.length === 1 && !m[0].isMainWorktree ? stripRef(m[0].branch) || null : null;
}

// Returns { job, warnings[], problem, changed }. `strict` (the one corrected retry after a selector failure) rebuilds even a
// selector that looked valid: an existing-checkout selector becomes the repo's main worktree id, a branch becomes new-child.
export function resolveLaunch(job, lookup, { strict = false } = {}) {
  const warnings = [];
  const out = { ...job };
  const target = job.target || 'local';
  const remote = target !== 'local';
  let local, there;
  try { local = lookup('local'); there = remote ? lookup(target) : local; } catch (e) {
    warnings.push(`could not read the workspace lists (${String(e.message || e).split('\n')[0]}); launching as given`);
    return { job: out, warnings, problem: null, changed: false };
  }
  const wt = String(job.worktree || 'new-child');
  const name = repoNameOf(job, local);
  const repoThere = name ? there.repos.find((r) => r.name === name) : null;

  // Folder project: its own workspace, never a new worktree, never --repo.
  if (repoThere?.kind === 'folder' && NEW.includes(wt)) {
    const main = mainOf(repoThere, there.worktrees);
    out.worktree = main ? `id:${main.id}` : `path:${repoThere.path}`;
    out.repo = null; delete out.baseBranch; delete out.name;
    warnings.push(`${name} is a folder project, which cannot create a worktree: starting in its own workspace ${out.worktree}`);
    return { job: out, warnings, problem: null, changed: true };
  }

  if (!remote) {
    if (NEW.includes(wt)) {
      if (!job.repo) return { job: out, warnings, problem: `new worktree with no --repo: name the project`, changed: false };
      if (!repoThere) warnings.push(`project ${job.repo} is not in this Mac's orca repo list`);
      return { job: out, warnings, problem: null, changed: false };
    }
    const hits = matchWorktrees(wt, local.worktrees);
    if (hits.length === 1 && !strict) return { job: out, warnings, problem: null, changed: false };
    if (hits.length === 1 && strict) { out.worktree = `id:${hits[0].id}`; return { job: out, warnings, problem: null, changed: out.worktree !== wt }; }
    // No or several matches: rebuild from the repo.
    const repo = name ? local.repos.find((r) => r.name === name) : null;
    const branch = wt.startsWith('branch:') ? wt.slice(7) : null;
    if (!repo) {
      if (!/^(id|path|branch|name):/.test(wt)) return { job: out, warnings, problem: null, changed: false }; // current, active, identity:, issue:, folder:
      return { job: out, warnings, problem: `worktree ${wt} matches ${hits.length ? 'several' : 'no'} workspace on this Mac and no project is named to rebuild it from`, changed: false };
    }
    if (branch) {
      Object.assign(out, { worktree: 'new-child', repo: `id:${repo.id}`, baseBranch: `origin/${branch}` });
      warnings.push(`branch:${branch} matches ${hits.length} workspaces on this Mac: starting a new worktree of ${repo.name} from origin/${branch}`);
    } else {
      const main = mainOf(repo, local.worktrees);
      out.worktree = main ? `id:${main.id}` : `path:${repo.path}`;
      warnings.push(`worktree ${wt} matches ${hits.length} workspaces on this Mac: using ${repo.name}'s main checkout ${out.worktree}`);
    }
    return { job: out, warnings, problem: null, changed: true };
  }

  // Remote target.
  if (!name) return { job: out, warnings, problem: `target ${target}: no project can be read from --repo ${job.repo || '(none)'} or worktree ${wt}; name the project with --repo`, changed: false };
  if (!repoThere) return { job: out, warnings, problem: `project ${name} is not set up on ${target} (orca repo list --environment ${target} lists ${there.repos.map((r) => r.name).join(', ') || 'none'}); run it on local instead`, changed: false };
  const rid = `id:${repoThere.id}`;
  if (NEW.includes(wt)) {
    const changed = out.repo !== rid;
    if (changed) warnings.push(`--repo ${job.repo || '(none)'} -> ${rid} (${target}'s own repo id)`);
    out.repo = rid;
    return { job: out, warnings, problem: null, changed };
  }
  // An id: selector from that server's own list passes through.
  const remoteHits = matchWorktrees(wt, there.worktrees);
  if (wt.startsWith('id:') && remoteHits.length === 1 && !isMacPath(remoteHits[0].path)) return { job: out, warnings, problem: null, changed: false };
  const branch = branchOf(job, local);
  if (branch) {
    const onThere = there.worktrees.filter((w) => w.repoId === repoThere.id && stripRef(w.branch) === branch);
    if (onThere.length === 1 && !strict) {
      out.worktree = `id:${onThere[0].id}`; out.repo = null;
      warnings.push(`worktree ${wt} -> ${out.worktree} (${target}'s own workspace on ${branch})`);
    } else {
      Object.assign(out, { worktree: 'new-child', repo: rid, baseBranch: `origin/${branch}` });
      out.note = `You run on ${target}. Your worktree starts from origin/${branch} on its own branch; push fixes with \`git push origin HEAD:${branch}\`.`;
      warnings.push(`worktree ${wt} -> new-child of ${name} on ${target} from origin/${branch}`);
    }
    return { job: out, warnings, problem: null, changed: true };
  }
  // An existing checkout (path:, name:, a Mac id:): that server's main checkout of the repo.
  const main = mainOf(repoThere, there.worktrees);
  if (!main) {
    Object.assign(out, { worktree: 'new-child', repo: rid });
    warnings.push(`no main checkout of ${name} on ${target}: starting a new worktree`);
  } else {
    out.worktree = `id:${main.id}`; out.repo = null;
    warnings.push(`worktree ${wt} -> ${out.worktree} (${target}'s main checkout of ${name})`);
  }
  return { job: out, warnings, problem: null, changed: true };
}

// Permanent launch failures: the command can never work as given (bad selector, unknown project, a folder that cannot create a
// worktree, a flag Orca rejects). Anything else (a timeout, a server that did not answer) is transient.
const PERMANENT = /selector_not_found|No Orca workspace matched|Folder projects cannot|invalid_argument|unknown (?:repo|project)|repo(?:sitory)? not found|not set up on|needs --repo|no project can be read|matches (?:no|several) workspace|new worktree with no --repo|Unknown option|Model not found/i;
// "Only a bot writes items, from one of its own chats" is where the drain ran (outside GOD's chat), not the job: transient, so the
// job stays queued for GOD's own next drain.
export const isPermanent = (text) => PERMANENT.test(String(text || '')) && !/Only a bot writes items/i.test(String(text || ''));
export const isSelectorFailure = (text) => /selector_not_found|No Orca workspace matched|Folder projects cannot|needs --repo|matches (?:no|several) workspace|not set up on/i.test(String(text || ''));

// Reads a server's lists with the Orca CLI (exec is execFileSync-like, returns stdout).
export function orcaLookup(exec, orca = 'orca') {
  const cache = new Map();
  return (target) => {
    if (cache.has(target)) return cache.get(target);
    const env = target === 'local' ? [] : ['--environment', target];
    const rj = JSON.parse(exec(orca, ['repo', 'list', '--json', ...env]));
    const wj = JSON.parse(exec(orca, ['worktree', 'list', '--json', '--limit', '2000', ...env]));
    const repos = (rj.result?.repos || []).map((r) => ({ id: r.id, name: r.displayName, path: r.path, kind: r.kind || 'git' }));
    const worktrees = (wj.result?.worktrees || []).map((w) => ({ id: w.id, repoId: w.repoId, path: w.path, branch: w.branch, isMainWorktree: !!w.isMainWorktree, displayName: w.displayName }));
    const v = { repos, worktrees };
    cache.set(target, v);
    return v;
  };
}
