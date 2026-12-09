"""CI is not a blocker (owner, 9 Dec 2026, ADR 0046): the one answer to "are this PR head's checks green?" for every merge and deploy decision.

    CI green at the head          -> green (use it)
    CI red (a failing conclusion) -> red (a real failure: blocks)
    CI not run / stuck / queued past STUCK_AFTER / cancelled / no runner
                                  -> the repo's own checks run on this machine against that exact head (spawn_local, detached so a
                                     tick never waits). The result is the check: the commit status LOCAL_CONTEXT on that head (so the
                                     next read sees it, from any machine) and one PR comment with each command and its output.
    a new head                    -> a new run (the status belongs to the head)

The status is the only state: pending = the run is going (stale after LOCK_STALE: a dead run starts again), success, failure, and error =
the checks could not start here (no checkout, none configured, a missing tool): that says why in the comment and waits, it never blocks as red.

`decide` is pure (rollup in, verdict out); `verdict` reads the PR; `run_local` is the executor behind `bin/ci-local`."""

import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, List, NamedTuple, Optional

LOCAL_CONTEXT = 'local/ci'
STUCK_AFTER = 30 * 60  # a check still queued or running this long after it started is stuck
RUN_TIMEOUT = 45 * 60  # the whole local run
LOCK_STALE = RUN_TIMEOUT + 300
OUTPUT_TAIL = 6000

GOOD = {'SUCCESS', 'NEUTRAL', 'SKIPPED'}
RED = {'FAILURE'}  # a real failing conclusion (ERROR on a status context is a check that broke, handled with the others below)
PENDING = {'', 'PENDING', 'QUEUED', 'IN_PROGRESS', 'WAITING', 'REQUESTED', 'EXPECTED'}
# every other conclusion (CANCELLED, TIMED_OUT, STARTUP_FAILURE, ACTION_REQUIRED, STALE) says the run did not finish: not a failure of the change


class Verdict(NamedTuple):
    state: str  # green | red | wait | local
    why: str = ''

    @property
    def green(self) -> bool:
        return self.state == 'green'


def _epoch(iso) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(iso).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def _kind(c: dict, now: float, stale: float = STUCK_AFTER) -> str:
    """good | red | pending | stuck for one rollup entry (a check run, or a commit status)."""
    done = c.get('status') and str(c['status']).upper() == 'COMPLETED'
    raw = str(c.get('conclusion') or c.get('state') or ('COMPLETED' if done else c.get('status')) or '').upper()
    started = _epoch(c.get('startedAt') or c.get('createdAt'))
    if raw in GOOD or raw == 'COMPLETED':
        return 'good'
    if raw in RED or (raw == 'ERROR' and c.get('context')):
        return 'red'
    if raw in PENDING:
        return 'stuck' if started and now - started > stale else 'pending'
    return 'stuck'


def decide(rollup: list, now: float) -> Verdict:
    """The state of a head's checks from its statusCheckRollup. Pure."""
    ours = [c for c in rollup if (c.get('context') or c.get('name')) == LOCAL_CONTEXT]
    theirs = [(c.get('name') or c.get('context') or '?', _kind(c, now)) for c in rollup if c not in ours]
    red = [n for n, k in theirs if k == 'red']
    if red:
        return Verdict('red', f'check failed: {", ".join(red[:3])}')  # a real failure is never overridden
    for c in ours[-1:]:
        raw = str(c.get('state') or '').upper()
        if raw == 'FAILURE':
            return Verdict('red', f"{LOCAL_CONTEXT} failed (the repo's own checks on this head)")
        if raw == 'SUCCESS':
            return Verdict('green', f'{LOCAL_CONTEXT} passed')
        if raw == 'ERROR':
            return Verdict('wait', f"{LOCAL_CONTEXT}: the repo's checks could not run here (see the PR comment)")
        if _kind(c, now, LOCK_STALE) != 'stuck':
            return Verdict('wait', 'the local check run is going')
    kinds = {k for _, k in theirs}
    if theirs and kinds == {'good'}:
        return Verdict('green')
    if not theirs:
        return Verdict('local', 'CI did not run on this head')
    if 'stuck' in kinds:
        return Verdict('local', 'CI is stuck, queued too long, cancelled or has no runner')
    return Verdict('wait', 'CI is still running')


def _gh(*args) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False, timeout=120)
    if done.returncode:
        raise RuntimeError(f'gh {" ".join(args[:3])}: {done.stderr.strip()[:200]}')
    return done.stdout


def post_status(repo: str, sha: str, state: str, text: str, gh: Callable = _gh) -> None:
    gh('api', f'repos/{repo}/statuses/{sha}', '-f', f'state={state}', '-f', f'context={LOCAL_CONTEXT}', '-f', f'description={text}'[:150])


