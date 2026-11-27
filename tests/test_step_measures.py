"""pane/step_measures.py (T-73): per-step cost and time on a profile's graph, read from a fixture sessions.db with known numbers;
the budget classes; the repeating hand-offs; the retro's marks; and the one-card rule: two checks of one over-budget run post one
card, a new run posts again. runpane is a fake that logs calls."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
sys.path.insert(0, str(ROOT / 'tests'))
import archify_graph
import step_measures
from test_review_card import FAKE_RUNPANE

PRICES = {'models': [
    {'model': 'claude-opus-5.5', 'inputPerMTok': 4, 'outputPerMTok': 20, 'cacheReadPerMTok': 0.2, 'cacheWritePerMTok': 5},
    {'model': 'claude-sonnet-5.5', 'inputPerMTok': 2, 'outputPerMTok': 10, 'cacheReadPerMTok': 0.1, 'cacheWritePerMTok': 2.5},
]}  # fmt: skip
MIN = 60_000
T0 = 1_800_000_000_000


def stamp(offset_ms):
    from datetime import datetime, timezone

    return datetime.fromtimestamp((T0 + offset_ms) / 1000, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')  # noqa: UP017


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db_file = self.root / 'sessions.db'
        db = sqlite3.connect(self.db_file)
        db.executescript("""
            create table sessions (id text, worktree_name text, worktree_path text, created_at text);
            create table tool_panels (id text, session_id text, title text, created_at text, updated_at text);
            create table usage_events (id text, timestamp_ms int, model text, input_tokens int, output_tokens int,
                                       cache_read_tokens int, cache_creation_tokens int, cwd text);
        """)
        self.db = db
        (self.root / 'prices.json').write_text(json.dumps(PRICES))
        self.saved = {k: os.environ.get(k) for k in ('SF_PRICES', 'SF_PI_SESSIONS', 'SF_WORKER_MODELS_LEDGER')}
        os.environ.update({'SF_PRICES': str(self.root / 'prices.json'), 'SF_PI_SESSIONS': str(self.root / 'pi'),
                           'SF_WORKER_MODELS_LEDGER': str(self.root / 'none.jsonl')})  # fmt: skip
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.saved.items():
            os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)

    def run_row(self, name, start, tabs, calls, profile='sf-matt-ticket'):
        """tabs: [(title, at_min)]; calls: [(at_min, model, input_tokens, output_tokens)] in the run's folder."""
        sid, path = f'id-{name}', f'/w/{profile}-{name}'
        self.db.execute('insert into sessions values (?,?,?,?)', (sid, f'{profile}-{name}', path, stamp(start * MIN)))
        for k, (title, at) in enumerate(tabs):
            self.db.execute(
                'insert into tool_panels values (?,?,?,?,?)', (f'{sid}-{k}', sid, title, stamp(at * MIN), stamp((at + 1) * MIN))
            )
        for k, (at, model, i, o) in enumerate(calls):
            self.db.execute('insert into usage_events values (?,?,?,?,?,?,?,?)', (f'{sid}-c{k}', T0 + at * MIN, model, i, o, 0, 0, path))
        self.db.commit()
        return sid

    def runs(self, **kw):
        return step_measures.runs('sf-matt-ticket', db=sqlite3.connect(f'file:{self.db_file}?mode=ro', uri=True), **kw)


