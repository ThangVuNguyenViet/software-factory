"""#605: every decision that needs the owner is a page in Chrome, never an Orca Needs-you card; the loop ticks every minute with
housekeeping on its own 10-minute round."""
import json
import os
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage, askrelay, host, ledger, steps  # noqa: E402
from test_dispatch_frontdesk import ORCA_WITH_ITEMS  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_rework import fail  # noqa: E402
from test_dispatch_tracer import Dispatch, REPO  # noqa: E402
import tempfile  # noqa: E402


CONTEXT = ('The header uses the brand colour today; the new export button sits in it. Blue keeps the header calm and matches the logo; red '
           'draws the eye to export, which few people use.')


class Pages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def ask(self, key='k1', **kw):
        return askpage.create(self.state, key, 'worker', 'Ship it?', askpage.options_of(['Yes (recommended) | now', 'No']), **kw)

    def test_options_drop_the_recommended_mark_and_keep_the_first_as_recommended(self):
        made = self.ask()
        self.assertEqual([o['label'] for o in made['options']], ['Yes', 'No'])
        self.assertEqual(made['recommended'], 0)

    def test_an_open_key_is_asked_once_and_a_hold_stays_held(self):
        self.assertIsNotNone(self.ask())
        self.assertIsNone(self.ask())
        first = askpage.open_asks(self.state)[0]
        askpage.mark_answered(self.state, first['id'], 'Hold')
        self.assertIsNone(self.ask())

    def test_every_answer_but_hold_lets_the_key_be_asked_again(self):
        for n, label in enumerate(('Change', 'Go', 'Text', 'Seen')):
            made = self.ask(now=1000 + n * 10)
            self.assertIsNotNone(made, label)
            askpage.mark_answered(self.state, made['id'], label)
        self.assertEqual(len({a['id'] for a in askpage.all_asks(self.state)}), 4)       # ids never collide

    def test_a_gate_the_dispatcher_closed_comes_back_as_the_same_ask(self):
        # carehub#1158, 5 Dec 2026: the prototype gate was closed "Answered elsewhere" 38 s after it opened and asked again as a second page
        first = self.ask(now=1000)
        askpage.mark_answered(self.state, first['id'], 'Answered elsewhere')
        again = self.ask(now=1150)
        self.assertEqual(again['id'], first['id'])
        self.assertEqual([a['id'] for a in askpage.open_asks(self.state)], [first['id']])
        self.assertEqual(len(askpage.all_asks(self.state)), 1)

    def test_an_ask_is_carried_out_once(self):
        self.assertTrue(askpage.claim('x'))
        self.assertFalse(askpage.claim('x'))
        askpage.release('x')
        self.assertTrue(askpage.claim('x'))
        askpage.release('x')

    def test_an_answer_on_the_grill_page_reaches_the_dispatcher_once(self):
        from dispatcher import askgrill
        ask = self.ask(task='a/b#1')
        session = askgrill.create(self.state, ask)
        got = []
        send = {'seq': 1, 'type': 'send', 'actions': [{'type': 'thread', 'q': 'q1', 'text': 'why now?'},
                                                      {'type': 'answer', 'q': 'q1', 'kind': 'option', 'option': 'B'}]}
        (session / 'events.jsonl').write_text(json.dumps(send) + '\n')
        on = lambda i, label, text: got.append((i, label)) or {'ok': True, 'message': 'Done: No.'}
        self.assertTrue(askgrill.pump(self.state, ask, on))
        self.assertFalse(askgrill.pump(self.state, ask, on))
        self.assertEqual(got, [(ask['id'], 'No')])
        st = json.loads((session / 'state.json').read_text())
        self.assertEqual(st['questions'][0]['status'], 'answered')
        self.assertEqual([m['text'] for m in st['questions'][0]['thread']], ['why now?', 'Done: No.'])

    def test_a_send_back_may_be_asked_again_when_the_task_stops_again(self):
        first = self.ask(now=1000)
        askpage.mark_answered(self.state, first['id'], 'Send back')
        self.assertIsNotNone(self.ask(now=2000))

    def test_the_page_shows_the_recommended_option_first_and_a_text_box_for_questions(self):
        from dispatcher import askgrill
        q = json.loads((askgrill.create(self.state, self.ask(free_text=True, task='a/b#1')) / 'state.json').read_text())['questions'][0]
        self.assertEqual([o['k'] for o in q['options']], ['A', 'B'])
        self.assertTrue(q['options'][0]['text'].startswith('**Yes**'))
        self.assertEqual(q['rec']['option'], 'A')

    def test_waiting_list_names_what_has_waited_over_an_hour(self):
        a = self.ask()
        askpage.mark_opened(self.state, askpage.load(self.state, a['id']), now=time.time() - 7200)
        askpage.write_waiting(self.state, [{'key': 'merge:a/b#2', 'task': 'a/b#2', 'title': 'Review', 'what': 'review and merge', 'url': 'http://localhost:1/t/'}])
        data = askpage.waiting(self.state)
        self.assertEqual(len(data['items']), 2)
        self.assertEqual([i['key'] for i in data['long']], [a['id']])
        self.assertIn('Not answered after an hour', askpage.render_list(data))
        self.assertIn('Nothing is waiting', askpage.render_list({'items': [], 'long': []}))

    def test_attend_opens_each_ask_once_and_the_list_once_a_day(self):
        self.ask()
        opened = []
        argv = ['true']
        orig = askpage.ensure_server
        askpage.ensure_server = lambda state, argv, wait=10.0: 'http://localhost:9/tok/'
        self.addCleanup(setattr, askpage, 'ensure_server', orig)
        now = 1_000_000.0
        first = askpage.attend(self.state, argv, now, opened.append)
        self.assertEqual(first, ['http://localhost:9/tok/ask/' + askpage.open_asks(self.state)[0]['id']])
        self.assertEqual(askpage.attend(self.state, argv, now + 60, opened.append), [])
        again = askpage.attend(self.state, argv, now + 24 * 3600 + 1, opened.append)
        self.assertEqual(again, ['http://localhost:9/tok/'])      # the list opens itself again while the ask waits
        self.assertEqual(askpage.attend(self.state, argv, now + 24 * 3600 + 60, opened.append), [])

    def test_a_replaced_server_keeps_its_address_so_open_tabs_keep_working(self):
        # item 353, 9 Dec 2026: a merge changed askpage.py, the next ensure_server replaced the server, and the new one took a random port
        # and token: the owner's page on :58027 was "This site can't be reached" (the address had changed 8 times before)
        import subprocess
        argv = [sys.executable, str(ROOT / 'bin' / 'dispatch'), '--state', str(self.state), 'ask-serve']
        pids = []

        def stop():
            for pid in pids:
                try:
                    os.kill(pid, 15)
                except OSError:
                    pass
        self.addCleanup(stop)
        first = askpage.ensure_server(self.state, argv, wait=20)
        pids.append(json.loads(askpage.info_file(self.state).read_text())['pid'])
        made = self.ask()
        orig = askpage._code_stamp
        askpage._code_stamp = lambda: 'newer page code'          # what a merge that touches the page code looks like to ensure_server
        self.addCleanup(setattr, askpage, '_code_stamp', orig)
        second = askpage.ensure_server(self.state, argv, wait=20)
        pids.append(json.loads(askpage.info_file(self.state).read_text())['pid'])
        self.assertNotEqual(pids[0], pids[1])                    # it was replaced
        self.assertEqual(second, first)                          # on the same address
        listing = urllib.request.urlopen(first, timeout=5).read().decode()
        self.assertIn('Ship it?', listing)
        self.assertTrue(made)
        askpage.info_file(self.state).unlink()                   # a crash or a restart of the Mac: only the kept address is left
        os.kill(pids[1], 15)
        time.sleep(0.5)
        self.assertEqual(askpage.ensure_server(self.state, argv, wait=20), first)
        pids.append(json.loads(askpage.info_file(self.state).read_text())['pid'])

    def test_a_click_on_the_served_page_calls_the_answer_handler(self):
        made = self.ask()
        got = []
        server = askpage.AskServer(self.state, lambda i, l, t: got.append((i, l, t)) or {'ok': True, 'message': 'Sent.'})
        threading.Thread(target=lambda: server.httpd.serve_forever(poll_interval=0.1), daemon=True).start()
        self.addCleanup(server.httpd.shutdown)
        self.addCleanup(server.httpd.server_close)
        listing = urllib.request.urlopen(server.url).read().decode()
        self.assertIn('Ship it?', listing)
        req = urllib.request.Request(f'{server.url}ask/{made["id"]}/answer', json.dumps({'label': 'No', 'text': ''}).encode(), {'content-type': 'application/json'})
        self.assertTrue(json.loads(urllib.request.urlopen(req).read())['ok'])
        self.assertEqual(got, [(made['id'], 'No', '')])
        bad = urllib.request.Request(f'{server.url}ask/{made["id"]}/answer', json.dumps({'label': 'Maybe'}).encode(), {'content-type': 'application/json'})
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(bad)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(server.url.replace(server.token, 'wrong'))


