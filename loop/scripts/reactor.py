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

  merged          after_merge.settle (claim in the ledger; close issues, end the session, the loop starts the next ticket; notes only);
                  the base moved, so the repository's open PRs that are now BEHIND or DIRTY get bin/pr-rebase (`after-merge`)
  head moved      bin/review-gate post (ao-review pending on the new head)
  review changed  bin/review-gate post
  conflicting     a `conflicting` line in the attention list, then bin/pr-rebase one: the DIRTY or BEHIND PR is rebased onto its
                  base, gated through the machine queue and pushed pinned to its old head (two tries, then needs-input)
  session ended   room may have freed: run the loop (`thread-done`), whose launch.py starts tickets within max_running when allowed
  ticket changed  an issue of a factory repository was opened, labelled, closed or reopened since the last sweep: run the loop
                  (`--event ticket`), which reads blockers and the queue again. This is what ticket-loop.yml's `issues` trigger did on the
                  self-hosted runner; the sweep needs neither GitHub Actions nor the runner (owner, 2026-11-13)

  reactor.py run            follow the stream and sweep every 5 minutes, forever (launchd: bin/dev.dartdesk.reactor.plist)
  reactor.py sweep          one sweep, then exit
  reactor.py drain          handle what is in the inbox, then exit

Never merges, never reverts; the only push is bin/pr-rebase's, pinned with --force-with-lease. Runs on macOS's /usr/bin/python3 (3.9).
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

import ghcache
import ledger

SWEEP_SECONDS = int(os.environ.get('REACTOR_SWEEP_SECONDS', '300'))
DAEMON = os.environ.get('REACTOR_DAEMON') or 'http://127.0.0.1:{port}'
RUNNING_JSON = Path(os.environ.get('AO_RUNNING_JSON') or Path.home() / '.ao/running.json')
REPOS = [r for r in os.environ.get('REACTOR_REPOS', 'ThangVuNguyenViet/software-factory,ThangVuNguyenViet/hackathon').split(',') if r]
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
    known = {item['key'] for item in read_lines(inbox_path())} | {item['key'] for item in read_lines(done_path())}
    if key in known:
        return False
    append(inbox_path(), {'kind': kind, 'key': key, 'at': ledger.now(), **facts})
    return True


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
    """bin/pr-rebase in the background: a rebase gates for minutes, and the reactor must keep hearing events meanwhile. Its own
    per-PR lock keeps two runs off one PR; its output goes to the reactor's log folder."""
    if os.environ.get('REACTOR_NO_REBASE'):
        return 'off'
    log = state_dir() / 'pr-rebase.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'a') as out:
        subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'pr-rebase'), *args], stdout=out, stderr=out, start_new_session=True, cwd=ROOT)
    return 'started'


def default_actions():
    """What each fact does on this Mac."""

    def merged(item):
        from after_merge import after_merge

        return {'after_merge': after_merge(item['repo'], item['pr']), 'pr_rebase': pr_rebase('after-merge', '--repo', item['repo'])}

    def review(item):
        done = subprocess.run(
            [sys.executable, str(ROOT / 'bin' / 'review-gate'), 'post', '--repo', item['repo'], '--pr', str(item['pr'])],
            text=True,
            capture_output=True,
            check=False,
        )
        return {'review_gate': done.returncode == 0 or done.stderr.strip()[-300:]}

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

    return {
        'merged': merged,
        'head': review,
        'review': review,
        'conflicting': conflicting,
        'session_ended': session_ended,
        'ticket': ticket,
    }


def run_forever():
    actions, last_sweep = default_actions(), 0.0
    while True:
        if time.time() - last_sweep >= SWEEP_SECONDS:
            sweep()
            last_sweep = time.time()
        drain(actions)
        try:
            follow(stop=lambda: time.time() - last_sweep >= SWEEP_SECONDS)
        except OSError:
            time.sleep(10)  # the daemon restarts or is down: the cursor keeps the place
        drain(actions)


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
