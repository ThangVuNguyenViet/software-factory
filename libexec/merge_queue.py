"""The scripted merge queue (owner, 2026-11-27, T-72, control 2 of the sf spend retro): the open PRs of a repo merged one at a time in a
fixed order by code, with no model. The retro's 12-branch case cost a worker session a day of re-merging by hand; this does it by script.

    order(prs, files) -> [pr numbers]       dependency first: a PR whose base branch is another open PR's head branch goes after it.
                                            Among the PRs ready at once, the one sharing the most files with the PRs still waiting goes
                                            first (it conflicts with the most, so it lands on the freshest main), then the lower number:
                                            the same input always gives the same order
    Queue(repo_dir, gate, land, run).go(prs) -> report
                                            for each PR in that order: fetch origin, merge origin/<base> into the PR's head in a
                                            throwaway worktree, run the gate ONCE on that head, land it, move on. A PR whose merge hits a
                                            real conflict, or whose gate fails, is stopped and reported (one line each) and the PRs stacked
                                            on it are skipped; every other PR carries on

`run(args, cwd)` is the one place a program is started; the queue starts only git and the gate command, never an agent (a test asserts
it). `gate(worktree, pr)` is `bin/ship gate --now --report DIR --pr N`, the same command libexec/ship-merge's Update uses (libexec/
local-ci's train gates every waiting PR in one run, which is the opposite of one suite per head, so it is not used here).
`land(worktree, pr, head)` is, for software-factory itself, `land_local`: push the queue's head to the PR's own branch, then
`gh pr merge <n> --merge --match-head-commit <head>` (AGENTS.md, owner 2026-12-03); nothing pushes to main; for another repo it is `bin/ship merge <pr> --commit <head>`, which since 2026-12-03 checks nothing (the person's Merge answer is a note,
libexec/merge_checks.py merge_refusal). A failing suite is a warning, not a stop (owner, 2026-12-03). Parses on Python 3.9.
"""

import shutil
import subprocess
import tempfile

IDENTITY = ['-c', 'user.name=merge queue', '-c', 'user.email=merge-queue@localhost']


def order(prs, files):
    """PR numbers in merge order. `prs` is [{number, head, base}] (head and base are branch names); `files` {number: set of paths}.
    A base that names no open PR's head is main (or another branch outside the queue) and waits for nothing."""
    by_head = {p['head']: p['number'] for p in prs}
    waits = {p['number']: by_head.get(p['base']) for p in prs if by_head.get(p['base']) not in (None, p['number'])}
    left, done, out = {p['number'] for p in prs}, set(), []
    while left:
        ready = sorted(n for n in left if waits.get(n) is None or waits[n] in done)
        if not ready:  # a cycle of bases: take the lowest number, never loop for ever
            ready = [min(left)]

        def shared(n):
            return len({f for m in left if m != n for f in files.get(n, set()) & files.get(m, set())})

        pick = min(ready, key=lambda n: (-shared(n), n))
        out.append(pick)
        done.add(pick)
        left.discard(pick)
    return out


def default_run(args, cwd=None):
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
    return done.returncode, (done.stdout + done.stderr)


