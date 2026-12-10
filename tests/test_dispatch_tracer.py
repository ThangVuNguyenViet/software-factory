"""#513: one issue through the grill gate to a started worker, driven through bin/dispatch with fake `gh` and `orca` on PATH (the
pattern the old merge-queue tests used). The fakes record every call; tests check labels, pages and command lines."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, ledger, steps  # noqa: E402

REPO = 'acme/app'
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
args = sys.argv[1:]
db['calls'].append(['gh'] + args)
def flag(name):
    return args[args.index(name) + 1] if name in args else None
def flags(name):
    return [args[i + 1] for i, a in enumerate(args) if a == name]
def issue(n):
    return next(i for i in db['issues'] if i['number'] == int(n))
out = ''
if args[:2] == ['issue', 'list']:
    wanted = flag('--state')
    out = json.dumps([i for i in db['issues'] if wanted in (None, 'all') or bool(i.get('closed')) == (wanted == 'closed')])
elif args[:2] == ['issue', 'create']:
    n = max([i['number'] for i in db['issues']] + [0]) + 1
    db['issues'].append({'number': n, 'title': flag('--title'), 'body': flag('--body'), 'comments': [],
                         'labels': [{'name': l} for l in flags('--label')]})
    out = f'https://github.com/x/issues/{n}\n'
elif args[:2] == ['issue', 'edit']:
    i = issue(args[2])
    if flag('--body') is not None:
        i['body'] = flag('--body')
    names = [l['name'] for l in i['labels']]
    names = [n for n in names if n not in flags('--remove-label')] + flags('--add-label')
    i['labels'] = [{'name': n} for n in dict.fromkeys(names)]
elif args[:2] == ['issue', 'comment']:
    i = issue(args[2])
    if db.get('fail_api_patch_and_new_block') and 'ctx_' in (flag('--body') or ''):
        sys.stderr.write('HTTP 502'); sys.exit(1)
    cid = len(i['comments']) + 100
    import datetime   # GitHub stamps each comment with its time (the signal cap reads it)
    i['comments'].append({'body': flag('--body'), 'url': f'https://x/issues/{i["number"]}#issuecomment-{cid}',
                          'createdAt': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')})
    out = i['comments'][-1]['url'] + '\n'
elif args[:2] == ['issue', 'view']:
    out = json.dumps({**issue(args[2]), 'body': issue(args[2]).get('body', ''), 'state': 'CLOSED' if issue(args[2]).get('closed') else 'OPEN'})
    if flag('-q') == '.state':       # gh applies the jq filter itself
        out = json.loads(out)['state'] + '\n'
elif args[:1] == ['label']:
    pass
elif args[:2] == ['issue', 'close']:
    issue(args[2])['closed'] = True
elif args[:2] == ['pr', 'view']:
    pr = db['prs'][args[2].rsplit('/', 1)[-1]]      # gh takes a PR's number or its URL
    out = json.dumps({'headRefOid': pr['head'], 'files': [{'path': p} for p in pr['files']], 'headRefName': pr.get('branch', 'feature'),
                      'state': pr.get('state', 'OPEN'), 'body': pr.get('body', ''), 'baseRefName': pr.get('base', 'main'),
                      'mergeCommit': pr.get('mergeCommit'), 'mergeable': pr.get('mergeable', 'MERGEABLE'),
                      'statusCheckRollup': pr.get('checks', [{'conclusion': 'SUCCESS'}])})
elif args[:2] == ['pr', 'diff']:
    out = db['prs'][args[2].rsplit('/', 1)[-1]]['diff']
elif args[:2] == ['pr', 'list']:
    out = json.dumps(db.get('open_prs', {}).get(flag('--head'), []) if flag('--head') else db.get('all_prs', []))
elif args[:2] == ['pr', 'create']:
    db['prs']['99'] = {'head': 'abc99', 'files': ['AGENTS.md'], 'diff': ''}
    db.setdefault('created', []).append(flag('--head'))
    out = 'https://github.com/x/pull/99\n'
elif args[:2] == ['pr', 'merge']:
    if db.get('merge_error'):             # a test's scripted refusal (a conflict with main, a GitHub error)
        json.dump(db, open(state, 'w'))
        sys.stderr.write(db['merge_error']); sys.exit(1)
    db.setdefault('merged_heads', []).append(db['prs'][args[2].rsplit('/', 1)[-1]]['head'])
elif args[:1] == ['api'] and args[1].endswith('/reviews'):
    # GitHub's PR reviews (ADR 0046): a test's 'reviews' on the PR, oldest first ({'state', 'commit_id', 'body'})
    out = json.dumps(db['prs'].get(args[1].split('/')[-2], {}).get('reviews', []))
elif args[:3] == ['api', '-X', 'PUT'] and args[3].endswith('/update-branch'):
    # GitHub's branch update (ADR 0035): a PR's 'update' says what GitHub answers; by default the merge conflicts (a real overlap)
    pr = db['prs'][args[3].split('/')[-2]]
    if pr.get('update') == 'slow':      # GitHub accepted it (202) and has not moved the head yet
        pass
    elif pr.get('update', 'conflict') != 'ok':
        json.dump(db, open(state, 'w'))
        sys.stderr.write('merge conflict between base and head (HTTP 422)' if pr.get('update', 'conflict') == 'conflict' else 'HTTP 502')
        sys.exit(1)
    if pr.get('update') == 'slow':
        json.dump(db, open(state, 'w')); sys.exit(0)
    pr['updates'] = pr.get('updates', 0) + 1       # each update is a new merge commit: 'e' * 40, then 'f' * 40, ...
    pr['head'], pr['mergeable'] = chr(ord('d') + pr['updates']) * 40, 'MERGEABLE'
    db.get('behind', {}).pop(pr.get('branch', 'feature'), None)      # the branch has main now
elif args[:1] == ['api'] and db.get('deps_api') and (args[-1].startswith('issue_id=') or '/comments/' not in args[1]):
    # GitHub's issue dependencies API, when a test turns it on: an issue's numeric id, the blocked-by list, a new link
    if 'POST' in args:
        db.setdefault('deps', []).append([args[3], args[-1]])
    elif args[1].endswith('/dependencies/blocked_by'):
        out = '[]'
    else:
        out = json.dumps({'id': 9000 + int(args[1].rsplit('/', 1)[1])})
elif args[:1] == ['api'] and '/compare/' in args[1]:
    # GitHub's compare API: a commit is on main ('behind' or 'identical') when a test lists it in on_main
    # sf#896: a test's 'behind' says how far a branch is behind main (0 when it does not say), at main's head 'main_sha'
    head = args[1].rsplit('...', 1)[1]
    out = json.dumps({'status': 'behind' if head in db.get('on_main', []) else 'diverged',
                      'behind_by': db.get('behind', {}).get(head, 0), 'base_commit': {'sha': db.get('main_sha', 'c' * 40)}})
elif args[:3] == ['api', '-X', 'PATCH']:
    if db.get('fail_api_patch_and_new_block') and 'ctx_' in args[5]:
        sys.stderr.write('HTTP 502'); sys.exit(1)
    cid = int(args[3].rsplit('/', 1)[1])
    for i in db['issues']:
        for c in i['comments']:
            if c['url'].endswith(f'issuecomment-{cid}'):
                c['body'] = args[5][len('body='):]
elif args[:1] == ['api'] and '-X' not in args:
    cid = int(args[1].rsplit('/', 1)[1])
    found = [c for i in db['issues'] for c in i['comments'] if c['url'].endswith(f'issuecomment-{cid}')]
    if not found:
        sys.stderr.write('HTTP 404'); sys.exit(1)
    out = found[0]['body']
else:
    sys.stderr.write('fake gh: unhandled ' + ' '.join(args)); sys.exit(1)
json.dump(db, open(state, 'w'))
sys.stdout.write(out)
'''
FAKE_ORCA = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
args = sys.argv[1:]
db['calls'].append(['orca'] + args)
o = db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}})
caller = os.environ.get('FAKE_CALLER', 'chat-1')
def flag(name):
    return args[args.index(name) + 1] if name in args else None
def save():
    json.dump(db, open(state, 'w'))
cmd = args[:2]
fail = o.get('fail', {}).get(cmd[-1] if len(cmd) == 2 else '')
if fail:                                  # scripted errors: {'worker-start': ['consumer_fenced: ...', ...]}, one per call
    msg = fail.pop(0)
    save()
    sys.stderr.write(msg); sys.exit(1)
if flag('--environment') in o.get('down', {}):    # a machine whose Orca does not answer: {'brother-vm': 'remote_runtime_unavailable: ...'}
    sys.stderr.write(o['down'][flag('--environment')]); sys.exit(1)
if cmd == ['orchestration', 'worker-start']:
    ctx = 'ctx_abc123def%03x' % (0x456 + len(o['workers']))
    run = flag('--run') or 'run_0123456789ab'
    task = flag('--task') or 'task_%012x' % (0xa00 + len(o['workers']))
    # Orca's lock (checked live on 9 Dec 2026): a Task with an active Dispatch starts nothing more
    if flag('--task') and any(w.get('taskId') == task and w.get('state') not in ('failed', 'stopped', 'succeeded') for w in o['workers'].values()):
        save()
        sys.stderr.write('task_not_startable: Task %s is dispatched; only a ready Task can start.' % task); sys.exit(1)
    where = flag('--worktree') or ''
    if flag('--retry-of') and not where.startswith('path:'):
        where = 'path:' + o['workers'].get(flag('--retry-of'), {}).get('workspace', '::').split('::', 1)[1]
    path = where[5:] if where.startswith('path:') else os.path.join(os.path.dirname(state), 'wt', flag('--name') or ctx)
    if not where.startswith('path:'):
        os.makedirs(path, exist_ok=True)          # a new worktree is a folder on its machine
    o['workers'][ctx] = {'dispatchId': ctx, 'runId': run, 'state': 'ready', 'stage': 'input_accepted', 'liveness': 'live',
                         'terminal': 'term_' + ctx[-3:], 'taskId': task, 'workspace': 'repo-1::' + path}
    save()
    print(json.dumps({'dispatch': {'id': ctx}, 'run': {'id': run}, 'task': {'id': task}}))
elif cmd == ['worktree', 'create']:
    path = os.path.join(os.path.dirname(state), 'wt', flag('--name'))
    os.makedirs(path, exist_ok=True)
    o.setdefault('worktrees', []).append({'path': path, 'branch': flag('--branch'), 'machine': flag('--environment') or 'local'})
    save()
    print(json.dumps({'ok': True, 'result': {'worktree': {'path': path, 'branch': flag('--branch')}}}))
elif cmd == ['worktree', 'list']:
    # the worktrees create made on this machine and rm has not removed (replacement.IO.create looks for its name first)
    gone = set(o.get('removed', []))
    print(json.dumps({'ok': True, 'result': {'worktrees': [
        {'path': w['path'], 'displayName': os.path.basename(w['path']), 'branch': w['branch']} for w in o.get('worktrees', [])
        if w['machine'] == (flag('--environment') or 'local') and 'path:' + w['path'] not in gone]}}))
elif cmd == ['worktree', 'rm']:
    o.setdefault('removed', []).append(flag('--worktree'))
    save()
    print(json.dumps({'ok': True, 'result': {'removed': True}}))
elif cmd == ['orchestration', 'worker-show']:
    save()
    if flag('--dispatch') in o.get('deleted', []):
        sys.stderr.write('worker not found: ' + flag('--dispatch')); sys.exit(1)
    if not flag('--environment') and flag('--dispatch') in o.get('mac_unknown', []):     # a VM worker the Mac's Orca has no record of
        sys.stderr.write('dispatch_not_found: Worker Dispatch %s was not found.' % flag('--dispatch')); sys.exit(1)
    if flag('--environment') and flag('--dispatch') in o.get('vm_workers', {}):     # the VM's own record: its own Run number (sf#897)
        print(json.dumps({'ok': True, 'result': o['vm_workers'][flag('--dispatch')]})); sys.exit(0)
    print(json.dumps({'ok': True, 'result': o['workers'].get(flag('--dispatch'), {'liveness': 'live', 'stage': 'input_accepted', 'terminal': 'term_x'})}))
elif cmd == ['orchestration', 'run-use']:
    if flag('--environment'):
        save()
        sys.stderr.write('session_caller_host_boundary: Run the command on that host.'); sys.exit(1)
    if 'runs' in o and flag('--id') not in o['runs']:     # the Runs the Mac's Orca knows, when a test names them (sf#897)
        save()
        sys.stderr.write('run_not_found: Run %s was not found or is inspect-only.' % flag('--id')); sys.exit(1)
    o['bound'][caller] = flag('--id')
    save()
    print('ok')
elif cmd == ['orchestration', 'send']:
    ctx = flag('--to').split(':', 1)[1]
    if flag('--environment'):
        save()
        sys.stderr.write('agent_server_route_refused: use --on'); sys.exit(1)
    if ctx in o['workers'] and not flag('--on') and o['bound'].get(caller) != o['workers'][ctx]['runId']:
        save()
        sys.stderr.write('consumer_fenced: This caller coordinates Run %s, not %s' % (o['bound'].get(caller), o['workers'][ctx]['runId']))
        sys.exit(1)
    save()
    print(json.dumps({'ok': True}))
elif cmd == ['orchestration', 'worker-list']:
    save()
    if o.get('list_fails'):
        sys.stderr.write('worker-list unavailable'); sys.exit(1)
    print(json.dumps({'ok': True, 'result': {'workers': [{'dispatchId': k, 'state': v.get('state'), 'liveness': v.get('liveness'),
                                                          'stage': v.get('stage')} for k, v in o['workers'].items()]}}))
elif cmd == ['orchestration', 'worker-stop']:
    if flag('--dispatch') in o['workers']:
        o['workers'][flag('--dispatch')].update(state='stopped', liveness='exited')
    save()
elif cmd == ['terminal', 'switch']:
    save()
    if (flag('--terminal') or '').startswith('structworker_'):
        sys.stderr.write('terminal_unsupported_for_agent_session'); sys.exit(1)
    print('ok')
elif cmd == ['worktree', 'activate']:
    save()
    print(json.dumps({'ok': True}))
elif cmd == ['terminal', 'read']:
    save()
    print(o['screens'].get(flag('--terminal'), ''))
elif cmd == ['terminal', 'create']:
    save()
    print(json.dumps({'ok': True, 'result': {'terminal': {'handle': 'term_loop'}}}))
else:
    save()
    sys.stderr.write('fake orca: unhandled ' + ' '.join(args)); sys.exit(1)
'''
FAKE_TOOL = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
db['calls'].append([os.path.basename(sys.argv[0])] + sys.argv[1:])
json.dump(db, open(state, 'w'))
'''


FAKE_BASELINE = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
args = sys.argv[1:]
db['calls'].append(['ui-baseline'] + args)
new = db.get('baseline_head')
if new:                                     # the promotion pushed its baseline commit to the PR branch
    db['prs'][args[args.index('--pr') + 1]]['head'] = new
json.dump(db, open(state, 'w'))
print(json.dumps({'head': new, 'note': f'promoted the reviewed UI baseline in {new[:9]}' if new else 'no baseline'}))
'''


FAKE_CLASSIFIER = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
db['calls'].append(['classifier', sys.stdin.read()[:200]])
json.dump(db, open(state, 'w'))
print(db.get('classifier_answer') or '{"ui": false, "task": null, "why": "fake"}')
'''


FAKE_GATE = '''if case " $HOLD_TARGETS " in *" $1 "*) true;; *) false;; esac; then echo "HOLD target=$1"; exit 1; fi
echo "ALLOW target=$1"
'''


def issue(number=7, step='grill', labels=(), title='Add the export button', body='Export the table as CSV.', comments=(),
          answers=True, extra=()):
    """An issue; each approved:<gate> label gets its answer comment (as bin/dispatch approve writes it) unless answers=False
    or the comments are given."""
    names = [f'step:{step}', *labels]
    if answers and not comments:
        comments = [{'body': f'Approved {l[9:]} by owner on 2026-12-04:\n\n> Go', 'url': f'https://x/issues/{number}#issuecomment-{k}'}
                    for k, l in enumerate(labels) if l.startswith('approved:')]
    return {'number': number, 'title': title, 'body': body, 'labels': [{'name': n} for n in names],
            'comments': [*comments, *extra]}


def stop_servers(root) -> None:
    """End every process whose command line names `root` (a temp folder only tests use): grill and review servers they started."""
    for name in {str(root), str(root).replace('/private/var/', '/var/')}:     # macOS: the same folder under both names
        for pid in subprocess.run(['pgrep', '-f', name], capture_output=True, text=True, check=False).stdout.split():
            if int(pid) != os.getpid():
                try:
                    os.kill(int(pid), 15)
                except OSError:
                    pass


class Dispatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'osascript').write_text('#!/bin/sh\necho none\n')
        (self.bin / 'osascript').chmod(0o755)
        for name, text in (('gh', FAKE_GH), ('orca', FAKE_ORCA), ('rsync', FAKE_TOOL), ('ship', FAKE_TOOL), ('open', FAKE_TOOL), ('ssh', FAKE_TOOL), ('wt-cap', FAKE_TOOL), ('contain', FAKE_TOOL), ('proc-reap', FAKE_TOOL), ('sf-install', FAKE_TOOL), ('classifier', FAKE_CLASSIFIER), ('ui-baseline', FAKE_BASELINE)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.state_file = self.root / 'gh.json'
        (self.root / 'gate.sh').write_text(FAKE_GATE)
        self.hold = ''      # machines the fake spawn gate holds
        self.home = self.root / 'god'
        self.addCleanup(self.stop_ask_server)
        self.config = self.root / 'dispatcher.yaml'
        shutil.copy(ROOT / 'dispatcher.yaml', self.config)
        text = self.config.read_text().replace('ThangVuNguyenViet/software-factory', REPO)
        import yaml
        data = yaml.safe_load(text)
        data['repos'] = [REPO]      # the fake gh answers every repo with the same issues
        data.pop('hold', None)      # the shipped yaml holds software-factory (ADR 0046), which the copy renamed to REPO
        data['machines'].pop('my-pc', None)     # these tests are about two machines; tests/test_dispatch_machines.py covers three
        data['machines']['local']['max_workers'] = 3        # the placement tests below pin caps so headroom differs; the shipped yaml has none
        data['machines']['brother-vm']['max_workers'] = 6
        self.config.write_text(yaml.safe_dump(data))

    def stop_ask_server(self):
        """A tick that opens an owner page starts the ask server and review servers (detached processes); the test ends every process
        started on this test's folder (audit C7, owner 6 Dec 2026: tests stop what they start)."""
        for info in self.root.glob('**/ask-server.json'):
            try:
                os.kill(int(json.loads(info.read_text())['pid']), 15)
            except (OSError, ValueError, KeyError):
                pass
        stop_servers(self.root)

    def grill_session(self, today=None, prototype=0) -> str:
        """A grill-with-ui session whose last round asks Approve spec (the check of #597 reads its state.json); `today` 'screens' and a
        prototype visual of version `prototype` make it a session with screens (dispatcher/ui.py)."""
        folder = self.root / 'grill-session'
        folder.mkdir(exist_ok=True)
        doc = folder / 'design.md'      # ADR 0040: approve reads the design doc's Constraints section
        doc.write_text('# Design\n\n## Constraints\n\nNone.\n')
        state = {'questions': [{'id': 'q1', 'round': 1, 'title': 'Approve spec / Change / Hold'}], 'doc': str(doc)}
        if today:
            state['today'] = {'kind': today}
        if prototype:
            state['visual'] = {'kind': 'prototype', 'version': prototype}
        (folder / 'state.json').write_text(json.dumps(state))
        return str(folder)

    def built_page(self) -> str:
        """A review page as bin/ship review-page writes it (the check of #597 reads its generator mark)."""
        page = self.root / 'built-page'
        page.mkdir(exist_ok=True)
        (page / 'index.html').write_text('<html><head><meta name="generator" content="software-factory review/review-page.mjs"></head></html>')
        return str(page)

    def seed(self, *issues, prs=None):
        self.state_file.write_text(json.dumps({'issues': list(issues), 'calls': [], 'prs': prs or {}}))

    def merge_fails(self, error):
        """The next `gh pr merge` calls fail with `error` (None: they merge again)."""
        db = self.db()
        db['merge_error'] = error
        self.state_file.write_text(json.dumps(db))

    def db(self):
        return json.loads(self.state_file.read_text())

    def reviewed(self, *numbers, verdict='APPROVED', body=''):
        """The PR's reviewer posted a GitHub review at each PR's current head (ADR 0046): APPROVED, CHANGES_REQUESTED or COMMENTED."""
        db = self.db()
        for n in numbers or ('2', '12'):
            if str(n) in db['prs']:
                pr = db['prs'][str(n)]
                pr.setdefault('reviews', []).append({'state': verdict, 'commit_id': pr['head'], 'body': body})
        self.state_file.write_text(json.dumps(db))

    def evidenced(self, pr_number='12', number=7):
        """The implementor declared a named exception and ran `dispatch test-evidence` for this PR (worker-done for a build needs it)."""
        db = self.db()
        db['prs'][str(pr_number)]['body'] = 'No test: UI copy\n'
        self.state_file.write_text(json.dumps(db))
        repo = self.root / 'evidence-repo'
        repo.mkdir(exist_ok=True)
        subprocess.run(['git', '-C', str(repo), 'init', '-q', '-b', 'main'], check=True)
        done = self.run_cli('test-evidence', f'{REPO}#{number}', '--pr', str(pr_number), '--repo-dir', str(repo), '--base', 'HEAD', '--out', str(self.root / 'evidence-out'))
        self.assertEqual(done.returncode, 0, done.stderr)

    def labels(self, number=7):
        return {l['name'] for i in self.db()['issues'] if i['number'] == number for l in i['labels']}

    def calls(self, tool, *prefix):
        """Calls of `tool` starting with `prefix`. The change gate's read-only worker-list is left out unless asked for."""
        return [c for c in self.db()['calls'] if c[0] == tool and c[1:1 + len(prefix)] == list(prefix)
                and (c[1:3] != ['orchestration', 'worker-list'] or prefix[:2] == ('orchestration', 'worker-list'))]

    def run_cli(self, *args, home=None, caller='chat-1'):
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'DISPATCH_NO_LOCAL_CI': '1', 'FAKE_STATE': str(self.state_file), 'FAKE_CALLER': caller,
               'DISPATCH_WT_CAP': str(self.bin / 'wt-cap'), 'DISPATCH_CONTAIN': str(self.bin / 'contain'), 'DISPATCH_PROC_REAP': str(self.bin / 'proc-reap'), 'DISPATCH_SF_INSTALL': str(self.bin / 'sf-install'), 'DISPATCH_UI_BASELINE': str(self.bin / 'ui-baseline'), 'GOD_STATE_DIR': str(self.root / 'godstate'),
               'REVIEW_STAGING': str(self.root / 'review-staging'), 'DISPATCH_CLASSIFIER': str(self.bin / 'classifier'),
               'GOD_SPAWN_GATE': str(self.root / 'gate.sh'), 'HOLD_TARGETS': self.hold,
               # libexec/chrome-open: a fake osascript (no tab found), so a test never reads the owner's Chrome and every machine takes
               # the Chrome path (brother-vm has no Chrome.app)
               'CHROME_OPEN_OSASCRIPT': str(self.bin / 'osascript'), 'CHROME_OPEN_OPEN': str(self.bin / 'open')}
        done = subprocess.run([sys.executable, str(ROOT / 'bin' / 'dispatch'), '--config', str(self.config),
                               '--state', str(home or self.home), *args], capture_output=True, text=True, env=env, check=False)
        return done

    def starts(self):
        return self.calls('orca', 'orchestration', 'worker-start')

    def started_names(self):
        """The worktree each start made (--name), or the folder it reuses (--worktree path:), or 'retry' for Orca's retry in place."""
        return [c[c.index('--name') + 1] if '--name' in c else os.path.basename(c[c.index('--worktree') + 1]) if '--worktree' in c
                else 'retry' for c in self.starts()]

    def worker(self, ctx, **fields):
        db = self.db()
        db['orca']['workers'][ctx].update(fields)
        self.state_file.write_text(json.dumps(db))

    def actions(self, done):
        # the per-mail and tick lines; `dispatch event`'s one event-block summary for the router (sf#655) is read on its own
        return [a for a in (json.loads(l) for l in done.stdout.splitlines()) if a.get('action') != 'event-block']


