"""sf#807 (design docs/design/807-page-click-tick-design.md): only the loop, inside its Orca terminal, ticks. A process outside Orca
(the review page server's page-event, the router's event, the rework page's Send back) records the answer and wakes the loop; Orca's
"not from a live terminal" refusal stops a tick and files nothing. sf#832 (folded in): a worker whose workspace Orca removed gets a fresh
worker when the tick's message is refused, never a fix issue.

The case it comes from: the owner's Merge clicks on #736 and #758 (7 Dec 2026) ran a whole tick in the page server's process; every
`run-use --from bot:GOD` was refused (stable_pane_required) and the tick filed this issue. The fake orca here refuses a bot caller the
same way."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.test_dispatch_checks import beat
from tests.test_dispatch_merge import HEAD1, block, issue, pr, worker
from tests.test_dispatch_tick_now import load_dispatch
from tests.test_dispatch_tracer import REPO, Dispatch, worker_block
from dispatcher import host, workers

STABLE = ('stable_pane_required: run-use needs a caller with a live Orca pane; a bot handle has none. No effects were applied.')
REFUSING = f'''#!/bin/sh
# Orca refuses a caller with no live pane (orcad-server.js requireStablePane), as it did for the page server's tick
case " $* " in *" --from bot:GOD"*) case "$2" in run-use|send|worker-start) echo "{STABLE}" >&2; exit 1;; esac;; esac
exec "$(dirname "$0")/orca-real" "$@"
'''
REMOVED = ("runtime_error: The workspace Dispatch ctx_abc123def456's worker ran in was removed; start a new worker with worker-start. "
           'No effects were applied.')


class Case(Dispatch):
    def setUp(self):
        super().setUp()
        (self.bin / 'orca').rename(self.bin / 'orca-real')
        (self.bin / 'orca').write_text(REFUSING)
        (self.bin / 'orca').chmod(0o755)

    def cli(self, *args, orca=False):
        """bin/dispatch as the loop runs it (orca=True: inside its Orca terminal) or as the page server runs it (no Orca terminal)."""
        env = {k: v for k, v in os.environ.items() if k not in ('ORCA_TERMINAL_HANDLE', 'ORCA_AGENT_SESSION_ID')}
        if orca:
            env['ORCA_TERMINAL_HANDLE'] = 'term_loop'
        with mock.patch.dict(os.environ, env, clear=True):
            return self.run_cli(*args)

    def orca_calls(self):
        return [c for c in self.db()['calls'] if c[0] == 'orca']

    def filed(self):
        return self.calls('gh', 'issue', 'create')

    def woken(self) -> bool:
        return (self.home / host.WAKE).exists()

    def gate(self):
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]), prs={'12': pr()})
        beat(self.home)       # the loop is up on this machine


class PageClick(Case):
    """Owner, 9 Dec 2026: a click on his page takes effect in its own request, never handed to the loop (Go on carehub#1357 and #1358
    sat in Needs you for 20 minutes while the page server's hook only woke a 10-minute loop)."""
    def test_a_merge_click_outside_orca_merges_in_its_own_request(self):
        self.gate()
        done = self.cli('review-answer', f'{REPO}#7', '--head', HEAD1, '--choice', 'merge', '--note', '')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertTrue(self.db()['issues'][0].get('closed'))   # what the owner sees: the PR merged, the task done
        self.assertFalse(self.woken())
        self.assertEqual(self.filed(), [])


COORDINATOR = 'term_dispatcher_loop'


class AskPageClick(Case):
    """Item 353 (sf#893) and carehub#1358 (9 Dec 2026): the owner's answer and comment on a page reach the worker as an Orca message from
    the coordinator of its Run, in the click's own request; with no live worker they go on the issue for the next worker."""

    def asked(self, live=True):
        from dispatcher import askgrill, askpage, ledger, reviewsession
        ref = {**worker('build', 'build'), 'sent': ['build']}
        marker = f'{ledger.ASK_MARK}abc123 -->\n' + json.dumps({'question': 'Use port 80?', 'options': ['Yes (recommended) | now', 'No | later'],
                                                                 'worker': 'ctx_aaaaaaaaaaaa'})
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([ref], {'pr': '12'}),
                                                                         {'body': marker, 'url': 'https://x/issues/7#issuecomment-5'}]),
                  prs={'12': pr()})
        db = self.db()
        db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}})
        db['orca']['workers']['ctx_aaaaaaaaaaaa'] = {'dispatchId': 'ctx_aaaaaaaaaaaa', 'runId': 'run_0123456789ab', 'stage': 'input_accepted',
                                                     'state': 'ready' if live else 'succeeded', 'liveness': 'live' if live else 'exited'}
        db['orca']['coordinators'] = {'run_0123456789ab': COORDINATOR}
        self.state_file.write_text(json.dumps(db))
        beat(self.home)
        self.assertEqual(self.cli('tick', orca=True).returncode, 0)
        ask = [a for a in askpage.open_asks(self.home) if a['kind'] == 'ask'][0]
        session = askgrill.create(self.home, ask)
        reviewsession.set_hook(session, ['true'], {'kind': 'ask', 'ask': ask['id']})
        return ask, session

    def click(self, session, *actions):
        (session / 'events.jsonl').write_text(json.dumps({'seq': 1, 'type': 'send', 'actions': list(actions)}) + '\n')
        before = len(self.orca_calls())
        done = self.cli('page-event', str(session))         # the page server's hook: no Orca terminal
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.woken())
        return [c for c in self.orca_calls()[before:] if c[1:3] == ['orchestration', 'send']]

    def comments(self):
        return [c['body'] for c in self.db()['issues'][0]['comments']]

    def thread(self, session):
        from dispatcher import reviewsession
        return [(m['who'], m['text']) for m in reviewsession.thread_load(session / 'thread.json')]

    def test_an_answer_outside_orca_reaches_the_live_worker_from_its_coordinator_at_once(self):
        from dispatcher import askpage, ledger
        ask, session = self.asked()
        sends = self.click(session, {'type': 'answer', 'q': 'q1', 'kind': 'accept', 'option': 'A'})
        self.assertEqual(len(sends), 1, sends)
        self.assertIn('dispatch:ctx_aaaaaaaaaaaa', sends[0])
        self.assertEqual(sends[0][sends[0].index('--from') + 1], COORDINATOR)
        self.assertEqual(askpage.load(self.home, ask['id'])['answered']['label'], 'Yes')     # the ask leaves Needs you now
        self.assertEqual(len([c for c in self.comments() if c.startswith(ledger.ASK_ANSWER_MARK)]), 1)
        self.assertIn(('dispatcher', askpage.SENT_TO_WORKER), self.thread(session))

    def test_with_no_live_worker_his_words_go_on_the_issue_for_the_next_worker(self):
        from dispatcher import askpage
        ask, session = self.asked(live=False)
        sends = self.click(session, {'type': 'thread', 'q': 'q1', 'text': 'can the user still use our bot on day 1?'})
        self.assertEqual(sends, [])
        mine = [c for c in self.comments() if 'can the user still use our bot on day 1?' in c]
        self.assertEqual(len(mine), 1)
        self.assertTrue(mine[0].startswith(askpage.NEXT_WORKER_FIRST))
        self.assertEqual(self.thread(session)[-1], ('dispatcher', askpage.ON_THE_ISSUE))     # the page says where they went
        waits = [i for i in askpage.waiting(self.home)['items'] if i['key'] == ask['id']][0]
        self.assertEqual(waits['sent'], 'the issue')         # Needs you moves on: it waits on the next worker, not on him

    def test_a_send_orca_refuses_goes_on_the_issue(self):
        from dispatcher import askpage
        ask, session = self.asked()
        db = self.db()
        db['orca']['coordinators'] = {}         # no coordinator on record: GOD's bot, which this Orca refuses
        self.state_file.write_text(json.dumps(db))
        self.click(session, {'type': 'thread', 'q': 'q1', 'text': 'port 80 is taken'})
        self.assertEqual(len([c for c in self.comments() if 'port 80 is taken' in c]), 1)
        self.assertEqual(self.thread(session)[-1], ('dispatcher', askpage.ON_THE_ISSUE))


