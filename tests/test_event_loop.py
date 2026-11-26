"""The sf-matt-pocock and sf-matt-ticket loops wake on Pane's daemon events, not a timer (pane/events.py, sf event-driven loop).

Each event starts its step; an event handled once is never handled again, across a restart too; with no event the fallback
heartbeat fires; loop_limit 6 still ends the loop. The last class replays a real batch (tests/fixtures/event_loop, taken from this
Mac's Pane journal and `runpane profiles runs` on 2026-11-26) under the old 20-second poll and under the event loop, and counts the
reads of the runs each makes while the batch is idle."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import events

STEP = ROOT / 'pane' / 'steps' / 'matt-batch'
FIXTURE = ROOT / 'tests' / 'fixtures' / 'event_loop' / 'batch-261125-2249.json'
EPOCH = 'ep-1'

# runpane for the launch step: `watch` hands out the queued events after the cursor (as the daemon does), `profiles runs` lists
# the runs (a run in state['end_on_read'] ends when it is read after its event), and every call is logged.
FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    path = os.environ['FAKE_STATE']
    state = json.load(open(path))
    argv = sys.argv[1:]
    args = [a for a in argv if a != '--json']
    state['calls'].append(args)
    def save():
        json.dump(state, open(path, 'w'))
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    if args[:1] == ['watch']:
        since, epoch = int(opt('--since', '0')), opt('--epoch', '')
        kinds = (opt('--kinds') or '').split(',')
        panes = [argv[i + 1] for i, a in enumerate(argv) if a == '--pane']
        if epoch != state['epoch']:
            print(json.dumps({'kind': '_reset', 'reason': 'epoch-changed', 'epoch': state['epoch'], 'generation': state['gen']}))
            if '--until-event' not in argv:
                save(); sys.exit(0)
        found = [e for e in state['events'] if e['gen'] > since and e['kind'] in kinds and (not panes or e.get('paneId') in panes)]
        if found and '--until-event' in argv:
            event = found[0]
            state['delivered'].append(event['gen'])
            for ref in event.get('ends', []):
                state['ended'].append(ref)
            print(json.dumps({**event, 'epoch': state['epoch']}))
            save(); sys.exit(0)
        if '--until-event' in argv:
            state['timeouts'] += 1
            for ref in state.get('end_on_timeout', []):
                state['ended'].append(ref)
            state['end_on_timeout'] = []
            print(json.dumps({'kind': '_timeout', 'timeoutMs': 1}))
            save(); sys.exit(124)
        save(); sys.exit(0)
    if args[:2] == ['profiles', 'runs']:
        for run in state['runs']:
            if run['ref'] in state['ended']:
                run['state'] = 'ended'
        save()
        print(json.dumps({'ok': True, 'runs': state['runs']}))
    elif args[:2] == ['profiles', 'launch']:
        prompt = args[args.index('--prompt') + 1]
        ref = prompt.split('Member: ')[1].split()[0]  # the brief ends with the worker-contract pointer (#389)
        n = len(state['runs']) + 1
        run = {'id': f'run-{n}', 'paneId': f'pane-{ref}', 'prompt': prompt, 'state': 'running', 'profile': args[2], 'ref': ref,
               'history': [], 'updatedAt': '2026-11-26T00:00:00Z'}
        state['runs'].append(run)
        save()
        print(json.dumps({'ok': True, 'run': run}))
    elif args[:2] == ['sessions', 'associate']:
        print(json.dumps({'ok': True}))
    elif args[:2] == ['panels', 'submit']:
        state['sent'].append({'panel': opt('--panel'), 'text': opt('--text')})
        save()
        print(json.dumps({'ok': True}))
    elif args[:2] == ['panels', 'list']:
        print(json.dumps({'ok': True, 'panels': [{'id': 'tab-' + opt('--pane', ''), 'agentType': 'pi', 'running': True}]}))
    else:
        sys.exit(f'fake runpane: {args}')
""")


