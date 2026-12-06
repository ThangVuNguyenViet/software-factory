"""A listener the loop started and that exited stays a zombie until reaped; os.kill(pid, 0) still succeeds on it, so the review page
looked served while nobody listened (the loop re-execs on new code, so Popen never reaps them), and the owner's Merge clicks on software-factory#662 and #649 were never handled (6 Dec)."""
import subprocess
import sys
import time
import unittest

from dispatcher import askpage, reviewsession


class ExitedChildIsNotAlive(unittest.TestCase):
    def _exited_child(self) -> int:
        p = subprocess.Popen([sys.executable, '-c', 'pass'])
        self._held = p                  # held, so subprocess never reaps it: as after the loop's execv, which drops Popen's records
        time.sleep(0.5)                 # exited, not reaped: a zombie of this process
        return p.pid

    def test_review_listener_that_exited_is_not_alive(self):
        self.assertFalse(reviewsession._alive(self._exited_child()))

    def test_ask_server_that_exited_is_not_alive(self):
        self.assertFalse(askpage._alive(self._exited_child()))

    def test_running_child_is_alive(self):
        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'])
        try:
            self.assertTrue(reviewsession._alive(p.pid))
            self.assertTrue(askpage._alive(p.pid))
        finally:
            p.kill()
            p.wait()


if __name__ == '__main__':
    unittest.main()
