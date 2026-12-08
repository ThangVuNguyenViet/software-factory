"""ADR 0046 (owner, 8 Dec 2026): a repo listed under `hold:` in dispatcher.yaml is left alone by the tick: no worker, page or issue."""

import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_tracer import REPO, Dispatch, issue  # noqa: E402


class Hold(Dispatch):
    def hold_repos(self, *repos):
        data = yaml.safe_load(self.config.read_text())
        data['hold'] = list(repos)
        self.config.write_text(yaml.safe_dump(data))

    def test_a_held_repo_gets_no_action_and_lets_go_when_released(self):
        self.seed(issue(labels=['approved:grill']))
        self.hold_repos(REPO)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.actions(done), [])
        self.assertEqual(self.calls('orca', 'orchestration', 'worker-start'), [])
        self.assertEqual(self.labels(), {'step:grill', 'approved:grill'})
        self.hold_repos()
        done = self.run_cli('tick')
        self.assertIn('move', [a['action'] for a in self.actions(done)])


if __name__ == '__main__':
    unittest.main()