class GateRefusal(Dispatch):
    def test_grill_opens_its_page_and_never_reaches_build(self):
        self.seed(issue())
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['start-worker', 'wait'])    # nothing for the owner until the page is up (#517)
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:4317/?t=x', '--session', self.grill_session())
        done = self.run_cli('tick')
        self.assertEqual([(a['task'], a['action'], a['gate']) for a in self.actions(done)], [(f'{REPO}#7', 'gate-open', 'grill')])
        self.assertEqual(self.labels(), {'step:grill', 'on:brother-vm'})
        self.assertEqual(self.started_names(), ['app-7-grill'])        # the primary thread runs the grill; nothing builds

    def test_step_build_set_by_hand_is_put_back_at_the_grill(self):
        self.seed(issue(step='build'))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['revert', 'start-worker', 'wait'])
        self.assertEqual(self.labels(), {'step:grill', 'on:brother-vm'})
        self.assertEqual(self.started_names(), ['app-7-grill'])

    def test_ui_task_at_build_without_prototype_approval_goes_back_to_the_prototype_step(self):
        self.seed(issue(step='build', labels=['approved:grill'], extra=[ui_block()]))
        done = self.run_cli('tick')
        self.assertEqual(self.actions(done)[0]['to'], 'prototype')      # no prototype to show yet: the step that makes it
        self.assertEqual(self.started_names(), ['app-7-prototype'])      # nothing builds before the prototype is approved

    def test_two_step_labels_wait(self):
        self.seed(issue(labels=['step:build']))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(self.starts(), [])

    def test_move_refuses_without_approval_whatever_the_caller(self):
        self.seed(issue())
        config = steps.load_config(self.config)
        task = ledger.parse_task(REPO, issue())
        with self.assertRaises(ledger.GateRefused):
            ledger.move(task, 'build', 'try', config)
        with self.assertRaises(ledger.GateRefused):
            ledger.move(task, 'prototype', 'try', config)
        approved = ledger.parse_task(REPO, issue(labels=['approved:grill']))
        with self.assertRaises(ledger.GateRefused):
            ledger.move(approved, 'merge-gate', 'skipping steps', config)
        self.assertEqual(self.calls('gh', 'issue', 'edit'), [])


