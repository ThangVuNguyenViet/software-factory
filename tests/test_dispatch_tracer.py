"""#513: one issue through the grill gate to a started worker, driven through bin/dispatch with fake `gh` and `orca` on PATH (the
pattern of tests/test_merge_queue.py and libexec/gh-shim). The fakes record every call; tests check labels, cards and command lines."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, steps  # noqa: E402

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
    out = json.dumps(db['issues'])
elif args[:2] == ['issue', 'edit']:
    i = issue(args[2])
    names = [l['name'] for l in i['labels']]
    names = [n for n in names if n not in flags('--remove-label')] + flags('--add-label')
    i['labels'] = [{'name': n} for n in dict.fromkeys(names)]
elif args[:2] == ['issue', 'comment']:
    i = issue(args[2])
    if db.get('fail_api_patch_and_new_block') and 'ctx_' in (flag('--body') or ''):
        sys.stderr.write('HTTP 502'); sys.exit(1)
    cid = len(i['comments']) + 100
    i['comments'].append({'body': flag('--body'), 'url': f'https://x/issues/{i["number"]}#issuecomment-{cid}'})
    out = i['comments'][-1]['url'] + '\n'
elif args[:1] == ['label']:
    pass
elif args[:2] == ['issue', 'close']:
    issue(args[2])['closed'] = True
elif args[:2] == ['pr', 'view']:
    pr = db['prs'][args[2]]
    out = json.dumps({'headRefOid': pr['head'], 'files': [{'path': p} for p in pr['files']]})
elif args[:2] == ['pr', 'diff']:
    out = db['prs'][args[2]]['diff']
elif args[:2] == ['pr', 'merge']:
    pass
elif args[:3] == ['api', '-X', 'PATCH']:
    if db.get('fail_api_patch_and_new_block') and 'ctx_' in args[5]:
        sys.stderr.write('HTTP 502'); sys.exit(1)
    cid = int(args[3].rsplit('/', 1)[1])
    for i in db['issues']:
        for c in i['comments']:
            if c['url'].endswith(f'issuecomment-{cid}'):
                c['body'] = args[5][len('body='):]
else:
    sys.stderr.write('fake gh: unhandled ' + ' '.join(args)); sys.exit(1)
json.dump(db, open(state, 'w'))
sys.stdout.write(out)
'''
FAKE_ORCA = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
db['calls'].append(['orca'] + sys.argv[1:])
json.dump(db, open(state, 'w'))
print(json.dumps({'dispatch': {'id': 'ctx_abc123def456'}, 'run': {'id': 'run_0123456789ab'}}))
'''
FAKE_TOOL = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ['FAKE_STATE']
db = json.load(open(state))
db['calls'].append([os.path.basename(sys.argv[0])] + sys.argv[1:])
json.dump(db, open(state, 'w'))
'''


FAKE_GATE = '''if case " $HOLD_TARGETS " in *" $1 "*) true;; *) false;; esac; then echo "HOLD target=$1"; exit 1; fi
echo "ALLOW target=$1"
'''


def issue(number=7, step='grill', labels=(), title='Add the export button', body='Export the table as CSV.', comments=(),
          answers=True):
    """An issue; each approved:<gate> label gets its answer comment (as bin/dispatch approve writes it) unless answers=False
    or the comments are given."""
    names = [f'step:{step}', *labels]
    if answers and not comments:
        comments = [{'body': f'Approved {l[9:]} by owner on 2026-12-04:\n\n> Go', 'url': f'https://x/issues/{number}#issuecomment-{k}'}
                    for k, l in enumerate(labels) if l.startswith('approved:')]
    return {'number': number, 'title': title, 'body': body, 'labels': [{'name': n} for n in names], 'comments': list(comments)}


class Dispatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name, text in (('gh', FAKE_GH), ('orca', FAKE_ORCA), ('rsync', FAKE_TOOL), ('ship', FAKE_TOOL)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.state_file = self.root / 'gh.json'
        (self.root / 'gate.sh').write_text(FAKE_GATE)
        self.hold = ''      # machines the fake spawn gate holds
        self.home = self.root / 'god'
        self.config = self.root / 'dispatcher.yaml'
        shutil.copy(ROOT / 'dispatcher.yaml', self.config)
        text = self.config.read_text().replace('ThangVuNguyenViet/software-factory', REPO)
        self.config.write_text(text)

    def seed(self, *issues, prs=None):
        self.state_file.write_text(json.dumps({'issues': list(issues), 'calls': [], 'prs': prs or {}}))

    def db(self):
        return json.loads(self.state_file.read_text())

    def labels(self, number=7):
        return {l['name'] for i in self.db()['issues'] if i['number'] == number for l in i['labels']}

    def calls(self, tool, *prefix):
        return [c for c in self.db()['calls'] if c[0] == tool and c[1:1 + len(prefix)] == list(prefix)]

    def run_cli(self, *args, home=None):
        env = {**os.environ, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file),
               'DISPATCH_SHIP': str(self.bin / 'ship'), 'GOD_STATE_DIR': str(self.root / 'godstate'),
               'REVIEW_STAGING': str(self.root / 'review-staging'),
               'GOD_SPAWN_GATE': str(self.root / 'gate.sh'), 'HOLD_TARGETS': self.hold}
        done = subprocess.run([sys.executable, str(ROOT / 'bin' / 'dispatch'), '--config', str(self.config),
                               '--state', str(home or self.home), *args], capture_output=True, text=True, env=env, check=False)
        return done

    def actions(self, done):
        return [json.loads(l) for l in done.stdout.splitlines()]


class GateRefusal(Dispatch):
    def test_grill_posts_one_card_and_never_reaches_build(self):
        self.seed(issue())
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['post-card'])
        card = json.loads(next((self.home / 'outbox').glob('*.json')).read_text())
        self.assertEqual(card['task'], f'{REPO}#7')
        self.assertTrue(card['asks'][0]['question'].endswith('?'))
        self.assertEqual(self.labels(), {'step:grill'})
        self.assertEqual(self.calls('orca'), [])

    def test_step_build_set_by_hand_is_put_back_at_the_grill(self):
        self.seed(issue(step='build'))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['revert', 'post-card'])
        self.assertEqual(self.labels(), {'step:grill'})
        self.assertEqual(self.calls('orca'), [])

    def test_ui_task_at_build_without_prototype_approval_goes_back_to_the_first_unapproved_gate(self):
        self.seed(issue(step='build', labels=['ui', 'approved:grill']))
        done = self.run_cli('tick')
        self.assertEqual(self.actions(done)[0]['to'], 'prototype-gate')
        self.assertEqual(self.calls('orca'), [])

    def test_two_step_labels_wait(self):
        self.seed(issue(labels=['step:build']))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'])
        self.assertEqual(self.calls('orca'), [])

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
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill'})
        edits = self.calls('gh', 'issue', 'edit')
        comments = self.calls('gh', 'issue', 'comment')
        self.assertIn('approved:grill', edits[-1])
        self.assertIn('> Go, CSV only', comments[-1][-1])
        self.assertEqual(self.calls('orca'), [])

        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'start-worker'], done.stderr)
        self.assertEqual(self.labels(), {'step:build', 'approved:grill', 'on:brother-vm'})
        orca = self.calls('orca')
        self.assertEqual(len(orca), 1)
        self.assertEqual(orca[0][1:3], ['orchestration', 'worker-start'])
        self.assertIn('--agent', orca[0])
        block = [c['body'] for c in self.db()['issues'][0]['comments'] if ledger.WORKERS_MARK in c['body']]
        self.assertIn('ctx_abc123def456', block[0])

    def test_a_started_worker_is_not_started_twice(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])
        self.assertEqual(len(self.calls('orca')), 1)

    def test_approve_of_a_gate_the_task_is_not_at_is_refused(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        done = self.run_cli('approve', f'{REPO}#7', 'merge', '--answer', 'Merge')
        self.assertEqual(done.returncode, 2)
        self.assertNotIn('approved:merge', self.labels())

    def test_ui_task_goes_through_the_prototype_steps_a_plain_one_skips(self):
        self.seed(issue(labels=['ui', 'approved:grill']))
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
        cmd = self.calls('orca')[-1]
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
        self.seed(issue(7, labels=['approved:grill']),
                  issue(8, step='build', labels=['approved:grill', 'on:brother-vm'], comments=[workers_comment(*refs)]))
        self.run_cli('tick')
        self.assertEqual(self.orca_machine(), 'local')
        refs = [worker('brother-vm', n=i) for i in range(3)]       # VM 3 of 6 -> 3; Mac 3 -> tie
        self.seed(issue(7, labels=['approved:grill']),
                  issue(8, step='build', labels=['approved:grill', 'on:brother-vm'], comments=[workers_comment(*refs)]))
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
        self.assertEqual(len(self.calls('orca')), 1)

    def test_vm_worker_is_started_on_the_vm_and_never_addresses_a_mac_item(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        cmd = self.calls('orca')[0]
        self.assertEqual(cmd[cmd.index('--on') + 1], 'brother-vm')
        self.assertNotIn('--item', cmd)
        spec = Path(cmd[cmd.index('--spec-file') + 1]).read_text()
        self.assertNotRegex(spec, r'--item|item #?\d')

    def test_a_task_with_a_started_worker_already_counts_against_its_machine(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick')
        db = self.db()
        ref = json.loads(db['issues'][0]['comments'][-1]['body'].split('```json\n')[1].split('\n```')[0])['workers'][0]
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
            self.assertEqual(calls_first, [[x.replace('/b/', '/a/') for x in c] for c in self.db()['calls']])

    def test_tick_after_losing_state_does_not_repeat_what_the_issue_records(self):
        self.seed(issue(labels=['approved:grill']))
        self.run_cli('tick', home=self.root / 'a')
        shutil.rmtree(self.root / 'a')
        again = self.run_cli('tick', home=self.root / 'a')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'])
        self.assertEqual(len(self.calls('orca')), 1)


class CriticHoles(Dispatch):
    """Critic of #529: ways past a gate, or a second worker, that the tracer tests above do not cover."""

    def test_an_approved_label_without_the_answer_comment_does_not_pass_the_gate(self):
        # any agent or a crash between approve's label and its comment leaves the label alone
        self.seed(issue(labels=['approved:grill'], answers=False))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['post-card'], done.stdout)
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill'})
        self.assertEqual(self.calls('orca'), [])

    def test_an_approval_from_before_the_task_reached_the_gate_does_not_pass_it(self):
        # round 1 was approved; the task came back to the gate (rework, a hand edit): the old approval is not this round's
        old = {'body': 'Approved grill by owner on 2026-12-01:\n\n> Go', 'url': 'https://x/issues/7#issuecomment-1'}
        back = {'body': 'dispatch: build -> grill: sent back', 'url': 'https://x/issues/7#issuecomment-2'}
        self.seed(issue(labels=['approved:grill'], comments=[old, back]))
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['post-card'], done.stdout)
        self.assertEqual(self.calls('orca'), [])

    def test_approve_then_tick_still_passes(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Go')
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['move', 'start-worker'], done.stdout + done.stderr)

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


if __name__ == '__main__':
    unittest.main()