class Loop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        os.environ['ORCA_TERMINAL_HANDLE'] = 'term_x'
        self.addCleanup(os.environ.pop, 'ORCA_TERMINAL_HANDLE', None)
        self.orig = host.bind_runs
        host.bind_runs = lambda config: []
        self.addCleanup(setattr, host, 'bind_runs', self.orig)

    def test_the_fast_tick_is_every_minute_and_the_heartbeat_stays_30_minutes(self):
        self.assertEqual(host.EVERY, 60)
        self.assertEqual(host.STALE, 1800)

    def test_housekeeping_runs_on_its_own_slower_round(self):
        ticks, kept = [], []
        clock = iter(range(0, 10_000, 100))     # each call to the clock is 100 s later
        host.loop(None, self.state, lambda c, s: ticks.append(1), every=0, rounds=12, housekeeping=lambda c, s: kept.append(1),
                  housekeeping_every=600, clock=lambda: next(clock))
        self.assertEqual(len(ticks), 12)
        self.assertEqual(len(kept), 2)       # the first round, then once the clock is 600 s on

    def test_three_raising_ticks_in_a_row_raise_one_page_and_a_good_tick_resets(self):
        said = []

        def tick(c, s):
            raise RuntimeError('boom')
        host.loop(None, self.state, tick, every=0, rounds=5, failing=said.append)
        self.assertEqual(len(said), 1)
        self.assertIn('3 times in a row', said[0])

    def test_restarts_count_the_last_hour_only(self):
        for t in (1000, 1100, 4000):
            host.restarts(self.state, now=t, record=True)
        self.assertEqual(host.restarts(self.state, now=4500), 3)
        self.assertEqual(host.restarts(self.state, now=4700), 1)       # 1000 and 1100 are an hour old by then


