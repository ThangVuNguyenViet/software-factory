"""sf#897 (ADR 0045, docs/vm-session-run-design.md): the dispatcher records and binds only its own Run, never the Run number another
machine's Orca reports, and heals a refused Run once from the Mac's own record of the worker.

The case it comes from (7 Dec 2026): carehub#1270's design session ran on brother-vm; its record had no Run, so the tick took the Run
brother-vm's Orca reports (run_b8dc5ffe829e, brother-vm's own copy) and `run-use` on the Mac failed with run_not_found every tick.
carehub#1279 to #1285 were filed `--settled` by a design session on brother-vm and recorded machine local with that same number.
The records below are those issues' real blocks from before the hand repair (tests/fixtures/sf897). Driven through bin/dispatch with
the fake gh and Orca of test_dispatch_tracer; in the fake, the Mac's Orca knows only the dispatcher Run."""

import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from tests.test_dispatch_tracer import REPO, Dispatch, issue
from dispatcher import ledger, workers

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'sf897'
DISPATCHER_RUN = 'run_9846c507a3d5'      # dispatcher.yaml machines.<m>.run, the same for every machine
VM_OWN_RUN = 'run_b8dc5ffe829e'          # brother-vm's own copy of it, which the Mac's Orca does not know
DESIGN_1270 = 'ctx_de7bc6786709'
DESIGN_1279 = 'ctx_c60001b9cce5'


def record(name):
    """A carehub issue's dispatch:workers block from the fixtures, as the issue comment it was."""
    data = json.loads((FIXTURES / name).read_text())
    return {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps(data) + '\n```', 'url': 'https://x/issues/7#issuecomment-71'}


