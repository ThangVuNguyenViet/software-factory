#!/usr/bin/env python3
"""The factory's reactor: one process on the Mac that hears what happened and acts once (option C, owner 2026-11-12).

Two doorbells feed one inbox; the third doorbell, GitHub's runner, already calls on_github.py, which claims merges through the same
ledger, so whichever path is first handles a merge and the others only acknowledge.

  1. Orchestrator's event stream (GET /api/v1/events on the daemon, replayable by sequence number). The reactor keeps its cursor in
     the ledger folder and stores it only after the events up to it are in the inbox, so a restart replays and never skips.
  2. A sweep every 5 minutes and on start: every open PR of the factory's repositories, and PRs merged since the last sweep, read
     through ghcache (REST, shared, ETag, quota floor). It catches what the stream missed: a sleeping Mac, a runner that was offline,
     PRs whose session ended (Orchestrator stops watching those).

Each fact becomes an inbox line with an idempotency key; a key already done is skipped. What each fact does:

  merged          the loop's merge event (merge_event.fire: on_github.py --event merge): after_merge.settle (claim in the ledger; close
                  issues; notes only), and the loop (its proposal goes to needs-review.md, nothing to GitHub), once per merge;
                  the base moved, so the repository's open PRs that are now BEHIND or DIRTY get bin/ship pr-rebase (`after-merge`)
  head moved      bin/ship review-gate post (ao-review pending on the new head)
  review changed  bin/ship review-gate post
  conflicting     a `conflicting` line in the attention list, then bin/ship pr-rebase one: the DIRTY or BEHIND PR is rebased onto its
                  base, gated through the machine queue and pushed pinned to its old head (two tries, then needs-input)
  session ended   room may have freed: run the loop (`thread-done`), whose launch.py starts tickets within max_running when allowed
  ticket changed  an issue of a factory repository was opened, labelled, closed or reopened since the last sweep: run the loop
                  (`--event ticket`), which reads blockers and the queue again. This is what ticket-loop.yml's `issues` trigger did on the
                  self-hosted runner; the sweep needs neither GitHub Actions nor the runner (owner, 2026-11-13)
  idea filed      an open issue opened or labelled `idea` or `bug`, from the webhook: `libexec/durable-run idea OWNER/REPO#N`
                  starts its idea run (sf#253); the run is one per issue, so a later event for it attaches and starts nothing

  3. GitHub's own webhook deliveries, forwarded to this Mac by `gh webhook forward` (one per repository, the owner's gh login, no
     public address, no GitHub Actions): pull_request and issues events reach a local port and become the same facts the moment they
     happen. While the forwarders run, the sweep is only the fallback, every REACTOR_FALLBACK_SWEEP_SECONDS (30 minutes); without them
     (no `gh webhook` extension, no admin right on the repository) it stays at 5 minutes.

A new head also runs bin/ship local-ci on-push: what the project's pull_request workflows did on GitHub Actions (the pending review status,
the ready gate), and the static checks for a ready PR whose head has no local result (owner, 2026-11-13: workflows run locally, never
on GitHub Actions; issues and PRs are tracking only).

  reactor.py run            follow the stream and the webhooks, sweep as above, forever (launchd: launchd/dev.dartdesk.reactor.plist)
  reactor.py sweep          one sweep, then exit
  reactor.py drain          handle what is in the inbox, then exit

Never merges, never reverts; the only push is bin/ship pr-rebase's, pinned with --force-with-lease. Runs on macOS's /usr/bin/python3 (3.9).
"""

import argparse
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

import ghcache
import ledger
import merge_event

SWEEP_SECONDS = int(os.environ.get('REACTOR_SWEEP_SECONDS', '300'))
FALLBACK_SWEEP_SECONDS = int(os.environ.get('REACTOR_FALLBACK_SWEEP_SECONDS', '1800'))
WEBHOOK_PORT = int(os.environ.get('REACTOR_WEBHOOK_PORT', '8787'))
WEBHOOK_EVENTS = 'pull_request,issues'
# An issue the owner files with one of these labels starts an idea run (procedures/idea, sf#253).
IDEA_LABELS = {'idea', 'bug'}
# The inbox is appended by the webhook server's threads and drained by the main one.
INBOX_LOCK = threading.RLock()
WAKE = threading.Event()
DAEMON = os.environ.get('REACTOR_DAEMON') or 'http://127.0.0.1:{port}'
RUNNING_JSON = Path(os.environ.get('AO_RUNNING_JSON') or Path.home() / '.ao/running.json')
# Every repository the loop reads (loop/ticket-sources.json) and software-factory itself; REACTOR_REPOS overrides (merge_event.repos).
REPOS = merge_event.repos()
GH = os.environ.get('MERGE_BUTTON_GH', 'gh')
# Only these projects' sessions take the loop's room, so only their end can let another ticket start.
LOOP_PROJECTS = set(os.environ.get('REACTOR_PROJECTS', 'software-factory,hackathon,nestle-vn').split(','))