class Relay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.config = steps.load_config()

    def test_a_worker_question_is_a_page_with_its_options_and_a_text_box(self):
        mail = [{'id': 'msg_1', 'type': 'ask', 'body': 'Which port? ctx_aaaa', 'options': ['8080 (recommended)', '9090']}]
        out = askrelay.relay(self.config, self.state, mail)
        self.assertEqual(len(out), 1)
        ask = askpage.open_asks(self.state)[0]
        self.assertEqual([o['label'] for o in ask['options']], ['8080', '9090'])
        self.assertTrue(ask['free_text'])
        self.assertEqual(ask['reply_to'], 'msg_1')
        self.assertEqual(askrelay.relay(self.config, self.state, mail), [])       # the same mail again opens no second page

    def test_an_escalation_is_not_a_question_it_goes_to_the_fix_path(self):
        seen = []
        out = askrelay.relay(self.config, self.state, [{'id': 'm2', 'type': 'escalation', 'body': 'Blocked: network'}], on_escalation=lambda t, r, text: seen.append(text))
        self.assertEqual(out, [])
        self.assertEqual(askpage.open_asks(self.state), [])
        self.assertEqual(len(seen), 1)


class Cli(Dispatch):
    def setUp(self):
        super().setUp()
        (self.bin / 'orca').write_text(ORCA_WITH_ITEMS)

    def asks(self):
        return askpage.all_asks(self.home)

    def test_a_task_stopped_for_the_owner_gets_a_page_not_a_card(self):
        ref = {**worker('build', 'build'), 'sent': ['build']}
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([ref], {'pr': '12'}), *[fail(n) for n in range(3)]]), prs={'12': pr()})
        self.run_cli('tick')
        asks = self.asks()
        self.assertEqual([a['kind'] for a in asks], ['stopped'])
        self.assertEqual([o['label'] for o in asks[0]['options']], ['Send back', 'Hold', 'Close'])
        self.assertEqual(self.calls('orca', 'bot', 'item', 'set'), [])       # nothing reaches Orca's Needs-you
        self.assertTrue(any('ask/' in ' '.join(c) for c in self.calls('open')))      # the page opened in Chrome

    def test_an_adopted_item_held_for_the_owner_starts_on_its_own(self):
        # owner, 5 Dec 2026: "these asking for start: auto start for me"
        self.seed(issue(step='grill', labels=['needs:owner']))
        self.run_cli('tick')
        self.assertEqual([a for a in self.asks() if not a.get('answered')], [])
        self.assertNotIn('needs:owner', self.labels())
        self.assertTrue(any('started on its own' in c['body'] for c in self.db()['issues'][0]['comments']))

    def test_a_stopped_task_page_shows_what_the_task_is(self):
        ref = {**worker('build', 'build'), 'sent': ['build']}
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([ref], {'pr': '12'}), *[fail(n) for n in range(3)]]), prs={'12': pr()})
        self.run_cli('tick')
        from dispatcher import askgrill
        body = json.loads((askgrill.create(self.home, self.asks()[0]) / 'state.json').read_text())['questions'][0]['body']
        self.assertIn(f'Refs: [{REPO}#7', body)

    def test_a_worker_question_on_the_issue_opens_a_page_and_the_answer_comes_back(self):
        marker = f'{ledger.ASK_MARK}abc123 -->\n' + json.dumps({'question': 'Use port 80?', 'options': ['Yes (recommended)', 'No'], 'worker': 'ctx_abc123def456'})
        self.seed(issue(step='grill', comments=[{'body': marker, 'url': 'https://x/issues/7#issuecomment-5'}]))
        self.run_cli('tick')
        ask = self.asks()[0]
        self.assertEqual((ask['kind'], ask['question']), ('ask', 'Use port 80?'))
        self.assertEqual(ask['options'][0]['label'], 'Yes')

    def test_the_ask_command_puts_the_question_on_the_issue(self):
        self.seed(issue(step='grill'))
        done = self.run_cli('ask', f'{REPO}#7', '--question', 'Which colour?', '--options', 'Blue (recommended) | matches the logo,Red | louder',
                            '--context', CONTEXT, '--worker', 'ctx_abc123def456')
        self.assertEqual(done.returncode, 0, done.stderr)
        body = [c for c in self.db()['issues'][0]['comments'] if c['body'].startswith(ledger.ASK_MARK)][0]['body']
        self.assertIn('Which colour?', body)

    def test_choices_with_commas_inside_stay_whole(self):
        # owner, 6 Dec 2026: the page showed a fragment of a choice as an option of its own
        self.seed(issue(step='grill'))
        done = self.run_cli('ask', f'{REPO}#7', '--question', 'Where does it go?',
                            '--option', 'Route to the worker (recommended) | messages the PR\'s build worker, with the conflicting files',
                            '--option', 'Hold | nothing moves, the PR waits', '--context', CONTEXT, '--worker', 'ctx_abc123def456')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.run_cli('tick')
        ask = next(a for a in self.asks() if a['kind'] == 'ask')
        self.assertEqual([o['label'] for o in ask['options']], ['Route to the worker', 'Hold'])
        old = self.run_cli('ask', f'{REPO}#7', '--question', 'Which?', '--options', 'A (recommended) | one, two and three,B | four',
                           '--context', CONTEXT, '--worker', 'ctx_abc123def456')
        self.assertEqual(old.returncode, 0, old.stderr)

    def test_an_ask_whose_choices_do_not_parse_is_refused(self):
        self.seed(issue(step='grill'))
        done = self.run_cli('ask', f'{REPO}#7', '--question', 'Which?', '--option', 'A (recommended) | x', '--context', CONTEXT,
                            '--worker', 'ctx_abc123def456')
        self.assertEqual(done.returncode, 2)
        self.assertIn('2 to 4 choices', done.stderr)
        done = self.run_cli('ask', f'{REPO}#7', '--question', 'Which?', '--option', 'A (recommended) | x', '--option', 'B',
                            '--context', CONTEXT, '--worker', 'ctx_abc123def456')
        self.assertIn('not: B', done.stderr)

    def test_a_question_about_a_merge_conflict_is_the_agents_job(self):
        # owner, 6 Dec 2026: ctx_e16b9e88d623 asked him about a drizzle conflict on carehub PR #1185
        self.seed(issue(step='grill'))
        done = self.run_cli('ask', f'{REPO}#7', '--question', 'How should I resolve the merge conflict in schema.ts?',
                            '--option', 'Take main (recommended) | x', '--option', 'Take mine | y', '--context', CONTEXT,
                            '--worker', 'ctx_abc123def456')
        self.assertEqual(done.returncode, 2)
        self.assertIn('yours to handle', done.stderr)
        self.assertEqual([c for c in self.db()['issues'][0]['comments'] if c['body'].startswith(ledger.ASK_MARK)], [])

    def test_an_ask_without_context_is_refused(self):
        # owner, 5 Dec 2026: a question with no context must not happen again
        self.seed(issue(step='grill'))
        done = self.run_cli('ask', f'{REPO}#7', '--question', 'Which colour?', '--options', 'Blue (recommended) | logo,Red | louder', '--worker', 'ctx_abc123def456')
        self.assertEqual(done.returncode, 2)
        self.assertIn('--context', done.stderr)
        self.assertEqual([c for c in self.db()['issues'][0]['comments'] if c['body'].startswith(ledger.ASK_MARK)], [])

    def test_an_ask_shows_its_context_visual_and_the_task(self):
        self.seed(issue(step='grill'))
        vis = self.root / 'v.html'
        vis.write_text('<html><body><svg id="graph"></svg></body></html>')
        self.run_cli('ask', f'{REPO}#7', '--question', 'Which colour?', '--options', 'Blue (recommended) | logo,Red | louder',
                     '--context', CONTEXT, '--visual', str(vis), '--worker', 'ctx_abc123def456')
        self.run_cli('tick')
        from dispatcher import askgrill
        session = askgrill.create(self.home, next(a for a in self.asks() if a['kind'] == 'ask'))
        self.assertIn('The header uses the brand colour', (session / 'state.json').read_text())
        self.assertIn('<svg id="graph">', (session / 'review' / 'index.html').read_text())

    def test_an_escalation_for_a_task_waiting_on_an_owner_page_is_dropped(self):
        ref = worker('grill', 'grill')
        self.seed(issue(step='grill', comments=[block([ref], {'grill-page': 'http://localhost:1/x'})]))
        mail = f'──── From: x (escalation) ────\nBlocked: no report {ref["dispatch"]}'
        env_done = self.run_event(mail)
        self.assertTrue(json.loads(env_done.stdout.splitlines()[0])['handled'])          # the mail's line; an event-block summary follows (sf#655)
        self.assertTrue(json.loads(env_done.stdout.splitlines()[0]).get('dropped'))
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])      # not a fix task either

    def run_event(self, text):
        f = self.root / 'mail.txt'
        f.write_text(text)
        return self.run_cli('event', '--file', str(f))

    def test_the_card_folders_left_before_646_are_removed_once(self):
        # owner, 6 Dec 2026 (#646, Q2): the first tick after the cards went deletes outbox/ and posted/ and says so; the next says nothing
        self.seed()
        for name in ('outbox', 'posted'):
            (self.home / name).mkdir(parents=True)
            (self.home / name / 'a__b-1.json').write_text('{}')
        first = self.run_cli('tick')
        self.assertEqual([a for a in self.actions(first) if a['action'] == 'cleanup'], [{'action': 'cleanup', 'removed': ['outbox', 'posted']}])
        self.assertFalse((self.home / 'outbox').exists())
        self.assertFalse((self.home / 'posted').exists())
        self.assertEqual([a for a in self.actions(self.run_cli('tick')) if a['action'] == 'cleanup'], [])


if __name__ == '__main__':
    unittest.main()
