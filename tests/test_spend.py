"""T-72 control 3: the spend ledger per Session and per day from recorded Pi and Claude Code session files (tests/fixtures/spend, trimmed
and anonymised), and the budget cards replayed on the Fix Session's 26 Nov spend (retro: $75 at 15:04, $120 at 15:46, $150 at 16:39 ICT)."""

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
    found = spend.calls(0, FIX / 'pi', FIX / 'claude', spend.load_prices(FIX / 'prices.json'))
    return found, spend.owners(owners['panes'], owners['sessions'])


class Ledger(unittest.TestCase):
    def test_totals_per_session_per_worker_with_model_match_the_hand_computed_values(self):
        found, resolve = fixture_calls()
        led = spend.ledger(found, resolve, '2026-11-26')
        self.assertEqual(set(led), {SESSION})
        row = led[SESSION]
        # Pi worker 1.50 + 2.25 (its own cost), Claude opus 2*4 + 100*20 + 10000*0.2 + 20000*2*4 = 164008 µ$ once (a repeated
        # message+request id is one call), Claude sonnet 1000*2 + 500*10 = 7000 µ$; orchestrator 4.00 + 1.00
        self.assertAlmostEqual(row['total'], 3.75 + 0.164008 + 0.007 + 5.0, places=6)
        by = {w['worker']: w for w in row['workers']}
        self.assertEqual([w['worker'] for w in row['workers']], ['orchestrator', 'fix7-grill'], 'workers by cost, highest first')
        self.assertAlmostEqual(by['fix7-grill']['usd'], 3.921008, places=6)
        self.assertEqual(by['fix7-grill']['model'], 'claude-opus-5-5')
        self.assertAlmostEqual(by['fix7-grill']['models']['claude-sonnet-5-5'], 0.007, places=6)
        self.assertAlmostEqual(by['orchestrator']['usd'], 5.0, places=6)
        self.assertEqual(by['orchestrator']['model'], 'claude-sonnet-5-5')

    def test_the_day_ends_at_ict_midnight_not_utc_midnight(self):
        found, resolve = fixture_calls()
        self.assertAlmostEqual(
            spend.ledger(found, resolve, '2026-11-27')[SESSION]['total'], 0.5, places=6, msg='17:01Z is 00:01 ICT on the 27th'
        )
        self.assertEqual(spend.day_of(datetime(2026, 11, 26, 16, 59, tzinfo=UTC).timestamp()), '2026-11-26')
        self.assertEqual(spend.day_of(datetime(2026, 11, 26, 17, 1, tzinfo=UTC).timestamp()), '2026-11-27')
        self.assertEqual(
            spend.day_of(datetime(2026, 11, 26, 17, 1, tzinfo=UTC).timestamp(), 'UTC'), '2026-11-26', 'the zone is configurable'
        )

    def test_a_cwd_with_no_pane_goes_to_no_session_and_an_unpriced_model_costs_nothing(self):
        owners = json.loads((FIX / 'owners.json').read_text())
        resolve = spend.owners(owners['panes'], owners['sessions'])
        self.assertEqual(resolve('/elsewhere/thing')[0], spend.NO_SESSION)
        self.assertEqual(resolve('/Users/dev/Workspace/software-factory/worktrees/fix7-grill/sub/dir')[2], 'fix7-grill')
        self.assertEqual(spend.list_price('mystery-model', {}, 1, 1, 1, 1), 0.0)

    def test_the_json_for_the_step_graph_is_stable(self):
        found, resolve = fixture_calls()
        a = spend.ledger_json(found, resolve, '2026-11-26')
        b = spend.ledger_json(list(reversed(found)), resolve, '2026-11-26')
        self.assertEqual(a, b)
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