class Measures(Fixture):
    def setUp(self):
        super().setUp()
        # run a: build 3 calls (1M in + 0.1M out each on sonnet = $2 + $1 = $3 per call? no: 1M*2 + 0.1M*10 = $3), reviewed by opus, built again
        self.run_row('a', 0, [('implementer · build', 0), ('reviewer · review', 10), ('implementer · build', 20)],
                     [(1, 'claude-sonnet-5-5', 1_000_000, 100_000), (4, 'claude-sonnet-5-5', 0, 0),
                      (11, 'claude-opus-5-5', 500_000, 50_000), (21, 'claude-sonnet-5-5', 1_000_000, 0)])  # fmt: skip
        self.run_row('b', 100, [('implementer · build', 100), ('reviewer · review', 110), ('Rebase #9', 115), ('Rebase #9', 116)],
                     [(101, 'claude-sonnet-5-5', 2_000_000, 0), (111, 'claude-opus-5-5', 1_000_000, 0)])  # fmt: skip

    def test_a_calls_dollars_are_list_prices(self):
        self.assertAlmostEqual(step_measures.dollars(step_measures.prices(), 'claude-sonnet-5-5', 1_000_000, 100_000), 3.0)
        self.assertAlmostEqual(step_measures.dollars(step_measures.prices(), 'claude-opus-5-5', 500_000, 50_000), 3.0)

    def test_each_call_goes_to_the_newest_tab_before_it(self):
        found = {r['name']: r for r in self.runs()}
        steps = found['sf-matt-ticket-a']['steps']
        self.assertEqual(
            [(s['step'], round(s['usd'], 4), s['calls']) for s in steps], [('build', 3.0, 2), ('review', 3.0, 1), ('build', 2.0, 1)]
        )

    def test_a_pause_is_waiting_not_work(self):
        build = self.runs()[1]['steps'][0]  # run a's first build: calls at minute 1 and 4
        self.assertAlmostEqual(build['minutes'], 3.0)

    def test_the_window_reruns_and_shares(self):
        report = step_measures.measure('sf-matt-ticket', db=sqlite3.connect(f'file:{self.db_file}?mode=ro', uri=True))
        build, review = report['steps']['build'], report['steps']['review']
        self.assertEqual(report['runs'], 2)
        self.assertAlmostEqual(report['total_usd'], 3 + 3 + 2 + 4 + 4)
        self.assertEqual((build['reruns'], build['rerun_runs']), (1, 1))  # run a built twice
        self.assertAlmostEqual(build['mean_usd'], (5 + 4) / 2)
        self.assertEqual(review['model'], 'claude-opus-5-5')
        self.assertIn({'kind': 'send-back', 'from': 'review', 'to': 'build', 'count': 1}, report['repeats'])
        self.assertIn({'kind': 'rebase', 'from': 'merge', 'to': 'build', 'count': 2}, report['repeats'])
        self.assertTrue(any(m.startswith('Opus→Sonnet') for m in report['marks']['review']))
        self.assertTrue(any(m.startswith('rebase churn') for m in report['marks']['merge']))

    def test_a_run_with_no_recorded_spend_is_not_measured(self):
        self.run_row('c', 200, [('implementer · build', 200)], [])
        self.assertEqual(sorted(r['name'] for r in self.runs()), ['sf-matt-ticket-a', 'sf-matt-ticket-b'])

    def test_the_last_n_runs_only(self):
        self.assertEqual([r['name'] for r in self.runs(n=1)], ['sf-matt-ticket-b'])

    def test_the_t70_launch_record_names_the_model_when_present(self):
        ledger = self.root / 'models.jsonl'
        ledger.write_text(json.dumps({'panel': 'id-a-0', 'model': 'claude-haiku-5-5'}) + '\n')
        os.environ['SF_WORKER_MODELS_LEDGER'] = str(ledger)
        self.assertEqual(self.runs()[1]['steps'][0]['model'], 'claude-haiku-5-5')

    def test_a_pi_session_file_is_read_with_pi_costs_parser(self):
        folder = self.root / 'pi' / '--w-sf-matt-ticket-p--'
        folder.mkdir(parents=True)
        at = stamp(1 * MIN).replace(' ', 'T') + '.000Z'
        entries = [{'type': 'session', 'id': 'x'}, {'type': 'model_change', 'id': 'm', 'modelId': 'claude-sonnet-5-5', 'provider': 'anthropic'},
                   {'type': 'message', 'id': 'e1', 'timestamp': at, 'message': {'role': 'assistant', 'usage': {'input': 1_000_000, 'output': 0}}}]  # fmt: skip
        (folder / 't_x.jsonl').write_text('\n'.join(json.dumps(e) for e in entries))
        self.run_row('p', 300, [('implementer · build', 0)], [])
        self.assertAlmostEqual(self.runs()[0]['steps'][0]['usd'], 2.0)