class Unit(unittest.TestCase):
    """pane/events.py with a scripted wait: the dispatcher alone."""

    def dispatcher(self, script, cursor=None, routes=None):
        cursor = cursor or events.Cursor()
        cursor.epoch = cursor.epoch or EPOCH
        handled, beats = [], []
        queue = list(script)
        routes = routes or {k: (lambda e, k=k: handled.append((k, e['gen']))) for k in ('pr.merged', 'agent.report')}
        d = events.Dispatcher(cursor, routes, wait=lambda: queue.pop(0), heartbeat=beats.append)
        return d, handled, beats, cursor

    def test_each_event_starts_its_own_step(self):
        d, handled, beats, _ = self.dispatcher([{'gen': 5, 'kind': 'pr.merged'}, {'gen': 6, 'kind': 'agent.report'}])
        d.once()
        d.once()
        self.assertEqual(handled, [('pr.merged', 5), ('agent.report', 6)])
        self.assertEqual(beats, [])

    def test_a_duplicate_event_is_handled_once(self):
        d, handled, _, _ = self.dispatcher([{'gen': 5, 'kind': 'pr.merged'}] * 3)
        for _ in range(3):
            d.once()
        self.assertEqual(handled, [('pr.merged', 5)])
        self.assertEqual(d.counts['duplicates'], 2)

    def test_the_cursor_survives_a_restart_and_no_event_is_handled_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'cursor.json'
            first, handled, _, cursor = self.dispatcher([{'gen': 7, 'kind': 'pr.merged', 'epoch': EPOCH}], events.Cursor(path))
            first.once()
            self.assertEqual((cursor.epoch, cursor.gen), (EPOCH, 7))
            again, handled2, _, cursor2 = self.dispatcher([{'gen': 7, 'kind': 'pr.merged', 'epoch': EPOCH}], events.Cursor(path))
            self.assertEqual(cursor2.gen, 7, 'the restarted loop reads on from gen 7')
            again.once()
            self.assertEqual((handled, handled2), ([('pr.merged', 7)], []))

    def test_no_event_and_the_heartbeat_fires(self):
        d, handled, beats, _ = self.dispatcher([{'kind': '_timeout'}])
        d.once()
        self.assertEqual((handled, beats, d.counts['heartbeats']), ([], ['timeout'], 1))

    def test_a_reset_journal_moves_the_cursor_and_runs_the_heartbeat(self):
        cursor = events.Cursor(epoch='old', gen=900)
        reset = [{'kind': '_reset', 'reason': 'epoch-changed', 'epoch': 'new', 'generation': 40}, {'kind': '_timeout'}]

        def fake_call(binary, args, timeout):
            return 0, [reset.pop(0)], ''

        real, events.call = events.call, fake_call
        try:
            woke = events.wait_one('runpane', cursor, ('pr.merged',), timeout=1)
        finally:
            events.call = real
        self.assertEqual(woke['kind'], '_reset')
        self.assertEqual((cursor.epoch, cursor.gen), ('new', 39))

    def test_wait_one_asks_the_daemon_from_the_cursor_for_the_kinds_and_panes(self):
        seen = []

        def fake_call(binary, args, timeout):
            seen.append(args)
            return 0, [{'gen': 12, 'kind': 'pr.checks', 'checks': 'failed'}], ''

        real, events.call = events.call, fake_call
        try:
            woke = events.wait_one('runpane', events.Cursor(epoch=EPOCH, gen=11), ('pr.checks',), panes=['p1'], timeout=5)
        finally:
            events.call = real
        self.assertEqual(woke['gen'], 12)
        args = seen[0]
        self.assertIn('--until-event', args)
        self.assertEqual(args[args.index('--since') + 1], '11')
        self.assertEqual(args[args.index('--epoch') + 1], EPOCH)
        self.assertEqual(args[args.index('--pane') + 1], 'p1')
        self.assertNotIn('--as', args, 'an anonymous cursor: never takes over an orchestrator named watch')


