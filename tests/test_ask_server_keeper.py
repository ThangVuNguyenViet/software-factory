"""Items 353 and 373 (9 Dec 2026): the ask server on :58027 died and every link posted through it answered 'This site can't be reached',
because only a new ask ever started it again and a restart forgot its url. The tick now brings it back, on the url it had."""
import json
import os
import signal
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, proc  # noqa: E402


def answers(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=3) as got:
            return got.status
    except OSError:
        return 0


class AskServerKeeper(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.argv = [sys.executable, str(ROOT / 'bin' / 'dispatch'), '--state', str(self.state), 'ask-serve']
        self.addCleanup(self.stop)

    def stop(self):
        try:
            os.kill(int(json.loads(askpage.info_file(self.state).read_text())['pid']), signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            pass

    def kill_server(self):
        pid = int(json.loads(askpage.info_file(self.state).read_text())['pid'])
        os.kill(pid, signal.SIGKILL)
        end = time.time() + 5
        while proc.alive(pid) and time.time() < end:
            time.sleep(0.05)

    def test_a_state_dir_that_never_had_a_server_gets_none(self):
        self.assertIsNone(askpage.keep_server(self.state, self.argv))
        self.assertFalse(askpage.info_file(self.state).exists())

    def test_a_dead_server_comes_back_on_the_same_url_and_its_links_answer(self):
        url = askpage.ensure_server(self.state, self.argv)
        self.assertEqual(answers(url), 200)
        self.kill_server()
        self.assertEqual(answers(url), 0)
        self.assertEqual(askpage.keep_server(self.state, self.argv), url)
        self.assertEqual(answers(url), 200)

    def test_a_server_on_older_page_code_is_replaced_on_the_same_url(self):
        url = askpage.ensure_server(self.state, self.argv)
        info = json.loads(askpage.info_file(self.state).read_text())
        askpage.info_file(self.state).write_text(json.dumps({**info, 'code': 'older'}))
        self.assertEqual(askpage.keep_server(self.state, self.argv), url)
        self.assertNotEqual(json.loads(askpage.info_file(self.state).read_text())['pid'], info['pid'])
        self.assertEqual(answers(url), 200)


if __name__ == '__main__':
    unittest.main()
