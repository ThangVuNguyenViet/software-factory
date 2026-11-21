"""The eligibility check: each rule, the decision model and its agent fallback, and the two places the owner reads the result."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import eligibility as e
import loop
import run_loop

SPEC = {'autostart': {'park': ['(?i)rate.?limit']}, 'eligibility': {'close_after_days': 60, 'model_calls': 2}}
NO_HISTORY = ({}, '')


def issue(number, title='Add a thing', body='', days=1, merged=(), repo='hackathon', updated='2026-11-01T00:00:00Z'):
    return {'source': 'github', 'repo': repo, 'own': True, 'base': '/nowhere', 'number': number, 'path': f'https://github.com/o/r/issues/{number}',
            'title': title, 'body': body, 'updated_at': updated, 'ticket_days': days, 'merged_pulls': list(merged), 'effort': 'GitHub'}


def never_asked(ticket, text):
    raise AssertionError(f"the model was asked about {ticket['number']}")


def run(tickets, ask=never_asked, every=None, history=NO_HISTORY, roots=None, deleted=lambda root, path: False, **kw):
    return e.eligibility(tickets, [], every or tickets, [], SPEC, roots or {}, history=history, ask=ask, deleted=deleted, **kw)


class Rules(unittest.TestCase):
    def test_a_commit_on_main_that_closes_it_proposes_to_close(self):
        _, _, close, _ = run([issue(7)], history=({7: ('abc1234', 'closes')}, ''))
        self.assertIn('commit abc1234 on main says it closes it', close[0]['reason'])
        self.assertEqual(close[0]['checked_by'], 'rules')

    def test_a_trailer_or_merged_pr_is_evidence_the_model_weighs_not_a_reason(self):
        seen = []
        def ask(ticket, text):
            seen.append(text)
            return ('done', None)
        _, _, close, _ = run([issue(5, merged=[40])], history=({5: ('abc1234', 'trailer')}, ''), ask=ask)
        self.assertIn('Already landed: merged PR 40 names it; commit abc1234 on main carries its Ticket trailer.', seen[0])
        self.assertIn('(merged PR 40 names it; commit abc1234 on main carries its Ticket trailer)', close[0]['reason'])
        self.assertEqual(close[0]['checked_by'], 'model')
        fresh, _, close, _ = run([issue(5, merged=[40])], ask=lambda t, x: ('ready', None))
        self.assertEqual((close, len(fresh)), ([], 1))

    def test_a_closing_commit_wins_over_a_newer_trailer(self):
        log = 'new\x00feat: x\n\nTicket: 9\x01old\x00fix: y\n\nCloses #9\x01older\x00chore\n\nTicket: 10\x01'
        named, messages = e.commit_names(log)
        self.assertEqual(named, {9: ('old', 'closes'), 10: ('older', 'trailer')})
        self.assertIn('feat: x', messages)

    def test_the_digest_stays_under_the_models_word_limit(self):
        text = e.digest(issue(1, title='Big ticket'), '## Why\n\n' + 'word ' * 500, ['merged PR 4 names it'])
        self.assertLessEqual(len(text.split()), e.DIGEST_WORDS + 5)
        self.assertLessEqual(len(text), e.DIGEST_CHARS)
        self.assertTrue(text.startswith('Big ticket. Already landed: merged PR 4 names it. Ticket: Why word'))

    def test_the_trailer_pattern_reads_ticket_and_closes_lines(self):
        found = [int(m.group(1) or m.group(2)) for m in e.TRAILER.finditer('fix: x\n\nCloses #12\nTicket: 13\nTicket: #14')]
        self.assertEqual(found, [12, 13, 14])

    def test_another_issue_that_supersedes_it_proposes_to_close(self):
        old, new = issue(8), issue(9, body='This supersedes #8 and keeps its scope.')
        fresh, _, close, _ = run([old], every=[old, new], ask=lambda t, x: ('ready', None))
        self.assertEqual([c['ticket']['number'] for c in close], [8])
        self.assertIn('hackathon#9 says it supersedes this', close[0]['reason'])
        self.assertEqual(fresh, [])

    def test_a_supersede_line_in_another_repository_does_not_count(self):
        old, other = issue(8), issue(9, body='Supersedes #8.', repo='software-factory')
        fresh, _, close, _ = run([old], every=[old, other], ask=lambda t, x: ('ready', None))
        self.assertEqual(close, [])
        self.assertEqual([t['number'] for t in fresh], [8])

    def test_a_ticket_whose_own_status_line_says_superseded_is_closed(self):
        _, _, close, _ = run([issue(3, body='Status: superseded by #4')])
        self.assertIn('its Status says superseded', close[0]['reason'])

    def test_a_title_on_the_parked_list_proposes_to_close(self):
        _, _, close, _ = run([issue(11, title='Per-key rate limit dashboard')])
        self.assertIn('parked list', close[0]['reason'])

    def test_paths_that_were_all_removed_propose_to_close(self):
        with tempfile.TemporaryDirectory() as root:
            ticket = issue(12, body='Change `services/old/app.ts` and `services/old/`.')
            _, _, close, _ = run([ticket], roots={'hackathon': Path(root)}, deleted=lambda r, p: True)
            self.assertIn('`services/old/app.ts`', close[0]['reason'])

    def test_a_path_still_there_or_never_there_keeps_it(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'services').mkdir()
            Path(root, 'services/app.ts').write_text('')
            kept = issue(13, body='Edit `services/app.ts`, drop `services/gone.ts`.')
            new = issue(14, body='Add `services/new.ts`.')
            fresh, _, close, _ = run([kept, new], roots={'hackathon': Path(root)}, deleted=lambda r, p: p == 'services/gone.ts',
                                     ask=lambda t, x: ('ready', None))
            self.assertEqual(close, [])
            self.assertEqual([t['number'] for t in fresh], [13, 14])

    def test_named_paths_skip_urls_placeholders_and_words(self):
        text = '`https://x.io/a.md` `<n>/x.py` `npm run` `docs/a.md:12` `src/` `~/x/y.py`'
        self.assertEqual(e.named_paths(text), ['docs/a.md', 'src/'])

    def test_an_old_ticket_is_proposed_for_its_age_only(self):
        _, _, close, _ = run([issue(15, days=90)])
        self.assertIn('not updated for 90 days (age only, not a verdict)', close[0]['reason'])

    def test_running_work_is_never_judged(self):
        ticket = issue(16, merged=[1])
        fresh, _, close, _ = e.eligibility([ticket], [], [ticket], ['hackathon#16'], SPEC, {}, history=NO_HISTORY, ask=never_asked)
        self.assertEqual((len(fresh), close), (1, []))
        self.assertNotIn('body', fresh[0])


class Model(unittest.TestCase):
    def test_a_ticket_no_rule_closes_asks_the_model_once_and_caches_its_answer(self):
        cache, asked = {}, []
        def ask(ticket, text):
            asked.append(ticket['number'])
            return ('done', None)
        _, _, close, _ = run([issue(20)], ask=ask, cache=cache)
        self.assertEqual(asked, [20])
        self.assertIn('The decision model reads the ticket text as work that is already built. It read a short digest', close[0]['reason'])
        _, _, again, _ = run([issue(20)], cache=cache)
        self.assertEqual(len(again), 1)

    def test_a_changed_issue_is_asked_again(self):
        cache = {}
        run([issue(21)], ask=lambda t, x: ('ready', None), cache=cache)
        asked = []
        run([issue(21, updated='2026-11-09T00:00:00Z')], ask=lambda t, x: asked.append(1) or ('ready', None), cache=cache)
        self.assertEqual(asked, [1])

    def test_each_event_asks_at_most_model_calls_times(self):
        asked = []
        fresh, _, _, unchecked = run([issue(n) for n in (30, 31, 32)], ask=lambda t, x: asked.append(t['number']) or ('ready', None))
        self.assertEqual(asked, [30, 31])
        self.assertEqual(unchecked, ['hackathon#32'])
        self.assertEqual(len(fresh), 3)

    def test_a_failing_model_stops_asking_and_backs_off(self):
        cache, asked = {}, []
        fresh, _, close, unchecked = run([issue(40), issue(41)], ask=lambda t, x: asked.append(1) or (None, None), cache=cache, now=1000)
        self.assertEqual((asked, close, len(fresh)), ([1], [], 2))
        self.assertEqual(unchecked, ['hackathon#40', 'hackathon#41'])
        self.assertEqual(cache['_unavailable_until'], 1000 + 60 * 60)
        run([issue(40)], cache=cache, now=2000)  # inside the back-off: never_asked would raise

    def test_a_pause_goes_to_the_agent_and_is_not_asked_again(self):
        pending = {}
        pause = {'run_id': 'r1', 'proposed': 'obsolete'}
        fresh, _, _, unchecked = run([issue(50)], ask=lambda t, x: (None, pause), pending=pending)
        key = e.cache_key(issue(50), e.digest(issue(50), '', []))
        self.assertEqual(pending[key], {'ticket': 'hackathon#50', 'title': 'Add a thing', 'url': issue(50)['path'], 'run_id': 'r1', 'proposed': 'obsolete'})
        self.assertEqual((len(fresh), unchecked), (1, ['hackathon#50']))
        run([issue(50)], pending=pending)  # waiting on the agent: never_asked would raise

    def test_the_agents_answer_resumes_the_run_and_is_used_next_event(self):
        with tempfile.TemporaryDirectory() as folder:
            cache_path, pending_path = Path(folder, 'cache.json'), Path(folder, 'pending.json')
            key = e.cache_key(issue(51), e.digest(issue(51), '', []))
            e.save_json({key: {'ticket': 'hackathon#51', 'run_id': 'r9'}}, pending_path)
            resumed = []
            e.answer(key, 'obsolete', cache_path, pending_path, resume=lambda run_id, verdict: resumed.append((run_id, verdict)))
            self.assertEqual(resumed, [('r9', 'obsolete')])
            self.assertEqual(e.load_json(pending_path), {})
            _, _, close, _ = run([issue(51)], cache=e.load_json(cache_path))
            self.assertIn('The agent reads the ticket text as out of date or no longer wanted.', close[0]['reason'])
            self.assertEqual(close[0]['checked_by'], 'agent')
            with self.assertRaises(SystemExit):
                e.answer(key, 'maybe', cache_path, pending_path)

    def test_skill_run_output_is_read_as_a_verdict_or_a_pause(self):
        self.assertEqual(e.read_run(0, json.dumps({'state': {'verdict': 'done'}})), ('done', None))
        unsure = ('The decision model is unsure about step verdict. It proposes {"verdict": "done"} for this state:\n{}\n'
                  '---\nAnswer {} to accept, then run: skill-run --resume ab12 --input <answer.json>')
        self.assertEqual(e.read_run(0, unsure), (None, {'run_id': 'ab12', 'proposed': 'done'}))
        failed = 'The decision model could not answer step verdict (X), so answer it yourself.\n then run: skill-run --resume cd34 --input <a>'
        self.assertEqual(e.read_run(0, failed), (None, {'run_id': 'cd34', 'proposed': None}))
        self.assertEqual(e.read_run(1, ''), (None, None))
        self.assertEqual(e.read_run(0, 'garbage'), (None, None))

    def test_the_procedure_asks_one_choice_with_the_three_verdicts(self):
        import yaml
        text = (loop.SKILL / 'eligibility/SKILL.md').read_text()
        procedure = yaml.safe_load(text.split('```yaml')[-1].split('```')[0])
        step = procedure['steps'][0]
        self.assertEqual((step['kind'], set(step['questions']['verdict']['criteria'])), ('decision', set(e.VERDICTS)))


class Shown(unittest.TestCase):
    CLOSE = [{'ticket': issue(5), 'reason': 'Reasons: merged PR 40 names it.', 'checked_by': 'rules'}]

    def test_needs_review_shows_ready_to_start_and_propose_to_close(self):
        text = loop.review_list([], [], proposed=[], to_close=self.CLOSE, not_checked=['hackathon#9', 'hackathon#10'], with_agent=1)
        self.assertIn('## Propose to close', text)
        self.assertIn('**hackathon#5**: Add a thing. Reasons: merged PR 40 names it. Reply `close 5`.', text)
        self.assertIn('Decide whether to close the 1 ticket under Propose to close', text)
        self.assertIn("Not checked yet, so they stay in Ready to start: 1 wait for the agent's answer (the decision model was unsure or failed), 1 for the decision model at the next event.", text)

    def test_a_number_two_proposals_share_is_named_in_full(self):
        both = [{'ticket': issue(5), 'reason': 'r.'}, {'ticket': issue(5, repo='software-factory'), 'reason': 'r.'}]
        self.assertEqual(loop.close_command(both[1], both), 'close software-factory#5')


class Close(unittest.TestCase):
    SOURCES = {'hackathon': {'trackers': []}, 'software-factory': {'remote': 'https://github.com/ThangVuNguyenViet/software-factory'}}

    def test_close_closes_only_a_proposed_issue_with_its_reason(self):
        calls = []
        gh = lambda *args: calls.append(args) or SimpleNamespace(returncode=0, stdout='', stderr='')
        dispatch = {'to_close': [{'ticket': issue(5, repo='software-factory'), 'reason': 'Reasons: merged PR 40 names it.'}]}
        self.assertEqual(run_loop.close(['5'], dispatch, self.SOURCES, gh), {'closed': ['software-factory#5']})
        self.assertEqual(calls[0][:3], ('issue', 'close', '5'))
        self.assertIn('merged PR 40 names it', calls[0][calls[0].index('--comment') + 1])
        self.assertEqual(calls[0][-2:], ('--repo', 'ThangVuNguyenViet/software-factory'))
        with self.assertRaises(SystemExit):
            run_loop.close(['6'], dispatch, self.SOURCES, gh)
        self.assertEqual(len(calls), 1)

class LeftOutAtStart(unittest.TestCase):
    def test_the_owners_start_prints_the_brief_lines_the_ticket_leaves_out(self):
        # sf#205: `start <n>` shows the use case's lines that no open ticket covers and the owner has not parked.
        said = 'o/r#5: every start item is on the ticket\nLeft out of SALES-1: 1 line no open ticket covers and the owner has not parked\n  · SALES-1.L01: x\n'
        asked = []
        tickets = [{'source': 'github', 'repo': 'r', 'number': 5, 'path': 'https://github.com/o/r/issues/5'}, {'source': 'file', 'repo': 'r', 'number': 6}]
        out = run_loop.left_out(tickets, lambda repo, n: asked.append((repo, n)) or said)
        self.assertEqual(asked, [('o/r', '5')])
        self.assertEqual(out, {'r#5': 'Left out of SALES-1: 1 line no open ticket covers and the owner has not parked\n  · SALES-1.L01: x'})
        self.assertEqual(run_loop.left_out(tickets[:1], lambda repo, n: 'o/r#5: every start item is on the ticket\n'), {})


if __name__ == '__main__':
    unittest.main()