def state_dir():
    return ledger.root() / 'reactor'


def inbox_path():
    return state_dir() / 'inbox.jsonl'


def done_path():
    return state_dir() / 'done.jsonl'


def read_lines(path):
    try:
        return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    except OSError:
        return []


def append(path, item):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a') as out:
        out.write(json.dumps(item) + '\n')


def enqueue(kind, key, **facts):
    """Adds one fact to the inbox unless its key is already in the inbox or done."""
    with INBOX_LOCK:
        known = {item['key'] for item in read_lines(inbox_path())} | {item['key'] for item in read_lines(done_path())}
        if key in known:
            return False
        append(inbox_path(), {'kind': kind, 'key': key, 'at': ledger.now(), **facts})
    WAKE.set()
    return True


# GitHub's webhooks, forwarded to this Mac --------------------------------------------------------------------------------------------


def facts_from_webhook(event, payload):
    """The inbox facts one GitHub webhook delivery becomes: the same keys the sweep uses, so whichever sees it first handles it."""
    repo = (payload.get('repository') or {}).get('full_name')
    if not repo:
        return
    if event == 'pull_request':
        pull, action = payload.get('pull_request') or {}, payload.get('action')
        pr = pull.get('number')
        if action == 'closed' and pull.get('merged'):
            yield 'merged', f'merged:{repo}#{pr}', {'repo': repo, 'pr': pr}
        elif action in ('opened', 'synchronize', 'reopened', 'ready_for_review') and pull.get('state') == 'open':
            sha = (pull.get('head') or {}).get('sha')
            # ready_for_review keeps the head, so its own key lets a draft that turned ready get its checks.
            suffix = '+ready' if action == 'ready_for_review' else ''
            yield 'head', f'head:{repo}#{pr}@{sha}{suffix}', {'repo': repo, 'pr': pr, 'sha': sha}
    elif event == 'issues' and 'pull_request' not in (payload.get('issue') or {}):
        issue = payload.get('issue') or {}
        if payload.get('action') in ('opened', 'closed', 'reopened', 'labeled', 'unlabeled'):
            number = issue.get('number')
            yield (
                'ticket',
                f'ticket:{repo}#{number}@{issue.get("updated_at")}',
                {'repo': repo, 'issue': number, 'state': issue.get('state')},
            )
        # Filed as an idea or a bug: opened with the label, or the label itself just added; any other label on an old bug starts nothing.
        labels = {label.get('name') for label in issue.get('labels') or []}
        added = (payload.get('label') or {}).get('name')
        filed = labels & IDEA_LABELS if payload.get('action') == 'opened' else payload.get('action') == 'labeled' and added in IDEA_LABELS
        if issue.get('state') == 'open' and filed:
            yield 'idea', f'idea:{repo}#{number}', {'repo': repo, 'issue': number}


class WebhookHandler(http.server.BaseHTTPRequestHandler):
    """Takes `gh webhook forward`'s POSTs on 127.0.0.1 only and turns each into inbox facts."""

    def do_POST(self):  # noqa: N802 (http.server's name)
        try:
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            payload = json.loads(body or b'{}')
            for kind, key, facts in facts_from_webhook(self.headers.get('X-GitHub-Event', ''), payload):
                enqueue(kind, key, **facts)
            self.send_response(204)
        except (ValueError, OSError):
            self.send_response(400)
        self.end_headers()

    def log_message(self, *args):
        pass


