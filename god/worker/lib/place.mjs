// VM-first placement (owner, item 206, 4 Dec 2026): work goes to brother-vm FIRST and to the Mac second.
// The same shape as software-factory's libexec/spill.py place(target, pin, gate), with the order turned round for a job that
// names no machine (target auto). Applied by queue.mjs once, when a job is launched for the first time; a resume never comes here.
//
//   auto, not pinned, repo on the VM: the VM gate ALLOWs -> brother-vm; else the Mac gate ALLOWs -> local; else hold (both).
//   auto, pinned (asked, a folder project such as ~ or GOD's own folder, a repo not set up on the VM, a Mac workspace that is not
//     the repo's main checkout, or the VM's list cannot be read): the Mac gate only.
//   local: the Mac gate only.  brother-vm: the VM gate only (a pinned brother-vm job warns and goes to the Mac gate instead).
// Nothing here refuses. gate(target) -> { allow, out }; lookup(target) -> { repos, worktrees } (lib/launch.mjs shape).

export const LOCAL = 'local';
export const VM = 'brother-vm';
export const HOLD = 'hold';
export const isAuto = (t) => !t || t === 'auto';

const stripRef = (b) => String(b || '').replace(/^refs\/heads\//, '');

// The project a job means, read from the Mac's list: --repo (name:/id:/path:/bare), else its worktree selector. Longest path wins,
// so a path inside ~/Workspace/<repo> is that repo, not the ~ folder project.
export function jobRepo(job, local) {
  const repos = local.repos || [];
  const byPath = (p) => repos.filter((r) => p === r.path || p.startsWith(`${r.path}/`)).sort((a, b) => b.path.length - a.path.length)[0] || null;
  const s = job.repo ? String(job.repo) : '';
  if (s.startsWith('id:')) return repos.find((r) => r.id === s.slice(3)) || null;
  if (s.startsWith('path:')) return byPath(s.slice(5));
  if (s) { const n = s.replace(/^name:/, ''); return repos.find((r) => r.name === n) || { name: n, kind: 'unknown' }; }
  const wt = String(job.worktree || '');
  if (wt.startsWith('id:')) return repos.find((r) => r.id === wt.slice(3).split('::')[0]) || null;
  if (wt.startsWith('path:')) return byPath(wt.slice(5));
  if (wt.startsWith('branch:')) {
    const ids = new Set((local.worktrees || []).filter((w) => stripRef(w.branch) === wt.slice(7)).map((w) => w.repoId));
    return ids.size === 1 ? repos.find((r) => r.id === [...ids][0]) || null : null;
  }
  return null;
}

// A Mac workspace the job names that is not its repo's main checkout (a branch worktree with work in it): the job needs it.
function namesMacWorkspace(job, local, repo) {
  const wt = String(job.worktree || 'new-child');
  if (['new-child', 'new-top-level'].includes(wt)) return null;
  if (wt.startsWith('branch:')) return null; // a branch is on origin; lib/launch.mjs starts the VM from origin/<branch>
  const hits = (local.worktrees || []).filter((w) => (wt.startsWith('id:') && w.id === wt.slice(3)) || (wt.startsWith('path:') && w.path === wt.slice(5)) || (wt.startsWith('name:') && w.displayName === wt.slice(5)));
  if (hits.length === 1 && !hits[0].isMainWorktree && !(repo && hits[0].path === repo.path)) return hits[0].path;
  if (!hits.length && wt.startsWith('path:') && repo && wt.slice(5) !== repo.path) return wt.slice(5);
  return null;
}

// Why the job must stay on the Mac, or null. `home` is GOD's own folder.
export function autoPin(job, { local, vm, vmError, home } = {}) {
  if (job.pin === true || job.pin === 'true') return 'it is pinned (needs the Mac itself)';
  const repo = jobRepo(job, local || { repos: [], worktrees: [] });
  const wt = String(job.worktree || '');
  if (home && (wt === `path:${home}` || wt.startsWith(`path:${home}/`))) return 'it runs in GOD\'s own folder';
  if (!repo) return 'no project can be read from its --repo or worktree';
  if (repo.kind === 'folder') return `${repo.name} is a folder project on the Mac`;
  if (vmError) return `brother-vm's project list could not be read (${vmError})`;
  if (!(vm?.repos || []).some((r) => r.name === repo.name)) return `${repo.name} is not set up on brother-vm`;
  const ws = namesMacWorkspace(job, local, repo);
  if (ws) return `it needs the Mac workspace ${ws}`;
  return null;
}

// Returns { placement: local|brother-vm|hold, asked, pinned, why, gate: [line...], gates: { local?, 'brother-vm'? } }.
export function place(job, { gate, lookup, home } = {}) {
  const asked = isAuto(job.target) ? 'auto' : job.target;
  const lines = [];
  const gates = {};
  const ask = (t) => { const g = gate(t); gates[t] = g; lines.push(g.out); return g.allow; };
  if (asked === LOCAL) return ask(LOCAL) ? { placement: LOCAL, asked, pinned: false, why: 'the job asked for the Mac', gate: lines, gates } : { placement: HOLD, asked, pinned: false, why: 'the Mac gate holds (the job asked for the Mac)', gate: lines, gates };
  const pinnedAsked = job.pin === true || job.pin === 'true';
  if (asked !== 'auto' && !pinnedAsked) return ask(asked) ? { placement: asked, asked, pinned: false, why: `the job asked for ${asked}`, gate: lines, gates } : { placement: HOLD, asked, pinned: false, why: `the ${asked} gate holds (the job asked for ${asked})`, gate: lines, gates };
  let local = { repos: [], worktrees: [] }, vm = null, vmError = null;
  try { local = lookup(LOCAL); } catch { /* read below as no project */ }
  try { vm = lookup(VM); } catch (e) { vmError = String(e.message || e).split('\n')[0].slice(0, 160); }
  const pin = pinnedAsked ? (asked !== 'auto' ? `it is pinned (needs the Mac itself); it asked for ${asked}, which a pinned job never uses` : 'it is pinned (needs the Mac itself)') : autoPin(job, { local, vm, vmError, home });
  if (!pin) {
    if (ask(VM)) return { placement: VM, asked, pinned: false, why: 'brother-vm first: the project is set up there and its gate allows', gate: lines, gates };
    const vmLine = lines[0];
    if (ask(LOCAL)) return { placement: LOCAL, asked, pinned: false, why: `the brother-vm gate holds (${vmLine})`, gate: lines, gates };
    return { placement: HOLD, asked, pinned: false, why: 'both gates hold', gate: lines, gates };
  }
  if (ask(LOCAL)) return { placement: LOCAL, asked, pinned: true, why: pin, gate: lines, gates };
  return { placement: HOLD, asked, pinned: true, why: `the Mac gate holds and ${pin}`, gate: lines, gates };
}

// The Building line's tail: "on brother-vm" / "on the Mac, because ...".
export const whereText = (p) => (p.placement === VM ? 'on brother-vm' : p.placement === LOCAL ? `on the Mac, because ${p.why}` : `on ${p.placement}`);