def spawn_local(repo: str, pr, sha: str) -> None:
    """Mark the head's run as going (the pending status is the lock), then start `bin/ci-local` detached."""
    post_status(repo, sha, 'pending', "The repo's own checks are running on the factory's machine")
    exe = Path(__file__).resolve().parent.parent / 'bin' / 'ci-local'
    subprocess.Popen(
        [sys.executable, str(exe), '--repo', repo, '--pr', str(pr), '--sha', sha],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def verdict(repo: str, pr, gh: Callable = _gh, now: Optional[float] = None, spawn: Optional[Callable] = None) -> Verdict:
    """THE answer for a PR's head, read by every merge and deploy decision (bin/dispatch ci_green). Unreadable = wait."""
    try:
        got = json.loads(gh('pr', 'view', str(pr), '-R', repo, '--json', 'statusCheckRollup,headRefOid') or '{}')
    except Exception:  # GhError from the dispatcher's gh, RuntimeError from ours, bad JSON
        return Verdict('wait', "the PR's checks could not be read")
    out = decide(got.get('statusCheckRollup') or [], now if now is not None else time.time())
    sha = got.get('headRefOid') or ''
    if out.state != 'local' or not sha:
        return out
    if spawn is not None:
        try:
            spawn(repo, pr, sha)
        except Exception as err:
            return Verdict('wait', f'the local check run could not start: {err}')
    return Verdict('wait', f"{out.why}; the repo's own checks run here on {sha[:8]}")


# ---- the executor ------------------------------------------------------------------------------------------------------------------------


def _checkout(entry: Optional[dict], repo: str) -> Optional[Path]:
    for p in ([entry['path']] if entry and entry.get('path') else []) + [f'~/Workspace/{repo.split("/")[-1]}']:
        path = Path(p).expanduser()
        if (path / '.git').exists():
            return path
    return None


def commands_for(entry: Optional[dict], tree: Optional[Path]) -> List[str]:
    """The repo's own checks: `local_checks` in its sdlc/merge-checks.json entry, else the `run` of each step of its ship.json."""
    if entry and entry.get('local_checks'):
        return list(entry['local_checks'])
    try:
        return [s['run'] for s in json.loads((tree / 'ship.json').read_text()).get('steps', []) if s.get('run')]
    except (OSError, ValueError, TypeError):
        return []


def run_commands(commands: List[str], cwd: Path, timeout: float = RUN_TIMEOUT) -> List[dict]:
    """Each command in order, stopping at the first red. rc 126/127 = the command could not start here (setup, not the change)."""
    results, deadline = [], time.time() + timeout
    for cmd in commands:
        try:
            done = subprocess.run(['bash', '-lc', cmd], cwd=cwd, capture_output=True, text=True, timeout=max(1, deadline - time.time()))
            rc, text = done.returncode, (done.stdout or '') + (done.stderr or '')
        except subprocess.TimeoutExpired:
            rc, text = 124, 'timed out'
        results.append({'cmd': cmd, 'rc': rc, 'tail': text[-OUTPUT_TAIL:]})
        if rc:
            break
    return results


def outcome_of(results: List[dict]) -> str:
    bad = [r for r in results if r['rc']]
    if not results:
        return 'unrunnable'
    return 'success' if not bad else 'unrunnable' if bad[0]['rc'] in (126, 127) else 'failure'


def comment_body(sha: str, results: List[dict], outcome: str) -> str:
    head = {'success': 'passed', 'failure': 'FAILED', 'unrunnable': 'could not run'}[outcome]
    lines = [
        f"Local checks {head} at `{sha}` (CI gave no answer; the repo's own checks ran on the factory's machine, on this exact head).",
        '',
    ]
    for r in results:
        lines += [f'`{r["cmd"]}` exited {r["rc"]}', '```', r['tail'].strip() or '(no output)', '```']
    return '\n'.join(lines)


def run_local(repo: str, pr, sha: str, gh: Callable = _gh, merge_entry: Optional[dict] = None) -> str:
    """Run the repo's checks against `sha` in a detached worktree, then record the result: the commit status and one PR comment."""
    if merge_entry is None:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import merge_checks

        merge_entry = merge_checks.repo_entry(repo)
    root, results = _checkout(merge_entry, repo), []
    if root is None:
        results = [{'cmd': '(find the checkout)', 'rc': 127, 'tail': f'no local checkout of {repo}'}]
    else:
        tree = Path(tempfile.mkdtemp(prefix='ci-local-')) / 'wt'
        subprocess.run(['git', '-C', str(root), 'fetch', '-q', 'origin', sha], capture_output=True, timeout=300)
        added = subprocess.run(
            ['git', '-C', str(root), 'worktree', 'add', '--detach', '-f', str(tree), sha], capture_output=True, text=True
        )
        if added.returncode:
            results = [{'cmd': 'git worktree add', 'rc': 127, 'tail': added.stderr[-OUTPUT_TAIL:]}]
        else:
            try:
                commands = commands_for(merge_entry, tree)
                results = (
                    run_commands(commands, tree)
                    if commands
                    else [{'cmd': '(none configured)', 'rc': 127, 'tail': f'add "local_checks" for {repo} in sdlc/merge-checks.json'}]
                )
            finally:
                subprocess.run(['git', '-C', str(root), 'worktree', 'remove', '--force', str(tree)], capture_output=True)
    outcome = outcome_of(results)
    why = '; '.join(f'{r["cmd"]} rc={r["rc"]}' for r in results)
    state = {'success': 'success', 'failure': 'failure', 'unrunnable': 'error'}[outcome]
    gh('pr', 'comment', str(pr), '-R', repo, '--body', comment_body(sha, results, outcome))
    post_status(
        repo,
        sha,
        state,
        f'Repo checks {"passed" if outcome == "success" else "failed" if outcome == "failure" else "could not run"} here: {why}',
        gh,
    )
    return outcome


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--repo', required=True)
    ap.add_argument('--pr', required=True)
    ap.add_argument('--sha', required=True)
    a = ap.parse_args(argv)
    out = run_local(a.repo, a.pr, a.sha)
    print(out)
    return 0 if out == 'success' else 1
