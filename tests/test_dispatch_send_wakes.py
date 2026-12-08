"""A message the dispatcher sends a worker must wake it (7 Dec 2026): `orchestration send` without --type is a status note, and a status
note never wakes the worker, so a bounced report sat unread while the worker idled."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dispatcher import workers  # noqa: E402


class SendWakes(unittest.TestCase):
    def test_a_message_to_a_worker_is_a_handoff_not_a_status_note(self):
        sent = []
        ref = workers.WorkerRef(**{f: None for f in workers.WorkerRef.__dataclass_fields__} | {'dispatch': 'ctx_1', 'machine': 'local', 'run': None})
        with tempfile.NamedTemporaryFile('w', suffix='.md') as body, \
                mock.patch.object(workers, '_fenced_retry', lambda cmd, run: sent.append(cmd)), mock.patch.object(workers, '_wake'):
            workers.send(ref, 'Your report was bounced', Path(body.name))
        cmd = sent[0]
        self.assertIn('--type', cmd)
        self.assertEqual(cmd[cmd.index('--type') + 1], 'handoff')


if __name__ == '__main__':
    unittest.main()