def serve_webhooks(port=WEBHOOK_PORT):
    """The local end of the forwarders, in a thread of its own. Returns the server, or None when the port is taken."""
    try:
        server = http.server.ThreadingHTTPServer(('127.0.0.1', port), WebhookHandler)
    except OSError:
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def forwarder_available():
    try:
        return subprocess.run([GH, 'webhook', '--help'], capture_output=True, check=False, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def start_forwarders(repos, port=WEBHOOK_PORT, running=None):
    """One `gh webhook forward` per repository, started again when one ended. Returns {repo: process}."""
    running = dict(running or {})
    log = state_dir() / 'webhook-forward.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    for repo in repos:
        if repo in running and running[repo].poll() is None:
            continue
        out = open(log, 'a')
        running[repo] = subprocess.Popen(
            [GH, 'webhook', 'forward', f'--repo={repo}', f'--events={WEBHOOK_EVENTS}', f'--url=http://127.0.0.1:{port}/'],
            stdout=out,
            stderr=out,
            start_new_session=True,
        )
    return running


# The stream ---------------------------------------------------------------------------------------------------------------------


def cursor():
    try:
        return int((state_dir() / 'cursor').read_text().strip())
    except (OSError, ValueError):
        return None


def save_cursor(seq):
    path = state_dir() / 'cursor'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(seq))


def facts_from_event(event, prs):
    """The inbox facts one Orchestrator event becomes. `prs` holds the last seen state per PR URL, so only real changes count."""
    kind, payload = event.get('type'), event.get('payload') or {}
    if kind in ('pr_created', 'pr_updated') and payload.get('url'):
        url, before = payload['url'], prs.get(payload['url'], {})
        prs[url] = payload
        repo, pr = repo_and_number(url)
        if payload.get('state') == 'merged' and before.get('state') != 'merged':
            yield 'merged', f'merged:{repo}#{pr}', {'repo': repo, 'pr': pr}
        if payload.get('mergeability') == 'conflicting' and before.get('mergeability') != 'conflicting':
            yield 'conflicting', f'conflicting:{repo}#{pr}@{event["seq"]}', {'repo': repo, 'pr': pr, 'session': payload.get('session')}
        if payload.get('state') in ('open', 'draft') and (
            kind == 'pr_created' or (before and payload.get('review') != before.get('review'))
        ):
            yield 'review', f'review:{repo}#{pr}@{event["seq"]}', {'repo': repo, 'pr': pr}
    elif kind == 'pr_check_recorded' and payload.get('pr') and payload.get('commit'):
        repo, pr = repo_and_number(payload['pr'])
        yield 'head', f'head:{repo}#{pr}@{payload["commit"]}', {'repo': repo, 'pr': pr, 'sha': payload['commit']}
    elif kind == 'review_run_updated':
        url = payload.get('prUrl') or payload.get('pr')
        if url:
            repo, pr = repo_and_number(url)
            yield 'review', f'review:{repo}#{pr}@{event["seq"]}', {'repo': repo, 'pr': pr}
    elif kind == 'session_updated' and payload.get('isTerminated') and event.get('projectId') in LOOP_PROJECTS:
        yield 'session_ended', f'ended:{payload.get("id")}', {'session': payload.get('id')}


def repo_and_number(url):
    parts = url.rstrip('/').split('/')
    return f'{parts[-4]}/{parts[-3]}', int(parts[-1])


def daemon_url():
    try:
        port = json.loads(RUNNING_JSON.read_text())['port']
    except (OSError, ValueError, KeyError):
        port = 3001
    return DAEMON.format(port=port)


def follow(stop=lambda: False, open_url=urllib.request.urlopen):
    """Reads the event stream from the stored cursor and enqueues its facts; returns when the stream ends or `stop()` says so."""
    after = cursor()
    url = f'{daemon_url()}/api/v1/events?after={after if after is not None else "latest"}'
    prs, seq = {}, after
    with open_url(url, timeout=60) as stream:
        for raw in stream:
            line = raw.decode().strip()
            if line.startswith('id:'):
                seq = int(line[3:].strip())
            elif line.startswith('data:') and line[5:].strip() not in ('', '{}'):
                event = json.loads(line[5:])
                for kind, key, facts in facts_from_event(event, prs):
                    enqueue(kind, key, **facts)
                save_cursor(event.get('seq', seq))  # only after its facts are in the inbox
            if stop():
                return


# The sweep ----------------------------------------------------------------------------------------------------------------------


def open_prs(repo):
    """Open PR numbers of `repo`, one REST call (paged at 100)."""
    done = subprocess.run(
        [GH, 'api', f'repos/{repo}/pulls?state=open&per_page=100', '--jq', '[.[].number]'], text=True, capture_output=True, check=False
    )
    return json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else []


