"""pane/steps/grill-cards posts each grilling card once (run 9bd4010b, 2026-11-26). Pane relaunched finished post-round tabs in a
new shell; each reran `grill-cards post` on the run's current round.json, so "Grill round 2, card 1/3" went out from three tabs
and "Grill round 3, card 1/2" from two. These tests replay that: a live tab holds the run's lock while relaunched tabs wait and
then post nothing, an answered round is never asked again, a card already waiting (the ledger, `runpane autopilot waiting`) is
waited on rather than posted, and a duplicate closed by the person does not post the card again while its twin is open.
runpane is a fake on PATH, safe for several tabs at once."""

import json
import os
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'grill-cards'
PANE_TAB = ('PANE_SESSION_DIR', 'PANE_PANEL_ID', 'PANE_ORCHESTRATION_SESSION_ID', 'PANE_SCRATCH_DIR', 'PANE_SESSION_ID')

# state: calls, reports [{id, question, at, panel}], closed [report ids], waiting [autopilot items], hold (no answers while set)
FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import fcntl, json, os, sys
    path = os.environ['FAKE_STATE']
    with open(path + '.lock', 'w') as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        state = json.load(open(path))
        args = [a for a in sys.argv[1:] if a != '--json']
        panel = os.environ.get('PANE_PANEL_ID', 'tab')
        state['calls'].append([panel] + args)
        out = None
        if args[:2] == ['panels', 'open']:
            out = {'ok': True}
        elif args[:2] == ['autopilot', 'waiting']:
            out = {'ok': True, 'items': state['waiting']}
        elif args[:1] == ['report']:
            n = len(state['reports'])
            at = f'2026-11-26T12:{40 + n:02d}:00.000Z'
            q = args[args.index('--question') + 1]
            body = args[args.index('--questions') + 1] if '--questions' in args else None
            choices = args[args.index('--choices') + 1] if '--choices' in args else None
            state['reports'].append({'id': f'in-{n}', 'question': q, 'at': at, 'panel': panel, 'questions': body, 'choices': choices})
            out = {'ok': True, 'paneId': 'pane-1', 'panelId': panel, 'sessionIds': ['s-1'],
                   'report': {'state': 'blocked', 'question': q, 'reportedAt': at}}
        elif args[:1] == ['inbox']:
            items, answers = [], []
            held_from = state.get('hold_from')
            for i, r in enumerate(state['reports'] + state.get('elsewhere', [])):
                if r['id'] in state['closed']:
                    continue
                if state['hold'] or (held_from is not None and i >= held_from):
                    items.append({'id': r['id'], 'panelId': r['panel'], 'kind': 'report',
                                  'report': {'state': 'blocked', 'question': r['question'], 'reportedAt': r['at']}})
                    continue
                if r.get('questions'):
                    text = ' · '.join(next(c['label'] for c in q['choices'] if c.get('recommended')) for q in json.loads(r['questions']))
                else:
                    text = next(c['label'] for c in json.loads(r['choices']) if c.get('recommended'))
                answers.append({'id': r['id'], 'title': r['question'], 'answer': text, 'by': 'you', 'panelId': r['panel'],
                                'answeredAt': r['at'].replace('.000Z', '.500Z')})
            out = {'ok': True, 'items': items, 'answers': answers}
        else:
            sys.exit(f'fake runpane: {args}')
        with open(path + '.tmp', 'w') as f:
            json.dump(state, f)
        os.replace(path + '.tmp', path)
    print(json.dumps(out))