class Queue:
    def __init__(self, repo_dir, gate, land, run=default_run, base='main', remote='origin'):
        self.repo, self.gate, self.land, self.run = str(repo_dir), gate, land, run
        self.base, self.remote = base, remote

    def git(self, *args, cwd=None):
        return self.run(['git', *args], cwd or self.repo)

    def changed(self, head):
        code, out = self.git('diff', '--name-only', f'{self.remote}/{self.base}...{head}')
        return {line for line in out.splitlines() if line} if code == 0 else set()

    def go(self, prs):
        """Merges `prs` ([{number, head, base, title?}]) in order. Returns {'merged': [n], 'stopped': [{pr, why, files?}], 'skipped': [...],
        'order': [n], 'gates': n}; stops at nothing: the next PR is always tried."""
        report = {'merged': [], 'stopped': [], 'skipped': [], 'order': [], 'gates': 0, 'lines': []}
        code, out = self.git(
            'fetch',
            '-q',
            self.remote,
            *[f'+refs/heads/{p["head"]}:refs/queue/{p["number"]}' for p in prs],
            f'+refs/heads/{self.base}:refs/remotes/{self.remote}/{self.base}',
        )
        if code:
            report['lines'].append(f'queue: git fetch failed: {out.strip()[-200:]}')
            report['stopped'].append({'pr': None, 'why': 'git fetch failed'})
            return report
        files = {p['number']: self.changed(f'refs/queue/{p["number"]}') for p in prs}
        report['order'] = order(prs, files)
        by_number = {p['number']: p for p in prs}
        blocked = {}
        for number in report['order']:
            pr = by_number[number]
            parent = next((p['number'] for p in prs if p['head'] == pr['base']), None)
            if parent in blocked or parent in [s['pr'] for s in report['stopped']]:
                why = f'stacked on #{parent}, which did not merge'
                report['skipped'].append({'pr': number, 'why': why})
                blocked[number] = why
                report['lines'].append(f'#{number}: skipped, {why}')
                continue
            self.one(pr, report)
            if number not in report['merged']:
                blocked[number] = 'stopped'
        for p in prs:
            self.git('update-ref', '-d', f'refs/queue/{p["number"]}')
        return report

    def one(self, pr, report):
        number = pr['number']
        tree = tempfile.mkdtemp(prefix=f'merge-queue-{number}-')
        try:
            self.git(
                'fetch', '-q', self.remote, f'+refs/heads/{self.base}:refs/remotes/{self.remote}/{self.base}'
            )  # main moved with the last landing
            code, out = self.git('worktree', 'add', '-q', '--detach', tree, f'refs/queue/{number}')
            if code:
                return self.stop(report, number, f'no worktree: {out.strip()[-200:]}')
            code, out = self.git(
                *IDENTITY,
                'merge',
                '--no-ff',
                '--no-edit',
                '-m',
                f'Merge {self.base} into {pr["head"]} (merge queue)',
                f'{self.remote}/{self.base}',
                cwd=tree,
            )
            if code:
                conflicted = sorted(set(self.git('diff', '--name-only', '--diff-filter=U', cwd=tree)[1].split()))
                self.git('merge', '--abort', cwd=tree)
                return self.stop(report, number, f'real conflict in {", ".join(conflicted[:5]) or "the merge"}', files=conflicted)
            head = self.git('rev-parse', 'HEAD', cwd=tree)[1].strip()
            report['gates'] += 1
            ok, said = self.gate(tree, number)
            if not ok:
                # Advisory (owner, 2026-12-03): a failing suite is a warning line; the PR still lands.
                report.setdefault('warnings', []).append({'pr': number, 'why': f'the suite failed at {head[:9]}: {said.strip()[-200:]}'})
                report['lines'].append(f'#{number}: warning (advisory, landing anyway): the suite failed at {head[:9]}')
            ok, said = self.land(tree, number, head, pr['head'])
            if not ok:
                return self.stop(report, number, f'landing {head[:9]} was refused: {said.strip()[-200:]}')
            report['merged'].append(number)
            report['lines'].append(f'#{number}: merged at {head[:9]}')
        finally:
            self.git('worktree', 'remove', '--force', tree)
            shutil.rmtree(tree, ignore_errors=True)
            self.git('worktree', 'prune')

    @staticmethod
    def stop(report, number, why, files=None):
        entry = {'pr': number, 'why': why}
        if files is not None:
            entry['files'] = files
        report['stopped'].append(entry)
        report['lines'].append(f'#{number}: stopped, {why}')


def land_local(run=default_run, remote='origin', gh='gh', repo=None):
    """software-factory's own rule (AGENTS.md, owner 2026-12-03): a PR lands with `gh pr merge <n> --merge --match-head-commit <sha>`, never a
    push to main. The queue's head is main merged into the PR's head, so it is first pushed to the PR's own branch (not main), and GitHub
    merges exactly that commit."""

    def land(tree, number, head, branch):
        code, out = run(['git', 'push', '-q', remote, f'HEAD:refs/heads/{branch}'], tree)
        if code:
            return False, out
        args = [gh, 'pr', 'merge', str(number), '--merge', '--match-head-commit', head] + (['--repo', repo] if repo else [])
        code, out = run(args, tree)
        return code == 0, out

    return land


def land_ship(ship, repo, run=default_run):
    """Any other repo: bin/ship merge, which merges on the owner's command and notes a missing Merge answer."""

    def land(tree, number, head, branch=None):
        args = [ship, 'merge', str(number), '--commit', head] + (['--repo', repo] if repo else [])
        code, out = run(args, tree)
        return code == 0, out

    return land