class Budgets(unittest.TestCase):
    def test_within_over_and_far_over(self):
        budget = {'usd': 2, 'minutes': 20}
        self.assertEqual(step_measures.verdict({'usd': 2, 'minutes': 5}, budget), 'within')
        self.assertEqual(step_measures.verdict({'usd': 3, 'minutes': 5}, budget), 'over')
        self.assertEqual(step_measures.verdict({'usd': 1, 'minutes': 40}, budget), 'far')  # the time alone doubles it
        self.assertEqual(step_measures.verdict({'usd': 9, 'minutes': 9}, None), '')

    def test_both_profiles_declare_budgets_the_loader_reads(self):
        for profile, expect in (('sf-matt-ticket', 'build'), ('sf-matt-pocock', 'grill')):
            budget = step_measures.flow(profile)[expect]['budget']
            self.assertTrue(budget['usd'] > 0 and budget['minutes'] > 0, profile)

    def test_every_profile_step_with_a_budget_is_an_agent_step(self):
        for profile in ('sf-matt-ticket', 'sf-matt-pocock'):
            for name, info in step_measures.flow(profile).items():
                if info['budget']:
                    self.assertTrue(info['agent'], f'{profile}.{name}')

    def test_the_review_card_checker_still_accepts_the_profiles(self):
        import review_card

        for profile in ('sf-matt-ticket', 'sf-matt-pocock'):
            self.assertEqual(review_card.profile_problems(ROOT / 'pane' / 'profiles' / f'{profile}.profile.yaml'), [])


class Graph(Fixture):
    def test_the_plain_graph_has_no_numbers_and_the_measured_one_has_classes_numbers_and_marks(self):
        self.run_row('a', 0, [('implementer · build', 0), ('reviewer · review', 10)],
                     [(1, 'claude-sonnet-5-5', 3_000_000, 0), (11, 'claude-opus-5-5', 1_000_000, 0)])  # fmt: skip
        report = step_measures.measure('sf-matt-ticket', db=sqlite3.connect(f'file:{self.db_file}?mode=ro', uri=True))
        plain = step_measures.mermaid('sf-matt-ticket')
        self.assertNotIn('$', plain)
        self.assertNotIn(':::within', plain)
        after = step_measures.mermaid('sf-matt-ticket', report)
        self.assertIn('build<br/>$6.00', after)  # 3M in on sonnet
        self.assertRegex(after, r'build\[.*\]:::(within|over|far)')  # fmt: skip
        self.assertIn('#Opus→Sonnet', after)

    def test_archify_gets_the_class_numbers_and_marks(self):
        source = 'flowchart TD\n  a["build<br/>$0.95 · 8m · sonnet<br/>#reruns ×15"]:::far\n  b["review"]:::within\n  a -->|ok| b'
        found = archify_graph.lifecycle(source, 't')
        state = {s['label']: s for s in found['states']}
        self.assertEqual(state['build']['type'], 'failure')
        self.assertEqual(state['build']['sublabel'], '$0.95 · 8m · sonnet')
        self.assertEqual(state['build']['tag'], 'reruns ×15')
        self.assertEqual(state['review']['type'], 'success')


