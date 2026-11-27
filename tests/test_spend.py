"""T-72 control 3: the spend ledger per Session and per day from recorded Pi and Claude Code session files (tests/fixtures/spend, trimmed
and anonymised), and the budget cards replayed on the Fix Session's 26 Nov spend (retro: $75 at 15:04, $120 at 15:46, $150 at 16:39 ICT)."""

import gzip
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import choices
import spend

FIX = ROOT / 'tests' / 'fixtures' / 'spend'
SESSION = '__orchestration_session_aaaa1111__'
ICT = timezone(timedelta(hours=7))


def fixture_calls():
    owners = json.loads((FIX / 'owners.json').read_text())
    found = spend.calls(0, FIX / 'pi', FIX / 'claude', spend.load_prices(FIX / 'fix-prices.json'))
    return found, spend.owners(owners['panes'], owners['sessions'])


class Ledger(unittest.TestCase):
    """tests/fixtures/spend/pi and claude hold lines cut from real session files (real usage blocks and model fields; content dropped, the
    home folder renamed /Users/dev): a Pi worker session with gemini-4-hydrogen and claude-sonnet-5-5 turns on 25 Nov ICT, and a Claude Code
    session of claude-haiku-5-5 on 26 Nov in which one streamed message is written four times under one message id and request id."""

    def test_pi_totals_per_session_worker_and_model_are_the_sum_of_pis_own_costs(self):
        found, resolve = fixture_calls()
        led = spend.ledger(found, resolve, '2026-11-25')
        self.assertEqual(set(led), {SESSION})
        row = led[SESSION]
        # Pi's own cost.total of the six cut turns: gemini 0.0395295 + 0.00743355 + 0.0056697, sonnet 0.403743 + 0.0175452 + 0.017748
        self.assertAlmostEqual(row['total'], 0.49166895, places=6)
        (worker,) = row['workers']
        self.assertEqual(worker['worker'], 'pr-358-rebase')
        self.assertEqual(worker['model'], 'claude-sonnet-5-5', 'the model that cost the most')
        self.assertAlmostEqual(worker['models']['claude-sonnet-5-5'], 0.4390362, places=6)
        self.assertAlmostEqual(worker['models']['gemini-4-hydrogen'], 0.05263275, places=6)

    def test_claude_code_prices_from_the_price_file_and_a_repeated_message_is_one_call(self):
        found, resolve = fixture_calls()
        led = spend.ledger(found, resolve, '2026-11-26')
        # four lines, one message id and request id: one call. haiku-5.5: 2 in x 0.1 + 472 out x 0.5 + 5722 cache read x 0.01
        # + 5569 one-hour cache write x 2 x 0.1 (per MTok) = 1.40722 cents of a cent: $0.00140722
        self.assertEqual(len([c for c in found if c['src'] == 'cc']), 1)
        self.assertAlmostEqual(led[SESSION]['total'], 0.00140722, places=6)
        self.assertEqual(led[SESSION]['workers'][0]['worker'], 'loop-scripts')
        self.assertEqual(led[SESSION]['workers'][0]['model'], 'claude-haiku-5-5')

    def test_each_day_has_only_its_own_calls(self):
        found, resolve = fixture_calls()
        self.assertEqual(spend.ledger(found, resolve, '2026-11-24'), {}, '22:39Z on the 24th is 05:39 ICT on the 25th')
        self.assertEqual(spend.ledger(found, resolve, '2026-11-27'), {})

    def test_the_day_ends_at_ict_midnight_not_utc_midnight(self):
        self.assertEqual(spend.day_of(datetime(2026, 11, 26, 16, 59, tzinfo=UTC).timestamp()), '2026-11-26')
        self.assertEqual(spend.day_of(datetime(2026, 11, 26, 17, 1, tzinfo=UTC).timestamp()), '2026-11-27')
        self.assertEqual(
            spend.day_of(datetime(2026, 11, 26, 17, 1, tzinfo=UTC).timestamp(), 'UTC'), '2026-11-26', 'the zone is configurable'
        )

    def test_a_cwd_with_no_pane_goes_to_no_session_and_an_unpriced_model_costs_nothing(self):
        owners = json.loads((FIX / 'owners.json').read_text())
        resolve = spend.owners(owners['panes'], owners['sessions'])
        self.assertEqual(resolve('/elsewhere/thing')[0], spend.NO_SESSION)
        self.assertEqual(resolve('/Users/dev/Workspace/software-factory/worktrees/pr-358-rebase/sub/dir')[2], 'pr-358-rebase')
        self.assertEqual(resolve('/Users/dev/.pane/sessions/__orchestration_session_aaaa1111__')[2], 'orchestrator')
        self.assertEqual(spend.list_price('mystery-model', {}, 1, 1, 1, 1), 0.0)

    def test_the_json_for_the_step_graph_is_stable(self):
        found, resolve = fixture_calls()
        a = spend.ledger_json(found, resolve, '2026-11-25')
        self.assertEqual(a, spend.ledger_json(list(reversed(found)), resolve, '2026-11-25'))
        self.assertEqual(json.loads(a)['sessions'][SESSION]['workers'][0].keys(), {'worker', 'model', 'models', 'usd'})


