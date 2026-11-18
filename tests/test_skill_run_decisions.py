"""bin/skill-run's decision steps against the real aip and a stub decision model on localhost, which answers like Fastino's GLiDE."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

SKILL_RUN = Path(__file__).resolve().parent.parent / 'bin' / 'skill-run'
KEY = 'stub-key-must-not-leak'
PROCEDURE = """```yaml
purpose: A test procedure.
trigger_when: [A test runs it.]
steps:
  - name: failure
    kind: decision
    description: Reads why the gate failed.
    inputs: [{name: gate_log, type: string}]
    questions:
      failure:
        type: choice
        instructions: Is this gate failure flaky or real?
        criteria:
          flaky: A timeout or a test that passes when run again.
          real: The change broke something.
    thresholds: {failure: 0.9}
    inputs_to: end
  - name: end
    kind: end
    description: Done.
    inputs: [{name: failure, type: string}]
```
"""


class StubModel(BaseHTTPRequestHandler):
    """Answers every choice with its first option. `mode` is sure, unsure, error or hang."""

    mode = 'sure'
    seen: ClassVar[list] = []

    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        StubModel.seen.append({'path': self.path, 'model': body.get('model'), 'auth': self.headers.get('Authorization')})
        if self.mode == 'error':
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"error": "boom"}')
            return
        if self.mode == 'hang':
            time.sleep(15)
        confidence = 0.99 if self.mode == 'sure' else 0.55
        answers = {}
        for name, question in body['questions'].items():
            labels = list(question['criteria'])
            rest = (1 - confidence) / (len(labels) - 1)
            answers[name] = {
                'type': 'choice',
                'choice': labels[0],
                'confidence': confidence,
                'probabilities': {label: confidence if index == 0 else rest for index, label in enumerate(labels)},
            }
        reply = json.dumps({'model': 'glide_v2', 'answers': answers, 'usage': {'input_tokens': 1, 'output_tokens': 0}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(reply)


class Decisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), StubModel)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        StubModel.mode, StubModel.seen = 'sure', []
        self.root = Path(tempfile.mkdtemp(prefix='skill-run-decision-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home = self.root / 'home'
        self.env = {name: value for name, value in os.environ.items() if not name.startswith(('TYPESAFE_', 'FASTINO_'))}
        self.env.update(
            {
                'SKILL_RUN_HOME': str(self.home),
                'AIP_HOME': str(self.root / 'aip'),
                # Plain aip whatever runs on this Mac: a live durable worker (libexec/durable-run) would otherwise take the run.
                'SKILL_RUN_DURABLE': '0',
                'SKILL_RUN_ENV_FILE': str(self.root / 'no.env'),
                'FASTINO_API_KEY': KEY,
                'TYPESAFE_BASE_URL': f'http://127.0.0.1:{self.server.server_port}',
            }
        )
        self.skill = self.root / 'dec'
        for part in ('scripts', 'assets', 'source'):
            (self.skill / part).mkdir(parents=True)
        runtime = subprocess.run(['aip-spec', 'runtime'], capture_output=True, text=True, check=True).stdout.rstrip()
        (self.skill / 'SKILL.md').write_text(
            f'---\nname: dec\ndescription: A test skill.\nmetadata:\n  aip-version: "0.6a1"\n---\n\n{runtime}\n\n{PROCEDURE}'
        )
        (self.skill / 'source' / 'README.md').write_text('A test.\n')
        self.input = self.root / 'input.json'
        self.input.write_text('{"gate_log": "test_sync timed out after 30 s"}')
        self.answer = self.root / 'answer.json'
        self.answer.write_text('{"failure": "real"}')

    def run_tool(self, *arguments):
        result = subprocess.run([str(SKILL_RUN), *arguments], capture_output=True, text=True, env=self.env, cwd=self.root, check=False)
        self.assertNotIn(KEY, result.stdout + result.stderr)
        return result

    def start(self):
        return self.run_tool(str(self.skill), '--input', str(self.input))

    def resume(self, output, answer=None):
        run_id = output.split('skill-run --resume ')[1].split()[0]
        return self.run_tool('--resume', run_id, *(['--input', str(answer)] if answer else []))

    def log(self):
        text = (self.home / 'runs' / 'dec.jsonl').read_text()
        self.assertNotIn(KEY, text)
        return [json.loads(line) for line in text.splitlines()]

    def decision(self):
        return [line['decision'] for line in self.log() if line.get('decision')][-1]

    def test_a_sure_answer_takes_its_branch_without_waking_the_agent(self):
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['state'], {'failure': 'flaky'})
        self.assertEqual(
            self.decision(),
            {
                'resolver': 'typesafe',
                'model': 'glide_v2',
                'answers': {'failure': 'flaky'},
                'confidence': {'failure': 0.99},
                'reviewed': False,
                'overridden': [],
            },
        )

    def test_fastino_is_asked_with_its_own_model_name_and_the_key_from_the_environment(self):
        self.start()
        self.assertEqual(StubModel.seen, [{'path': '/v1/systemone', 'model': 'fastino/GLiDE', 'auth': f'Bearer {KEY}'}])

    def test_the_key_can_come_from_the_env_file(self):
        del self.env['FASTINO_API_KEY']
        (self.root / 'no.env').write_text(f'OTHER=1\nexport FASTINO_API_KEY="{KEY}"\n')
        result = self.start()
        self.assertEqual(json.loads(result.stdout)['state'], {'failure': 'flaky'})
        self.assertEqual(StubModel.seen[0]['auth'], f'Bearer {KEY}')

    def test_an_unsure_answer_pauses_for_the_agent_and_its_override_is_logged(self):
        StubModel.mode = 'unsure'
        paused = self.start()
        self.assertEqual(paused.returncode, 0, paused.stderr)
        self.assertIn('The decision model is unsure about step failure. It proposes {"failure": "flaky"}', paused.stdout)
        self.assertIn('"gate_log": "test_sync timed out after 30 s"', paused.stdout)
        self.assertIn('Answer {} to accept', paused.stdout)
        done = self.resume(paused.stdout, self.answer)
        self.assertEqual(json.loads(done.stdout)['state'], {'failure': 'real'})
        decision = self.decision()
        self.assertEqual((decision['reviewed'], decision['overridden'], decision['confidence']), (True, ['failure'], {'failure': 0.55}))

    def test_accepting_an_unsure_answer_is_logged_as_reviewed_but_not_overridden(self):
        StubModel.mode = 'unsure'
        paused = self.start()
        accept = self.root / 'accept.json'
        accept.write_text('{}')
        done = self.resume(paused.stdout, accept)
        self.assertEqual(json.loads(done.stdout)['state'], {'failure': 'flaky'})
        self.assertEqual((self.decision()['reviewed'], self.decision()['overridden']), (True, []))

    def test_a_failing_model_hands_the_decision_to_the_agent(self):
        StubModel.mode = 'error'
        paused = self.start()
        self.assertEqual(paused.returncode, 0, paused.stderr)
        self.assertIn(
            'The decision model could not answer step failure (TypeSafeInternalServerError), so answer it yourself.', paused.stdout
        )
        self.assertIn('"gate_log": "test_sync timed out after 30 s"', paused.stdout)
        self.assertIn('Answer as JSON with {"failure": "choice"}', paused.stdout)
        done = self.resume(paused.stdout, self.answer)
        self.assertEqual(json.loads(done.stdout)['state'], {'failure': 'real'})
        self.assertEqual(self.decision()['resolver'], 'manual')
        self.assertTrue(any(line['error'] for line in self.log()))

    def test_a_model_that_never_answers_hands_the_decision_to_the_agent(self):
        StubModel.mode = 'hang'
        paused = self.start()
        self.assertIn('The decision model could not answer step failure (TypeSafeAPITimeoutError)', paused.stdout)
        done = self.resume(paused.stdout, self.answer)
        self.assertEqual(json.loads(done.stdout)['state'], {'failure': 'real'})

    def test_without_a_key_the_agent_answers_and_sees_the_state(self):
        del self.env['FASTINO_API_KEY']
        paused = self.start()
        self.assertEqual(StubModel.seen, [])
        self.assertNotIn('could not answer', paused.stdout)
        self.assertIn('"gate_log": "test_sync timed out after 30 s"', paused.stdout)
        done = self.resume(paused.stdout, self.answer)
        self.assertEqual(json.loads(done.stdout)['state'], {'failure': 'real'})
        self.assertEqual(self.decision()['resolver'], 'manual')

    def test_the_report_counts_who_answered(self):
        self.start()
        StubModel.mode = 'unsure'
        self.resume(self.start().stdout, self.answer)
        report = self.run_tool('report', 'dec').stdout
        self.assertIn(
            'decisions: 2, by glide_v2; 1 answered by the model alone, 1 reviewed by the agent, 1 overridden, 0 answered by the agent alone',
            report,
        )


if __name__ == '__main__':
    unittest.main()