class OwnRun(Dispatch):
    def orca(self, **o):
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {}, 'runs': [DISPATCHER_RUN], **o}
        self.state_file.write_text(json.dumps(db))

    def workers_block(self, number=7):
        body = next(c['body'] for i in self.db()['issues'] if i['number'] == number for c in i['comments'] if ledger.WORKERS_MARK in c['body'])
        return json.loads(body.split('```json\n')[1].split('\n```')[0])['workers']

    def run_uses(self):
        return [c[c.index('--id') + 1] for c in self.calls('orca', 'orchestration', 'run-use')]

    def sends(self):
        return self.calls('orca', 'orchestration', 'send')

    def hosts(self, **names):
        """Name the host of each machine in the test's dispatcher.yaml (machines.<m>.host)."""
        data = yaml.safe_load(self.config.read_text())
        for machine, host in names.items():
            data['machines'][machine.replace('_', '-')]['host'] = host
        self.config.write_text(yaml.safe_dump(data))

    # Path 1: carehub#1270, a VM design session recorded with no Run, at its prototype step

    def test_a_vm_session_with_no_run_on_file_is_resumed_through_the_dispatcher_run_never_the_vms_own(self):
        self.seed(issue(step='prototype', labels=['approved:grill'], body='Fix the pricing page notes.',
                        extra=[record('carehub-1270-before.json')]))
        self.orca(vm_workers={DESIGN_1270: {'dispatchId': DESIGN_1270, 'runId': VM_OWN_RUN, 'state': 'ready', 'stage': 'settled',
                                            'liveness': 'unverifiable', 'coordinatedFrom': 'MacBook Pro'}},
                  workers={DESIGN_1270: {'dispatchId': DESIGN_1270, 'runId': DISPATCHER_RUN, 'state': 'ready', 'stage': 'server_record',
                                         'server': 'brother-vm'}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertNotIn(VM_OWN_RUN, self.run_uses())
        self.assertEqual(self.run_uses(), [DISPATCHER_RUN])
        send = self.sends()[0]
        self.assertEqual((send[send.index('--on') + 1], send[send.index('--run') + 1]), ('brother-vm', DISPATCHER_RUN))
        self.assertNotIn('error', [a['action'] for a in self.actions(done)])

    # Heal: carehub#1279, a record with the VM's own Run and machine local

    def test_a_refused_run_is_healed_once_from_the_macs_record_and_the_corrected_record_is_written(self):
        self.seed(issue(step='prototype', labels=['approved:grill'], body='Scout reads the site.',
                        extra=[record('carehub-1279-before.json')]))
        self.orca(workers={DESIGN_1279: {'dispatchId': DESIGN_1279, 'runId': DISPATCHER_RUN, 'state': 'ready', 'stage': 'server_record',
                                         'server': 'brother-vm'}})
        issues_before = len(self.db()['issues'])
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(self.run_uses(), [VM_OWN_RUN, DISPATCHER_RUN])
        self.assertEqual(len(self.sends()), 1)
        send = self.sends()[0]
        self.assertEqual((send[send.index('--on') + 1], send[send.index('--run') + 1]), ('brother-vm', DISPATCHER_RUN))
        ref = next(w for w in self.workers_block() if w['dispatch'] == DESIGN_1279)
        self.assertEqual((ref['run'], ref['machine']), (DISPATCHER_RUN, 'brother-vm'))
        self.assertEqual(len(self.db()['issues']), issues_before)       # no fix issue

    def test_the_next_message_after_a_heal_binds_the_right_run_at_once(self):
        self.test_a_refused_run_is_healed_once_from_the_macs_record_and_the_corrected_record_is_written()
        db = self.db()
        db['calls'] = []
        self.state_file.write_text(json.dumps(db))
        self.run_cli('route', 'Let the seller skip the scout', '--repo', REPO, '--to', '7', '--why', 'same flow', '--from', 'GOD chat')
        self.assertEqual(self.run_uses(), [DISPATCHER_RUN])

    def test_a_second_refusal_after_the_heal_raises(self):
        self.seed(issue(step='prototype', labels=['approved:grill'], body='Scout reads the site.',
                        extra=[record('carehub-1279-before.json')]))
        self.orca(runs=[], workers={DESIGN_1279: {'dispatchId': DESIGN_1279, 'runId': DISPATCHER_RUN, 'state': 'ready',
                                                  'stage': 'server_record', 'server': 'brother-vm'}})
        done = self.run_cli('tick')
        self.assertEqual(self.run_uses(), [VM_OWN_RUN, DISPATCHER_RUN])     # one heal per bind (owner, Q4: "Keep the line")
        self.assertEqual(self.sends(), [])
        errors = [a for a in self.actions(done) if a['action'] == 'error']
        self.assertEqual(len(errors), 1, done.stdout)
        self.assertIn('run_not_found', errors[0]['why'])

    def test_a_worker_the_mac_does_not_know_is_not_healed_and_keeps_its_run_not_found_for_the_gone_rule(self):
        # ADR 0045, Q3 A: the heal comes before the gone-worker rule (ADR 0041), which reads this run_not_found as a gone worker.
        # A VM session its VM still shows, with the VM's own Run on file, that the Mac's Orca has no record of.
        block = record('carehub-1279-before.json')
        block['body'] = block['body'].replace('"machine": "local"', '"machine": "brother-vm"')
        self.seed(issue(step='prototype', labels=['approved:grill'], body='Scout reads the site.', extra=[block]))
        self.orca(mac_unknown=[DESIGN_1279], vm_workers={DESIGN_1279: {'dispatchId': DESIGN_1279, 'runId': VM_OWN_RUN, 'state': 'ready',
                                                                       'stage': 'settled', 'liveness': 'unverifiable'}})
        done = self.run_cli('tick')
        self.assertEqual(self.run_uses(), [VM_OWN_RUN])
        self.assertEqual(self.sends(), [])
        errors = [a for a in self.actions(done) if a['action'] == 'error']
        self.assertEqual(len(errors), 1, done.stdout)
        self.assertIn(f'run-use --id {VM_OWN_RUN}: run_not_found', errors[0]['why'])

    # Path 2: `file-change --settled` from a design session

    def test_settled_on_the_mac_records_the_workers_real_machine_and_the_dispatcher_run(self):
        self.hosts(local=socket.gethostname().split('.')[0], brother_vm='some-other-host')
        self.seed()
        self.orca(workers={DESIGN_1279: {'dispatchId': DESIGN_1279, 'runId': DISPATCHER_RUN, 'state': 'ready', 'stage': 'server_record',
                                         'server': 'brother-vm'}},
                  vm_workers={DESIGN_1279: {'dispatchId': DESIGN_1279, 'runId': VM_OWN_RUN, 'state': 'ready', 'stage': 'settled'}})
        done = self.run_cli('file-change', 'Scout reads the site', '--repo', REPO, '--from', DESIGN_1279, '--settled',
                            '--decided', 'Approved in the onboarding design session (owner)')
        self.assertEqual(done.returncode, 0, done.stderr)
        child = max(self.db()['issues'], key=lambda i: i['number'])
        ref = next(w for w in self.workers_block(child['number']) if w['dispatch'] == DESIGN_1279)
        self.assertEqual((ref['machine'], ref['run']), ('brother-vm', DISPATCHER_RUN))

    def test_settled_on_a_vm_records_that_vm_and_the_dispatcher_run_never_its_own_number(self):
        self.hosts(local='some-mac', brother_vm=socket.gethostname().split('.')[0])
        self.seed()
        self.orca(workers={DESIGN_1279: {'dispatchId': DESIGN_1279, 'runId': VM_OWN_RUN, 'state': 'ready', 'stage': 'settled'}})
        done = self.run_cli('file-change', 'Scout reads the site', '--repo', REPO, '--from', DESIGN_1279, '--settled',
                            '--decided', 'Approved in the onboarding design session (owner)')
        self.assertEqual(done.returncode, 0, done.stderr)
        child = max(self.db()['issues'], key=lambda i: i['number'])
        ref = next(w for w in self.workers_block(child['number']) if w['dispatch'] == DESIGN_1279)
        self.assertEqual((ref['machine'], ref['run']), ('brother-vm', DISPATCHER_RUN))


if __name__ == '__main__':
    unittest.main()