class OneCard(Fixture):
    def setUp(self):
        super().setUp()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        self.state = self.root / 'state.json'
        self.state.write_text(json.dumps({'calls': [], 'replies': ['pick'] * 5}))
        keep = {k: os.environ.get(k) for k in ('PANE_RUNPANE_BIN', 'FAKE_STATE', 'SF_NEXT_WORK_LEDGER', 'PANE_SCRATCH_DIR', 'SF_CARDS_POLL',
                                               'PANE_SESSION_DIR', 'PANE_PANEL_ID', 'PANE_ORCHESTRATION_SESSION_ID')}  # fmt: skip
        os.environ.update({'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'FAKE_STATE': str(self.state), 'SF_CARDS_POLL': '0',
                           'SF_NEXT_WORK_LEDGER': str(self.root / 'ledger.json'), 'PANE_SCRATCH_DIR': str(self.root / 'scratch')})  # fmt: skip
        for key in ('PANE_SESSION_DIR', 'PANE_PANEL_ID', 'PANE_ORCHESTRATION_SESSION_ID'):
            os.environ.pop(key, None)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in keep.items()])
        now_min = (step_measures.now_ms() - T0) // MIN
        self.seed(now_min - 120)  # the check was installed two hours ago
        # budget of build in sf-matt-ticket is $1.15 / 12 min: 3M tokens in on sonnet is $6, far over
        self.over = self.run_row(
            'over1', now_min - 30, [('implementer · build', now_min - 30)], [(now_min - 29, 'claude-sonnet-5-5', 3_000_000, 0)]
        )

    def seed(self, minutes_since_t0):
        (self.root / 'ledger.json').write_text(json.dumps({step_measures.SINCE_KEY: {'state': 'mark', 'at': T0 + minutes_since_t0 * MIN}}))

    def cards(self, expect=None):
        """The notify calls so far; with `expect`, waits (at most 10 s) for the detached poster to have made that many."""
        end = time.time() + 10
        while True:
            found = [c for c in json.loads(self.state.read_text())['calls'] if c[0] == 'notify']
            if expect is None or len(found) >= expect or time.time() > end:
                return found
            time.sleep(0.05)

    def check(self):
        db = sqlite3.connect(f'file:{self.db_file}?mode=ro', uri=True)
        return step_measures.check('sf-matt-ticket', hours=48, db=db)

    def test_two_checks_of_one_over_budget_run_post_one_card(self):
        # the fixture's clock is T0 (2027), so move the window: runs started "now" are the ones checked
        first, second = self.check(), self.check()
        self.assertEqual(len(first), 1, first)
        self.assertTrue(first[0]['posted'])
        self.assertFalse(second[0]['posted'])
        self.assertEqual(len(self.cards(1)), 1)
        card = self.cards()[0]
        self.assertTrue(card[card.index('--title') + 1].startswith('Over budget: build'))
        choices = json.loads(card[card.index('--choices') + 1])
        self.assertEqual(sum(1 for c in choices if c.get('recommended')), 1)

    def test_a_new_run_posts_again_and_a_step_within_budget_posts_nothing(self):
        self.check()
        self.cards(1)  # the detached poster of the first card has finished its call
        now_min = (step_measures.now_ms() - T0) // MIN
        self.run_row('over2', now_min - 20, [('implementer · build', now_min - 20)], [(now_min - 19, 'claude-sonnet-5-5', 3_000_000, 0)])
        self.run_row('fine', now_min - 10, [('implementer · build', now_min - 10)], [(now_min - 9, 'claude-sonnet-5-5', 100_000, 0)])
        again = self.check()
        self.assertEqual(sorted((r['run'][-5:], r['posted']) for r in again), [('over1', False), ('over2', True)])
        self.assertEqual(len(self.cards(2)), 2)

    def test_a_restart_with_the_same_ledger_posts_nothing(self):
        self.check()
        subprocess.run([sys.executable, '-c', 'pass'], check=True)  # a new process shares nothing but the ledger file
        self.assertFalse(self.check()[0]['posted'])
        self.assertEqual(len(self.cards(1)), 1)

    def test_a_notify_that_never_returns_does_not_hold_the_check(self):
        (self.bin / 'runpane').write_text('#!/bin/sh\nsleep 60\n')
        started = time.time()
        got = self.check()
        self.assertLess(time.time() - started, 1.0)
        self.assertTrue(got[0]['posted'])
        subprocess.run(['pkill', '-f', 'step_measures.py post'], check=False)

    def test_the_first_check_only_seeds_the_mark_and_cards_nothing_that_ended_before_it(self):
        (self.root / 'ledger.json').unlink()  # the check was never run
        first = self.check()
        self.assertEqual(first, [], 'the over-budget run ended before the check was installed')
        self.assertEqual(self.cards(), [])
        mark = json.loads((self.root / 'ledger.json').read_text())[step_measures.SINCE_KEY]['at']
        self.assertAlmostEqual(mark, step_measures.now_ms(), delta=5000)
        # a step of that run that reports after the install is checked (its tab ends after the mark)
        (self.root / 'ledger.json').write_text(
            json.dumps({step_measures.SINCE_KEY: {'state': 'mark', 'at': step_measures.now_ms() - 3_600_000}})
        )
        self.assertEqual(len(self.check()), 1)


if __name__ == '__main__':
    unittest.main()
