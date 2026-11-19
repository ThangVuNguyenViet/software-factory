"""One ship round per run (sf#254), through the ticket run's one seam: a real `durable-run ticket` run of procedures/ticket on the fixture
of tests/test_ticket_run.py (fake gh, runpane, pi, claude and software-factory's bin/ship). It asserts what the owner sees: which steps
ran an agent and which ran a script, what each fresh reviewer was told and allowed, the branch the reviewers leave alone, the page, the
outcome, and that the owner's next round is a new run."""

import json
import re
import subprocess
import unittest
from pathlib import Path

from test_ticket_run import DURABLE, TicketFixture, git

STEPS_WITH_AGENTS = {'build', 'review', 'graphs', 'ui-review'}


class OneRoundTest(TicketFixture):
    def agents_ran(self, run):
        return [row['step'] for row in self.outcome(run)['steps'] if row.get('agent')]

    def answer(self, run, env=None):
        done = subprocess.run([str(DURABLE), 'answer', run], check=False, capture_output=True, text=True, env=env or self.env, timeout=120)
        return done

    def test_scripts_gate_and_publish_while_fresh_read_only_reviewers_write_the_review_and_graphs(self):
        self.worker()
        shown = self.shown(self.ticket())
        run, result = shown['run_id'], shown['result']
        self.assertEqual(result['outcome'], 'reviewed')
        self.assertEqual(result['pr'], 13)  # the ticket's own open PR, not a new one
        self.assertEqual(self.gh_calls('pr create'), [])

        # The deterministic part is scripts: no agent ran for the preflight, diff, gate, captures, page or close.
        self.assertEqual(self.agents_ran(run), ['build', 'review', 'graphs'])
        self.assertEqual(self.ship_calls(), ['preflight', 'path', 'diff', 'gate', 'review-page', 'publish'])
        self.assertEqual(len(self.argvs()), 3)

        # The build brief embeds tdd; the review brief embeds code-review's two axes, with the ticket, the diff, the builder's summary
        # and the work in flight, and nothing of the builder's conversation.
        build, review, graphs = self.briefs()
        self.assertIn('Rules of the loop', build)
        self.assertNotIn('Diagnosing Bugs', build)
        self.assertIn('preflight', build)
        for seen in ('**Standards**', '**Spec**', 'Make the widget', 'src/widget.py | 3', 'widget built by pi', '#12', 'graph-124'):
            self.assertIn(seen, review)
        self.assertIn('Mermaid', graphs)
        self.assertIn('widget built by pi', graphs)

        # Reviewers get read-only tools plus node (Pi's bash), never edit or write.
        for argv in self.argvs()[1:]:
            tools = argv[argv.index('--tools') + 1].split(',')
            self.assertNotIn('edit', tools)
            self.assertNotIn('write', tools)
            self.assertIn('bash', tools)
            self.assertIn('edit', argv[argv.index('--exclude-tools') + 1])

        # Both reviewers wrote and committed a file where they ran: neither reached the branch or the worktree.
        head = git(self.work, 'rev-parse', 'HEAD')
        self.assertEqual(head, result['head'])
        self.assertEqual(sorted(path.name for path in self.work.glob('by-*.txt')), ['by-pi-0.txt'])
        self.assertEqual(git(self.work, 'status', '--porcelain'), '')

        # The page has the review, the graphs, the gate and the merge command for this head; the outcome record says reviewed.
        page = Path(result['page']).read_text()
        for seen in ('No findings on either axis', 'ticket --&gt; widget', 'passed', f'ship merge 13 --commit {head}'):
            self.assertIn(seen, page)
        self.assertEqual(result['merge_command'], f'ship merge 13 --repo o/r --commit {head}')
        self.assertEqual(self.outcome(run)['outcome'], 'reviewed')
        handoff = json.loads((self.fake / 'reports' / head[:12] / 'handoff.json').read_text())
        self.assertEqual((handoff['summary'], handoff['head'], handoff['ticket']), ('widget built by pi', head, 'o/r#7'))

    def test_a_failed_preflight_stops_the_round_before_anything_ships_and_the_builder_fixes_it(self):
        (self.fake / 'preflight-fails').touch()
        self.worker()
        done = self.ticket()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('Step preflight failed', done.stdout)
        self.assertIn('E501 line too long', done.stdout)
        run = re.search(r'--resume (\w+)', done.stdout).group(1)
        self.assertEqual(self.ship_calls(), ['preflight'])  # no gate, no diff, no page
        self.assertEqual(self.gh_calls('pr create'), [])
        self.assertEqual(self.agents_ran(run), ['build'])

        # Fixed in the builder's tab: the same run carries on from the preflight.
        (self.fake / 'preflight-fails').unlink()
        again = self.answer(run)
        self.assertEqual(again.returncode, 0, again.stderr + again.stdout)
        self.assertEqual(json.loads(again.stdout)['result']['outcome'], 'reviewed')
        self.assertEqual(self.ship_calls()[:2], ['preflight', 'preflight'])

    def test_a_failed_gate_ends_the_round_as_gate_failed_with_no_reviewer_and_no_page(self):
        (self.fake / 'gate-fails').touch()
        self.worker()
        shown = self.shown(self.ticket())
        self.assertEqual(shown['result']['outcome'], 'gate-failed')
        self.assertIn('gate.json', shown['result']['next'])
        # The round's outcome names the failed step, its log and its last lines, so nobody reruns the gate by hand to see them.
        self.assertIn('It failed at tests (exit 1); log ', shown['result']['next'])
        self.assertIn('01-tests.log', shown['result']['next'])
        self.assertIn('FAIL src/widget.test.py::test_renders', shown['result']['next'])
        self.assertNotIn('page', shown['result'])
        self.assertEqual(self.agents_ran(shown['run_id']), ['build'])
        self.assertNotIn('publish', self.ship_calls())
        self.assertEqual(self.outcome(shown['run_id'])['outcome'], 'gate-failed')

    def test_a_gate_that_could_not_run_pauses_for_a_retry_instead_of_failing_the_round(self):
        (self.fake / 'gate-broken').touch()
        self.worker()
        done = self.ticket()
        self.assertIn('Step gate failed', done.stdout)
        self.assertIn('machine queue is not answering', done.stdout)
        run = re.search(r'--resume (\w+)', done.stdout).group(1)
        (self.fake / 'gate-broken').unlink()
        self.assertEqual(json.loads(self.answer(run).stdout)['result']['outcome'], 'reviewed')

    def test_a_reviewer_is_told_only_its_own_checkout_and_one_that_reaches_the_branch_is_refused(self):
        (self.fake / 'escape').touch()
        self.worker()
        done = self.ticket()
        self.assertIn('the reviewer changed the branch', done.stdout)
        review = self.briefs()[1]
        self.assertNotIn(f'in {self.work}.', review)
        self.assertIn('review-checkouts', review)
        self.assertNotIn('publish', self.ship_calls())

    def test_a_head_waiting_for_the_train_still_gets_its_page(self):
        (self.fake / 'gate-train').touch()
        self.worker()
        shown = self.shown(self.ticket())
        self.assertEqual(shown['result']['outcome'], 'reviewed')
        self.assertIn('waiting for the train', Path(shown['result']['page']).read_text())

    def capture_config(self, verdict):
        """ship.json: a capture command that writes one before/after pair when the change touches *.txt; the UI reviewer's verdict."""
        make = (
            "python3 -c \"import os, pathlib; d = pathlib.Path(os.environ['SHIP_REPORT']) / 'pairs'; d.mkdir(parents=True, exist_ok=True); "
            "[(d / f'home-{side}.png').write_bytes(b'png') for side in ('before', 'after')]\""
        )
        (self.work / 'ship.json').write_text(json.dumps({'gate': 'true', 'ui': {'globs': ['*.txt'], 'capture': make}}))
        git(self.work, 'add', 'ship.json')
        git(self.work, 'commit', '-qm', 'capture config')
        blocking = '- home: the save button overlaps the title' if verdict == 'fix' else '- None.'
        review = f'commit: HEADSHA\nreviewer: independent\ndisposition: {verdict}\n\n**Blocking**\n\n{blocking}\n\n**Notes**\n\n- None.\n\n**Pairs**\n\n- home: {verdict}\n'
        (self.fake / 'answers.json').write_text(json.dumps({'ui_review_md': review}))

    def test_captured_screens_get_a_fresh_ui_review_and_reach_the_page_when_it_ships(self):
        self.capture_config('ship')
        self.worker()
        shown = self.shown(self.ticket())
        run, result = shown['run_id'], shown['result']
        self.assertEqual(result['outcome'], 'reviewed')
        self.assertEqual(self.agents_ran(run), ['build', 'review', 'graphs', 'ui-review'])
        ui = self.briefs()[3]
        self.assertIn('You did not build it', ui)
        self.assertIn('home-after.png', ui)
        self.assertNotIn('No findings on either axis', ui)  # the UI reviewer never sees the code review
        page = Path(result['page']).read_text()
        self.assertIn('pairs/home-after.png', page)
        self.assertIn('disposition: ship', (self.fake / 'reports' / result['head'][:12] / 'ui-review.md').read_text())

    def test_a_ui_review_that_finds_a_blocking_problem_ends_the_round_as_ui_fix(self):
        self.capture_config('fix')
        self.worker()
        shown = self.shown(self.ticket())
        self.assertEqual(shown['result']['outcome'], 'ui-fix')
        self.assertIn('ui-review.md', shown['result']['next'])
        self.assertNotIn('publish', self.ship_calls())

    def test_a_handoff_of_a_new_head_supersedes_a_stopped_round_as_stale(self):
        (self.fake / 'preflight-fails').touch()
        self.worker()
        stopped = re.search(r'--resume (\w+)', self.ticket().stdout).group(1)
        (self.fake / 'preflight-fails').unlink()
        (self.work / 'widget.py').write_text('widget = 1\n')
        git(self.work, 'add', '.')
        git(self.work, 'commit', '-qm', 'fixed\n\nCloses #7')
        fresh = self.shown(self.ticket('--summary', 'fixed in my tab'))
        self.assertNotEqual(fresh['run_id'], stopped)
        self.assertEqual(fresh['result']['outcome'], 'reviewed')
        self.assertEqual(self.outcome(stopped)['outcome'], 'stale')
        self.assertIn('stale', self.page(stopped))

    def test_a_bug_is_diagnosed_before_it_is_built(self):
        (self.fake / 'labels.json').write_text(json.dumps(['bug']))
        self.worker()
        self.shown(self.ticket())
        build = self.briefs()[0]
        self.assertIn('Diagnosing Bugs', build)
        self.assertIn('Rules of the loop', build)
        self.assertLess(build.index('Diagnosing Bugs'), build.index('Rules of the loop'))

    def test_a_handed_off_build_runs_no_build_agent_and_the_owners_next_round_is_a_new_run(self):
        (self.work / 'widget.py').write_text('widget = 1\n')
        git(self.work, 'add', '.')
        git(self.work, 'commit', '-qm', 'widget\n\nCloses #7')
        self.worker()
        first = self.shown(self.ticket('--summary', 'built in my own tab'))
        self.assertEqual(first['result']['summary'], 'built in my own tab')
        self.assertEqual(first['result']['head'], git(self.work, 'rev-parse', 'HEAD'))
        self.assertEqual(self.agents_ran(first['run_id']), ['review', 'graphs'])
        before = self.outcome(first['run_id'])

        # The owner asks for changes; the builder commits them and hands off again: a new run, and the first one is left as it was.
        (self.work / 'widget.py').write_text('widget = 2\n')
        git(self.work, 'commit', '-qam', 'changes\n\nCloses #7')
        second = self.shown(self.ticket('--summary', "the owner's changes"))
        self.assertNotEqual(second['run_id'], first['run_id'])
        self.assertEqual(second['result']['outcome'], 'reviewed')
        self.assertEqual(self.outcome(first['run_id'])['steps'], before['steps'])
        self.assertEqual(self.outcome(first['run_id'])['result'], before['result'])


if __name__ == '__main__':
    unittest.main()
