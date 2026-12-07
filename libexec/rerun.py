"""A gate step that ran out of time runs once more on a quieter machine (ADR 0035 item 9, sf#798).

A timeout says the machine was busy as often as it says the step hangs, so the step gets one more run elsewhere: on the first machine
in dispatcher.yaml, other than this one, whose spawn gate says ALLOW (the same `ALLOW|HOLD target=...` gate placement reads,
libexec/spill.py). The commit goes there as a git bundle over ssh, is checked out in a fresh clone of the repository's origin under
~/tmp/ship-rerun/ (borrowing objects from ~/Workspace/<repo> when that machine has it), ship.json's ci.install runs, then the step,
under the same time limit. The copy is removed whatever happens. When no machine allows, or none can be reached, the step stays failed.

`local` is never a candidate: on the Mac it is this machine, and elsewhere it is the dispatcher's name for the Mac, not an ssh host. A
machine that names itself (brother-vm's gate run on brother-vm) is asked like any other: when its gate now allows, it is quieter.

Environment: SHIP_MACHINES (comma-separated) replaces the machines read from dispatcher.yaml; SHIP_SSH replaces the ssh command line
(`ssh -o BatchMode=yes -o ConnectTimeout=10`); GOD_SPAWN_GATE is the spawn gate (spill.default_gate)."""

import os
import re
import shlex
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import spill

ROOT = Path(__file__).resolve().parent.parent
EXIT_TIMED_OUT = 124
SETUP_FAILED = 125  # the copy could not be made there (clone, fetch, ci.install): the next machine is tried
SETUP_SECONDS = 900  # what the clone, the fetch and ci.install may take on top of the step's own limit


def machines(config_path=ROOT / 'dispatcher.yaml'):
    """The machine names in dispatcher.yaml's `machines:` block, in order (a plain read: the gate's Python may lack PyYAML)."""
    given = os.environ.get('SHIP_MACHINES')
    if given is not None:
        return [name.strip() for name in given.split(',') if name.strip()]
    try:
        text = Path(config_path).read_text()
    except OSError:
        return []
    names, inside = [], False
    for line in text.splitlines():
        if re.match(r'^machines:\s*$', line):
            inside = True
            continue
        if inside and re.match(r'^\S', line):
            break
        found = re.match(r'^  ([A-Za-z0-9_.-]+):', line) if inside else None
        if found:
            names.append(found.group(1))
    return names


def candidates(names):
    """The machines a re-run may go to: every listed one but `local`."""
    return [name for name in names if name != 'local']


def git(*args, **kw):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=False, **kw)


