"""#597: code checks for the design session and the review page; the worker's report runs a tick; a worker's question reaches the owner."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from dispatcher import askrelay, checks, host, reviewsession, workers
from tests.test_dispatch_merge import block, issue, pr, worker
from tests.test_dispatch_tracer import REPO, Dispatch


def built_page(folder: Path) -> Path:
    """What `bin/ship review-page review` writes: an index.html with the generator mark."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'index.html').write_text(f'<!doctype html><html><head>{checks.GENERATOR}</head><body>x</body></html>')
    return folder


def grill_session(folder: Path, final=True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    qs = [{'id': 'q1', 'round': 1, 'title': 'Which button?', 'options': [{'k': 'A', 'text': 'CSV'}]}]
    if final:
        qs.append({'id': 'q2', 'round': 2, 'title': 'Approve spec / Change / Hold', 'options': [{'k': 'A', 'text': 'Approve spec'}]})
    (folder / 'state.json').write_text(json.dumps({'questions': qs}))
    return folder


def beat(home: Path):
    home.mkdir(parents=True, exist_ok=True)
    host.beat_file(home).write_text(f'{time.time()} 1\n')


class ReviewPageCheck(Dispatch):
    def build_issue(self):
        return issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])])

    def test_a_readme_saying_review_none_is_refused_for_a_non_docs_pr(self):
        self.seed(self.build_issue(), prs={'12': pr()})
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>Review: none</body></html>')
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', str(page))
        self.assertEqual(done.returncode, 2)
        self.assertIn('Review: none', done.stderr)
        self.assertIn('never no page', done.stderr)
        self.assertNotIn('"pr"', json.dumps(self.db()['issues'][0]['comments'][-1]))

    def test_a_missing_page_is_refused(self):
        self.seed(self.build_issue(), prs={'12': pr()})
        self.critic_decided()
        self.assertEqual(self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12').returncode, 2)
        self.critic_decided()
        self.assertEqual(self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', str(self.root / 'nope')).returncode, 2)

    def test_a_page_built_by_ship_review_page_is_accepted(self):
        self.seed(self.build_issue(), prs={'12': pr()})
        page = built_page(self.root / 'page')
        self.critic_decided()
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', str(page))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_build_without_critic_decide_is_refused(self):
        self.seed(self.build_issue(), prs={'12': pr()})
        page = built_page(self.root / 'page')
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', str(page))
        self.assertEqual(done.returncode, 2)
        self.assertIn('critic-decide', done.stderr)

    def test_a_docs_only_pr_needs_no_page(self):
        self.seed(self.build_issue(), prs={'12': pr(files=('docs/a.md', 'README.md'))})
        self.critic_decided()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_build_brief_says_review_none_means_no_critic(self):
        task = SimpleNamespace(id=f'{REPO}#7', number=7, repo=REPO, title='t', approvals=frozenset(), states=(), artifacts={})
        self.assertIn('never no page', workers.brief(task, 'build', 'build'))
        self.assertIn('never no page', workers.message(task, 'build', 'build'))


class GrillReadyCheck(Dispatch):
    def test_round_one_opens_the_page(self):
        # owner, 5 Dec 2026: a grill on brother-vm sat unseen at round 1, because grill-ready waited for the last round
        self.seed(issue())
        self.run_cli('tick')
        session = grill_session(self.root / 's', final=False)
        done = self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(session))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/').returncode, 2)

    def test_an_empty_session_is_refused(self):
        self.seed(issue())
        self.run_cli('tick')
        empty = self.root / 'e'
        empty.mkdir()
        (empty / 'state.json').write_text(json.dumps({'questions': []}))
        self.assertEqual(self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(empty)).returncode, 2)

    def test_approve_needs_the_final_approve_spec_round(self):
        self.seed(issue())
        self.run_cli('tick')
        session = grill_session(self.root / 's', final=False)
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(session))
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertEqual(done.returncode, 2)
        self.assertIn('ADR 0013', done.stderr)
        grill_session(self.root / 's')      # the last round is added
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_approve_question_must_be_in_the_last_round(self):
        session = grill_session(self.root / 's')
        state = json.loads((session / 'state.json').read_text())
        state['questions'].append({'id': 'q3', 'round': 3, 'title': 'One more thing'})
        (session / 'state.json').write_text(json.dumps(state))
        self.assertIsNotNone(checks.grill_page_problem(str(session)))

    def test_the_grill_brief_never_asks_to_skip(self):
        self.assertIn('ADR 0013', workers.PRIMARY_BRIEF)
        self.assertIn('never ask whether to skip', workers.PRIMARY_BRIEF.replace('you never ask', 'never ask'))