class Launch(unittest.TestCase):
    """matt-batch launch end to end, its watch and runs given by a fake runpane."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        self.state_path = self.root / 'state.json'
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        self.session = self.root / 'session'

    def run_launch(self, members, events_=(), end_on_timeout=(), heartbeat='0.01'):
        entry = {'id': 'entry-run', 'paneId': 'entry', 'prompt': 'Build #401', 'state': 'running', 'profile': 'sf-matt-pocock',
                 'ref': 'entry', 'repoId': 4, 'sessionId': 's-1', 'history': [], 'updatedAt': '2026-11-26T00:00:00Z'}  # fmt: skip
        self.state_path.write_text(json.dumps({'calls': [], 'runs': [entry], 'events': list(events_), 'epoch': EPOCH, 'gen': 100,
                                               'delivered': [], 'ended': [], 'timeouts': 0, 'sent': [],
                                               'end_on_timeout': list(end_on_timeout)}))  # fmt: skip
        plan = {'members': [{'ref': r, 'kind': 'build'} for r in members]}
        (self.scratch / 'batch.json').write_text(json.dumps(plan))
        self.approve_all(plan)
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
               'SF_PANE_PATH_PREFIX': str(self.bin), 'PANE_SESSION_ID': 'entry', 'PANE_SCRATCH_DIR': str(self.scratch),
               'PANE_SESSION_DIR': str(self.session), 'PANE_WORKSPACE_PATH': str(self.root), 'MATT_BATCH_HEARTBEAT': heartbeat,
               'MATT_BATCH_SETTLE': '0.01', 'ARCHIFY_BIN': 'none', 'SF_APPROVALS_DIR': str(self.root / 'approvals')}  # fmt: skip
        done = subprocess.run([str(STEP), 'launch'], env=env, capture_output=True, text=True, check=False, timeout=120)
        return done, json.loads(self.state_path.read_text())

    def approve_all(self, plan):
        """Your approval of every member, as the propose step records it (pane/proposals.py, the same as tests/test_matt_batch.py)."""
        import proposals

        with mock.patch.dict(os.environ, {'SF_APPROVALS_DIR': str(self.root / 'approvals')}):
            ids = [m['ref'] for m in plan['members']]
            stub = {'workstreams': [{'id': i, 'title': i, 'what': i, 'size': 'S', 'repos': ['o/r'],
                                     'why': [{'quote': 'go', 'source': 'test', 'at': 'now'}]} for i in ids]}  # fmt: skip
            found = proposals.record(stub, dict.fromkeys(ids, 'start'), via='test', by='you')
        (self.scratch / 'approval.json').write_text(json.dumps({'id': found['id'], 'plan': proposals.digest(plan)}))

    def journal(self):
        (path,) = (self.session / 'matt-batches').glob('*-events.ndjson')
        return [json.loads(line) for line in path.read_text().splitlines()]

    def ev(self, gen, kind, ref, **more):
        return {'gen': gen, 'kind': kind, 'paneId': f'pane-{ref}', 'panelId': f'tab-{ref}', **more}

    def test_each_event_starts_its_step(self):
        a, b = 'o/r#1', 'o/r#2'
        done, state = self.run_launch([a, b], [
            self.ev(101, 'agent.blocked', a, screenLines=['Pick one: retry or stop']),
            self.ev(102, 'agent.report.missing', a, reason='ready'),
            self.ev(103, 'pr.conflicted', b, pr={'number': 12, 'url': 'u', 'headOid': 'h'}),
            self.ev(104, 'pr.checks', b, pr={'number': 12, 'url': 'u', 'headOid': 'h'}, checks='failed', failingChecks=['test']),
            self.ev(105, 'pr.merged', b, pr={'number': 12, 'url': 'https://github.com/o/r/pull/12', 'headOid': 'h'}),
            self.ev(106, 'agent.report', a, report={'state': 'done'}, ends=[a]),
            self.ev(107, 'panel.exited', b, ends=[b]),
        ])  # fmt: skip
        self.assertEqual(done.returncode, 1, done.stderr)  # neither ticket ended with a PR: launch fails, as before
        self.assertIn('o/r#1 is blocked; its card is up in Pane now: Pick one: retry or stop', done.stdout)
        sent = {(s['panel'], s['text'].split(':')[0].split('.')[0]) for s in state['sent']}
        self.assertIn(('tab-o/r#1', 'Your step ended without `runpane report`'), sent, 'a missing report nudges that worker')
        self.assertIn(('tab-o/r#2', 'PR #12 no longer merges on main'), sent, 'a conflict goes back to the worker')
        self.assertIn(('tab-o/r#2', 'PR #12'), sent, 'a failing check goes back to the worker')
        self.assertEqual(json.loads((self.scratch / 'merged.json').read_text())['merged'], [12], 'a merge starts the next plan')
        woke = [entry['wake'] for entry in self.journal()]
        self.assertEqual(woke, ['agent.blocked', 'agent.report.missing', 'pr.conflicted', 'pr.checks', 'pr.merged', 'agent.report',
                                'panel.exited'])  # fmt: skip
        self.assertEqual(state['timeouts'], 0, 'no heartbeat while events come')

    def test_a_duplicate_event_is_handled_once(self):
        a = 'o/r#1'
        exited = self.ev(101, 'panel.exited', a)
        self.run_launch([a], [exited, dict(exited), self.ev(102, 'agent.report', a, report={'state': 'done'}, ends=[a])])
        sent_back = [e for e in self.journal() if e.get('wake') == 'panel.exited']
        self.assertEqual(len(sent_back), 1, self.journal())

    def test_a_rerun_of_launch_carries_on_from_its_cursor(self):
        a = 'o/r#1'
        missing = self.ev(101, 'agent.report.missing', a, reason='ready')
        self.run_launch([a], [missing], end_on_timeout=[a])
        first = json.loads(self.state_path.read_text())
        self.assertEqual(len(first['sent']), 1)
        (cursor,) = (self.session / 'matt-batches').glob('*.cursor.json')
        self.assertEqual(json.loads(cursor.read_text())['gen'], 101)
        # The same batch again (a rerun of a launch that stopped): the nudge is not sent a second time.
        state = json.loads(self.state_path.read_text())
        for run in state['runs']:
            run['state'] = 'running' if run['ref'] == a else run['state']
        state.update(ended=[], end_on_timeout=[a], sent=[])
        self.state_path.write_text(json.dumps(state))
        env_done = subprocess.run([str(STEP), 'launch'], env={**os.environ, 'FAKE_STATE': str(self.state_path),
                                  'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'SF_PANE_PATH_PREFIX': str(self.bin),
                                  'PANE_SESSION_ID': 'entry', 'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_SESSION_DIR': str(self.session),
                                  'PANE_WORKSPACE_PATH': str(self.root), 'MATT_BATCH_HEARTBEAT': '0.01',
                                  'SF_APPROVALS_DIR': str(self.root / 'approvals')},
                                  capture_output=True, text=True, check=False, timeout=120)  # fmt: skip
        again = json.loads(self.state_path.read_text())
        self.assertEqual(again['sent'], [], env_done.stderr)
        self.assertEqual(len(list((self.session / 'matt-batches').glob('*.cursor.json'))), 1)

    def test_no_event_and_the_heartbeat_fires(self):
        a = 'o/r#1'
        done, state = self.run_launch([a], [], end_on_timeout=[a])
        self.assertEqual(state['timeouts'], 1)
        beats = [e for e in self.journal() if e.get('wake') == 'heartbeat (fallback)']
        self.assertEqual(len(beats), 1)
        self.assertIn('o/r#1: its run ended without a PR (ended; seen on heartbeat (timeout))', done.stderr)
        self.assertIn('1 on the fallback heartbeat', done.stdout)

    def test_the_watch_is_scoped_to_the_batch_panes_and_reads_from_its_cursor(self):
        a = 'o/r#1'
        self.run_launch([a], [self.ev(101, 'panel.exited', a, ends=[a])])
        state = json.loads(self.state_path.read_text())
        watch = next(c for c in state['calls'] if c[:1] == ['watch'] and '--until-event' in c)
        self.assertEqual(watch[watch.index('--pane') + 1], 'pane-o/r#1')
        self.assertEqual(watch[watch.index('--epoch') + 1], EPOCH)
        self.assertIn('pr.merged', watch[watch.index('--kinds') + 1])


class LoopLimit(unittest.TestCase):
    def test_loop_limit_6_still_stops_the_loop(self):
        """The loop guard is unchanged and both profiles keep loop_limit 6; tests/test_loop_guard.py drives it at 6 and 7 rounds."""
        import importlib.util

        for name in ('sf-matt-pocock', 'sf-matt-ticket'):
            self.assertRegex((ROOT / 'pane' / 'profiles' / f'{name}.profile.yaml').read_text(), r'(?m)^loop_limit: 6$')
        spec = importlib.util.spec_from_file_location('test_loop_guard', ROOT / 'tests' / 'test_loop_guard.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        case = module.LoopGuard('test_at_the_limit_it_ends_the_run_with_a_note_of_what_looped_how_often_and_where')
        result = unittest.TestResult()
        case.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)


def at(text):
    return datetime.fromisoformat(text).timestamp()


def replay(fixture, poll=None, heartbeat=600.0):
    """The reads of the runs `launch` makes over the real batch, from its start until its last ticket ended (or the replay's end).
    poll: the old loop, one read every `poll` seconds. heartbeat: the event loop, one read per event of a batch Pane that can end
    a run (agent.report done or failed, panel.exited, pane.gone) and one per heartbeat with no such event."""
    start = at(fixture['launchStartedAt'])
    ends = [at(m['endedAt']) for m in fixture['members']]
    stop = max(ends)
    if poll:
        return int((stop - start) // poll) + 1
    wakes = sorted(
        at(e['at'])
        for e in fixture['events']
        if start <= at(e['at']) <= stop
        and (e['kind'] in ('panel.exited', 'pane.gone') or (e['kind'] == 'agent.report' and (e.get('report') or {}).get('state') in ('done', 'failed')))
    )  # fmt: skip
    reads, last = 1, start  # the first read, at the start
    for moment in [*wakes, stop]:
        while moment - last > heartbeat:  # no event for a heartbeat: the fallback reads once
            last += heartbeat
            reads += 1
        if moment in wakes:
            reads += 1
        last = moment
    return reads


class Replay(unittest.TestCase):
    """Batch 261125-2249 (5 baron tickets) as it really ran: the old loop read `runpane profiles runs` every 20 s until the last
    ticket ended; the event loop reads it once per event of the batch's Panes and once per 10-minute heartbeat without one."""

    def test_idle_waiting_drops(self):
        fixture = json.loads(FIXTURE.read_text())
        before = replay(fixture, poll=20)
        after = replay(fixture)
        ends = [m['endedAt'] for m in fixture['members']]
        hours = (at(max(ends)) - at(fixture['launchStartedAt'])) / 3600
        print(f'\nreplay of batch {fixture["batch"]}: {hours:.1f} h of waiting; reads of the runs: {before} polling, {after} on events')
        self.assertGreater(before, 2000)
        self.assertLess(after, before / 10)
        # The first four tickets ended within 15 minutes: the event loop's reads in that window are the events, not a clock.
        early = dict(fixture, members=fixture['members'][:4])
        self.assertLess(replay(early), replay(early, poll=20))


class NamedCursor(unittest.TestCase):
    """The queue keeper's API (fix/queue-keeper, loop/scripts/keeper.py) lives here too, so both loops share one module: these are
    its tests from tests/test_queue_keeper.py (Watch), pointed at pane/events.py."""

    def test_until_event_parses_the_event_and_skips_the_reset_line(self):
        out = '{"kind":"_reset","generation":5}\n{"gen":6,"epoch":"e","kind":"pr.merged"}\n'
        seen = []

        def fake(cmd, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, out, '')

        event = events.until_event('keeper', run=fake, runpane='rp')
        self.assertEqual(event['kind'], 'pr.merged')
        self.assertEqual(seen[0][:6], ['rp', 'watch', '--until-event', '--json', '--as', 'keeper'])
        self.assertIn('pr.merged,agent.report,agent.blocked,panel.exited,pane.gone', seen[0])

    def test_the_heartbeat_is_a_timeout_and_returns_none(self):
        def slow(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, kw['timeout'])

        self.assertIsNone(events.until_event('keeper', timeout_s=1, run=slow))

    def test_a_failed_watch_waits_out_the_heartbeat_instead_of_spinning(self):
        waited = []

        def failed(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, '', 'daemon down')

        self.assertIsNone(events.until_event('keeper', timeout_s=600, run=failed, sleep=waited.append))
        self.assertGreater(waited[0], 590)

    def test_the_cursor_handles_each_event_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            cursor = events.Handled(Path(tmp) / 'c.json')
            event = {'gen': 6, 'epoch': 'e', 'kind': 'pr.merged'}
            self.assertTrue(cursor.fresh(event))
            cursor.mark(event)
            self.assertFalse(cursor.fresh(event))
            self.assertTrue(cursor.fresh({'gen': 7, 'epoch': 'e'}))
            self.assertTrue(cursor.fresh({'gen': 1, 'epoch': 'reset'}), 'a new journal epoch starts over')


if __name__ == '__main__':
    unittest.main()