def bundle(base):
    """A git bundle of HEAD (only what the base lacks, when that is not empty), as bytes; None when git cannot make one."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'head.bundle'
        for refs in (['HEAD', f'^{base}'], ['HEAD']):
            if git('bundle', 'create', str(path), *refs).returncode == 0:
                return path.read_bytes()
    return None


def remote_script(where, origin, name, sha, command, seconds, env, install):
    """The shell the other machine runs: a fresh clone at `sha`, ci.install, the step under its limit in a process group of its own
    (ended TERM, then KILL), then the copy removed. The clone uses the other machine's own origin URL for the repository when it has
    the checkout (its credentials may differ from this machine's), else this one's. Exits with the step's code, or EXIT_TIMED_OUT when its limit stopped it, whatever
    the step printed or exited with after the TERM. Every command reads /dev/null: the script itself arrives on stdin."""
    q = shlex.quote
    exports = ''.join(f'export {key}={q(value)}\n' for key, value in env.items())
    limit = max(1, round(seconds))
    watch = f'sleep {limit}; touch "$dir/timed-out"; kill -TERM -$pid; sleep 5; kill -KILL -$pid'
    # `exec` makes the background job itself the group leader, so $! is the group the watcher ends (without it the job's subshell
    # keeps $! and setsid's group is a child of it: the kill missed, sf#808 critic).
    return f"""# A process group of its own for the step and its watcher: setsid (Linux), else job control (macOS sh is bash).
if command -v setsid >/dev/null 2>&1; then group() {{ exec setsid "$@"; }}; else set -m; group() {{ exec "$@"; }}; fi
dir="$HOME/{where}"
trap 'rm -rf "$dir"' EXIT
cd "$dir" || exit {SETUP_FAILED}
url=$(git -C "$HOME/Workspace/{name}" remote get-url origin 2>/dev/null) || url={q(origin)}
git clone -q --no-checkout --reference-if-able "$HOME/Workspace/{name}" "$url" repo </dev/null || exit {SETUP_FAILED}
cd repo && git fetch -q ../head.bundle HEAD </dev/null && git checkout -q --detach {q(sha)} </dev/null || exit {SETUP_FAILED}
{exports}{f'sh -c {q(install)} </dev/null || exit {SETUP_FAILED}' if install else ''}
group sh -c {q(command)} </dev/null &
pid=$!
export pid dir
group sh -c {q(watch)} </dev/null >/dev/null 2>&1 &
watcher=$!
wait $pid
code=$?
kill -KILL -$watcher 2>/dev/null
[ -f "$dir/timed-out" ] && code={EXIT_TIMED_OUT}
exit $code
"""


def run_on(machine, command, seconds, env, install, payload):
    """Runs `command` on `machine` at this HEAD (`payload`, its bundle): (exit code, output); EXIT_TIMED_OUT when it ran out of time
    there too; (None, why) when it could not run there."""
    ssh = shlex.split(os.environ.get('SHIP_SSH') or 'ssh -o BatchMode=yes -o ConnectTimeout=10')
    origin = git('remote', 'get-url', 'origin').stdout.strip()
    if not origin:
        return None, 'this checkout has no origin to clone on the other machine'
    sha = git('rev-parse', 'HEAD').stdout.strip()
    name = re.sub(r'\.git$', '', origin.rstrip('/').rsplit('/', 1)[-1])
    where = f'tmp/ship-rerun/{uuid.uuid4().hex[:12]}'
    try:
        sent = subprocess.run(
            [*ssh, machine, f'mkdir -p "$HOME/{where}" && cat > "$HOME/{where}/head.bundle"'],
            input=payload,
            capture_output=True,
            check=False,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        return None, f'could not send the commit to {machine}: {err}'
    if sent.returncode:
        return None, f'could not send the commit to {machine}: {(sent.stderr or b"").decode(errors="replace").strip()[-200:]}'
    text = remote_script(where, origin, name, sha, command, seconds, env, install)
    try:
        done = subprocess.run(
            [*ssh, machine, 'sh -s'], input=text, capture_output=True, text=True, check=False, timeout=seconds + SETUP_SECONDS
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        return EXIT_TIMED_OUT, f'{machine} did not answer in time: {err}'
    if done.returncode == SETUP_FAILED:
        return None, f'{machine} could not make its copy: {(done.stdout + done.stderr).strip()[-200:]}'
    return done.returncode, done.stdout + done.stderr


def elsewhere(command, seconds, env, install, base, gate=None):
    """Runs a timed-out step once more on the first other machine whose spawn gate allows. Returns what gate.json records:
    {'machine', 'exitCode', 'seconds'} after a run, or {'machine': None, 'why': ...} when it could not run anywhere."""
    gate = gate or spill.default_gate()
    payload = bundle(base)
    if payload is None:
        print('ship: git could not bundle HEAD, so it is not run again elsewhere', flush=True)
        return {'machine': None, 'why': 'git could not bundle HEAD'}
    said = []
    for machine in candidates(machines()):
        allowed, line = spill.ask_gate(gate, machine)
        if not allowed:
            said.append(line)
            continue
        print(f'ship: running it again on {machine} ({line})', flush=True)
        started = time.time()
        code, output = run_on(machine, command, seconds, env, install, payload)
        if code is None:
            said.append(output)
            continue
        print(output[-3000:], flush=True)
        return {'machine': machine, 'exitCode': code, 'seconds': round(time.time() - started)}
    why = '; '.join(said) or 'no other machine is listed'
    print(f'ship: no quieter machine to run it again on: {why}', flush=True)
    return {'machine': None, 'why': why}
