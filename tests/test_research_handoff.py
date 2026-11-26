"""pane/steps/research-handoff hands off from sf-research to sf-matt-pocock in the same repo and Session with the
research artifact paths in the prompt. runpane is a fake on PATH that records what it was asked."""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'research-handoff'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a != '--json']
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': state.get('runs', [])}))
    elif args[:2] == ['profiles', 'launch']:
        if state.get('busy', 0) > 0:
            state['busy'] -= 1
            state['busy_seen'] = state.get('busy_seen', 0) + 1
            json.dump(state, open(state_path, 'w'))
            sys.exit('runpane: machine_busy: memory pressure is high')
        state['launched'].append(args)
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True, 'run': {'id': 'run-matt-1', 'paneId': 'pane-m', 'sessionId': 'sess-42'}}))
    elif args[:2] == ['sessions', 'associate']:
        state.setdefault('associated', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True}))
    else:
        sys.exit(f'fake runpane: {args}')
""")


FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state = json.load(open(os.environ['FAKE_STATE']))
    if sys.argv[1:3] == ['pr', 'list']:
        print(json.dumps(state.get('prs', [])))
    else:
        sys.exit(f'fake gh: {sys.argv[1:]}')
""")


def git(folder, *args):
    return subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True, text=True)


class ResearchHandoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        (self.bin / 'gh').write_text(FAKE_GH)
        (self.bin / 'gh').chmod(0o755)
        self.worktree = self.root / 'repo'
        self.worktree.mkdir()
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()
        self.state_path = self.root / 'state.json'
        self.state_path.write_text(json.dumps({'runs': [], 'launched': []}))

    def run_step(self, runs=(), pane_id='pane-1', **state):
        self.state_path.write_text(json.dumps({'runs': list(runs), 'launched': [], **state}))
        env = {
            **os.environ,
            'SF_PANE_PATH_PREFIX': str(self.bin),
            'HANDOFF_POLL': '0',
            'HANDOFF_WAIT': '0.5',
            'FAKE_STATE': str(self.state_path),
            'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
            'PANE_SCRATCH_DIR': str(self.scratch),
            'PANE_WORKSPACE_PATH': str(self.worktree),
            'PANE_SESSION_ID': pane_id,
            'SF_APPROVALS_DIR': str(self.root / 'approvals'),
        }
        done = subprocess.run([str(STEP)], env=env, capture_output=True, text=True, check=False, timeout=60)
        return done, json.loads(self.state_path.read_text())

    def test_handoff_carries_session_repo_harness_and_artifacts_to_sf_matt_pocock(self):
        git(self.worktree, 'init', '-q', '-b', 'main')
        (self.worktree / 'docs' / 'research').mkdir(parents=True)
        old_doc = self.worktree / 'docs' / 'research' / 'research-old.md'
        old_doc.write_text('historical doc\n')
        git(self.worktree, 'add', '-A')
        git(self.worktree, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'init')
        git(self.worktree, 'update-ref', 'refs/remotes/origin/main', 'HEAD')

        # Artifacts written during the research run: some in scratch, some in the worktree.
        (self.scratch / 'research.md').write_text('# UI Research\n')
        (self.scratch / 'references.json').write_text('[]\n')
        (self.scratch / 'round-1').mkdir()
        (self.scratch / 'round-1' / 'index.html').write_text('<html></html>\n')
        new_adr = self.worktree / 'docs' / 'decisions' / '0001-choice.md'
        new_adr.parent.mkdir(parents=True)
        new_adr.write_text('# ADR 1\n')

        self.chose_handoff()
        live_run = {
            'id': 'run-research-1',
            'paneId': 'pane-1',
            'sessionId': 'sess-42',
            'repoId': 'repo-7',
            'state': 'running',
            'prompt': 'Research competitor onboarding and queue architecture',
            'harness': {'router': 'pi', 'ui_researcher': 'pi', 'sota_researcher': 'pi'},
            'commands': {'pi': '/usr/local/bin/pi'},
            'history': [{'step': 'research', 'summary': '4 competitors crawled'}],
            'updatedAt': '2026-11-24T00:00:00Z',
        }
        done, state = self.run_step(runs=[live_run], pane_id='pane-1')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(state['launched']), 1)
        args = state['launched'][0]
        self.assertEqual(args[:3], ['profiles', 'launch', 'sf-matt-pocock'])
        self.assertIn('--yes', args)
        self.assertEqual(args[args.index('--repo') + 1], 'repo-7')
        self.assertEqual(args[args.index('--session') + 1], 'sess-42')
        self.assertEqual(state['associated'], [['--session', 'sess-42', '--pane', 'pane-m']], 'the new run joins the Session')
        self.assertEqual(args[args.index('--harness') + 1], 'pi')
        self.assertEqual(args[args.index('--command') + 1], 'pi=/usr/local/bin/pi')

        prompt = args[args.index('--prompt') + 1]
        self.assertIn('Original request: Research competitor onboarding and queue architecture', prompt)
        self.assertIn(str((self.scratch / 'research.md').resolve()), prompt)
        self.assertIn(str((self.scratch / 'references.json').resolve()), prompt)
        self.assertIn(str((self.scratch / 'round-1' / 'index.html').resolve()), prompt)
        self.assertIn(str(new_adr.resolve()), prompt)
        self.assertNotIn(str(old_doc.resolve()), prompt)

    def chose_handoff(self, key='proceed', via='orchestrator'):
        """The research card's recorded answer (pane/review_card.py): you chose the hand-off, which is its approval."""
        card = {'title': 'Are these changes good?', 'kind': 'review', 'via': via, 'key': key, 'artifact': '', 'answer': {'answer': key},
                'choices': [{'key': 'proceed', 'label': 'Hand the research to sf-matt-pocock to plan and build', 'recommended': True},
                            {'key': 'again', 'label': 'Research again'}, {'key': 'done', 'label': 'Done'}]}  # fmt: skip
        (self.scratch / 'final-card.json').write_text(json.dumps(card))

    def test_no_handoff_without_your_answer_choosing_it(self):
        (self.scratch / 'research.md').write_text('# UI Research\n')
        live_run = {'id': 'run-r', 'paneId': 'pane-1', 'state': 'running', 'prompt': 'Research', 'history': [], 'updatedAt': '1'}
        for key, via in (('done', 'orchestrator'), ('proceed', 'report')):
            self.chose_handoff(key, via)
            done, state = self.run_step(runs=[live_run], pane_id='pane-1')
            self.assertNotEqual(done.returncode, 0)
            self.assertIn('not approved', done.stderr)
            self.assertEqual(state['launched'], [])

    def researching(self, prompt):
        (self.scratch / 'research.md').write_text('# Research\n')
        self.chose_handoff()  # you chose the hand-off on the research card (main's approval rule)
        return {'id': 'run-research-1', 'paneId': 'pane-1', 'sessionId': 'sess-42', 'repoId': 'repo-7', 'state': 'running',
                'profile': 'sf-research', 'prompt': prompt, 'updatedAt': '2026-11-24T00:00:00Z'}  # fmt: skip

    def test_handoff_refuses_a_request_that_a_live_builder_run_already_has(self):
        runs = [self.researching('Export invoices, o/r#402'),
                {'id': 'run-by-hand', 'paneId': 'pane-9', 'sessionId': 'sess-42', 'state': 'running', 'profile': 'sf-matt-pocock',
                 'prompt': 'Plan and build o/r#402 now'}]  # fmt: skip
        done, state = self.run_step(runs=runs)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('sf-matt-pocock run run-by-hand (Pane pane-9) is already live', done.stderr)
        self.assertEqual(state['launched'], [])

    def test_handoff_ignores_an_ended_run_and_a_run_in_another_session(self):
        runs = [self.researching('Export invoices, o/r#402'),
                {'id': 'old', 'paneId': 'pane-8', 'sessionId': 'sess-42', 'state': 'ended', 'profile': 'sf-matt-pocock', 'prompt': 'o/r#402'},
                {'id': 'other', 'paneId': 'pane-9', 'sessionId': 'sess-other', 'state': 'running', 'profile': 'sf-matt-ticket', 'prompt': 'o/r#402'}]  # fmt: skip
        done, state = self.run_step(runs=runs)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(state['launched']), 1)

    def test_handoff_refuses_a_request_with_an_open_pr_naming_its_issue(self):
        prs = [{'number': 996, 'url': 'https://github.com/o/r/pull/996', 'title': 'Export invoices', 'body': 'Closes #402'},
               {'number': 997, 'url': 'https://github.com/o/r/pull/997', 'title': 'Other', 'body': 'Closes #4021'}]  # fmt: skip
        done, state = self.run_step(runs=[self.researching('Export invoices, #402')], prs=prs)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('PR #996 (https://github.com/o/r/pull/996) is already open', done.stderr)
        self.assertEqual(state['launched'], [])

    def test_machine_busy_is_a_wait_and_the_launch_goes_through_once_the_gate_opens(self):
        done, state = self.run_step(runs=[self.researching('Export invoices')], busy=2)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((state['busy_seen'], len(state['launched'])), (2, 1))
        self.assertIn('machine_busy', done.stderr)

    def test_machine_busy_for_good_fails_naming_the_wait(self):
        done, state = self.run_step(runs=[self.researching('Export invoices')], busy=10**6)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('Still waiting', done.stderr)
        self.assertEqual(state['launched'], [])

    def test_handoff_fails_cleanly_when_no_research_artifacts_or_summaries_exist(self):
        done, state = self.run_step(runs=[], pane_id='pane-1')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('nothing to hand off', done.stderr)
        self.assertEqual(state['launched'], [])


if __name__ == '__main__':
    unittest.main()
