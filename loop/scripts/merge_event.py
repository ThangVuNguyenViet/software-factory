#!/usr/bin/env python3
"""Every merge fires the ticket loop's merge event, for every repository, whatever harness runs the workers (sf#165).

The loop's merge reaction is `loop/scripts/on_github.py --event merge --repo OWNER/NAME --pr N`: it records the merge (after_merge.py),
runs the loop, which proposes what can start in plans/reports/loop/needs-review.md (nothing is posted on GitHub). The terminal ship
command (bin/ship merge, which sf-step's merge runs) and the Merge button (bin/ship merge-button) fire it right after their merge; for a
merge made elsewhere, the `pr.merged` event of the PR's Pane watch (`runpane pr watch`, sf#343) is the signal: `merge_event.py follow`
(launchd/dev.dartdesk.merge-follow.plist) streams Pane's pr.merged events (`runpane watch --follow`, a named cursor, so a restart misses
none) and fires the event for each PR of a watched repository. No poller of ours reads GitHub. on_github.py runs the loop once per
merge whichever comes first (ledger.loop_ran).

The repositories are the ones the loop reads (loop/ticket-sources.json, each `remote`) and software-factory itself.
SF_REPOS (OWNER/NAME,...) overrides; REACTOR_REPOS, its old name, still works.

  merge_event.py repos                         the watched repositories, one per line
  merge_event.py fire --repo OWNER/NAME --pr N [--wait]
                                               run the merge event for that PR, detached unless --wait (its output goes to the
                                               ledger folder's merge-events.log)
  merge_event.py follow                        stream Pane's pr.merged events and fire the merge event for each watched PR
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SOURCES = ROOT / 'loop' / 'ticket-sources.json'
sys.path.insert(0, str(HERE))

import ledger

FACTORY = 'ThangVuNguyenViet/software-factory'
CURSOR = 'sf-merge-event'
PR_URL = re.compile(r'https://github\.com/([^/]+/[^/]+)/pull/(\d+)')


def slug_of(remote):
    """OWNER/NAME of a GitHub remote URL, or None."""
    text = str(remote or '').strip().removesuffix('.git').rstrip('/')
    for prefix in ('https://github.com/', 'git@github.com:', 'ssh://git@github.com/'):
        if text.startswith(prefix):
            rest = text[len(prefix) :]
            return rest if rest.count('/') == 1 else None
    return None


def factory_slug(root=ROOT):
    done = subprocess.run(['git', '-C', str(root), 'remote', 'get-url', 'origin'], text=True, capture_output=True, check=False)
    return slug_of(done.stdout) or FACTORY


def repos(env=os.environ, sources_path=SOURCES, root=ROOT):
    """OWNER/NAME of every repository whose merges fire the loop: software-factory and each ticket source on GitHub, once each."""
    named = env.get('SF_REPOS') or env.get('REACTOR_REPOS')
    if named:
        return [r for r in named.split(',') if r]
    try:
        sources = json.loads(Path(sources_path).read_text())
    except (OSError, ValueError):
        sources = {}
    found = [factory_slug(root)]
    for source in sources.values():
        slug = slug_of(source.get('remote'))
        if slug and slug.lower() not in {f.lower() for f in found}:
            found.append(slug)
    return found


def on_merge(repo, sources_path=SOURCES, popen=subprocess.Popen):
    """A repository's own release step after a merge to main (sf#174): the `on_merge` command its ticket source names (hackathon:
    tenants/carehub/deploy/release/send.sh), run with bash in its checkout, detached, its output appended to the ledger folder's
    on-merge.log. Returns what was started, or None when the repository names none."""
    try:
        sources = json.loads(Path(sources_path).read_text())
    except (OSError, ValueError):
        return None
    for source in sources.values():
        slug = slug_of(source.get('remote'))
        if not (slug and repo and slug.lower() == repo.lower() and source.get('on_merge') and source.get('checkout')):
            continue
        checkout = Path(os.path.expanduser(source['checkout']))
        log = ledger.root() / 'on-merge.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, 'a') as out:
            out.write(json.dumps({'on_merge': source['on_merge'], 'repo': repo, 'at': ledger.now()}) + '\n')
            out.flush()
            popen(['bash', str(checkout / source['on_merge'])], stdout=out, stderr=subprocess.STDOUT, cwd=checkout, start_new_session=True)
        return {'on_merge': source['on_merge'], 'repo': repo, 'log': str(log)}
    return None


def command(repo, pr, env=os.environ):
    """on_github.py's merge event; MERGE_EVENT_COMMAND names another program to run with the same arguments (tests: `true`)."""
    program = env.get('MERGE_EVENT_COMMAND')
    head = [program] if program else [sys.executable, str(HERE / 'on_github.py')]
    return [*head, '--event', 'merge', '--repo', repo, '--pr', str(pr)]


def fire(repo, pr, wait=False, popen=subprocess.Popen, run=subprocess.run):
    """Runs the loop's merge event for `repo#pr`. Detached by default, so the merge command returns at once; on_github.py takes the
    loop's lock, so two merges at once queue. Returns what was started."""
    if wait:
        done = run(command(repo, pr), text=True, capture_output=True, cwd=ROOT, check=False)
        return {'fired': 'merge', 'repo': repo, 'pr': int(pr), 'exit': done.returncode, 'out': (done.stdout or done.stderr)[-600:]}
    log = ledger.root() / 'merge-events.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'a') as out:
        out.write(json.dumps({'fire': 'merge', 'repo': repo, 'pr': int(pr), 'at': ledger.now()}) + '\n')
        out.flush()
        popen(command(repo, pr), stdout=out, stderr=subprocess.STDOUT, cwd=ROOT, start_new_session=True)
    return {'fired': 'merge', 'repo': repo, 'pr': int(pr), 'log': str(log)}


def follow_command(runpane=None):
    """Pane's stream of pr.merged events for every watched PR: a named cursor (a restart resumes where it stopped), each event at
    once (no batching, no settling) and no expiry."""
    runpane = runpane or os.environ.get('PANE_RUNPANE_BIN') or 'runpane'
    return [runpane, 'watch', '--follow', '--json', '--kinds', 'pr.merged', '--as', CURSOR, '--min-interval', '0', '--expire-after', '0']


def follow_lines(lines, watched, fire=fire):
    """Fires the merge event for each pr.merged line whose PR is in a watched repository (named as `watched` names it). Other lines
    (the stream's reset and status lines, other kinds) are skipped. Returns how many it fired."""
    by_lower = {repo.lower(): repo for repo in watched}
    fired = 0
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get('kind') != 'pr.merged':
            continue
        found = PR_URL.match((entry.get('pr') or {}).get('url') or '')
        repo = by_lower.get(found.group(1).lower()) if found else None
        if repo:
            fire(repo, int(found.group(2)))
            fired += 1
    return fired


def follow():
    """Runs Pane's pr.merged stream until it ends; launchd restarts it. Exit status: the stream's."""
    stream = subprocess.Popen(follow_command(), stdout=subprocess.PIPE, text=True)
    follow_lines(stream.stdout, repos())
    return stream.wait()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('repos')
    sub.add_parser('follow')
    fired = sub.add_parser('fire')
    fired.add_argument('--repo', required=True)
    fired.add_argument('--pr', required=True, type=int)
    fired.add_argument('--wait', action='store_true')
    args = parser.parse_args(argv)
    if args.command == 'repos':
        print('\n'.join(repos()))
        return 0
    if args.command == 'follow':
        return follow()
    print(json.dumps(fire(args.repo, args.pr, wait=args.wait)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
