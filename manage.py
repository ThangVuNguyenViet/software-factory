#!/opt/homebrew/bin/python3
import argparse, os, re, shlex, socket, subprocess, time, urllib.request, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'dsh-superagent-prototype'
ENV = dict(os.environ)
ENV['PATH'] = '/opt/homebrew/bin:/Users/vietthangvunguyen/.local/bin:' + ENV.get('PATH', '')
# The Harness reads shared skills from <agentsHome>/skills. Pointing it at an empty folder leaves ~/.dsh/skills,
# a hand-picked set, as the only catalog, which keeps the other ~60 skill descriptions out of every session's prompt.
ENV['DSH_AGENTS_HOME'] = str(Path.home() / '.dsh/agents-none')
PROJECTS = [(p['name'], p['profile'], p['port']) for p in json.load(open(ROOT / 'projects.json'))]


def run(args, **kw):
    return subprocess.run(args, env=ENV, **kw)


# Exit 2 and 3 mean the service runs but a component errs or waits for setup, which a start cannot fix.
def launch(profile, port, action):
    code = run(command(profile, port, action), cwd=SOURCE).returncode
    if code not in (0, 2, 3):
        raise SystemExit(f'{profile}: {action} failed (exit {code})')


def command(profile, port, action):
    return [str(SOURCE / 'scripts/dsh-superagent'), '--profile', profile, '--url', f'http://127.0.0.1:{port}', action]


def ready(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=2) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code in [401, 403]
    except Exception:
        return False


# A Harness too busy to answer in time still holds its port. Starting a second one over it would put two on one state.
def listening(port):
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex(('127.0.0.1', port)) == 0


def launcher_url(port):
    log = (
        ROOT / 'web.log'
        if port == 3080
        else max(
            (SOURCE / '.artifacts').glob(f'dsh-superagent-{dict((p, r) for _, r, p in PROJECTS)[port]}-[0-9]*.log'),
            key=lambda p: p.stat().st_mtime,
        )
    )
    values = re.findall(r'http://127\.0\.0\.1:' + str(port) + r'/\?token=[^\s]+', log.read_text())
    return values[-1] if values else f'http://127.0.0.1:{port}/'


# A stop on purpose, which the supervisor respects until the next start by hand.
STOPPED = ROOT / '.stopped'


# Changing the profile patch makes the Harness recompose: it replaces every plugin whose built files changed, in the running
# process, so sessions and their turns are not touched. Use this after a build; `restart` is only for a DSH upgrade.
def reload():
    patch = Path.home() / '.dsh/profiles/web/cordis.patch.yml'
    lines = [l for l in patch.read_text().splitlines(True) if not l.startswith('# reload stamp:')]
    patch.write_text(f'# reload stamp: {int(time.time())}\n' + ''.join(lines))
    print('Reload requested; the Harness keeps running.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['start', 'restart', 'stop', 'status', 'reload'])
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--respect-stop', action='store_true')
    args = parser.parse_args()
    if args.action == 'reload':
        return reload()
    if args.respect_stop and STOPPED.exists():
        return
    if args.action in ('start', 'restart'):
        STOPPED.unlink(missing_ok=True)
    if args.action in ('start', 'restart'):
        if (
            args.action == 'restart'
            and not run(['tmux', 'has-session', '-t', '=dsh-personal'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        ):
            run(['tmux', 'send-keys', '-t', '=dsh-personal:', 'C-c'])
            for _ in range(60):
                if run(['tmux', 'has-session', '-t', '=dsh-personal'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                    break
                time.sleep(0.5)
        if not ready(3080) and not listening(3080):
            if run(['tmux', 'has-session', '-t', '=dsh-personal'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                shell = (
                    'export DSH_AGENTS_HOME='
                    + shlex.quote(ENV['DSH_AGENTS_HOME'])
                    + '; exec dsh --profile web --no-open > '
                    + shlex.quote(str(ROOT / 'web.log'))
                    + ' 2>&1'
                )
                run(['tmux', 'new-session', '-d', '-s', 'dsh-personal', '-c', str(ROOT), shell], check=True)
            for _ in range(60):
                if ready(3080):
                    break
                time.sleep(0.5)
            else:
                raise SystemExit('Harness did not start. See web.log in the installation folder.')
        for name, profile, port in PROJECTS:
            status = run(command(profile, port, 'status'), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if args.action == 'restart':
                launch(profile, port, 'restart')
            elif status.returncode == 1:
                launch(profile, port, 'start')
        if args.open:
            for port in [3080, *[p for _, _, p in PROJECTS]]:
                run(['/usr/bin/open', launcher_url(port)], check=True)
        print('DeepSeek Harness is running. Personal: 3080; ' + '; '.join(f'{n}: {p}' for n, _, p in PROJECTS) + '.')
    elif args.action == 'stop':
        STOPPED.touch()
        for _, profile, port in PROJECTS:
            run(command(profile, port, 'stop'), cwd=SOURCE)
        if not run(['tmux', 'has-session', '-t', '=dsh-personal'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            run(['tmux', 'send-keys', '-t', '=dsh-personal', 'C-c'])
        print('Stop requested for the three Harness services.')
    else:
        print('Personal Harness:', 'running' if ready(3080) else 'stopped')
        for name, profile, port in PROJECTS:
            print(name)
            run(command(profile, port, 'status'), cwd=SOURCE)


if __name__ == '__main__':
    main()