class GateClick(Case):
    def test_go_on_the_prototype_page_outside_orca_records_the_approval_in_its_own_request(self):
        from dispatcher import askgrill, askpage, reviewsession
        self.seed(issue(step='prototype-gate', labels=['approved:grill'], comments=[block([worker('design', 'grill')], {})]))
        ask = askpage.create(self.home, f'gate:prototype:{REPO}#7', 'gate', 'Build it from this prototype?',
                             askpage.options_of(['Go | build it', 'Change | send it back', 'Hold | not now']), 'context', f'{REPO}#7', 'T',
                             extra={'step': 'prototype-gate'})
        session = askgrill.create(self.home, ask)
        reviewsession.set_hook(session, ['true'], {'kind': 'ask', 'ask': ask['id']})
        (session / 'events.jsonl').write_text(json.dumps({'seq': 1, 'type': 'send', 'actions': [
            {'type': 'answer', 'q': 'q1', 'kind': 'accept', 'option': 'A'}]}) + '\n')
        done = self.cli('page-event', str(session))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('approved:prototype', self.labels())
        self.assertEqual(askpage.load(self.home, ask['id'])['answered']['label'], 'Go')
        self.assertFalse(self.woken())


class ReviewHold(Case):
    def test_after_hold_the_tick_lists_nothing_waiting_on_him(self):
        from dispatcher import askpage
        self.gate()
        self.assertEqual(self.cli('tick', orca=True).returncode, 0)
        listed = lambda: [i['key'] for i in askpage.waiting(self.home)['items'] if i['key'].startswith('merge:')]  # noqa: E731
        self.assertEqual(listed(), [f'merge:{REPO}#7'])
        done = self.cli('review-answer', f'{REPO}#7', '--head', HEAD1, '--choice', 'hold', '--note', '')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.cli('tick', orca=True).returncode, 0)
        self.assertEqual(listed(), [])


