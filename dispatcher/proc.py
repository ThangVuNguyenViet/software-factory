"""Whether a process the dispatcher started is still running. A child that exited stays a zombie until reaped, and os.kill(pid, 0)
still succeeds on a zombie; the loop re-execs on new code, which drops Popen's records, so nothing else reaps its old children."""
from __future__ import annotations

import os
import subprocess


def alive(pid) -> bool:
    try:
        pid = int(pid)
    except (ValueError, TypeError):
        return False
    try:
        if os.waitpid(pid, os.WNOHANG)[0]:      # our child and it exited: reaped now
            return False
    except OSError:                             # not our child
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    stat = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return not stat.startswith('Z')             # another process's zombie
