import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
const plan = JSON.parse(readFileSync('/tmp/wt-plan.json','utf8'));
const res = new Map(JSON.parse(readFileSync('/tmp/wt-wip-result.json','utf8')).map(r=>[r.path,r]));
const list = JSON.parse(readFileSync('/tmp/wt-list.json','utf8')); const wts = list.result?.worktrees ?? list.worktrees ?? list;
const meta = new Map(wts.map(w=>[w.path,w]));
const ps = new Map(JSON.parse(readFileSync('/tmp/wt-ps.json','utf8')).result.worktrees.map(w=>[w.path,w]));
const prState = new Map();
const pr = (repoUrl, n) => { const k = repoUrl+'#'+n; if (!prState.has(k)) { let s='unknown'; try { s = JSON.parse(execFileSync('gh',['pr','view',String(n),'-R',repoUrl.replace(/^.*github\.com[:/]/,'').replace(/\.git$/,''),'--json','state'],{encoding:'utf8',timeout:30000})).state; } catch {} prState.set(k,s);} return prState.get(k); };
const keep = [], prune = [];
for (const p of plan) {
  if (!p.path || p.action==='skip') continue;
  const m = meta.get(p.path) || {}, q = ps.get(p.path) || {};
  const why = [];
  if (p.action==='keep') why.push('live terminal');
  if ((q.liveTerminalCount||0)>0 || q.hasAttachedPty) why.push('terminal open');
  if (Date.now() - (m.lastActivityAt||0) < 3*3600e3) why.push('active in last 3h');
  const named = p.branch && p.branch !== 'HEAD';
  const linked = m.linkedPR?.number;
  if (named) { // implementor / feature checkout: only when its PR is merged or closed
    if (!linked) why.push('named branch, no PR link'); else { const st = pr(p.remote, linked); if (st==='OPEN'||st==='unknown') why.push(`PR #${linked} ${st}`); }
  }
  if (p.action==='review' && !res.get(p.path)?.verified) why.push('commits not verified on GitHub');
  if (p.action==='wip-push' && res.get(p.path) && res.get(p.path).ref && !res.get(p.path).verified) why.push('wip unverified');
  (why.length?keep:prune).push({ path:p.path, branch:p.branch, why:why.join('; '), id:m.id, dirty:p.dirty });
}
console.log(JSON.stringify({keep,prune},null,1));