def recently_merged(repo, since):
    """PRs of `repo` merged since `since` (ISO time), one REST call."""
    done = subprocess.run(
        [
            GH,
            'api',
            f'repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=30',
            '--jq',
            f'[.[] | select(.merged_at != null and .merged_at >= "{since}") | .number]',
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    return json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else []


def changed_tickets(repo, since):
    """Issues of `repo` (never PRs) updated since `since` (ISO time), as (number, state, updated_at), one REST GET."""
    done = subprocess.run(
        [
            GH,
            'api',
            '-X',
            'GET',
            f'repos/{repo}/issues?state=all&sort=updated&direction=desc&per_page=30&since={since}',
            '--jq',
            '[.[] | select(.pull_request == null) | [.number, .state, .updated_at]]',
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    return [tuple(item) for item in json.loads(done.stdout)] if done.returncode == 0 and done.stdout.strip() else []


def sweep(repos=None, now=time.time):
    """One pass over every factory repository; returns what it enqueued."""
    marker = state_dir() / 'last-sweep'
    try:
        since = marker.read_text().strip()
    except OSError:
        since = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now() - 86400))
    found = []
    for repo in repos or REPOS:
        if ghcache.rate(repo) and ghcache.rate(repo)[0] < ghcache.RATE_FLOOR and now() < ghcache.rate(repo)[1]:
            continue  # below the quota floor: the next sweep tries again
        for pr in recently_merged(repo, since):
            if enqueue('merged', f'merged:{repo}#{pr}', repo=repo, pr=pr):
                found.append(('merged', repo, pr))
        for number, state, updated in changed_tickets(repo, since):
            if enqueue('ticket', f'ticket:{repo}#{number}@{updated}', repo=repo, issue=number, state=state):
                found.append(('ticket', repo, number))
        for pr in open_prs(repo):
            try:
                pull = ghcache.pull_state_or_raise(repo, pr, max_age=SWEEP_SECONDS)
            except (ghcache.RateLimited, RuntimeError):
                break
            if enqueue('head', f'head:{repo}#{pr}@{pull["headRefOid"]}', repo=repo, pr=pr, sha=pull['headRefOid']):
                found.append(('head', repo, pr))
            if pull['mergeStateStatus'] in ('DIRTY', 'BEHIND') and enqueue(
                'conflicting', f'conflicting:{repo}#{pr}@{pull["headRefOid"]}', repo=repo, pr=pr, state=pull['mergeStateStatus']
            ):
                found.append(('conflicting', repo, pr))
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now())))
    return found


# Handling -----------------------------------------------------------------------------------------------------------------------


def handle(item, act):
    """Runs one inbox fact through `act` (a dict of kind -> function). Returns what it did."""
    handler = act.get(item['kind'])
    return handler(item) if handler else {'skipped': f'no handler for {item["kind"]}'}


def drain(act):
    """Handles every inbox fact not yet done, oldest first, each once. A fact whose handler fails stays in the inbox for next time."""
    with INBOX_LOCK:
        return _drain(act)


def _drain(act):
    done_keys = {item['key'] for item in read_lines(done_path())}
    handled = []
    for item in read_lines(inbox_path()):
        if item['key'] in done_keys:
            continue
        try:
            result = handle(item, act)
        except Exception as failed:  # noqa: BLE001 (one bad fact must not stop the rest)
            result = {'error': str(failed)[-300:]}
        if 'error' in result:
            continue
        append(done_path(), {'key': item['key'], 'kind': item['kind'], 'at': ledger.now(), 'result': result})
        done_keys.add(item['key'])
        handled.append((item['key'], result))
    compact(done_keys)
    return handled


def compact(done_keys):
    """Drops handled facts from the inbox, so it holds only what is still to do."""
    path = inbox_path()
    left = [item for item in read_lines(path) if item['key'] not in done_keys]
    tmp = path.with_name('.inbox.tmp')
    tmp.write_text(''.join(json.dumps(item) + '\n' for item in left))
    os.replace(tmp, path)


def pr_rebase(*args):
    """bin/ship pr-rebase in the background: a rebase gates for minutes, and the reactor must keep hearing events meanwhile. Its own
    per-PR lock keeps two runs off one PR; its output goes to the reactor's log folder."""
    if os.environ.get('REACTOR_NO_REBASE'):
        return 'off'
    log = state_dir() / 'pr-rebase.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'a') as out:
        subprocess.Popen(
            [sys.executable, str(ROOT / 'libexec' / 'pr-rebase'), *args], stdout=out, stderr=out, start_new_session=True, cwd=ROOT
        )
    return 'started'


