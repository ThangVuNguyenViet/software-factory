"""#597: code checks for the design session and the review page; the worker's report runs a tick; a worker's question reaches the owner."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from dispatcher import askrelay, checks, host, reviewsession
from tests.test_dispatch_merge import block, issue, pr, worker
from tests.test_dispatch_tracer import REPO, Dispatch


def built_page(folder: Path) -> Path:
    """What `bin/ship review-page review` writes: an index.html with the generator mark."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'index.html').write_text(f'<!doctype html><html><head>{checks.GENERATOR}</head><body>x</body></html>')
    return folder


def grill_session(folder: Path, final=True, constraints='## Constraints\n\nNone.\n') -> Path:
    """A grill-with-ui session folder; its state names the design doc (written beside it), which carries `constraints` (ADR 0040)."""
    folder.mkdir(parents=True, exist_ok=True)
    qs = [{'id': 'q1', 'round': 1, 'title': 'Which button?', 'options': [{'k': 'A', 'text': 'CSV'}]}]
    if final:
        qs.append({'id': 'q2', 'round': 2, 'title': 'Approve spec / Change / Hold', 'options': [{'k': 'A', 'text': 'Approve spec'}]})
    doc = folder / 'export-design.md'
    doc.write_text('# Export\n\n## Decisions\n\nA CSV button.\n\n' + constraints)
    (folder / 'state.json').write_text(json.dumps({'questions': qs, 'doc': str(doc)}))
    return folder


def beat(home: Path):
    home.mkdir(parents=True, exist_ok=True)
    host.beat_file(home).write_text(f'{time.time()} 1\n')


class ScopeBleedRefusal(Dispatch):
    """sf#873, ADR 0044 (owner, 8 Dec 2026, Q4 A): worker-done refuses a build PR whose diff against its base shows files none of its own
    commits touch (#688), naming them and the fix; a clean stacked PR and a PR on main pass. Real git (a bare origin acme/app.git), fake
    GitHub."""

    def stacked(self, took_main: bool):
        from tests.test_scope_bleed import Repo
        r = Repo(self.root / 'git')
        r.branch('base', 'origin/main')
        r.commit('base.py')
        r.push('base')
        r.main_moves(680, 'week.py')
        r.branch('top', 'origin/base')
        r.commit('a.py')
        if took_main:
            r.merge('origin/main')
        r.push('top')
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])]),
                  prs={'12': {**pr(head=r.head(), files=('a.py', 'week.py') if took_main else ('a.py',)), 'branch': 'top', 'base': 'base'}})
        db = self.db()
        db['all_prs'] = [{'number': 12, 'headRefName': 'top', 'headRefOid': r.head()}]
        self.state_file.write_text(json.dumps(db))
        self.critic_decided()
        self.evidenced()
        return r

    def worker_done(self, r):
        return self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', str(built_page(self.root / 'page')),
                            '--repo-dir', str(r.dir))

    def test_a_stacked_pr_that_took_main_is_refused_with_its_files_and_the_fix(self):
        done = self.worker_done(self.stacked(took_main=True))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn('worker-done refused', done.stderr)
        self.assertIn('week.py', done.stderr)
        self.assertIn('merge origin/base', done.stderr)

    def test_a_clean_stacked_pr_is_accepted(self):
        done = self.worker_done(self.stacked(took_main=False))
        self.assertEqual(done.returncode, 0, done.stderr)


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

    def test_approve_refuses_a_design_doc_without_a_constraints_section(self):
        # ADR 0040 (sf#828, from carehub#1180): the owner sees each proposed constraint as a yes/no line before the build
        self.seed(issue())
        self.run_cli('tick')
        session = grill_session(self.root / 's', constraints='')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(session))
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertEqual(done.returncode, 2)
        self.assertIn('## Constraints', done.stderr)
        self.assertIn('ADR 0040', done.stderr)
        self.assertNotIn('approved:grill', self.labels())

    def test_approve_accepts_constraints_none_and_marked_lines(self):
        self.seed(issue())
        self.run_cli('tick')
        session = grill_session(self.root / 's', constraints='## Constraints\n\nNone.\n')
        self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(session))
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec')
        self.assertEqual(done.returncode, 0, done.stderr)
        marked = grill_session(self.root / 'm', constraints='## Constraints\n\n- At most 50 lines per buyer (owner, 7 Dec: "keep the cap")\n')
        self.assertIsNone(checks.grill_page_problem(str(marked)))

    def test_a_relative_doc_is_read_from_the_session_project(self):
        project = self.root / 'project'
        (project / 'docs').mkdir(parents=True)
        (project / 'docs' / 'x-design.md').write_text('# X\n')
        session = grill_session(self.root / 's')
        state = json.loads((session / 'state.json').read_text())
        state.update(doc='docs/x-design.md', project=str(project))
        (session / 'state.json').write_text(json.dumps(state))
        self.assertIn('## Constraints', checks.grill_page_problem(str(session)) or '')
        (project / 'docs' / 'x-design.md').write_text('# X\n\n## Constraints\n\nNone.\n')
        self.assertIsNone(checks.grill_page_problem(str(session)))

    def test_the_approve_question_must_be_in_the_last_round(self):
        session = grill_session(self.root / 's')
        state = json.loads((session / 'state.json').read_text())
        state['questions'].append({'id': 'q3', 'round': 3, 'title': 'One more thing'})
        (session / 'state.json').write_text(json.dumps(state))
        self.assertIsNotNone(checks.grill_page_problem(str(session)))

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

    def test_grill_ready_runs_a_tick_that_opens_the_page(self):
        self.seed(issue())
        self.run_cli('tick')
        beat(self.home)
        session = grill_session(self.root / 's')
        done = self.run_cli('grill-ready', f'{REPO}#7', '--url', 'http://localhost:1/', '--session', str(session))
        self.assertIn('gate-open', [a['action'] for a in self.actions(done)])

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
