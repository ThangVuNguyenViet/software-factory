"""The owner's requests are issues (owner, 9 Dec 2026: "I believe if any requests were to made into an issue list, it wouldn't be
forgotten in the context"). `god work` files an owner-request issue with his words, then starts its worker; the worker closes the issue
with its report. Each tick: a worker lost with the issue still open (its process exited with no report, it failed or was stopped) gets
one fresh worker, at most RESTARTS times; a worker that reported with the issue open is told once to close it or say what is left.
Durable (ADR 0046, 9 Dec 2026): a worker that changes code opens a draft PR from its first push, its body naming the request
(`Request: <owner/repo>#<n>`), and pushes every commit; a restart starts from that PR's branch on whichever machine has room, so no
pushed commit is lost and the work does not depend on the machine that lost it. Plain code, no model call."""
import re
import time

LABEL = 'owner-request'
RESTARTS = 2
IDLE_MINUTES = 45
MARK = re.compile(r'<!-- owner-request worker: (ctx_[0-9a-f]+)(?: on ([\w.-]+))? -->')
TOLD, GAVE_UP = '<!-- owner-request: told -->', '<!-- owner-request: gave up -->'
QUOTE = re.compile(r'(?s)^The owner asked, in his words:\n\n(.*?)\n\n---')


def marker(dispatch: str, machine: str = 'local') -> str:
    return f'<!-- owner-request worker: {dispatch}' + ('' if machine == 'local' else f' on {machine}') + ' -->'


def issue_body(words: str) -> str:
    return ('The owner asked, in his words:\n\n' + '\n'.join('> ' + l for l in words.strip().split('\n')) + '\n\n---\nFiled by `god work` '
            '(dispatcher/requests.py). Its worker closes this issue with its report; the dispatcher restarts a lost worker.')


def words_of(body: str) -> str:
    m = QUOTE.search(body or '')
    return '\n'.join(l[2:] if l.startswith('> ') else l.lstrip('>') for l in m.group(1).split('\n')).strip() if m else (body or '').strip()


class Request:
    def __init__(self, repo: str, issue: dict):
        self.repo, self.number, self.title = repo, issue['number'], issue.get('title', '')
        self.id, self.words = f'{repo}#{self.number}', words_of(issue.get('body'))
        bodies = [c.get('body') or '' for c in issue.get('comments') or []]
        found = [m for b in bodies for m in MARK.findall(b)]
        self.workers = [d for d, _ in found]
        self.worker, self.machine = (found[-1][0], found[-1][1] or 'local') if found else (None, 'local')
        self.told = any(TOLD in b and self.worker and self.worker in b for b in bodies)
        self.gave_up = any(GAVE_UP in b for b in bodies)


def pr_line(req: Request) -> str:
    """The line in a request's draft PR body that ties it to the request (the restart finds the PR by it)."""
    return f'Request: {req.id}'


def brief(req: Request, why: str = '', pr: dict = None) -> str:
    """pr: the request's draft PR ({'number', 'branch'}) a restart continues from."""
    return (f'The owner asked, in his words ({req.id}):\n\n"""\n{req.words}\n"""\n\n'
            'You are an ad hoc worker (~/AGENTS.md, Worker rules). Do the job fully yourself, now: no grill, no design session, no step '
            'labels, no owner page. A change users of a product would see is filed with `bin/dispatch file-change` at the end.\n'
            '- Look before you act (logs, git, the machines, the code); fix the root cause, and the shared cause when it happened before.\n'
            '- "Verify" means run it and show the command and its output.\n'
            '- Merge or deploy only when his words ask for it; name his words in the merge.\n'
            f'- When done, close the request with your report: `gh issue close {req.number} -R {req.repo} --comment "<report>"`, then '
            'report to GOD: first line what happened, at most 5 bullets with evidence, then Refs.\n'
            + (f'- You continue draft PR #{pr["number"]}: this worktree starts from its branch `{pr["branch"]}` as last pushed. Push to it '
               f'(`git push origin HEAD:{pr["branch"]}`) after every commit; open no other PR.\n' if pr else
               f'- If the job changes code: after your first commit push the branch and open a draft PR whose body has the line '
               f'`{pr_line(req)}`, then push after every commit, so a worker that takes over loses nothing.\n')
            + (f'\n{why}\n' if why else ''))


def is_lost(st, now: float) -> bool:
    """Orca says the session ended without a report: failed, stopped, gone, or its process exited and its last note is stale."""
    if st is None or st.live or st.state == 'succeeded':
        return False
    return st.state in ('failed', 'stopped') or st.stage == 'gone' or (
        st.liveness == 'exited' and (st.progress_at is None or now - st.progress_at > IDLE_MINUTES * 60))


def check_all(issues, status, restart, tell, say, now=None) -> list:
    """issues: (repo, issue) pairs; status(dispatch) -> workers.Status or None (Orca cannot say); restart(req, why) -> (new dispatch,
    its machine), or None when no machine has room (the next tick tries again);
    tell(req) messages the worker; say(req, text) comments on the issue. status is asked with the Request (its worker and machine). One {'request', 'action'} per owner-request issue.
    One request's error is its own row ('error', 'why'), never the pass's: on 9 Dec 2026 a fenced tell to sf#970's worker raised out of
    the loop every tick, so the requests after it were never looked at and the restarts made before it were never logged."""
    now, out = now or time.time(), []
    for repo, issue in issues:
        if LABEL not in [l.get('name') for l in issue.get('labels') or []]:
            continue
        req = Request(repo, issue)
        try:
            out.append(_check(req, status, restart, tell, say, now))
        except Exception as err:        # noqa: BLE001 -- the next request is still checked
            out.append({'request': req.id, 'action': 'error', 'worker': req.worker, 'why': f'{type(err).__name__}: {err}'[:400]})
    return out


def _check(req, status, restart, tell, say, now) -> dict:
    action = 'none'
    st = status(req) if req.worker and not req.gave_up else None
    if st is not None and st.state == 'succeeded' and not req.told:
        tell(req)
        say(req, f'{TOLD} Worker {req.worker} reported with this request still open: told to close it or say what is left.')
        action = 'tell'
    elif is_lost(st, now) and len(req.workers) > RESTARTS:
        say(req, f'{GAVE_UP} {len(req.workers)} workers ended without closing this request; it stays open for GOD and the owner.')
        action = 'give-up'
    elif is_lost(st, now):
        why = (f'Restarted by the dispatcher: worker {req.worker} ended with no report. Its workspace may hold work it never pushed '
               f'(`orca orchestration worker-show --dispatch {req.worker} --json`): carry it over before you redo anything.')
        got = restart(req, why)
        if got:
            new, machine = got
            say(req, f'{marker(new, machine)} Worker {req.worker} ended with no report; {new} takes over'
                     + ('' if machine == 'local' else f' on {machine}') + '.')
            action = 'restart'
        else:
            action = 'held'
    return {'request': req.id, 'action': action, 'worker': req.worker}