class TickAtOnce(Dispatch):
    def test_worker_done_runs_a_tick_at_once(self):
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])]), prs={'12': pr()})
        beat(self.home)
        page = built_page(self.root / 'page')
        self.critic_decided(decision='big')
        self.evidenced()
        done = self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', str(page))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('step:verify', self.labels())

    def test_grill_ready_runs_a_tick_that_posts_the_card(self):
        self.seed(issue())
        self.run_cli('tick')
        beat(self.home)
        session = grill_session(self.root / 's')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(session))
        self.assertTrue(list((self.home / 'outbox').glob('*.json')))

    def test_approve_runs_a_tick_at_once(self):
        self.seed(issue())
        self.run_cli('tick')
        beat(self.home)
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertIn('step:build', self.labels())

    def test_without_the_loop_nothing_ticks_here(self):
        self.seed(issue())
        self.run_cli('tick')
        self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertIn('step:grill', self.labels())


class Relay(Dispatch):
    def test_a_question_to_the_loop_becomes_a_page(self):
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])]))
        cfg = __import__('dispatcher.steps', fromlist=['x']).load_config(str(self.config))
        import os
        os.environ['FAKE_STATE'] = str(self.state_file)
        os.environ['PATH'] = f'{self.bin}:{os.environ["PATH"]}'
        wrote = askrelay.relay(cfg, self.home, mail=[{'id': 'm1', 'type': 'ask', 'from': 'ctx_aaaaaaaaaaaa', 'body': 'Skip the grill for this one?'}])
        self.assertEqual(wrote[0][0], f'{REPO}#7')
        ask = __import__('dispatcher.askpage', fromlist=['x']).open_asks(self.home)[0]
        self.assertIn('Skip the grill', ask['question'])
        self.assertTrue(ask['free_text'])

    def test_the_loop_reads_its_mail_each_round(self):
        seen = []
        beat_dir = self.home
        import os
        os.environ['ORCA_TERMINAL_HANDLE'] = 'term_x'
        try:
            host.loop(SimpleNamespace(machines={}), beat_dir, lambda c, s: 0, 1, 1, mail=lambda c, s: seen.append(1))
        finally:
            del os.environ['ORCA_TERMINAL_HANDLE']
        self.assertEqual(seen, [1])


class CommentKept(Dispatch):
    def test_a_comment_whose_send_failed_is_not_in_the_thread(self):
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader('dispatch_bin', str(Path(__file__).resolve().parent.parent / 'bin' / 'dispatch'))
        spec = importlib.util.spec_from_loader('dispatch_bin', loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        cfg = mod.steps.load_config(str(self.config))
        self.seed(issue(step='merge-gate', labels=['approved:grill'], comments=[block([worker('build', 'build')], {'pr': '12'})]))
        calls = []

        def boom(ref, subject, body, **kw):
            calls.append(1)
            raise mod.workers.OrcaError('send failed')
        mod.workers.send = boom
        import os
        os.environ['FAKE_STATE'] = str(self.state_file)
        os.environ['PATH'] = f'{self.bin}:{os.environ["PATH"]}'
        out = mod.comment_on_review(cfg, self.home, f'{REPO}#7', '', 'hello')
        self.assertFalse(out['ok'])
        self.assertEqual(reviewsession.thread_load(self.home / 'review-threads' / f'{REPO.replace("/", "__")}-7.json'), [])


if __name__ == '__main__':
    unittest.main()