def local_ci_on_push(item):
    """bin/ship local-ci on-push for a new head: the project's push checks, run on this Mac instead of GitHub Actions."""
    if os.environ.get('REACTOR_NO_LOCAL_CI'):
        return 'off'
    args = [sys.executable, str(ROOT / 'libexec' / 'local-ci'), 'on-push', '--repo', item['repo'], '--pr', str(item['pr'])]
    done = subprocess.run(args + (['--sha', item['sha']] if item.get('sha') else []), text=True, capture_output=True, check=False)
    if done.returncode:
        return {'error': done.stderr.strip()[-300:]}
    return json.loads(done.stdout or '{}').get('gate', 'ran')


def default_actions():
    """What each fact does on this Mac."""

    def merged(item):
        # The loop's merge event (sf#165): after_merge and the loop, which proposes what can start in needs-review.md. Once per merge:
        # when the ship command or the Merge button already fired it, on_github.py only acknowledges.
        # A loop that failed keeps the fact in the inbox, so the next drain runs it again.
        fired = merge_event.fire(item['repo'], item['pr'], wait=True)
        if fired['exit']:
            return {'error': f"the loop's merge event failed: {fired['out'][-300:]}"}
        return {'loop': 'ran', 'pr_rebase': pr_rebase('after-merge', '--repo', item['repo'])}

    def review(item):
        done = subprocess.run(
            [sys.executable, str(ROOT / 'libexec' / 'review-gate'), 'post', '--repo', item['repo'], '--pr', str(item['pr'])],
            text=True,
            capture_output=True,
            check=False,
        )
        return {'review_gate': done.returncode == 0 or done.stderr.strip()[-300:]}

    def head(item):
        return {**review(item), 'local_ci': local_ci_on_push(item)}

    def conflicting(item):
        attention = state_dir() / 'attention.jsonl'
        append(
            attention,
            {'state': 'conflicting', 'repo': item['repo'], 'pr': item['pr'], 'at': ledger.now(), 'mergeState': item.get('state', 'DIRTY')},
        )
        return {'listed': 'conflicting', 'pr_rebase': pr_rebase('one', '--repo', item['repo'], '--pr', str(item['pr']))}

    def session_ended(item):
        done = subprocess.run(
            [sys.executable, str(HERE / 'on_github.py'), '--event', 'done'], text=True, capture_output=True, check=False, cwd=ROOT
        )
        return {'loop': done.returncode == 0 or done.stderr.strip()[-300:]}

    def ticket(item):
        done = subprocess.run(
            [sys.executable, str(HERE / 'on_github.py'), '--event', 'ticket'], text=True, capture_output=True, check=False, cwd=ROOT
        )
        return {'loop': done.returncode == 0 or done.stderr.strip()[-300:]}

    def idea(item):
        done = subprocess.run(
            [str(ROOT / 'libexec' / 'durable-run'), 'idea', f'{item["repo"]}#{item["issue"]}', '--no-wait'],
            text=True,
            capture_output=True,
            check=False,
        )
        return {'idea_run': done.stdout.strip()} if done.returncode == 0 else {'error': (done.stderr or done.stdout).strip()[-300:]}

    return {
        'merged': merged,
        'idea': idea,
        'head': head,
        'review': review,
        'conflicting': conflicting,
        'session_ended': session_ended,
        'ticket': ticket,
    }


def follow_in_background():
    """Orchestrator's stream in a thread of its own, reconnecting; a stream that is down costs nothing but a retry every minute."""

    def loop():
        while True:
            try:
                follow()
            except (OSError, ValueError):
                time.sleep(60)

    threading.Thread(target=loop, daemon=True).start()


def run_forever():
    actions, last_sweep, forwarders = default_actions(), 0.0, {}
    server = serve_webhooks()
    webhooks = server is not None and forwarder_available()
    follow_in_background()
    while True:
        if webhooks:
            forwarders = start_forwarders(REPOS, running=forwarders)
        every = FALLBACK_SWEEP_SECONDS if webhooks else SWEEP_SECONDS
        if time.time() - last_sweep >= every:
            sweep()
            last_sweep = time.time()
        drain(actions)
        WAKE.wait(timeout=max(1.0, min(60.0, every - (time.time() - last_sweep))))
        WAKE.clear()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=['run', 'sweep', 'drain'])
    args = parser.parse_args(argv)
    if args.command == 'run':
        run_forever()
    elif args.command == 'sweep':
        print(json.dumps(sweep()))
    else:
        print(json.dumps(drain(default_actions()), indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