def replay_calls():
    """The Fix Session's 26 Nov spend as the retro found it: $75 reached at 15:04, $120 at 15:46, $150 at 16:39 ICT. Calls of $5 over
    three workers: 14 from 09:00 (to $70), the one that makes $75 at 15:04, 8 more to $115, the one at 15:46 ($120), 5 more to $145 and
    the one at 16:39 ($150)."""
    times = [datetime(2026, 11, 26, 9, 0, tzinfo=ICT) + timedelta(minutes=20 * i) for i in range(14)]
    times += [datetime(2026, 11, 26, 15, 4, tzinfo=ICT)]
    times += [datetime(2026, 11, 26, 15, 6, tzinfo=ICT) + timedelta(minutes=5 * i) for i in range(8)]
    times += [datetime(2026, 11, 26, 15, 46, tzinfo=ICT)]
    times += [datetime(2026, 11, 26, 15, 50, tzinfo=ICT) + timedelta(minutes=10 * i) for i in range(5)]
    times += [datetime(2026, 11, 26, 16, 39, tzinfo=ICT)]
    cwds = ['/w/fix7-grill', '/w/baron-landing', '/w/orch']
    return [{'at': t.timestamp(), 'src': 'pi', 'file': 'f', 'cwd': cwds[i % 3], 'model': 'claude-opus-5-5' if i % 3 != 2 else 'claude-sonnet-5-5',
             'usd': 5.0} for i, t in enumerate(sorted(times))]  # fmt: skip


def resolve_fix(cwd):
    return (
        SESSION,
        'Fix approval noise',
        {'/w/fix7-grill': 'fix7-grill', '/w/baron-landing': 'baron-landing', '/w/orch': 'orchestrator'}[cwd],
    )


