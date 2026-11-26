"""Model routing (sf#424): the Sonnet default check, the launcher and its ledger, escalation, and the per-model report."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import model_route

SETUP = ROOT / 'pane' / 'setup'
START = ROOT / 'libexec' / 'worker-start'
REPORT = ROOT / 'libexec' / 'model-report'
SESSIONS = ROOT / 'tests' / 'fixtures' / 'pi-sessions'
HAIKU_SESSION = 'a6e6b4f1-0000-4000-8000-000000000001'
OTHER_SESSION = 'b7c8d9e0-0000-4000-8000-000000000002'


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = self.root / 'ledger.jsonl'
        self.env = {**os.environ, 'SF_WORKER_MODELS_LEDGER': str(self.ledger), 'PI_CODING_AGENT_DIR': str(self.root / 'pi')}

    def run_cli(self, script, *args, env=None):
        return subprocess.run(
            [sys.executable, str(script), *args], capture_output=True, text=True, check=False, env={**self.env, **(env or {})}
        )

    def start(self, *args, **env):
        return self.run_cli(START, 'start', '--name', 'w', '--prompt', 'p', '--dry-run', *args, env=env)


class PiDefault(Base):
    def settings(self, content):
        (self.root / 'pi').mkdir(exist_ok=True)
        (self.root / 'pi' / 'settings.json').write_text(json.dumps(content))

    def test_check_shows_the_effective_default_and_flags_opus(self):
        self.settings({'defaultProvider': 'claude-code', 'defaultModel': 'claude-opus-5-5'})
        done = self.run_cli(SETUP, 'check', '--json')
        shown = json.loads(done.stdout)
        self.assertEqual(shown['effective']['piDefaultModel'], 'claude-opus-5-5')
        self.assertTrue(any('claude-opus-5-5' in n and 'install --pi-default-model' in n for n in shown['notes']))

    def test_sonnet_default_is_not_flagged(self):
        self.settings({'defaultProvider': 'claude-code', 'defaultModel': 'claude-sonnet-5-5'})
        shown = json.loads(self.run_cli(SETUP, 'check', '--json').stdout)
        self.assertEqual(shown['effective']['piDefaultModel'], 'claude-sonnet-5-5')
        self.assertFalse(any('default model' in n for n in shown['notes']))

    def test_install_sets_sonnet_and_keeps_every_other_key(self):
        self.settings({'defaultProvider': 'claude-code', 'defaultModel': 'claude-opus-5-5', 'theme': 'dark'})
        done = self.run_cli(SETUP, 'install', '--pi-default-model')
        self.assertEqual(done.returncode, 0, done.stderr)
        after = json.loads((self.root / 'pi' / 'settings.json').read_text())
        self.assertEqual(after, {'defaultProvider': 'claude-code', 'defaultModel': 'claude-sonnet-5-5', 'theme': 'dark'})

    def test_install_never_touches_the_real_settings(self):
        real = Path.home() / '.pi' / 'agent' / 'settings.json'
        before = real.read_bytes() if real.is_file() else None
        self.settings({})
        self.run_cli(SETUP, 'install', '--pi-default-model')
        self.assertEqual(real.read_bytes() if real.is_file() else None, before)


class Launcher(Base):
    def test_task_classes_pick_models(self):
        for task_class, model in [('mechanical', 'haiku-4-5'), ('coding', 'sonnet-5-5'), ('hard-debug', 'opus-5-5')]:
            done = self.start('--task-class', task_class, '--reason', 'r')
            self.assertEqual(done.returncode, 0, done.stderr)
            argv = json.loads(done.stdout)['argv']
            self.assertIn(
                f'pi --model claude-code/claude-{model}',
                ' '.join(argv) if model != 'haiku-4-5' else ' '.join(argv).replace('-20251001', ''),
            )
            self.assertEqual(argv[:5], ['agents', 'start', '--agent', 'pi', '--tool-command'])

    def test_unsure_defaults_to_sonnet(self):
        self.assertEqual(json.loads(self.start('--reason', 'r').stdout)['model'], 'sonnet')

    def test_a_launch_without_a_reason_is_refused(self):
        done = self.start('--task-class', 'coding')
        self.assertEqual(done.returncode, 2)
        self.assertIn('reason', done.stderr)

    def test_fable_needs_the_persons_words(self):
        self.assertEqual(self.start('--model', 'fable', '--reason', 'r').returncode, 2)
        self.assertEqual(self.start('--model', 'fable', '--reason', 'r', '--person-said', 'use fable').returncode, 0)

    def test_every_real_launch_writes_one_ledger_line(self):
        fake = self.root / 'runpane'
        fake.write_text('#!/bin/sh\necho \'{"ok":true,"paneId":"p1","panelId":"x1"}\'\n')
        fake.chmod(0o755)
        done = self.run_cli(
            START, 'start', '--name', 'w', '--prompt', 'p', '--todo', 'T-9', '--session', 's1', '--reason', 'tests first',
            '--task-class', 'coding', env={'SF_RUNPANE': str(fake)},
        )  # fmt: skip
        self.assertEqual(done.returncode, 0, done.stderr)
        (row,) = model_route.rows(self.ledger)
        self.assertEqual(
            {k: row[k] for k in ('session', 'todo', 'pane', 'panel', 'task_class', 'model', 'reason', 'attempt', 'escalated_from')},
            {'session': 's1', 'todo': 'T-9', 'pane': 'p1', 'panel': 'x1', 'task_class': 'coding', 'model': 'sonnet',
             'reason': 'tests first', 'attempt': 1, 'escalated_from': None},
        )  # fmt: skip
        self.assertIn('ts', row)


class Escalation(Base):
    def seed(self, *rows):
        for row in rows:
            model_route.append(row, self.ledger)

    def launch(self, model, **extra):
        return dict({'event': 'launch', 'todo': 'T-1', 'model': model, 'ts': 't', 'escalated_from': None}, **extra)

    def failed(self, model):
        return {'event': 'failed', 'todo': 'T-1', 'model': model, 'ts': 't'}

    def decide(self):
        return model_route.decide('T-1', self.ledger)

    def test_one_failure_retries_on_the_same_model(self):
        self.seed(self.launch('sonnet'), self.failed('sonnet'))
        self.assertEqual(self.decide()['action'], 'retry')

    def test_two_failures_escalate_one_step_up_each_time(self):
        for low, high in [('haiku', 'sonnet'), ('sonnet', 'opus')]:
            self.ledger.unlink(missing_ok=True)
            self.seed(self.launch(low), self.failed(low), self.failed(low))
            got = self.decide()
            self.assertEqual((got['action'], got['model'], got['escalated_from']), ('escalate', high, low))

    def test_after_the_one_escalation_it_stops(self):
        self.seed(
            self.launch('haiku'), self.failed('haiku'), self.failed('haiku'),
            self.launch('sonnet', escalated_from='haiku'), self.failed('sonnet'), self.failed('sonnet'),
        )  # fmt: skip
        self.assertEqual(self.decide()['action'], 'blocked')

    def test_opus_failing_twice_stops(self):
        self.seed(self.launch('opus'), self.failed('opus'), self.failed('opus'))
        self.assertEqual(self.decide()['action'], 'blocked')

    def test_the_launcher_escalates_once_then_exits_blocked(self):
        self.seed(self.launch('haiku'), self.failed('haiku'), self.failed('haiku'))
        done = self.start('--todo', 'T-1', '--reason', 'again')
        self.assertEqual(json.loads(done.stdout)['model'], 'sonnet')
        self.seed(self.launch('sonnet', escalated_from='haiku'), self.failed('sonnet'), self.failed('sonnet'))
        done = self.start('--todo', 'T-1', '--reason', 'again')
        self.assertEqual(done.returncode, 3)
        self.assertIn('blocked', done.stderr)


class Report(Base):
    def test_known_values_from_fixture_ledger_and_sessions(self):
        gh = self.root / 'gh'
        gh.write_text('#!/bin/sh\necho \'[{"number":11}]\'\n')
        gh.chmod(0o755)
        old = {'event': 'launch', 'todo': 'T-0', 'model': 'opus', 'ts': '2026-01-01T00:00:00Z'}
        rows = [
            old,
            {'event': 'launch', 'todo': 'T-1', 'model': 'haiku', 'ts': '2026-11-20T00:00:00Z'},
            {'event': 'launch', 'todo': 'T-2', 'model': 'haiku', 'ts': '2026-11-20T00:00:00Z'},
            {'event': 'done', 'todo': 'T-1', 'model': 'haiku', 'pr': 11, 'resume': HAIKU_SESSION, 'ts': '2026-11-20T01:00:00Z'},
            {'event': 'done', 'todo': 'T-2', 'model': 'haiku', 'pr': 12, 'resume': None, 'ts': '2026-11-20T01:00:00Z'},
            {'event': 'orchestrator', 'session': 's', 'resume': OTHER_SESSION, 'ts': '2026-11-20T00:00:00Z'},
        ]
        for row in rows:
            model_route.append(row, self.ledger)
        done = self.run_cli(REPORT, '--json', '--since', '2026-11-01', '--sessions-dir', str(SESSIONS), env={'SF_GH': str(gh)})
        self.assertEqual(done.returncode, 0, done.stderr)
        report = json.loads(done.stdout)
        haiku = report['models']['haiku']
        self.assertEqual((haiku['workers'], haiku['merged'], haiku['merge_rate']), (2, 1, 0.5))
        self.assertEqual(report['models']['opus']['workers'], 0)
        self.assertGreater(haiku['cost_per_merged_pr'], 0)
        self.assertEqual(haiku['cost_per_merged_pr'], haiku['cost'])
        self.assertEqual(report['work_cost'], haiku['cost'])
        self.assertAlmostEqual(report['coordination_over_work'], report['coordination_cost'] / report['work_cost'], places=3)
        self.assertEqual((report['baseline'], report['target']), (0.49, 0.25))


class Docs(unittest.TestCase):
    def test_rubric_and_pointer(self):
        rubric = (ROOT / 'docs' / 'agents' / 'model-routing.md').read_text()
        for word in ('haiku', 'sonnet', 'opus', 'fable', 'launchCommand'):
            self.assertIn(word, rubric)
        self.assertIn('model-routing.md', (ROOT / 'docs' / 'agents' / 'worker-contract.md').read_text())


if __name__ == '__main__':
    unittest.main()
