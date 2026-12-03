"""bin/sdlc brief-ledger: every brief line is a row, the live brief diffs against the saved copy, and only the owner parks a line (sf#204)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / 'libexec' / 'brief-ledger'
BRIEFS = ROOT / 'tests' / 'fixtures' / 'briefs'
NOV12 = BRIEFS / 'nestle-2026-11-12.md'
OCT30 = BRIEFS / 'nestle-2026-10-30.json'
CASES = ('SALES-1', 'MILO-1', 'CMS-2', 'BUC-2.2', 'FOOD-1')


class BriefLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / 'requirements'

    def tearDown(self):
        self.tmp.cleanup()

    def run_ledger(self, *args):
        return subprocess.run(
            [sys.executable, str(LEDGER), *args, '--dir', str(self.dir)], capture_output=True, text=True, cwd=ROOT, check=False
        )

    def init(self, case, quotes=True):
        done = self.run_ledger('init', str(NOV12), '--case', case, *(['--quotes', str(BRIEFS / f'{case}.quotes')] if quotes else []))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads((self.dir / f'{case}.json').read_text())

    def test_the_12_nov_briefs_give_the_lines_the_15_nov_check_read(self):
        # The 15 Nov brief check (nestle-vn) read the five focus briefs as 62 lines, 7 of them built.
        counts = {case: len(self.init(case)['lines']) for case in CASES}
        self.assertEqual(counts, {'SALES-1': 12, 'MILO-1': 10, 'CMS-2': 11, 'BUC-2.2': 15, 'FOOD-1': 14})
        self.assertEqual(sum(counts.values()), 62)
        sales = json.loads((self.dir / 'SALES-1.json').read_text())
        self.assertEqual(sales['lines'][0]['id'], 'SALES-1.L01')
        self.assertEqual(sales['lines'][0]['section'], 'Problem')
        self.assertEqual({r['status'] for r in sales['lines']}, {'not'})
        done = self.run_ledger('check')
        self.assertEqual(done.returncode, 0, done.stdout)
        done = self.run_ledger('report')
        self.assertIn('all: 0 of 62 built', done.stdout)

    def test_without_quotes_each_sentence_and_bullet_is_a_line(self):
        rows = self.init('MILO-1', quotes=False)['lines']
        self.assertEqual(rows[1]['quote'], 'Creators sell better – conversion by hook, format, offer and audience.')
        self.assertEqual([r['section'] for r in rows], ['Problem', 'Outcomes', 'Users', 'Users', 'Data', 'Tech'])

    def test_a_quote_not_in_the_brief_word_for_word_is_refused(self):
        quotes = Path(self.tmp.name) / 'bad.quotes'
        quotes.write_text('ranks next best moves by ROI\nranks moves by profit\n')
        done = self.run_ledger('init', str(NOV12), '--case', 'SALES-1', '--quotes', str(quotes))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('ranks moves by profit', done.stderr)

    def test_the_30_oct_copy_against_the_12_nov_copy_lists_what_the_brief_check_found(self):
        # The 15 Nov check: all five briefs changed since 30 Oct; SALES-1, MILO-1 and FOOD-1 ask for something different and CMS-2 is new.
        for case in CASES:
            self.init(case)
        said = {case: self.run_ledger('diff', case, '--from', str(NOV12), '--old', str(OCT30)).stdout for case in CASES}
        self.assertIn('eCommerce acceleration & predictive CRM. -> eCom Next Best Move', said['SALES-1'])
        self.assertIn('+ One daily growth hub: AI scans category and competitor activity', said['SALES-1'])
        self.assertIn('Daily Commercial Insight. -> AI-Powered Hybrid Affiliate Engine', said['MILO-1'])
        self.assertIn('- Every morning: what sold yesterday, where, why, and what to do today.', said['MILO-1'])
        self.assertIn('every line of the live brief is new', said['CMS-2'])
        self.assertIn('Insight Intelligence Hub. -> Consumer Intelligence Hub', said['BUC-2.2'])
        self.assertIn('Brand & commercial performance copilot. -> Insight-to-Action Copilot', said['FOOD-1'])
        self.assertTrue(all('no change' not in text for text in said.values()))
        self.assertIn('no change', self.run_ledger('diff', 'SALES-1', '--from', str(NOV12)).stdout)

    def test_a_changed_line_goes_back_to_not_until_a_ticket_covers_it(self):
        self.init('SALES-1')
        done = self.run_ledger('set', 'SALES-1.L08', '--status', 'part', '--ticket', '90')
        self.assertEqual(done.returncode, 0, done.stdout)
        live = Path(self.tmp.name) / 'live.md'
        live.write_text(NOV12.read_text().replace('Creator portfolios rebalanced monthly.', 'Creator portfolios rebalanced weekly.'))
        done = self.run_ledger('diff', 'SALES-1', '--from', str(live), '--apply')
        self.assertIn('~ Creator portfolios rebalanced monthly.\n  -> Creator portfolios rebalanced weekly.', done.stdout)
        self.assertIn('1 rows back to not, 0 added', done.stdout)
        row = next(r for r in json.loads((self.dir / 'SALES-1.json').read_text())['lines'] if r['id'] == 'SALES-1.L08')
        self.assertEqual((row['status'], row['tickets'], row['was_tickets']), ('not', [], ['90']))
        self.assertEqual(row['quote'], 'Creator portfolios rebalanced weekly.')

    def test_a_line_added_to_the_live_brief_becomes_a_new_row(self):
        self.init('MILO-1')
        live = Path(self.tmp.name) / 'live.md'
        live.write_text(NOV12.read_text().replace('- Affiliate creators\n', '- Affiliate creators\n- Retail media buyers\n'))
        done = self.run_ledger('diff', 'MILO-1', '--from', str(live), '--apply')
        self.assertIn('? new line no row covers: Retail media buyers', done.stdout)
        rows = json.loads((self.dir / 'MILO-1.json').read_text())['lines']
        self.assertEqual((rows[-1]['id'], rows[-1]['quote'], rows[-1]['status']), ('MILO-1.L11', 'Retail media buyers', 'not'))

    def test_check_warns_on_a_parked_row_with_no_owner_decision(self):
        self.init('CMS-2')
        path = self.dir / 'CMS-2.json'
        ledger = json.loads(path.read_text())
        ledger['lines'][0]['status'] = 'parked'
        ledger['lines'][0]['decision'] = 'pilot work'
        path.write_text(json.dumps(ledger))
        done = self.run_ledger('check')
        self.assertEqual(done.returncode, 0)  # advisory (owner, 2026-12-03): a warning, never a failure
        self.assertIn('warning (advisory)', done.stdout)
        self.assertIn('CMS-2.L01: parked with no owner decision', done.stdout)
        done = self.run_ledger(
            'set', 'CMS-2.L01', '--decision-by', 'owner', '--decision-date', '2026-11-12', '--decision-link', 'https://claude.ai/x/decision'
        )
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.run_ledger('check').returncode, 0)

    def test_check_warns_on_a_quote_its_saved_brief_no_longer_has(self):
        self.init('FOOD-1')
        path = self.dir / 'FOOD-1.json'
        ledger = json.loads(path.read_text())
        ledger['lines'][0]['quote'] = 'a line the brief never had'
        path.write_text(json.dumps(ledger))
        done = self.run_ledger('check', 'FOOD-1')
        self.assertEqual(done.returncode, 0)
        self.assertIn('FOOD-1.L01: the quote is no longer in', done.stdout)

    def test_a_handoff_pulls_every_person_message_and_each_ask_needs_an_answer(self):
        # 12 Nov 2026 (retro): the owner's UI point was in an AO (Pi) transcript, and the handoff extracted only the explainer asks.
        self.init('SALES-1')
        pi = Path(self.tmp.name) / 'pi.jsonl'
        pi.write_text(
            '\n'.join(
                json.dumps(x)
                for x in [
                    {'type': 'session', 'id': 's'},
                    {
                        'type': 'message',
                        'timestamp': '2026-11-12T10:20:00Z',
                        'message': {
                            'role': 'user',
                            'content': [
                                {'type': 'text', 'text': 'our current UI still need more work in order to conform with the new usecases'}
                            ],
                        },
                    },
                    {
                        'type': 'message',
                        'timestamp': '2026-11-12T10:21:00Z',
                        'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'ok'}]},
                    },
                    {
                        'type': 'message',
                        'timestamp': '2026-11-12T10:22:00Z',
                        'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'thanks'}]},
                    },
                ]
            )
        )
        claude = Path(self.tmp.name) / 'claude.jsonl'
        claude.write_text(
            '\n'.join(
                json.dumps(x)
                for x in [
                    {
                        'type': 'user',
                        'timestamp': '2026-11-12T10:28:00Z',
                        'message': {'role': 'user', 'content': 'SALES-1 explanation fits every part'},
                    },
                    {
                        'type': 'user',
                        'timestamp': '2026-11-12T10:29:00Z',
                        'message': {'role': 'user', 'content': [{'type': 'tool_result', 'content': 'tool output'}]},
                    },
                ]
            )
        )
        out = self.dir / 'handoffs' / 'h.md'
        done = self.run_ledger('handoff', str(pi), str(claude), '--out', str(out))
        self.assertEqual(done.returncode, 0, done.stderr)
        text = out.read_text()
        self.assertIn('ASK 2026-11-12T10:20:00Z (pi, pi.jsonl): our current UI still need more work', text)
        self.assertIn('ASK 2026-11-12T10:28:00Z (claude-code, claude.jsonl): SALES-1 explanation fits every part', text)
        self.assertIn('said 2026-11-12T10:22:00Z (pi, pi.jsonl): thanks', text)
        self.assertNotIn('tool output', text)
        done = self.run_ledger('check')
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout.count('an owner ask with no answer'), 2)
        out.write_text(
            text.replace('new usecases', 'new usecases -> https://github.com/Braise-Lab/nestle-vn/issues/66').replace(
                'fits every part', 'fits every part -> SALES-1.L01'
            )
        )
        self.assertEqual(self.run_ledger('check').returncode, 0)


FIT = ROOT / 'skills' / 'research-and-product-design' / 'references' / 'example-cms-2' / 'fit.json'


class BriefFit(BriefLedger):
    """The brief-fit table: every brief phrase to a screen, every other feature graded, and nothing designed until the owner has seen it."""

    def test_the_cms_2_table_cuts_8_screens_to_5_and_a_drawer_and_design_waits_for_the_owner(self):
        self.init('CMS-2')
        first = self.run_ledger('fit-check', 'CMS-2')
        self.assertEqual(first.returncode, 0)
        self.assertIn('no brief-fit table', first.stdout)
        shown = self.run_ledger('fit', 'CMS-2', '--file', str(FIT))
        self.assertIn('Screens: 8 before -> 5 plus 1 drawer', shown.stdout)
        self.assertEqual(self.run_ledger('fit-check', 'CMS-2').returncode, 0)
        refused = self.run_ledger('fit-check', 'CMS-2', '--design')
        self.assertEqual(refused.returncode, 0)
        self.assertIn('nothing is designed until they have', refused.stdout)
        self.run_ledger('fit', 'CMS-2', '--seen', '--by', 'owner', '--link', 'https://example.test/card')
        self.assertEqual(self.run_ledger('fit-check', 'CMS-2', '--design').returncode, 0)

    def test_a_feature_with_no_brief_phrase_is_priority_3_and_an_unserved_phrase_fails(self):
        self.init('CMS-2')
        fit = json.loads(FIT.read_text())
        fit['features'] = [f for f in fit['features'] if 'CMS-2.L08' not in (f.get('phrases') or [])]
        fit['features'].append({'name': 'A nice extra'})
        path = Path(self.tmp.name) / 'fit.json'
        path.write_text(json.dumps(fit))
        self.assertIn('P3  A nice extra', self.run_ledger('fit', 'CMS-2', '--file', str(path)).stdout)
        failed = self.run_ledger('fit-check', 'CMS-2')
        self.assertIn('CMS-2.L08: no screen or part serves this brief phrase', failed.stdout)


if __name__ == '__main__':
    unittest.main()


class StubsAndBuilt(unittest.TestCase):
    """sf#206: a STUB is declared in code, shows on the review page, and keeps its line from `built`; built needs a merged PR covering it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.repo)], check=True)
        done = subprocess.run(
            [sys.executable, str(LEDGER), 'init', str(NOV12), '--case', 'SALES-1', '--quotes', str(BRIEFS / 'SALES-1.quotes')],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        (self.repo / 'agent.ts').write_text('// STUB(SALES-1.L11): replies composed in code, #104\nexport const x = 1\n')
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'x'], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def run_ledger(self, *args, answers=None):
        env = dict(os.environ)
        if answers is not None:
            fake = self.repo / '.answers.json'
            fake.write_text(json.dumps(answers))
            env.update(
                SDLC_GH=str(ROOT / 'tests' / 'fixtures' / 'sdlc' / 'fake_gh.py'), SDLC_FAKE=str(fake), SDLC_FAKE_LOG=str(self.repo / '.log')
            )
        return subprocess.run([sys.executable, str(LEDGER), *args], cwd=self.repo, capture_output=True, text=True, env=env, check=False)

    def test_stubs_lists_every_stub_in_the_checkout(self):
        done = self.run_ledger('stubs')
        self.assertEqual(done.stdout.strip(), 'agent.ts:1: STUB(SALES-1.L11) replies composed in code, #104')

    def test_coverage_names_the_covered_lines_the_count_the_moves_and_the_stubs(self):
        base = subprocess.run(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(self.run_ledger('set', 'SALES-1.L03', '--status', 'part').returncode, 0)
        done = self.run_ledger('coverage', '--covers', 'SALES-1.L04', '--base', base)
        self.assertIn('SALES-1: 0 of 12 built (1 part, 11 not, 0 parked)', done.stdout)
        self.assertIn('SALES-1.L03 part (was not): ranks next best moves by ROI', done.stdout)
        self.assertIn('SALES-1.L04 not: across Traffic, CR and AOV', done.stdout)
        self.assertIn('STUB SALES-1.L11 agent.ts:1: replies composed in code, #104', done.stdout)
        html = self.run_ledger('coverage', '--covers', 'SALES-1.L04', '--html').stdout
        self.assertIn('<section data-brief-coverage>', html)
        self.assertIn('<p class="bad" data-stub="SALES-1.L11">', html)

    def test_built_needs_a_merged_pr_that_covers_the_line_and_no_stub(self):
        repo = 'Braise-Lab/nestle-vn'
        open_pr = {'merged_at': None, 'body': 'Covers: SALES-1.L01'}
        merged = {'merged_at': '2026-11-16T00:00:00Z', 'body': 'Closes #90'}
        answers = {
            f'repos/{repo}/pulls/7': open_pr,
            f'repos/{repo}/pulls/8': merged,
            f'repos/{repo}/issues/90': {'body': 'Covers: SALES-1.L01, SALES-1.L11'},
        }
        done = self.run_ledger('set', 'SALES-1.L01', '--status', 'built')
        self.assertIn('needs --pr N --repo OWNER/NAME', done.stdout)
        self.assertIn(
            'PR 7 has not merged',
            self.run_ledger('set', 'SALES-1.L01', '--status', 'built', '--pr', '7', '--repo', repo, answers=answers).stdout,
        )
        done = self.run_ledger('set', 'SALES-1.L02', '--status', 'built', '--pr', '8', '--repo', repo, answers=answers)
        self.assertIn('do not cover it', done.stdout)
        done = self.run_ledger('set', 'SALES-1.L11', '--status', 'built', '--pr', '8', '--repo', repo, answers=answers)
        self.assertIn('a STUB still names it (agent.ts:1)', done.stdout)
        done = self.run_ledger('set', 'SALES-1.L01', '--status', 'built', '--pr', '8', '--repo', repo, answers=answers)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('SALES-1.L01: built', done.stdout)