class Cards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'spend-state.json'
        self.cards = []
        self.calls = replay_calls()
        self.cfg = spend.load_limits()

    def post(self, card):
        self.cards.append(card)
        return True

    def at(self, h, m):
        return datetime(2026, 11, 26, h, m, tzinfo=ICT).timestamp()

    def run_at(self, h, m):
        return spend.run_once(self.calls, resolve_fix, self.post, self.state, now=self.at(h, m), cfg=self.cfg)

    def test_the_replay_has_the_retros_spend_at_the_retros_minutes(self):
        led = lambda h, m: spend.ledger(self.calls, resolve_fix, '2026-11-26', until=self.at(h, m))[SESSION]['total']
        self.assertEqual((led(15, 3), led(15, 5)), (70.0, 75.0))
        self.assertEqual((led(15, 45), led(15, 47)), (115.0, 120.0))
        self.assertEqual((led(16, 38), led(16, 40)), (145.0, 150.0))
        self.assertEqual(len(self.calls), 30)

    def test_exactly_one_card_each_at_50_80_and_100_percent_at_those_times(self):
        for h, m in [(10, 0), (14, 0), (15, 3)]:
            self.run_at(h, m)
        self.assertEqual(self.cards, [], 'under 50% of $150 nothing is posted')
        self.run_at(15, 5)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5])
        self.run_at(15, 30)
        self.assertEqual(len(self.cards), 1)
        self.run_at(15, 47)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5, 0.8])
        self.run_at(16, 20)
        self.run_at(16, 40)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5, 0.8, 1.0])
        self.assertEqual([c['spend'] for c in self.cards], [75.0, 120.0, 150.0])
        self.run_at(18, 0)
        self.run_at(23, 0)
        self.assertEqual(len(self.cards), 3, 'a rerun posts nothing new')

    def test_a_pass_that_finds_two_thresholds_at_once_posts_the_higher_one_card(self):
        self.run_at(15, 47)
        self.assertEqual([(c['threshold'], c['crossed']) for c in self.cards], [(0.8, [0.5, 0.8])])
        self.run_at(15, 50)
        self.assertEqual(len(self.cards), 1)

    def test_each_card_names_the_session_spend_budget_top_3_workers_and_one_recommended_action(self):
        self.run_at(15, 5)
        self.run_at(16, 40)
        for card in self.cards:
            self.assertEqual(choices.problems(card['choices'], card['title']), [])
            self.assertEqual(len(card['top']), 3)
            self.assertIn('Fix approval noise', card['title'])
            self.assertIn('$150', card['title'] if card['threshold'] == 1.0 else card['why'] + '$150')
            for w in card['top']:
                self.assertIn(w['worker'], card['why'])
            self.assertEqual(sum(1 for c in card['choices'] if choices.is_recommended(c)), 1)
        first, breach = self.cards
        self.assertIn('75', first['title'])
        self.assertIn('over its $150 budget', breach['title'])
        recommended = lambda card: next(c['label'] for c in card['choices'] if choices.is_recommended(c))
        self.assertTrue(recommended(first).startswith('Switch '), recommended(first))
        self.assertEqual(recommended(breach), 'Hold new workers until tomorrow')
        self.assertTrue(any(c['label'].startswith("Raise today's budget to $") for c in first['choices']))

    def test_a_card_that_did_not_go_out_is_tried_again_next_pass(self):
        self.cards.clear()
        refused = spend.run_once(self.calls, resolve_fix, lambda card: False, self.state, now=self.at(15, 5), cfg=self.cfg)
        self.assertEqual(refused['posted'], [])
        self.run_at(15, 6)
        self.assertEqual(len(self.cards), 1)

    def test_a_per_session_budget_and_a_raised_budget_move_the_thresholds(self):
        cfg = dict(self.cfg, per_session={SESSION: 300})
        spend.run_once(self.calls, resolve_fix, self.post, self.state, now=self.at(16, 40), cfg=cfg)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5], '$150 is half of a $300 budget: the 50% card, not the breach')
        self.assertIn('$300', self.cards[0]['title'])
        self.cards.clear()
        spend.raise_budget(self.state, '2026-11-26', SESSION, 450)
        spend.run_once(self.calls, resolve_fix, self.post, self.state, now=self.at(16, 41), cfg=cfg)
        self.assertEqual(
            self.cards, [], 'a raised budget of $450 is not yet at its next threshold ($225 for 50%... already posted for today)'
        )

    def test_the_next_day_starts_again(self):
        self.run_at(16, 40)
        calls = self.calls + [
            {
                'at': datetime(2026, 11, 27, 9, 0, tzinfo=ICT).timestamp(),
                'src': 'pi',
                'file': 'f',
                'cwd': '/w/orch',
                'model': 'm',
                'usd': 80.0,
            }
        ]
        spend.run_once(calls, resolve_fix, self.post, self.state, now=datetime(2026, 11, 27, 9, 1, tzinfo=ICT).timestamp(), cfg=self.cfg)
        self.assertEqual(len(self.cards), 2, 'the 27th has its own 50% card')
        self.assertEqual(self.cards[-1]['threshold'], 0.5)

    def test_no_card_stops_pauses_or_refuses_work(self):
        self.run_at(16, 40)
        text = ' '.join(json.dumps(c) for c in self.cards).lower()
        self.assertNotIn('stopped', text.replace('nothing is stopped', ''))
        self.assertTrue(all(c['choices'] and 'refuse' not in c['why'].lower() for c in self.cards))
        src = (ROOT / 'pane' / 'spend.py').read_text()
        for forbidden in ('subprocess', 'kill(', 'launch(', 'runpane'):
            self.assertNotIn(forbidden, src, 'spend.py only reads and posts a card')


if __name__ == '__main__':
    unittest.main()


