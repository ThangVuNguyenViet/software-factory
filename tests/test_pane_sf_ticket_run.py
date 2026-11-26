"""sf-ticket runs in an isolated Pane (sf#254): Pane's headless daemon with its own PANE_DIR and HOME, the sf-ticket profile installed,
fake agents in every agent step, fake `claude` behind `runpane ask`, and a fixture software-factory whose `bin/ship` and `gh` are the
fakes of tests/ticket_fakes.py, so nothing reaches GitHub. The `run:` steps are the real pane/steps/sf-step and the real ticket-run
scripts. It asserts only what the owner sees: the run's steps, the cards it raised and their answers, the outcome record, and which
ship commands ran.

It needs the Pane app (`SF_PANE_APP`, default /Applications/Pane.app); without it the test is skipped, since the run is Pane's to make."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane' / 'testing'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from isolated_pane import FAKEBIN, PROFILES, IsolatedPane, pane_installed
from ticket_fakes import GH, SHIP

MERGE = 'Merge it at the head the page shows'

PROMPT = 'o/r#7: make the widget'
OWN_PR = {
    'number': 13,
    'title': 'The widget, first try',
    'headRefName': 'ticket-7',
    'body': 'Closes https://github.com/o/r/issues/7',
    'closingIssuesReferences': [],
    'files': [{'path': 'src/widget.py'}],
}
OTHER_PR = {
    'number': 12,
    'title': 'Nestle graph',
    'headRefName': 'graph-124',
    'body': 'Closes #3',
    'closingIssuesReferences': [{'number': 3}],
    'files': [{'path': 'src/graph.py'}],
}


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(pane_installed(), 'needs the Pane app (set SF_PANE_APP)')
class SfTicketRun(unittest.TestCase):
    def setUp(self):
        self.pane = IsolatedPane()
        self.addCleanup(self.pane.close)
        root = self.pane.root
        self.fake = root / 'fake'
        self.fake.mkdir()
        (self.fake / 'prs.json').write_text(json.dumps([OTHER_PR, OWN_PR]))
        bin_dir = root / 'fakes'
        bin_dir.mkdir()
        (bin_dir / 'gh').write_text(GH.format(python=sys.executable))
        (bin_dir / 'gh').chmod(0o755)

        # A fixture software-factory: the real profile steps, ticket-run scripts and UI-review check, and the fake bin/ship.
        self.sf = root / 'sf'
        shutil.copytree(ROOT / 'pane', self.sf / 'pane', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'procedures' / 'ticket', self.sf / 'procedures' / 'ticket', ignore=shutil.ignore_patterns('__pycache__'))
        # The capture and UI check scripts share the change-id carry (sf#320) with bin/ship.
        (self.sf / 'libexec').mkdir()
        for module in ('carry.py', 'same_change.py'):
            shutil.copy(ROOT / 'libexec' / module, self.sf / 'libexec' / module)
        # sf-step keeps the card's answer per head in the ship ledger (fix 8).
        (self.sf / 'loop' / 'scripts').mkdir(parents=True)
        shutil.copy(ROOT / 'loop' / 'scripts' / 'ledger.py', self.sf / 'loop' / 'scripts' / 'ledger.py')
        (self.sf / 'review').mkdir()
        for name in ('ui-review.mjs', 'ui-review-brief.md'):
            shutil.copy(ROOT / 'review' / name, self.sf / 'review' / name)
        (self.sf / 'bin').mkdir()
        (self.sf / 'bin' / 'ship').write_text(SHIP.format(python=sys.executable))
        (self.sf / 'bin' / 'ship').chmod(0o755)
        for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'sf']):
            git(self.sf, *args)

        self.pane.extra_env.update(
            SOFTWARE_FACTORY=str(self.sf),
            SF_MARKDOWN_PAGE=str(ROOT / 'review' / 'markdown-page.mjs'),  # the copy has no review/ page builder
            FAKE_DIR=str(self.fake),
            SF_PANE_PATH_PREFIX=f'{bin_dir}:{FAKEBIN}',
            SF_FAKE_AGENT_COMMITS='implement,try-it',
        )
        self.pane.start()
        print(f'\nisolated Pane {self.pane.version} at {root}', file=sys.stderr)
        self.pane.install_profile(PROFILES / 'sf-ticket.profile.yaml')
        self.repo = self.pane.fixture_repo('fixture', branches=['ticket-7'])
        self.origin = root / 'fixture-origin.git'

    # What the owner sees ------------------------------------------------------------------------------------------------------------

    def launch(self, script):
        return self.pane.launch('sf-ticket', PROMPT, self.repo, script=script)

    def outcome(self, run):
        return json.loads((self.pane.session_dir(run) / 'sf-runs' / run['id'] / 'outcome.json').read_text())

    def ship_calls(self):
        path = self.fake / 'ship.log'
        return path.read_text().splitlines() if path.exists() else []

    def gh_calls(self):
        path = self.fake / 'gh.log'
        return path.read_text().splitlines() if path.exists() else []

    def cards(self, run):
        return [(entry['step'], entry['took']) for entry in run['history'] if entry['by'] == 'you']

    def scratch(self):
        """The run's scratch folder: the one worktree Pane made for it."""
        (scratch,) = (self.pane.root / 'fixture' / 'worktrees').glob('*/.pane/scratch/sf-round.json')
        return scratch.parent

    def ended(self, run):
        return self.pane.wait(run['id'], lambda r: r['state'] in ('ended', 'failed'), timeout=120)

    # The cases ----------------------------------------------------------------------------------------------------------------------

    def test_a_ticket_goes_from_build_to_the_merge_card_and_merge_runs_our_script_at_the_reviewed_head(self):
        run = self.launch({'implement': ['pushed'], 'code-review': ['findings'], 'try-it': ['issues']})
        run = self.pane.waiting_on(run['id'], 'visual', timeout=240)

        # Scripts did the deterministic part with no agent: only the three agent steps got a brief.
        self.assertEqual(sorted(name.split('-', 1)[1] for name in self.pane.briefs()), [
            'code-review.brief.txt', 'implement.brief.txt', 'try-it.brief.txt',
        ])  # fmt: skip
        record = self.outcome(run)
        self.assertEqual(record['outcome'], 'reviewed')
        reviewed = record['reviewed_head']
        self.assertEqual(record['pr'], 13)  # the ticket's own open PR, continued on its branch
        self.assertEqual(record['merge_command'], f'ship merge 13 --repo o/r --commit {reviewed}')
        self.assertEqual(git(self.origin, 'rev-parse', 'refs/heads/ticket-7'), reviewed)

        # QA committed a fix after the gate, so the page step gated QA's head before building the page on it.
        verbs = [line.split(' ')[0] for line in self.ship_calls()]
        self.assertEqual(verbs, ['preflight', 'path', 'diff', 'gate', 'path', 'diff', 'gate', 'review-page', 'publish'])
        page = Path(record['page']).read_text()
        self.assertIn(f'ship merge 13 --commit {reviewed}', page)  # the terminal merge command stays on the page
        self.assertIn('fake code-review reported findings', page)  # findings go to the page, not back to the build
        self.assertIn('fake try-it reported issues', page)
        self.assertIn(reviewed, (self.scratch() / 'page.md').read_text())

        # The build brief carries the ticket, the work in flight and tdd; review and graphs never saw the builder's conversation.
        survey = (self.scratch() / 'survey.md').read_text()
        for seen in ('Make the widget', 'graph-124', 'src/graph.py', 'Rules of the loop'):
            self.assertIn(seen, survey)
        self.assertIn('.pane/scratch/survey.md', next(text for name, text in self.pane.briefs().items() if 'implement' in name))
        asked = [json.loads(line) for line in self.pane.ask_log.read_text().splitlines()]
        self.assertEqual(len(asked), 1)
        self.assertIn('Mermaid', asked[0]['question'])

        self.pane.answer(run, choice=MERGE)
        run = self.ended(run)
        self.assertEqual(run['state'], 'ended', run.get('error'))
        self.assertEqual(self.pane.steps(run), [
            ('survey', 'clear'), ('implement', 'pushed'), ('preflight', 'green'), ('gate', 'green'), ('seen', 'new'), ('code-review', 'findings'),
            ('asks', 'done'), ('try-it', 'issues'), ('page', 'built'), ('visual', MERGE), ('ship', 'merged'),
        ])  # fmt: skip
        self.assertEqual(self.cards(run), [('visual', MERGE)])
        self.assertEqual(self.ship_calls()[-1], f'merge 13 --repo o/r --commit {reviewed}')
        self.assertEqual(self.outcome(run)['merged'], reviewed)
        self.assertFalse([call for call in self.gh_calls() if call.startswith('pr merge')])  # never greenfield's gh pr merge
        # The card's Merge is kept for exactly this head, which bin/ship merge requires (fix 8).
        (decided,) = (self.pane.home / '.dsh' / 'state' / 'ship-ledger' / 'decisions').glob('o__r#13@*.json')
        self.assertEqual(decided.name, f'o__r#13@{reviewed}.json')
        self.assertEqual(json.loads(decided.read_text())['pick'], 'Merge')

    def test_a_red_preflight_goes_back_to_the_build_and_a_red_gate_ends_the_round_on_one_card(self):
        (self.fake / 'preflight-fails-once').touch()
        (self.fake / 'gate-fails').touch()
        run = self.launch({'implement': ['pushed', 'pushed']})
        run = self.pane.waiting_on(run['id'], 'stopped', timeout=240)

        self.assertEqual(self.pane.steps(run), [
            ('survey', 'clear'), ('implement', 'pushed'), ('preflight', 'red'), ('implement', 'pushed'), ('preflight', 'green'),
            ('gate', 'red'),
        ])  # fmt: skip
        second_build = [text for name, text in self.pane.briefs().items() if 'implement' in name][1]
        self.assertIn('preflight.md', second_build)
        self.assertIn('Preflight exited with 1', second_build)
        record = self.outcome(run)
        self.assertEqual(record['outcome'], 'gate-failed')
        self.assertIn('gate.json', record['next'])
        self.assertNotIn('page', record)
        self.assertFalse([line for line in self.ship_calls() if line.split(' ')[0] in ('review-page', 'publish', 'merge')])

        self.pane.answer(run, choice='End the round')
        run = self.ended(run)
        self.assertEqual(run['state'], 'ended')
        self.assertEqual(self.cards(run), [('stopped', 'End the round')])

    def test_a_push_after_the_page_makes_merge_refuse_the_moved_head(self):
        run = self.launch({'implement': ['pushed'], 'code-review': ['approved'], 'try-it': ['passed']})
        run = self.pane.waiting_on(run['id'], 'visual', timeout=240)
        reviewed = self.outcome(run)['reviewed_head']

        # Someone pushes to the branch after the page was built.
        other = self.pane.root / 'other-clone'
        git(self.pane.root, 'clone', '-q', '-b', 'ticket-7', str(self.origin), str(other))
        (other / 'late.txt').write_text('late\n')
        git(other, 'add', 'late.txt')
        git(other, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'late push')
        git(other, 'push', '-q', 'origin', 'ticket-7')

        self.pane.answer(run, choice=MERGE)
        run = self.pane.waiting_on(run['id'], 'stopped')
        self.assertEqual(self.pane.steps(run)[-1], ('ship', 'stopped'))
        record = self.outcome(run)
        self.assertEqual(record['outcome'], 'stale')
        self.assertIn(reviewed[:12], record['next'])
        self.assertFalse([line for line in self.ship_calls() if line.startswith('merge')])

    def test_a_same_content_rebase_after_the_page_goes_to_ship_merge_with_the_reviewed_patch_id(self):
        run = self.launch({'implement': ['pushed'], 'code-review': ['approved'], 'try-it': ['passed']})
        run = self.pane.waiting_on(run['id'], 'visual', timeout=240)
        record = self.outcome(run)
        reviewed, patch_id = record['reviewed_head'], record['reviewed_patch_id']
        self.assertRegex(patch_id or '', r'^[0-9a-f]{40}$')

        # main moves and the run's worktree is rebased onto it: a new head, the same change.
        worktree = self.scratch().parent.parent
        other = self.pane.root / 'main-clone'
        git(self.pane.root, 'clone', '-q', '-b', 'main', str(self.origin), str(other))
        (other / 'elsewhere.txt').write_text('main moved\n')
        git(other, 'add', 'elsewhere.txt')
        git(other, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'main moves')
        git(other, 'push', '-q', 'origin', 'main')
        git(worktree, 'fetch', '-q', 'origin')
        git(worktree, '-c', 'user.email=t@t', '-c', 'user.name=t', 'rebase', '-q', 'origin/main')
        git(worktree, 'push', '-q', '--force', 'origin', 'HEAD:ticket-7')
        rebased = git(worktree, 'rev-parse', 'HEAD')
        self.assertNotEqual(rebased, reviewed)

        self.pane.answer(run, choice=MERGE)
        run = self.ended(run)
        self.assertEqual(run['state'], 'ended', run.get('error'))
        self.assertEqual(self.ship_calls()[-1], f'merge 13 --repo o/r --commit {reviewed} --patch-id {patch_id}')
        self.assertEqual(self.outcome(run)['merged'], rebased)

    def test_the_owners_changes_end_the_round_and_start_a_new_run(self):
        run = self.launch({'implement': ['pushed'], 'code-review': ['approved'], 'try-it': ['passed']})
        run = self.pane.waiting_on(run['id'], 'visual', timeout=240)
        self.pane.answer(run, choice='Request changes')
        run = self.pane.waiting_on(run['id'], 'changes')
        self.pane.answer(run, text='Make the widget blue.')
        run = self.ended(run)

        self.assertEqual(run['state'], 'ended', run.get('error'))
        self.assertEqual(self.pane.steps(run)[-3:], [('visual', 'Request changes'), ('changes', 'answered'), ('new-run', 'launched')])
        record = self.outcome(run)
        self.assertEqual(record['outcome'], 'changes')
        self.assertEqual(record['changes'], 'Make the widget blue.')
        self.assertFalse([line for line in self.ship_calls() if line.startswith('merge')])
        # The send-back is this head's decision; the next round's head starts with none (fix 8).
        decided = self.pane.home / '.dsh' / 'state' / 'ship-ledger' / 'decisions' / f'o__r#13@{record["reviewed_head"]}.json'
        self.assertEqual(json.loads(decided.read_text())['pick'], 'Send back')

        following = self.pane.run(record['next_run'])
        self.assertNotEqual(following['id'], run['id'])
        self.assertEqual(following['sessionId'], run['sessionId'])
        self.assertIn('Make the widget blue.', following['prompt'])
        self.assertIn('o/r#7', following['prompt'])
        self.assertEqual(following['harness'], run['harness'])  # the same agents as the round it follows

    def test_a_head_waiting_for_the_train_still_gets_its_page_and_is_posted_to_start_it(self):
        (self.fake / 'gate-train').touch()
        run = self.launch({'implement': ['pushed'], 'code-review': ['approved'], 'try-it': ['passed']})
        run = self.pane.waiting_on(run['id'], 'visual', timeout=240)

        self.assertEqual(self.outcome(run)['outcome'], 'reviewed')
        self.assertIn('waiting for the train', Path(self.outcome(run)['page']).read_text())
        self.assertIn('local-ci post --report', '\n'.join(self.ship_calls()))  # posting the waiting head starts the train

    def test_a_prompt_that_names_no_ticket_is_refused_before_any_agent_runs(self):
        run = self.pane.launch('sf-ticket', 'make the widget', self.repo, script={})
        run = self.pane.waiting_on(run['id'], 'stopped', timeout=120)

        self.assertEqual(self.pane.steps(run), [('survey', 'refused')])
        record = self.outcome(run)
        self.assertEqual(record['outcome'], 'refused')
        self.assertIn('names no ticket', record['next'])
        self.assertEqual(self.pane.briefs(), {})  # no agent ran
        self.assertEqual(self.ship_calls(), [])

    def test_a_run_on_the_branch_of_another_open_pr_is_refused_before_any_agent_runs(self):
        # The survey holds at its `gh pr list` while the run's worktree is put on graph-124, the branch of open PR #12.
        (self.fake / 'gh-hold').write_text('')
        run = self.launch({})
        self.pane.wait(run['id'], lambda r: any('pr list' in line for line in self.gh_calls()), what='the survey reading the PRs')
        (worktree,) = (self.pane.root / 'fixture' / 'worktrees').glob('sf-ticket-*')  # the run's, not Pane's _reserve-* spare
        git(worktree, 'checkout', '-q', '-b', 'graph-124')
        (self.fake / 'gh-hold').unlink()
        run = self.pane.waiting_on(run['id'], 'stopped', timeout=120)

        self.assertEqual(self.pane.steps(run), [('survey', 'refused')])
        record = self.outcome(run)
        self.assertEqual(record['outcome'], 'refused')
        self.assertIn('graph-124, the branch of open PR #12', record['next'])
        self.assertEqual(self.pane.briefs(), {})  # no agent ran
        self.assertEqual(self.ship_calls(), [])

    def test_a_survey_in_the_main_checkout_is_refused(self):
        # Pane always runs a profile in a worktree of its own, so this runs the survey step in the main checkout as a tab of a live
        # run would: the run's Pane, Session folder and scratch folder in its environment.
        run = self.launch({'implement': ['needs you']})
        run = self.pane.waiting_on(run['id'], 'unblock-builder', timeout=120)
        main = self.pane.root / 'fixture'
        session, scratch = self.pane.root / 'main-session', self.pane.root / 'main-scratch'
        done = subprocess.run(
            [sys.executable, str(self.sf / 'pane' / 'steps' / 'sf-step'), 'survey'], cwd=main, capture_output=True, text=True, check=False,
            env={**self.pane.env(), 'PANE_SESSION_ID': run['paneId'], 'PANE_WORKSPACE_PATH': str(main), 'PANE_SCRATCH_DIR': str(scratch),
                 'PANE_SESSION_DIR': str(session), 'PANE_RUNPANE_BIN': self.pane.runpane_bin(), 'PATH': f'{self.pane.root / "fakes"}:{FAKEBIN}:/usr/bin:/bin'},
        )  # fmt: skip

        self.assertEqual(done.returncode, 1, done.stderr + done.stdout)
        record = json.loads((session / 'sf-runs' / run['id'] / 'outcome.json').read_text())
        self.assertEqual(record['outcome'], 'refused')
        self.assertIn('the main checkout', record['next'])
        self.assertFalse((scratch / 'survey.md').exists())  # no build brief for the main checkout
        self.assertEqual(git(main, 'status', '--porcelain'), '')  # nothing touched it

    def test_a_run_resumes_at_its_step_after_pane_restarts_without_running_anything_twice(self):
        run = self.launch({'implement': ['pushed'], 'code-review': ['approved'], 'try-it': ['passed']})
        run = self.pane.waiting_on(run['id'], 'visual', timeout=240)
        before = self.pane.steps(run)
        briefs, calls = sorted(self.pane.briefs()), self.ship_calls()

        self.pane.stop()
        self.pane.start()
        run = self.pane.waiting_on(run['id'], 'visual', timeout=120)

        self.assertEqual(self.pane.steps(run), before)  # still at the Merge card, with every finished step on record
        self.assertEqual(sorted(self.pane.briefs()), briefs)  # no agent started again
        self.assertEqual(self.ship_calls(), calls)  # no script ran again
        self.pane.answer(run, choice=MERGE)
        run = self.ended(run)
        self.assertEqual(run['state'], 'ended', run.get('error'))
        self.assertEqual(self.pane.steps(run)[-2:], [('visual', MERGE), ('ship', 'merged')])

    def test_the_same_ticket_started_twice_has_one_pane_on_its_prs_branch(self):
        # The first run continues PR #13 on ticket-7 and waits for the owner with its Pane on that branch.
        first = self.pane.waiting_on(self.launch({'implement': ['needs you']})['id'], 'unblock-builder', timeout=120)
        # The second start of o/r#7 is refused by that Pane: Pane keeps one Pane per branch, so no second branch is made.
        second = self.pane.waiting_on(self.launch({})['id'], 'stopped', timeout=120)
        self.assertEqual(self.pane.steps(second), [('survey', 'refused')])
        self.assertIn("PR #13's branch ticket-7 already has Pane", self.outcome(second)['next'])
        self.assertIn(first['paneId'], self.outcome(second)['next'])
        listed = git(self.pane.root / 'fixture', 'worktree', 'list', '--porcelain').splitlines()
        self.assertEqual([line for line in listed if line.startswith('branch ')].count('branch refs/heads/ticket-7'), 1)
        self.assertEqual(self.pane.steps(self.pane.run(first['id'])), [('survey', 'clear'), ('implement', 'needs you')])


if __name__ == '__main__':
    unittest.main()