class Approve(Dispatch):
    def test_approve_labels_comments_then_the_next_tick_starts_one_worker(self):
        self.seed(issue())
        self.run_cli('tick')
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Go, CSV only')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill', 'on:brother-vm'})
        edits = self.calls('gh', 'issue', 'edit')
        comments = self.calls('gh', 'issue', 'comment')
        self.assertIn('approved:grill', edits[-1])
        self.assertIn('> Go, CSV only', comments[-1][-1])
        self.assertEqual(len(self.starts()), 1)                          # only the grill thread so far

        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'start-worker'], done.stderr)
        self.assertEqual(self.labels(), {'step:build', 'approved:grill', 'on:brother-vm'})   # the machine was fixed at the thread's start
        self.assertEqual(self.started_names(), ['app-7-grill', 'app-7-build'])   # ADR 0024: the build starts the one implementor
        block = [c['body'] for c in self.db()['issues'][0]['comments'] if ledger.WORKERS_MARK in c['body']]
        self.assertIn('ctx_abc123def456', block[0])
        self.assertIn('"build"', block[0])

    def test_a_task_approved_with_no_thread_starts_one_worker_and_not_twice(self):
        self.seed(issue(labels=['approved:grill']))
        first = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(first)], ['move', 'start-worker'])
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])
        self.assertEqual(len(self.starts()), 1)

    def test_approve_of_a_gate_the_task_is_not_at_is_refused(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        done = self.run_cli('approve', f'{REPO}#7', 'merge', '--answer', 'Merge')
        self.assertEqual(done.returncode, 2)
        self.assertNotIn('approved:merge', self.labels())

    def test_ui_task_goes_through_the_prototype_steps_a_plain_one_skips(self):
        self.seed(issue(labels=['approved:grill'], extra=[ui_block()]))
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a.get('role') or a.get('to')) for a in self.actions(done)],
                         [('move', 'prototype'), ('start-worker', 'prototype')])


