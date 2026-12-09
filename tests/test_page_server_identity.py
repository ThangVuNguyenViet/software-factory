"""9 Dec 2026: the owner's answers on ask pages never reached their workers. A worker's `bin/dispatch` call started the ask page server,
which kept that worker's Orca identity; Orca refused its run-use (worker_cannot_coordinate_own_run), so every answer's send failed and the
ask was later closed as "Answered elsewhere". A server the dispatcher leaves running starts without the calling session's identity."""
import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, host  # noqa: E402

WORKER_SESSION = {'ORCA_TERMINAL_HANDLE': 'structworker_1', 'ORCA_AGENT_SESSION_ID': 'c352cfc8', 'ORCA_AGENT_SESSION_SPAWN_TOKEN': 't',
                  'ORCA_STRUCTURED_SESSION': '1', 'ORCA_PI_STATUS_OWNED': '80537', 'ORCA_ENVIRONMENT': ''}


class AskServerStartedByAWorker(unittest.TestCase):
    def test_the_server_does_not_speak_as_the_worker_that_started_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            seen = state / 'env.json'
            fake_server = state / 'serve.py'      # stands in for `dispatch ask-serve`: records the environment it got, then says it is up
            fake_server.write_text(textwrap.dedent(f'''
                import json, os
                open({str(seen)!r}, 'w').write(json.dumps(dict(os.environ)))
                open({str(askpage.info_file(state))!r}, 'w').write(json.dumps({{'url': 'http://localhost:9/t/', 'pid': os.getpid(), 'code': ''}}))
            '''))
            with mock.patch.dict(os.environ, {**WORKER_SESSION, 'ORCA_CLI_COMMAND': '/x/orca', 'HOME': os.environ.get('HOME', '/')}):
                url = askpage.ensure_server(state, [sys.executable, str(fake_server)])
            self.assertEqual(url, 'http://localhost:9/t/')
            for _ in range(100):
                if seen.exists() and seen.read_text():
                    break
                time.sleep(0.05)
            got = json.loads(seen.read_text())
            self.assertEqual([k for k in WORKER_SESSION if k in got], [])
            self.assertEqual(got.get('ORCA_CLI_COMMAND'), '/x/orca')     # everything else is kept


class ServerEnv(unittest.TestCase):
    def test_only_the_session_identity_is_dropped(self):
        env = host.server_env({**WORKER_SESSION, 'PATH': '/bin', 'ORCA_USER_DATA_PATH': '/d'})
        self.assertEqual(env, {'PATH': '/bin', 'ORCA_USER_DATA_PATH': '/d'})


if __name__ == '__main__':
    unittest.main()
