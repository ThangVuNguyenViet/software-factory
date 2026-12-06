"""Code-heavy animation goes to a Fable worker (owner, 6 Dec 2026, sf#648): the design-session and implementor briefs name the agent
and model from dispatcher.yaml roles.animation; retro and verifier briefs carry no such line."""

import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger, steps, workers  # noqa: E402
from test_dispatch_tracer import REPO, issue  # noqa: E402


class Animation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = unittest.mock.patch.dict(os.environ, {'GOD_STATE_DIR': tmp.name})   # this machine's agy probe must not leak in
        env.start()
        self.addCleanup(env.stop)
        self.task = ledger.parse_task(REPO, issue())

    def config(self, animation):
        """The real dispatcher.yaml with roles.animation replaced (or removed when None), as the config every brief reads."""
        data = yaml.safe_load((ROOT / 'dispatcher.yaml').read_text())
        roles = data['worker'].setdefault('roles', {}) if 'roles' in data.get('worker', {}) else data.setdefault('roles', {})
        roles.pop('animation', None)
        if animation:
            roles['animation'] = animation
        path = self.dir / 'dispatcher.yaml'
        path.write_text(yaml.safe_dump(data))
        patch = unittest.mock.patch.object(steps, 'default_config_path', lambda: path)
        patch.start()
        self.addCleanup(patch.stop)

    def test_design_session_and_implementor_briefs_follow_roles_animation_and_retro_and_verifier_do_not(self):
        for model in ('test/fable-x', 'test/fable-y'):
            self.config({'agent': 'pi', 'model': model, 'effort': None})
            command = f'worker-start --agent pi --model {model}'
            for role, step in (('grill', 'grill'), ('prototype', 'prototype'), ('build', 'build')):
                self.assertIn(command, workers.brief(self.task, role, step), role)
            self.assertNotIn(command, workers.brief(self.task, 'verifier', 'verify'))
            self.assertNotIn(command, workers.brief(self.task, 'retro', 'retro'))

    def test_without_roles_animation_the_line_falls_back_to_the_fable_model(self):
        self.config(None)
        self.assertIn('worker-start --agent pi --model anthropic/claude-fable-5-2', workers.brief(self.task, 'build', 'build'))


if __name__ == '__main__':
    unittest.main()