def worker(machine, step='build', n=1):
    return {'dispatch': f'ctx_{n:012x}', 'run': None, 'machine': machine, 'role': step, 'step': step}


def workers_comment(*refs):
    return {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': list(refs), 'artifacts': {}}) + '\n```',
            'url': 'https://x/issues/1#issuecomment-5'}


class Placement(Dispatch):
    def started(self, done):
        return [a for a in self.actions(done) if a['action'] == 'start-worker']

    def orca_machine(self):
        cmd = self.starts()[-1]
        return cmd[cmd.index('--on') + 1] if '--on' in cmd else 'local'

    def test_pinned_goes_to_the_mac_even_when_the_vm_has_more_room(self):
        self.seed(issue(labels=['approved:grill', 'pin']))
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'local')
        self.assertEqual(self.labels(), {'step:build', 'approved:grill', 'pin', 'on:local'})

    def test_pinned_waits_when_the_mac_is_held_and_never_spills(self):
        self.seed(issue(labels=['approved:grill', 'pin']))
        self.hold = 'local'
        done = self.run_cli('tick')
        self.assertEqual(self.started(done), [])
        self.assertEqual(self.calls('orca'), [])

    def test_sticky_machine_label_wins_over_headroom(self):
        self.seed(issue(step='build', labels=['approved:grill', 'on:local']))
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'local')

    def test_sticky_machine_held_waits_instead_of_moving(self):
        self.seed(issue(step='build', labels=['approved:grill', 'on:local']))
        self.hold = 'local'
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(self.calls('orca'), [])

    def test_more_headroom_wins_and_the_choice_is_written_at_the_first_build_start(self):
        # local runs 1 of 3 (headroom 2); the VM runs 1 of 6 (headroom 5)
        self.seed(issue(7, labels=['approved:grill']),
                  issue(8, step='build', labels=['approved:grill', 'on:local'], comments=[workers_comment(worker('local'))]),
                  issue(9, step='build', labels=['approved:grill', 'on:brother-vm'],
                        comments=[workers_comment(worker('brother-vm', n=2))]))
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'brother-vm')
        self.assertIn('on:brother-vm', self.labels(7))

    def test_a_full_vm_sends_new_work_to_the_mac_and_a_tie_goes_to_the_mac(self):
        refs = [worker('brother-vm', n=i) for i in range(4)]       # VM 4 of 6 -> headroom 2; Mac 0 of 3 -> headroom 3
        answer = {'body': 'Approved grill by owner on 2026-12-04:\n\n> Go', 'url': 'https://x/issues/8#issuecomment-1'}
        self.seed(issue(7, labels=['approved:grill']),
                  issue(8, step='build', labels=['approved:grill', 'on:brother-vm'], comments=[answer, workers_comment(*refs)]))
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'local')
        refs = [worker('brother-vm', n=i) for i in range(3)]       # VM 3 of 6 -> 3; Mac 3 -> tie
        self.seed(issue(7, labels=['approved:grill']),
                  issue(8, step='build', labels=['approved:grill', 'on:brother-vm'], comments=[answer, workers_comment(*refs)]))
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'local')

    def test_one_held_machine_sends_work_to_the_other(self):
        self.seed(issue(labels=['approved:grill']))
        self.hold = 'brother-vm'
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'local')

    def test_both_held_waits_then_starts_on_the_next_tick_with_room(self):
        self.seed(issue(labels=['approved:grill']))
        self.hold = 'local brother-vm'
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'wait'])
        self.assertEqual(self.calls('orca'), [])
        self.assertEqual(self.labels(), {'step:build', 'approved:grill'})
        self.hold = 'local'
        done = self.run_cli('tick')
        self.assertEqual(self.started(done)[0]['machine'], 'brother-vm')
        self.assertEqual([c[2] for c in self.calls('orca')], ['run-use', 'worker-start', 'worker-show'])   # its workspace, for the cap (sf#796)

    def test_vm_worker_is_started_on_the_vm_and_never_addresses_a_mac_item(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        cmd = self.calls('orca', 'orchestration', 'worker-start')[0]
        self.assertEqual(cmd[cmd.index('--on') + 1], 'brother-vm')
        self.assertNotIn('--item', cmd)
        spec = Path(cmd[cmd.index('--spec-file') + 1]).read_text()
        self.assertNotRegex(spec, r'--item|item #?\d')

    def test_a_vm_start_binds_the_run_on_the_mac_first(self):
        # sf#625: worker-start --on brother-vm was fenced on the Mac when GOD's chat had rebound bot:GOD to another Run
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        calls = [c for c in self.calls('orca') if c[2] in ('run-use', 'worker-start')]
        self.assertEqual([c[2] for c in calls], ['run-use', 'worker-start'])
        start = calls[1]
        self.assertEqual(start[start.index('--on') + 1], 'brother-vm')
        self.assertEqual(calls[0][calls[0].index('--id') + 1], start[start.index('--run') + 1])
        self.assertNotIn('--environment', calls[0])

    def fail_starts(self, *errors):
        db = self.db()
        db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}})['fail'] = {'worker-start': list(errors)}
        self.state_file.write_text(json.dumps(db))

    def test_a_fenced_start_binds_again_and_retries_once(self):
        self.seed(issue(labels=['approved:grill']))
        self.fail_starts('consumer_fenced: This caller coordinates Run run_70dcbeebc5c2, not run_9846c507a3d5')
        done = self.run_cli('tick')
        self.assertEqual(self.started(done)[0]['machine'], 'brother-vm', done.stderr)
        self.assertEqual([c[2] for c in self.calls('orca') if c[2] in ('run-use', 'worker-start')],
                         ['run-use', 'worker-start', 'run-use', 'worker-start'])

    def test_a_second_fence_is_not_retried_again(self):
        self.seed(issue(labels=['approved:grill']))
        self.fail_starts(*['consumer_fenced: This caller coordinates Run run_70dcbeebc5c2, not run_9846c507a3d5'] * 3)
        done = self.run_cli('tick')
        self.assertEqual(self.started(done), [])
        self.assertIn('consumer_fenced', done.stdout + done.stderr)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'worker-start')), 2)

    def test_other_orca_errors_are_not_retried(self):
        self.seed(issue(labels=['approved:grill']))
        self.fail_starts('worker_cannot_coordinate: no')
        done = self.run_cli('tick')
        self.assertEqual(self.started(done), [])
        self.assertEqual(len(self.calls('orca', 'orchestration', 'worker-start')), 1)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'run-use')), 1)

    def test_a_task_with_a_started_worker_already_counts_against_its_machine(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        db = self.db()
        block = next(c['body'] for c in db['issues'][0]['comments'] if ledger.WORKERS_MARK in c['body'])
        ref = json.loads(block.split('```json\n')[1].split('\n```')[0])['workers'][0]
        self.assertEqual(ref['machine'], 'brother-vm')


class Recovery(Dispatch):
    def test_deleting_state_gives_the_same_actions(self):
        for labels in ([], ['approved:grill']):
            self.seed(issue(labels=labels))
            first = self.run_cli('tick', home=self.root / 'a')
            calls_first = self.db()['calls']
            self.seed(issue(labels=labels))
            shutil.rmtree(self.root / 'a')
            second = self.run_cli('tick', home=self.root / 'b')
            self.assertEqual(self.actions(first), [{**a, 'file': a['file'].replace('/b/', '/a/')} if 'file' in a else a
                                                   for a in self.actions(second)])
            # the state folder is an argument of wt-cap (--state, sf#701), so it is the same folder under its other name
            self.assertEqual(calls_first, [[re.sub(r'/b(/|$)', r'/a\1', x) for x in c] for c in self.db()['calls']])

    def test_tick_after_losing_state_does_not_repeat_what_the_issue_records(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick', home=self.root / 'a')
        shutil.rmtree(self.root / 'a')
        again = self.run_cli('tick', home=self.root / 'a')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])
        self.assertEqual(len(self.starts()), 1)

def ui_block(session='screens'):
    """The workers block as code writes it for a task whose design session showed screens (dispatcher/ui.py); no label involved."""
    return {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [], 'artifacts': {'ui-session': session}}) + '\n```',
            'url': 'https://x/issues/7#issuecomment-54'}