class RealFixSession(unittest.TestCase):
    """The Fix Session's 26 Nov spend from the REAL billed calls of the retro (retro-data/calls.jsonl: 5,065 calls of the Fix Session's
    Pane workers and orchestrator, each trimmed to its time, model, token counts and worker name), priced by pane/spend.py with the
    list prices in fix-prices.json (a copy of ~/.pane/openrouter-prices.json). The code is not tuned to the retro's times: its pricing
    and its Pane-to-Session mapping reach $75, $120 and $150 EARLIER than the retro's 15:04, 15:46 and 16:39 ICT (see the status file)."""

    @classmethod
    def setUpClass(cls):
        prices = spend.load_prices(FIX / 'fix-prices.json')
        with gzip.open(FIX / 'fix-session-2026-11-26.jsonl.gz', 'rt') as rows:
            cls.calls = [
                {'at': r['ts'], 'src': r['src'], 'file': 'f', 'cwd': r['worker'], 'model': r['model'],
                 'usd': r['picost'] if r.get('picost') is not None and r['src'] == 'pi'
                 else spend.list_price(r['model'], prices, r['in'], r['out'], r['cr'], r['cw'], r['cw1h'])}
                for r in map(json.loads, rows)
            ]  # fmt: skip
        cls.calls.sort(key=lambda c: c['at'])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 's.json'
        self.cards = []

    def pass_at(self, h, m):
        at = datetime(2026, 11, 26, h, m, tzinfo=ICT).timestamp()
        return spend.run_once(self.calls, resolve_real, lambda c: self.cards.append(c) or True, self.state, now=at)

    def test_the_real_calls_total_what_the_ledger_says_and_every_one_is_priced(self):
        self.assertEqual(len(self.calls), 5065)
        self.assertTrue(all(c['usd'] > 0 for c in self.calls if c['src'] == 'cc'))
        led = spend.ledger(self.calls, resolve_real, '2026-11-26')[SESSION]
        self.assertAlmostEqual(led['total'], sum(c['usd'] for c in self.calls), places=4)
        self.assertEqual(round(led['total']), 359)

    def test_one_card_each_at_50_80_and_100_percent_within_a_minute_of_the_times_the_real_calls_reach_them(self):
        self.pass_at(14, 49)
        self.assertEqual(self.cards, [], 'nothing before the first threshold of $75 at 14:50 ICT')
        self.pass_at(14, 51)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5])
        self.pass_at(15, 19)
        self.assertEqual(len(self.cards), 1, 'the $120 mark is at 15:20')
        self.pass_at(15, 21)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5, 0.8])
        self.pass_at(15, 36)
        self.assertEqual(len(self.cards), 2, 'the $150 mark is at 15:37')
        self.pass_at(15, 38)
        self.assertEqual([c['threshold'] for c in self.cards], [0.5, 0.8, 1.0])
        for card, mark in zip(self.cards, (75, 120, 150)):
            self.assertTrue(mark <= card['spend'] < mark + 3, (mark, card['spend']))
        for hour in (16, 18, 23):
            self.pass_at(hour, 0)
        self.assertEqual(len(self.cards), 3, 'a rerun posts nothing new, and the $359 by midnight crosses no further threshold')

    def test_the_top_three_workers_on_each_card_are_the_real_ones(self):
        for h, m in [(14, 51), (15, 21), (15, 38)]:
            self.pass_at(h, m)
        self.assertEqual(len(self.cards), 3)
        tops = [[(w['worker'], round(w['usd'], 1)) for w in c['top']] for c in self.cards]
        self.assertEqual(tops[0], [('fix5-review-page', 18.0), ('baron-landing-reference', 10.0), ('fix4-loop-limit', 9.3)])
        self.assertEqual(tops[1][0][0], 'baron-landing-reference')
        self.assertEqual(sorted(w for w, _ in tops[2]), ['baron-landing-reference', 'fix5-review-page', 'orchestrator'])
        for card in self.cards:
            self.assertEqual(choices.problems(card['choices'], card['title']), [])
            self.assertEqual(sum(1 for c in card['choices'] if choices.is_recommended(c)), 1)
            for w in card['top']:
                self.assertIn(w['worker'], card['why'])

    def test_the_cards_come_earlier_than_the_retros_times_and_the_gap_is_known(self):
        """The retro had $75, $120, $150 at 15:04, 15:46, 16:39 ICT. These real calls reach them at 14:50, 15:20 and 15:37."""
        seen, total = {}, 0.0
        for c in self.calls:
            total += c['usd']
            for mark in (75, 120, 150):
                if total >= mark and mark not in seen:
                    seen[mark] = spend.datetime.fromtimestamp(c['at'], spend.tzinfo(spend.DEFAULT_TZ)).strftime('%H:%M')
        self.assertEqual(seen, {75: '14:50', 120: '15:20', 150: '15:37'})


def resolve_real(cwd):
    return SESSION, 'Fix approval noise', cwd