class RouterEvent(Case):
    def test_a_nudge_outside_orca_wakes_the_loop_and_runs_no_tick(self):
        self.gate()
        mail = self.root / 'mail.txt'
        mail.write_text('nudge')
        done = self.cli('event', '--file', str(mail))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.orca_calls(), [])
        self.assertNotIn('"action": "tick"', done.stderr)
        self.assertTrue(self.woken())


class ReworkSendBack(Case):
    def test_send_back_outside_orca_resets_and_wakes_the_loop(self):
        fails = [{'body': f'dispatch: verify -> build: verify failed: check {n} broke', 'url': f'https://x/issues/7#issuecomment-{200 + n}'}
                 for n in range(3)]
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([{**worker('build', 'build'), 'sent': ['build']}], {'pr': '12'}),
                                                                           *fails]), prs={'12': pr()})
        beat(self.home)
        mod = load_dispatch()
        cfg = mod.steps.load_config(str(self.config))
        env = {k: v for k, v in os.environ.items() if k not in ('ORCA_TERMINAL_HANDLE', 'ORCA_AGENT_SESSION_ID')}
        env.update({'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'GOD_STATE_DIR': str(self.root / 'godstate')})
        with mock.patch.dict(os.environ, env, clear=True):
            task = mod.find_task(cfg, f'{REPO}#7')
            self.assertEqual(mod.answer_rework(cfg, self.home, task, 'Send back'), 0)
        self.assertEqual(self.orca_calls(), [])
        self.assertTrue(self.woken())
        self.assertEqual(self.filed(), [])


class TickStopsWhenItCannotCoordinate(Case):
    def tick_with(self, error):
        self.seed(issue(number=7), issue(number=8))
        mod = load_dispatch()
        cfg = mod.steps.load_config(str(self.config))
        stepped, filed = [], []

        def step(task, *a, **kw):
            stepped.append(task.id)
            raise error

        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'FAKE_STATE': str(self.state_file), 'GOD_STATE_DIR': str(self.root / 'godstate')}
        with mock.patch.dict(os.environ, env), mock.patch.object(mod, 'tick_task', step), \
                mock.patch.object(mod, 'failed', lambda *a, **kw: filed.append(a[0].id)):
            try:
                mod.tick(cfg, self.home)
                raised = None
            except Exception as err:      # noqa: BLE001
                raised = err
        return stepped, filed, raised

    def test_stable_pane_required_is_never_filed_and_stops_the_tick(self):
        for n, text in enumerate((STABLE, 'no_active_sender_terminal: no live terminal for this caller')):
            self.home = self.root / f'god-{n}'      # each case from a fresh tick state
            err = workers.OrcaError(f'orca orchestration run-use --id run_9846c507a3d5 --from bot:GOD: error: {text}')
            stepped, filed, raised = self.tick_with(err)
            self.assertEqual((filed, len(stepped)), ([], 1), text)
            self.assertIs(raised, err)


class Nap(unittest.TestCase):
    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.now = 1000.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def test_a_wake_written_during_the_nap_ends_it_within_a_second(self):
        def sleep(seconds):
            self.sleep(seconds)
            if len(self.slept) == 3:
                host.wake(self.state)
                os.utime(self.state / host.WAKE, (self.now, self.now))
        host.nap(self.state, 60, sleep=sleep, clock=self.clock)
        self.assertEqual(len(self.slept), 3)

    def test_without_a_wake_it_sleeps_the_whole_round(self):
        host.nap(self.state, 60, sleep=self.sleep, clock=self.clock)
        self.assertEqual(sum(self.slept), 60)

    def test_a_wake_written_during_the_rounds_tick_ends_the_nap_at_once(self):
        # critic on #855 (P2): a click handled while the loop's tick ran wrote loop.wake before the nap; it waited the whole round
        since = self.now - 20                       # the round (bind, tick, mail) started 20 s before the nap
        host.wake(self.state)
        os.utime(self.state / host.WAKE, (self.now - 5, self.now - 5))
        host.nap(self.state, 60, sleep=self.sleep, clock=self.clock, since=since)
        self.assertLessEqual(sum(self.slept), 1)

    def test_a_wake_from_before_the_nap_does_not_cut_it_short(self):
        host.wake(self.state)
        os.utime(self.state / host.WAKE, (self.now - 5, self.now - 5))
        host.nap(self.state, 60, sleep=self.sleep, clock=self.clock)
        self.assertEqual(sum(self.slept), 60)


class WorkspaceRemoved(Case):
    """sf#832 (carehub#1230, 7 Dec 2026): the tick's step message to a worker whose workspace Orca removed was refused and filed as
    'a dispatcher tick raised'. The task gets a fresh worker instead, as for any lost workspace (sf#702)."""

    def test_a_refused_message_to_a_removed_workspace_starts_a_fresh_worker_and_files_nothing(self):
        primary = 'ctx_abc123def456'
        self.seed(issue(step='build', labels=['approved:grill'], extra=[worker_block((primary, 'build', 'grill'))]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'fail': {'send': [REMOVED]}, 'workers': {primary: {
            'dispatchId': primary, 'runId': 'run_0123456789ab', 'liveness': 'live', 'stage': 'input_accepted', 'terminal': 't1'}}}
        self.state_file.write_text(json.dumps(db))
        done = self.cli('tick', orca=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        lost = [a for a in self.actions(done) if a['action'] == 'resume-lost']
        self.assertEqual([(a['replaces'], a['why']) for a in lost], [(primary, 'workspace')], done.stdout)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'worker-start')), 1)
        self.assertEqual(self.filed(), [])


if __name__ == '__main__':
    unittest.main()