def worker_block(*workers, machine='local', ui=False):
    refs = [{'dispatch': d, 'run': 'run_0123456789ab', 'machine': machine, 'role': r, 'step': st, 'sent': [st]} for d, r, st in workers]
    artifacts = {'pr': 'https://x/pull/9', **({'ui-session': 'screens'} if ui else {})}
    body = ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': refs, 'artifacts': artifacts}) + '\n```'
    return {'body': body, 'url': 'https://x/issues/7#issuecomment-55'}


class Resume(Dispatch):
    """ADR 0004, 0014, 0019: run-use before every send; warm, cold and small cases; a new chat; the primary thread always resumes."""
    PRIMARY, CHILD = 'ctx_abc123def456', 'ctx_abc123def457'

    def threads(self, primary=None, child=None, step='prototype', labels=('approved:grill', 'ui')):
        """A task at `step` with a primary thread (the grill) and a verifier worker, both known to the fake Orca."""
        self.seed(issue(step=step, labels=labels,
                        extra=[worker_block((self.PRIMARY, 'grill' if step in ('grill', 'prototype', 'prototype-gate') else 'build', 'grill'),
                                            (self.CHILD, 'prototype', 'x'), ui='ui' in labels)]))     # ADR 0024: from build on, the implementor
        db = self.db()
        base = {'state': 'ready', 'stage': 'input_accepted', 'runId': 'run_0123456789ab', 'terminal': 'term_1'}
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {
            self.PRIMARY: {**base, 'dispatchId': self.PRIMARY, 'liveness': 'live', **(primary or {})},
            self.CHILD: {**base, 'dispatchId': self.CHILD, 'liveness': 'live', **(child or {})}}}
        self.state_file.write_text(json.dumps(db))

    def orca_names(self):
        return [c[2] for c in self.calls('orca') if c[1] == 'orchestration']

    def test_run_use_precedes_send(self):
        self.threads(step='build', labels=['approved:grill'])
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'])
        names = self.orca_names()
        self.assertLess(names.index('run-use'), names.index('send'))
        run_use = self.calls('orca', 'orchestration', 'run-use')[0]
        self.assertEqual(run_use[run_use.index('--id') + 1], 'run_0123456789ab')
        send = self.calls('orca', 'orchestration', 'send')[0]
        self.assertIn(f'dispatch:{self.PRIMARY}', send)

    def test_a_tick_writing_its_old_copy_keeps_what_worker_done_recorded(self):
        # acceptance test 4 Dec 2026: the tick read the issue, the worker ran `dispatch worker-done` (PR and page), then the tick wrote
        # its copy of the block back and the PR and page were gone
        self.seed(issue(step='build', labels=['approved:grill'], extra=[worker_block((self.PRIMARY, 'build', 'build'))]),
                  prs={'2': {'head': 'a' * 40, 'files': ['a.py'], 'diff': ''}})
        old = ledger.parse_task(REPO, self.db()['issues'][0])
        page = self.built_page()
        self.reviewed()
        self.evidenced('2')
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '2', '--review-page', page)
        self.assertEqual(done.returncode, 0, done.stderr)
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'DISPATCH_NO_LOCAL_CI': '1', 'FAKE_STATE': str(self.state_file), 'FAKE_CALLER': 'chat-1'}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            ledger.record_sent(old, old.workers[0], 'merge-gate')
        finally:
            for k, v in saved.items():
                os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)
        now = ledger.parse_task(REPO, self.db()['issues'][0])
        self.assertEqual(now.artifacts.get('pr'), '2')
        self.assertEqual(now.artifacts.get('review-page'), page)
        self.assertTrue(now.workers[0].done)
        self.assertIn('merge-gate', now.workers[0].sent)

    def test_worker_done_without_machine_takes_the_tasks_machine(self):
        self.seed(issue(step='build', labels=['approved:grill', 'on:brother-vm'],
                        extra=[worker_block((self.PRIMARY, 'build', 'build'), machine='brother-vm')]),
                  prs={'2': {'head': 'a' * 40, 'files': ['a.py'], 'diff': ''}})
        self.reviewed()
        self.evidenced('2')
        self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '2', '--review-page', self.built_page())
        self.assertEqual(ledger.parse_task(REPO, self.db()['issues'][0]).artifacts.get('review-page-on'), 'brother-vm')

    def test_a_tick_with_no_orca_session_speaks_as_gods_bot(self):
        # acceptance test 4 Dec 2026: the launchd tick has no ORCA_AGENT_SESSION_ID or ORCA_TERMINAL_HANDLE, and Orca refused
        # every send and worker-start with no_active_sender_terminal
        saved = {k: os.environ.pop(k) for k in ('ORCA_AGENT_SESSION_ID', 'ORCA_TERMINAL_HANDLE') if k in os.environ}
        self.addCleanup(os.environ.update, saved)
        self.threads(step='build', labels=['approved:grill'])
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'], done.stderr)
        for name in ('run-use', 'send'):
            c = self.calls('orca', 'orchestration', name)[0]
            self.assertEqual(c[c.index('--from') + 1], 'bot:GOD')
        self.assertNotIn('--from', self.calls('orca', 'orchestration', 'worker-show')[0])

    def test_a_session_inside_orca_keeps_its_own_caller(self):
        if 'ORCA_AGENT_SESSION_ID' not in os.environ:
            os.environ['ORCA_AGENT_SESSION_ID'] = 'sess-1'
            self.addCleanup(os.environ.pop, 'ORCA_AGENT_SESSION_ID', None)
        self.threads(step='build', labels=['approved:grill'])
        self.run_cli('tick')
        self.assertNotIn('--from', self.calls('orca', 'orchestration', 'send')[0])

    def test_warmth_follows_the_handed_on_dispatch(self):
        # each message to a settled worker makes a follow-up dispatch; the old id reads settled, the newest one is live
        self.threads(step='build', labels=['approved:grill'],
                     primary={'liveness': 'unverifiable', 'stage': 'settled', 'state': 'succeeded', 'handedOnTo': 'ctx_abc123def999'})
        db = self.db()
        db['orca']['workers']['ctx_abc123def999'] = {'dispatchId': 'ctx_abc123def999', 'runId': 'run_0123456789ab', 'state': 'ready',
                                                      'stage': 'input_accepted', 'liveness': 'live', 'terminal': 'term_9'}
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'], done.stderr)
        self.assertEqual(self.calls('orca', 'orchestration', 'worker-start'), [])

    def test_a_vm_worker_is_reached_with_send_on_after_a_plain_run_use(self):
        # acceptance test 4 Dec 2026: run-use --environment and send --environment are both refused for a VM worker;
        # sf#625: the Mac's binding is still checked, so a plain run-use comes first
        self.seed(issue(step='build', labels=['approved:grill', 'on:brother-vm'],
                        extra=[worker_block((self.PRIMARY, 'build', 'grill'), machine='brother-vm')]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {self.PRIMARY: {
            'state': 'ready', 'stage': 'input_accepted', 'runId': 'run_0123456789ab', 'terminal': 'term_1',
            'dispatchId': self.PRIMARY, 'liveness': 'live'}}}
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'], done.stderr)
        run_use = self.calls('orca', 'orchestration', 'run-use')
        self.assertEqual(len(run_use), 1)
        self.assertNotIn('--environment', run_use[0])
        names = [c[2] for c in self.calls('orca') if c[2] in ('run-use', 'send')]
        self.assertEqual(names, ['run-use', 'send'])
        send = self.calls('orca', 'orchestration', 'send')[0]
        self.assertEqual(send[send.index('--on') + 1], 'brother-vm')
        self.assertEqual(send[send.index('--run') + 1], 'run_0123456789ab')
        self.assertNotIn('--environment', send)

    def test_a_new_chat_still_reaches_the_worker_in_the_dispatcher_run(self):
        self.threads(step='build', labels=['approved:grill'])
        first = self.run_cli('tick', caller='chat-1')
        self.assertEqual([a['action'] for a in self.actions(first)], ['resume-worker'], first.stderr)
        # a new GOD chat is a different caller bound to no Run, or to another one; the next step still gets through
        db = self.db()
        db['orca']['bound'] = {'chat-2': 'run_other000000'}
        for i in db['issues']:
            i['labels'] = [{'name': n} for n in ('step:prototype', 'approved:grill', 'ui')]
            for c in i['comments']:      # a UI task is one whose design session drew a prototype (dispatcher/ui.py), not a label
                if c['body'].startswith(ledger.WORKERS_MARK):
                    data = json.loads(c['body'].split('```json\n')[1].split('\n```')[0])
                    data['artifacts']['ui-session'] = 'prototype'
                    c['body'] = ledger.WORKERS_MARK + '\n```json\n' + json.dumps(data) + '\n```'
        self.state_file.write_text(json.dumps(db))
        second = self.run_cli('tick', caller='chat-2')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual([a['action'] for a in self.actions(second)], ['resume-worker'], second.stderr)
        self.assertEqual(self.db()['orca']['bound']['chat-2'], 'run_0123456789ab')

    def test_a_warm_worker_is_resumed(self):
        self.threads(child={'liveness': 'gone', 'finishedAt': time.time() - 10 * 60, 'contextTokens': 159000})
        done = self.run_cli('tick')
        # ADR 0024: the prototype step is the design session's; a stray prototype worker of the old flow gets nothing
        self.assertEqual([(a['action'], a['dispatch']) for a in self.actions(done)], [('resume-worker', self.PRIMARY)])
        self.assertEqual(self.starts(), [])

    def test_a_cold_design_session_is_resumed_not_replaced(self):
        # ADR 0024: the design session is resumed warm or cold; only one Orca says is gone is replaced
        self.threads(primary={'liveness': 'unverifiable', 'stage': 'settled', 'finishedAt': time.time() - 3 * 3600, 'contextTokens': 159000})
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a['dispatch']) for a in self.actions(done)], [('resume-worker', self.PRIMARY)])
        self.assertEqual(self.starts(), [])

    def test_a_cold_small_worker_is_resumed(self):
        self.threads(child={'liveness': 'gone', 'finishedAt': time.time() - 3 * 3600, 'contextTokens': 20000})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'])
        self.assertEqual(self.starts(), [])

    def test_a_primary_thread_orca_no_longer_knows_gets_a_fresh_session_that_replaces_it(self):
        # ADR 0019 (owner, 5 Dec 2026): a cold primary thread is resumed; only one Orca says is gone is replaced
        self.threads(step='build', labels=['approved:grill'], primary={'liveness': 'gone', 'finishedAt': time.time() - 9 * 3600, 'contextTokens': 159000})
        db = self.db()
        db['orca']['deleted'] = [self.PRIMARY]
        self.state_file.write_text(json.dumps(db))
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a.get('why')) for a in self.actions(done)], [('start-worker', 'cold')])
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])
        block = json.loads(next(c['body'] for c in self.db()['issues'][0]['comments'] if ledger.WORKERS_MARK in c['body']).split('```json\n')[1].split('\n```')[0])
        self.assertNotEqual(block['workers'][0]['dispatch'], self.PRIMARY)      # the new session is the primary thread
        self.assertEqual(block['workers'][0]['role'], 'build')

    def test_a_worker_told_about_the_step_is_not_messaged_again(self):
        self.threads(step='build', labels=['approved:grill'])
        self.run_cli('tick')
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 1)


class StuckPrompt(Dispatch):
    TRUST = 'Trust project folder?\n  /home/pi/work/app\n  1. Yes, trust\n  2. No, exit\n'

    def stuck(self, screen):
        self.seed(issue(labels=['approved:grill'], extra=[worker_block(('ctx_abc123def456', 'grill', 'grill'))]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {'term_1': screen}, 'workers': {'ctx_abc123def456': {
            'dispatchId': 'ctx_abc123def456', 'runId': 'run_0123456789ab', 'state': 'starting', 'stage': 'awaiting_agent',
            'liveness': 'live', 'terminal': 'term_1'}}}
        self.state_file.write_text(json.dumps(db))

    def test_trust_prompt_gives_one_ask_page_and_no_retry(self):
        self.stuck(self.TRUST)
        for _ in range(2):
            done = self.run_cli('tick')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual([a['action'] for a in self.actions(done) if a['task'] == f'{REPO}#7'], ['stuck'])     # #8 is the fix issue (#560)
        asks = [a for a in askpage.all_asks(self.home) if a['kind'] == 'stuck']
        self.assertEqual(len(asks), 1)
        self.assertIn('Trust project folder?', asks[0]['context'])
        self.assertEqual([o['label'] for o in asks[0]['options']][:1], ['Open session'])
        self.assertFalse((self.home / 'outbox').exists())
        self.assertEqual([n for n in self.started_names() if n.startswith('app-7')], [])
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill'})      # nothing moved on

    def test_not_ready_with_no_prompt_waits_without_an_ask(self):
        self.stuck('starting agent...\n')
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(askpage.all_asks(self.home), [])
        self.assertEqual(self.starts(), [])


class CriticHoles(Dispatch):
    """Critic of #529: ways past a gate, or a second worker, that the tracer tests above do not cover."""

    def test_an_approved_label_without_the_answer_comment_does_not_pass_the_gate(self):
        # any agent or a crash between approve's label and its comment leaves the label alone
        self.seed(issue(labels=['approved:grill'], answers=False))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['start-worker', 'wait'], done.stdout)
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill', 'on:brother-vm'})
        self.assertEqual(self.started_names(), ['app-7-grill'])     # the grill thread only; no build

    def test_an_approval_from_before_the_task_reached_the_gate_does_not_pass_it(self):
        # round 1 was approved; the task came back to the gate (rework, a hand edit): the old approval is not this round's
        old = {'body': 'Approved grill by owner on 2026-12-01:\n\n> Go', 'url': 'https://x/issues/7#issuecomment-1'}
        back = {'body': 'dispatch: build -> grill: sent back', 'url': 'https://x/issues/7#issuecomment-2'}
        self.seed(issue(labels=['approved:grill'], comments=[old, back]))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['start-worker', 'wait'], done.stdout)
        self.assertEqual(self.started_names(), ['app-7-grill'])     # the grill thread only; no build

    def test_approve_then_tick_still_passes(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Go')
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'start-worker'], done.stdout + done.stderr)   # ADR 0024

    def test_a_failed_ledger_write_after_worker_start_does_not_start_a_second_worker(self):
        # orca started the worker, then gh failed to record it: the next tick must not run worker-start again
        self.seed(issue(step='build', labels=['approved:grill']))
        db = self.db()
        db['fail_api_patch_and_new_block'] = True
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        db = self.db()
        db.pop('fail_api_patch_and_new_block')
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        self.assertLessEqual(len(self.calls('orca', 'orchestration', 'worker-start')), 1)

    def test_a_bad_workers_block_on_one_issue_does_not_stop_the_others(self):
        bad = {'body': ledger.WORKERS_MARK + '\n```json\n{not json\n```', 'url': 'https://x/issues/8#issuecomment-9'}
        self.seed(issue(number=8, comments=[bad]), issue(number=9))
        done = self.run_cli('tick')
        self.assertIn(f'{REPO}#9', [a['task'] for a in self.actions(done)], done.stderr[-400:])


class Config(unittest.TestCase):
    def good(self):
        import yaml
        return yaml.safe_load((ROOT / 'dispatcher.yaml').read_text())

    def test_shipped_yaml_is_valid(self):
        self.assertEqual(len(steps.parse(self.good()).steps), 6)

    def test_dangling_next_names_the_closest_step(self):
        data = self.good()
        data['steps'][3]['next'] = 'verfy'
        with self.assertRaisesRegex(steps.ConfigError, 'did you mean "verify"'):
            steps.parse(data)

    def test_gate_outside_the_three_and_gate_with_a_role_are_refused(self):
        data = self.good()
        data['steps'][0]['gate'] = 'build'
        data['steps'][0]['role'] = 'x'
        with self.assertRaisesRegex(steps.ConfigError, 'needs a gate from.*no role'):
            steps.parse(data)

    def test_unknown_requires_and_duplicate_step_are_refused(self):
        data = self.good()
        data['steps'][3]['requires'] = ['vibes']
        data['steps'].append(dict(data['steps'][0]))
        with self.assertRaisesRegex(steps.ConfigError, 'duplicate step "grill".*requires "vibes"'):
            steps.parse(data)

    def test_design_and_implementor_run_opus_medium(self):
        config = steps.parse(self.good())        # owner, 5 Dec 2026 (ADR 0024)
        self.assertEqual((config.worker.agent, config.worker.model, config.worker.effort), ('pi', 'anthropic/claude-opus-5-5', 'medium'))
        self.assertEqual(config.worker_for('build'), config.worker)
        self.assertEqual(config.worker_for('grill'), config.worker)
        self.assertEqual(config.worker_for('retro'), config.worker)     # ADR 0046 froze the retro; its Sonnet role left the yaml
        bare = steps.parse({**self.good(), 'worker': None})
        self.assertEqual((bare.worker.agent, bare.worker.effort), ('pi', 'medium'))

    def test_effort_without_a_model_and_unknown_worker_keys_are_refused(self):
        data = self.good()
        data['worker'] = {'agent': 'pi', 'model': None, 'effort': 'medium'}
        with self.assertRaisesRegex(steps.ConfigError, 'effort without a model'):
            steps.parse(data)
        data['worker'] = {'agent': 'pi', 'modle': 'x'}
        with self.assertRaisesRegex(steps.ConfigError, 'unknown key "modle"'):
            steps.parse(data)

class WorkerLaunch(Dispatch):
    def test_worker_start_carries_agent_model_effort_and_run(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        call = self.starts()[0]
        for flag, value in (('--agent', 'pi'), ('--model', 'anthropic/claude-opus-5-5'), ('--effort', 'medium'), ('--run', 'run_9846c507a3d5')):
            self.assertEqual(call[call.index(flag) + 1], value, call)


class Doctor(Dispatch):
    def test_doctor_names_its_interpreter(self):
        self.seed()
        done = self.run_cli("doctor")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f'python: {sys.executable}', done.stdout)

    def test_doctor_fails_when_yaml_cannot_load(self):
        from dispatcher import doctor
        import unittest.mock as mock
        real = doctor.importlib.import_module
        def broken(name):
            if name == 'yaml':
                raise ImportError('no yaml')
            return real(name)
        with mock.patch.object(doctor.importlib, 'import_module', broken):
            code, text = doctor.report()
        self.assertEqual(code, 1)
        self.assertIn('cannot load yaml', text)


if __name__ == '__main__':
    unittest.main()
