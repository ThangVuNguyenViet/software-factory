"""Research and scouting run as Antigravity Orca workers on the Mac (owner, 6 Dec 2026): the design brief names the agent and model from
dispatcher.yaml roles.research; doctor says one line when agy cannot answer, and the brief's fallback is the pi-subagents researcher."""

import sys
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import doctor, ledger, steps, workers  # noqa: E402
from test_dispatch_tracer import REPO, issue  # noqa: E402


class Research(unittest.TestCase):
    def setUp(self):       # this machine's own probe result must not leak in
        import os, tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {'GOD_STATE_DIR': tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_the_design_brief_names_the_antigravity_agent_and_model_from_the_yaml(self):
        config = steps.load_config(ROOT / 'dispatcher.yaml')
        w = config.worker_for('research')
        self.assertEqual((w.agent, w.model, w.machine), ('antigravity', 'gemini-4-hydrogen-high', 'local'))
        task = ledger.parse_task(REPO, issue())
        brief = workers.brief(task, 'grill', 'grill')
        self.assertIn(f'--agent {w.agent} --model {w.model}', brief)
        self.assertIn('pi-subagents researcher', brief)                  # the fallback when agy fails
        self.assertNotIn(w.model, workers.brief(task, 'build', 'build'))  # the implementor does no research

    def test_a_session_on_a_machine_without_agy_is_told_to_use_the_researcher(self):
        task = ledger.parse_task(REPO, issue())
        brief = workers.brief(task, 'grill', 'grill', machine='brother-vm')
        self.assertNotIn('--agent antigravity', brief)
        self.assertIn('runs only on the Mac', brief)
        self.assertIn('pi-subagents researcher', brief)

    def test_doctor_says_one_line_when_agy_fails_and_nothing_when_it_answers(self):
        w = steps.Worker(agent='antigravity', model='gemini-4-hydrogen-high', effort=None, machine='local')
        ok = lambda *a, **k: NS(returncode=0, stdout='ok\n', stderr='')
        banned = lambda *a, **k: NS(returncode=1, stdout='', stderr='403 disabled for violation of Terms of Service')
        self.assertEqual(doctor.research_check(w, ok), [])
        got = doctor.research_check(w, banned)
        self.assertEqual(len(got), 1)
        self.assertIn('403', got[0])
        self.assertIn('pi-subagents researcher', got[0])
        self.assertEqual(doctor.research_check(steps.Worker(agent='pi'), banned), [])

    def test_once_agy_fails_the_brief_names_only_the_sonnet_researcher(self):
        # 6 Dec 2026: both Antigravity accounts banned; no session may start an agy worker that stalls on the 403
        import os, tempfile
        from dispatcher import workers
        w = steps.Worker(agent='antigravity', model='gemini-4-hydrogen-high', machine='local')
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, {'GOD_STATE_DIR': d}):
            doctor.research_check(w, lambda *a, **k: NS(returncode=1, stdout='', stderr='403'))
            line = workers.research_line(machine='local')
            self.assertIn('never start an agy worker', line)
            self.assertNotIn('worker-start --agent antigravity', line)
            doctor.research_check(w, lambda *a, **k: NS(returncode=0, stdout='ok', stderr=''))
            self.assertNotIn('never start an agy worker', workers.research_line(machine='local'))


class Renamed(unittest.TestCase):
    def test_a_repo_github_renamed_is_one_line_naming_both(self):
        names = {'a/belluni': 'a/braise-ai', 'a/braise-ai': 'a/braise-ai', 'a/x': 'a/x'}
        got = doctor.renamed_repos(['a/belluni', 'a/braise-ai', 'a/x'], gh=names.get)
        self.assertEqual(got, ['repo a/belluni is now a/braise-ai on GitHub and it is listed under both names: list it once, as '
                               'a/braise-ai, in dispatcher.yaml'])


if __name__ == '__main__':
    unittest.main()
