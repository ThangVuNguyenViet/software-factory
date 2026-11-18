"""skills/propose run as a graph by bin/skill-run and the real aip, with GitHub replaced by recorded responses (tests/fixtures/propose).
The agent's and the owner's answers are given on resume, so the run goes through every script step: the map read in one call, earlier
research with the grill answers saved, and the tickets filed once, however often the filing step runs."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / 'skills' / 'propose'
SKILL_RUN = ROOT / 'bin' / 'skill-run'
FIXTURES = ROOT / 'tests' / 'fixtures' / 'propose'
REPO = 'ThangVuNguyenViet/software-factory'


@unittest.skipUnless(shutil.which('aip'), 'aip is not installed')
class ProposeSkill(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))
        self.checkout = self.dir / 'project'
        self.checkout.mkdir()
        gh = self.dir / 'gh'
        gh.write_text(f'#!/bin/sh\nexec {sys.executable} {FIXTURES / "fake_gh.py"} "$@"\n')
        gh.chmod(0o755)
        self.state = self.dir / 'gh-state.json'
        recorded15 = json.loads((FIXTURES / 'recorded' / 'issue-15.json').read_text())
        map13 = {
            'id': 7_000_000_013,
            'number': 13,
            'title': 'Wayfinder: production night watch',
            'html_url': f'https://github.com/{REPO}/issues/13',
        }
        self.state.write_text(
            json.dumps({'issues': {REPO: [recorded15, map13]}, 'sub_issues': {}, 'blocked_by': {}, 'calls': [], 'next': 100})
        )
        empty = self.dir / 'empty'
        empty.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ('TYPESAFE_API_KEY', 'FASTINO_API_KEY')}
        self.env = env | {
            'FACTORY_GH': str(gh),
            'FAKE_GH_STATE': str(self.state),
            'FACTORY_MEMORY_DIRS': str(empty),
            'FACTORY_RESEARCH_DIRS': str(empty),
            'SKILL_RUN_HOME': str(self.dir / 'home'),
            'SKILL_RUN_ENV_FILE': str(self.dir / 'no.env'),
            'AIP_HOME': str(self.dir / 'aip'),
            # Plain aip whatever runs on this Mac: a live durable worker (libexec/durable-run) would otherwise take the run.
            'SKILL_RUN_DURABLE': '0',
            'PATH': f'{Path(sys.executable).parent}:{os.environ["PATH"]}',
        }

    def tool(self, *arguments, answer=None):
        command = [str(SKILL_RUN), *arguments]
        if answer is not None:
            path = self.dir / 'answer.json'
            path.write_text(json.dumps(answer))
            command += ['--input', str(path)]
        run = subprocess.run(command, capture_output=True, text=True, env=self.env, cwd=self.checkout, check=False)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def run_id(self):
        return next((self.dir / 'home' / 'runs' / 'paused').glob('*.json')).stem

    def resume(self, answer):
        return self.tool('--resume', self.run_id(), answer=answer)

    def start(self, signal='CareHub owners ask to be told when a runbook fails at night.'):
        start = self.dir / 'start.json'
        start.write_text(json.dumps({'signal': signal, 'map': '13'}))
        return self.tool(str(SKILL), '--workdir', str(self.checkout), '--input', str(start))

    def folder(self):
        return next((self.dir / 'home' / 'runs' / 'propose').iterdir())

    def test_the_skill_is_valid_aip(self):
        run = subprocess.run(['aip', 'validate', str(SKILL)], capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_its_issue_tracker_reference_is_the_repositorys(self):
        self.assertEqual(
            (SKILL / 'references' / 'issue-tracker.md').read_text(), (ROOT / 'docs' / 'agents' / 'issue-tracker.md').read_text()
        )

    def test_a_signal_not_worth_an_idea_files_nothing(self):
        paused = self.start()
        self.assertIn('worth_proposing', paused)
        self.assertIn('Night watch sorts incidents by fixed rules', paused, 'the decision sees the frontier read by script')
        done = json.loads(self.resume({'worth_proposing': False}))
        self.assertEqual(done['state'], {'proposed': [], 'outcome': 'nothing-to-propose'})

    def test_a_proposal_runs_from_the_map_to_filed_tickets_and_saves_the_grill(self):
        self.start()
        pick = self.resume({'worth_proposing': True})
        self.assertIn('# Pick the idea', pick)
        grill = self.resume(
            {
                'idea': 'Owners hear when a runbook fails',
                'effort': 'night-watch',
                'terms': 'runbook alert owner',
                'questions': ['Alert by email or push?'],
            }
        )
        self.assertIn('# Grill the owner', grill)
        self.assertIn("'source': 'issue'", grill, 'the grill sees what find-prior-research found')
        flows = self.resume({'answers': [{'question': 'Alert by email or push?', 'answer': 'Email'}]})
        self.assertIn('# Check the flow', flows, 'batch-grill-me is followed by the optional flow-promises step')
        self.assertIn('docs/flows/<flow>/', flows)
        research = self.resume({'flow': 'skipped: one person reads one email'})
        self.assertIn('# Research only what is missing', research)
        log = self.checkout / 'docs' / 'wayfinder' / 'night-watch' / 'assets' / 'grill-log.jsonl'
        self.assertEqual([json.loads(line)['answer'] for line in log.read_text().splitlines()], ['Email'])
        self.resume({'research_file': ''})
        verdict = self.resume({'explainer': 'skipped: a test'})
        self.assertIn("The owner's verdict", verdict)
        tickets = self.resume({'approved': 'ship', 'explainer_url': 'https://claude.ai/artifact/x'})
        self.assertIn('# Write the tickets', tickets)
        self.assertIn('Flow promises: skipped: one person reads one email', tickets)
        path = self.folder() / 'tickets.yaml'
        path.write_text(
            f'repo: {REPO}\nmap: 13\ntickets:\n'
            '  - key: alert\n    title: Owners get an email when a night runbook fails\n    body: "## Why\\nOwners asked."\n'
            '  - key: test\n    title: The failed-runbook email is tested\n    blocked_by: [alert]\n    body: "## Why\\nSafety."\n'
        )
        done = json.loads(self.resume({'tickets': str(path)}))
        self.assertEqual(done['state']['outcome'], 'filed')
        self.assertEqual(done['state']['proposed'], [f'https://github.com/{REPO}/issues/101', f'https://github.com/{REPO}/issues/102'])
        github = json.loads(self.state.read_text())
        self.assertEqual(len(github['sub_issues'][f'{REPO}#13']), 2)
        self.assertEqual(len(github['blocked_by'][f'{REPO}#102']), 1)

        # The next proposal finds the owner's answer instead of asking again.
        found = subprocess.run(
            [str(ROOT / 'bin' / 'find-prior-research'), 'alert', 'email', '--no-issues'],
            capture_output=True,
            text=True,
            env=self.env,
            cwd=self.checkout,
            check=False,
        )
        self.assertIn('Alert by email or push?', found.stdout)


if __name__ == '__main__':
    unittest.main()