""")


def question(n):
    return {
        'id': f'q{n}',
        'title': f'Question {n}?',
        'choices': [{'label': f'Q{n} option {c}', 'detail': f'what {c} does', 'recommended': c == 0} for c in range(3)],
    }


def round_file(n, ids):
    return {'round': n, 'settled': ['Resend behind a seam'], 'facts': [], 'questions': [question(i) for i in ids]}


class GrillCardsOnce(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'bin').mkdir()
        self.fake = self.root / 'bin' / 'runpane'
        self.fake.write_text(FAKE_RUNPANE)
        self.fake.chmod(0o755)
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        self.state_path = self.root / 'state.json'
        self.write_state({'calls': [], 'reports': [], 'closed': [], 'waiting': [], 'hold': False})
        self.running = []
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for proc in self.running:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def state(self):
        return json.loads(self.state_path.read_text())

    def write_state(self, state):
        temp = self.state_path.with_suffix('.tmp')
        temp.write_text(json.dumps(state))
        os.replace(temp, self.state_path)

    def change(self, **values):
        import fcntl

        with open(str(self.state_path) + '.lock', 'w') as guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
            state = self.state()
            state.update(values)
            self.write_state(state)

    def env(self, panel):
        env = {k: v for k, v in os.environ.items() if k not in PANE_TAB}
        env.update({'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.fake), 'SF_CARDS_POLL': '0.05',
                    'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_WORKSPACE_PATH': str(self.root),
                    'PANE_SESSION_DIR': str(self.root / 'session'), 'PANE_SESSION_ID': 'pane-1', 'PANE_PANEL_ID': panel})  # fmt: skip
        return env

    def write_round(self, rnd):
        (self.scratch / 'round.json').write_text(json.dumps(rnd))

    def run_tab(self, panel):
        return subprocess.run([str(STEP), 'post'], env=self.env(panel), capture_output=True, text=True, check=False, timeout=60)

    def start_tab(self, panel):
        proc = subprocess.Popen([str(STEP), 'post'], env=self.env(panel), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.running.append(proc)
        return proc

    def until(self, check, what):
        end = time.time() + 20
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail(f'timed out waiting for {what}')

    def polled(self, panel):
        """The tab recorded its open card in the ledger and has read the inbox since."""
        try:
            book = json.loads((self.scratch / 'cards-posted.json').read_text())
        except (OSError, ValueError):
            return False
        if not any(v.get('state') == 'open' for v in book.values()):
            return False
        calls = self.state()['calls']
        last = max(i for i, c in enumerate(calls) if c[1] == 'report')
        return any(c[0] == panel and c[1] == 'inbox' for c in calls[last:])

    def open_in_ledger(self):
        try:
            book = json.loads((self.scratch / 'cards-posted.json').read_text())
        except (OSError, ValueError):
            return 0
        return sum(1 for v in book.values() if v.get('state') == 'open')

    def titles(self):
        return [r['question'] for r in self.state()['reports']]

    def test_replay_of_run_9bd4010b_posts_every_card_once(self):
        # Round 1 on tab e38e3733, answered.
        self.write_round(round_file(1, range(1, 13)))
        done = self.run_tab('e38e3733')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.titles()), 3)
        # The griller writes round 2; tab 1be1e49b posts its first card and the person has not answered yet.
        self.write_round(round_file(2, range(13, 23)))
        self.change(hold=True)
        live = self.start_tab('1be1e49b')
        self.until(lambda: len(self.titles()) == 4, 'round 2 card 1 to go out')
        # Pane relaunches e38e3733 in a new shell (12:43:02), and the griller emits round 2 again for a73d4218 (12:52:45).
        relaunched = self.start_tab('e38e3733')
        again = self.start_tab('a73d4218')
        time.sleep(1.0)
        self.assertEqual(len(self.titles()), 4, self.titles())
        self.change(hold=False)
        for proc in (live, relaunched, again):
            _, err = proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0, err)
        round2 = [t for t in self.titles() if t.startswith('Grill round 2')]
        self.assertEqual(len(round2), 3, round2)
        self.assertEqual(len(set(round2)), 3, round2)
        self.assertEqual(len(json.loads((self.scratch / 'answers-2.json').read_text())['answers']), 10)
        grill = (self.scratch / 'grill.md').read_text()
        self.assertEqual(grill.splitlines().count('### Round 2 answers'), 1, grill)
        self.assertIn('round 2 was answered already', grill)
        self.assertIn('as round 3', grill)
        # Round 3 on 919653d9; Pane relaunches 1be1e49b while it waits (13:00:10).
        self.write_round(round_file(3, range(23, 29)))
        self.change(hold=True)
        live = self.start_tab('919653d9')
        self.until(lambda: len(self.titles()) == 7, 'round 3 card 1 to go out')
        relaunched = self.start_tab('1be1e49b')
        time.sleep(0.6)
        self.change(hold=False)
        for proc in (live, relaunched):
            proc.communicate(timeout=60)
            self.assertEqual(proc.returncode, 0)
        round3 = [t for t in self.titles() if t.startswith('Grill round 3')]
        self.assertEqual(len(round3), 2, round3)
        self.assertEqual(len(set(round3)), 2, round3)

    def test_a_card_already_open_in_the_ledger_is_waited_on_not_posted_again(self):
        self.write_round(round_file(1, [1, 2]))
        self.change(hold=True)
        first = self.start_tab('tab-a')
        self.until(lambda: self.polled('tab-a'), 'the card to go out and be recorded')
        first.kill()  # Pane relaunches the tab: the process dies with its card still open
        first.wait()
        self.change(hold=False)
        done = self.run_tab('tab-a')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.titles()), 1, self.titles())
        self.assertIn('already on a card', done.stdout)
        self.assertEqual([a['answer'] for a in json.loads((self.scratch / 'answers-1.json').read_text())['answers']],
                         ['Q1 option 0', 'Q2 option 0'])  # fmt: skip

    def test_a_card_with_the_same_title_waiting_on_the_person_is_not_posted(self):
        self.write_round(round_file(1, [1, 2]))
        title = 'Grill round 1, card 1/1: Question 1?'
        body = json.dumps([{'title': q['title'], 'choices': q['choices']} for q in round_file(1, [1, 2])['questions']])
        twin = {'id': 'in-x', 'question': title, 'at': '2026-11-26T12:30:00.000Z', 'panel': 'other-tab', 'questions': body}
        self.change(
            elsewhere=[twin],
            waiting=[{'id': 'in-x', 'title': title, 'kind': 'question', 'sessionId': 's-1', 'paneId': 'pane-1',
                      'panelId': 'other-tab', 'createdAt': '2026-11-26T12:30:00.000Z'}],
        )  # fmt: skip
        done = self.run_tab('tab-a')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.titles(), [])
        self.assertTrue((self.scratch / 'answers-1.json').exists())

    def test_closing_a_duplicate_waits_for_its_open_twin_instead_of_post_again(self):
        self.write_round(round_file(1, [1, 2]))
        self.change(hold=True)
        live = self.start_tab('tab-a')
        self.until(lambda: self.polled('tab-a'), 'the card to go out and be read')
        title = self.titles()[0]
        mine = self.state()['reports'][0]
        twin = {**mine, 'id': 'in-twin', 'panel': 'tab-b'}
        # The person closes this tab's card as a duplicate; its twin from another tab is still waiting.
        self.change(
            closed=[mine['id']],
            elsewhere=[twin],
            waiting=[{'id': 'in-twin', 'title': title, 'kind': 'question', 'sessionId': 's-1', 'paneId': 'pane-1',
                      'panelId': 'tab-b', 'createdAt': mine['at']}],
        )  # fmt: skip
        time.sleep(0.6)
        self.change(hold=False)
        _, err = live.communicate(timeout=60)
        self.assertEqual(live.returncode, 0, err)
        self.assertEqual(len(self.titles()), 1, self.titles())
        self.assertTrue((self.scratch / 'answers-1.json').exists())

    def test_a_round_number_that_already_has_answers_goes_back_to_the_griller(self):
        self.write_round(round_file(2, [1, 2]))
        self.assertEqual(self.run_tab('tab-a').returncode, 0)
        self.write_round(round_file(2, [3, 4]))  # the griller wrote new questions under the answered round's number
        done = self.run_tab('tab-b')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.titles()), 1)
        grill = (self.scratch / 'grill.md').read_text()
        self.assertIn('### Round 2 not posted', grill)
        self.assertIn('as round 3', grill)

    def test_a_rerun_after_the_tab_died_between_cards_posts_only_the_cards_not_answered(self):
        # sf#408: tab e38e3733 had card 1/2 of round 2 answered and died (Pane relaunched it) before answers-2.json was written.
        self.write_round(round_file(2, range(1, 7)))
        self.change(hold_from=1)  # card 1 is answered; card 2 waits
        first = self.start_tab('e38e3733')
        self.until(lambda: self.open_in_ledger() == 1 and len(self.titles()) == 2, 'card 2 to go out and be recorded')
        first.kill()
        first.wait()
        self.assertFalse((self.scratch / 'answers-2.json').exists())
        self.change(hold_from=None)
        done = self.run_tab('e38e3733')
        self.assertEqual(done.returncode, 0, done.stderr)
        titles = self.titles()
        self.assertEqual(len(titles), 2, titles)  # card 1 read back from the ledger, card 2 waited on: zero new cards
        self.assertEqual(len(json.loads((self.scratch / 'answers-2.json').read_text())['answers']), 6)
        again = self.run_tab('a73d4218')  # and a second rerun of the same round posts nothing either
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(len(self.titles()), 2)

    def test_each_cards_status_file_is_keyed_by_its_round(self):
        self.write_round(round_file(1, [1, 2]))
        self.assertEqual(self.run_tab('tab-a').returncode, 0)
        self.write_round(round_file(2, [3, 4]))
        self.assertEqual(self.run_tab('tab-a').returncode, 0)
        names = sorted(p.name for p in self.scratch.glob('round-*-card-*.json'))
        self.assertEqual(names, ['round-1-card-1.json', 'round-2-card-1.json'])
        self.assertFalse(list(self.scratch.glob('round-card-*.json')))

    def test_a_lock_left_by_a_dead_tab_is_taken_over(self):
        self.write_round(round_file(1, [1, 2]))
        (self.scratch / 'grill-cards.lock').write_text(json.dumps({'pid': 999999, 'panel': 'gone'}))
        done = self.run_tab('tab-a')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.titles()), 1)
        self.assertFalse((self.scratch / 'grill-cards.lock').exists())


if __name__ == '__main__':
    unittest.main()
