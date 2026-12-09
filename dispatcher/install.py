"""#596: one install for every machine and repo. `bin/sf-install` makes this machine match what software-factory expects; the tick runs it
with --check on every machine in dispatcher.yaml and fixes drift (like dispatcher/sync.py); `dispatch doctor` shows what differs. No model call.

Per machine: Pi extensions (symlinks from ~/.pi/agent/extensions into hooks/pi), Pi's Claude models under the one name anthropic/, the Claude Code git-guardrail hook in ~/.claude/settings.json,
the sweep's timer (ADR 0035: a systemd user timer or a launchd agent running `dispatch sweep`),
~/AGENTS.md and the skills present (copied by dispatcher/sync.py, not here).
Per repo in dispatcher.yaml (the machine's checkout, ~/Workspace/<name>): the AGENTS.md SDLC block (reported only: it is fixed by the
sdlc-sync PR, ADR 0018), a test's throwaway author `t <t@t>` in the clone's own .git/config (sf#768, removed), hooks/pre-push and hooks/prepare-commit-msg (#662: marks agent commits), /worktrees/ in .git/info/exclude, Orca worktree base <repo>/worktrees (orca project setup-update).
Stdlib only: it runs on a machine whose Python has no yaml."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
REMOTE_SF = '~/Workspace/software-factory'
PRE_PUSH_MARK = 'software-factory pre-push'
PRE_PUSH = f'''#!/bin/sh
# {PRE_PUSH_MARK} (sf#336, installed by bin/sf-install): fast checks before a push. Remove this file to turn it off.
f="${{SOFTWARE_FACTORY:-$HOME/Workspace/software-factory}}/hooks/pre-push"
[ -x "$f" ] && exec "$f" "$@"
exit 0
'''
COMMIT_MARK = 'software-factory prepare-commit-msg'
COMMIT_HOOK = f'''#!/bin/sh
# {COMMIT_MARK} (sf#662, installed by bin/sf-install): marks a commit made in an agent session. Remove this file to turn it off.
f="${{SOFTWARE_FACTORY:-$HOME/Workspace/software-factory}}/hooks/prepare-commit-msg"
[ -x "$f" ] && exec "$f" "$@"
exit 0
'''
HOOKS = (('pre-push', PRE_PUSH_MARK, PRE_PUSH), ('prepare-commit-msg', COMMIT_MARK, COMMIT_HOOK))
TEST_EMAIL = 't@t'      # the tests' throwaway author (tests/test_git_guards.py and others); never a real clone's

Item = Tuple[str, str, Optional[Callable[[], None]]]     # (what, why it differs, fix or None when it cannot be fixed here)


def sf_dir() -> Path:
    """The main software-factory checkout on this machine (never a worktree: the links must outlive it)."""
    return Path(os.environ.get('SOFTWARE_FACTORY') or '~/Workspace/software-factory').expanduser()


def repo_slugs(config_text: str) -> List[str]:
    block = re.search(r'^repos:\s*\n((?:[ \t]+-.*\n?)+)', config_text, re.M)
    return [m.group(1) for m in re.finditer(r'^[ \t]+-\s+([\w.-]+/[\w.-]+)', block.group(1), re.M)] if block else []


def checkout(slug: str) -> Path:
    return Path('~/Workspace').expanduser() / slug.split('/')[-1]


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ''


# ---- per machine

def pi_items(sf: Path) -> List[Item]:
    items: List[Item] = []
    ext = Path('~/.pi/agent/extensions').expanduser()
    for src in sorted((sf / 'hooks' / 'pi').glob('*.ts')):
        link = ext / src.name

        def fix(link=link, src=src):
            link.parent.mkdir(parents=True, exist_ok=True)
            if link.is_symlink():
                link.unlink()
            link.symlink_to(src)
        if link.is_symlink():
            if os.readlink(link) == str(src) and src.exists():
                continue
            items.append((f'pi extension {src.name}', f'links to {os.readlink(link)}, not {src}', fix))
        elif link.exists():
            items.append((f'pi extension {src.name}', f'{link} is a file of its own, not a link to {src}', None))
        else:
            items.append((f'pi extension {src.name}', f'missing in {ext}', fix))
    return items


def claude_items(sf: Path) -> List[Item]:
    settings = Path(os.environ.get('CLAUDE_SETTINGS') or '~/.claude/settings.json').expanduser()
    if not settings.exists() and not settings.parent.exists():
        return []                                                     # Claude Code is not on this machine
    hook = sf / 'hooks' / 'claude' / 'git-guardrail'
    data = json.loads(settings.read_text() or '{}') if settings.exists() else {}
    if any(str(hook) in h.get('command', '') for e in data.get('hooks', {}).get('PreToolUse', []) for h in e.get('hooks', [])):
        return []

    def fix():
        d = json.loads(settings.read_text() or '{}') if settings.exists() else {}
        d.setdefault('hooks', {}).setdefault('PreToolUse', []).append({'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': str(hook)}]})
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps(d, indent=2) + '\n')
    return [('claude git-guardrail hook', f'not in {settings}', fix)]


SUBAGENT_OVERRIDES = {          # owner, 5-6 Dec 2026 (ADR 0024): the critic is the pi-subagents reviewer on Opus; research and scouting are
    'reviewer': {'model': 'anthropic/claude-opus-5-5'},     # Antigravity Orca workers (dispatcher.yaml roles.research), not pinned here
}


def subagent_items() -> List[Item]:
    """~/.pi/agent/settings.json subagents.agentOverrides carries SUBAGENT_OVERRIDES on every machine; other keys are kept."""
    path = Path(os.environ.get('PI_SETTINGS') or '~/.pi/agent/settings.json').expanduser()
    try:            # Pi runs every worker on every machine, so the file is expected everywhere
        data = json.loads(path.read_text() or '{}') if path.exists() else {}
    except ValueError as err:
        return [('pi subagent models', f'{path} is not JSON ({err})', None)]
    have = (data.get('subagents') or {}).get('agentOverrides') or {}
    wrong = [name for name, want in SUBAGENT_OVERRIDES.items() if any((have.get(name) or {}).get(k) != v for k, v in want.items())]
    if not wrong:
        return []

    def fix():
        d = json.loads(path.read_text() or '{}') if path.exists() else {}
        overrides = d.setdefault('subagents', {}).setdefault('agentOverrides', {})
        for name, want in SUBAGENT_OVERRIDES.items():
            overrides[name] = {**(overrides.get(name) or {}), **want}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, indent=2) + '\n')
    return [('pi subagent models', f'{", ".join(wrong)} not pinned in {path}', fix)]


def subagent_package_items() -> List[Item]:
    """npm:pi-subagents is in Pi's packages on every machine (ADR 0034): without it a worker has no reviewer tool for its critic. Pi
    installs a configured package on its next start; the other packages and settings are kept."""
    from . import doctor
    path = doctor.pi_settings()
    if doctor.reviewer_tool_installed(path):
        return []
    try:
        json.loads(path.read_text() or '{}') if path.exists() else {}
    except ValueError as err:
        return [('pi reviewer tool', f'{path} is not JSON ({err})', None)]

    def fix():
        d = json.loads(path.read_text() or '{}') if path.exists() else {}
        d['packages'] = [*(d.get('packages') or []), doctor.REVIEWER_PACKAGE]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, indent=2) + '\n')
    return [('pi reviewer tool', doctor.REVIEWER_MISSING, fix)]


ONE_PROVIDER = 'anthropic'
RETIRED_PROVIDERS = ('claude-code', 'cliproxy')     # same proxy as anthropic on every machine (Mac and my-pc, 9 Dec 2026)
RETIRED_PACKAGE = 'pi-claude-code'
ALIAS_SCRIPT = 'bin/pi-claude-code-alias.py'      # route_3028c52fc9 put it on each machine by hand; it re-adds claude-code
MODEL_DROP = ('provider', 'baseUrl', 'api', 'headers')


def _retired_ref(ref) -> Optional[str]:
    """'claude-code/claude-opus-5-5' -> 'anthropic/claude-opus-5-5'; None for any other reference."""
    if isinstance(ref, str) and '/' in ref and ref.split('/', 1)[0] in RETIRED_PROVIDERS:
        return f'{ONE_PROVIDER}/{ref.split("/", 1)[1]}'
    return None


def one_provider(models: dict, settings: dict, auth: dict, catalog: List[str]) -> Tuple[dict, dict, dict, List[str]]:
    """Pi's Claude models under one name, anthropic/ (owner, 9 Dec 2026: "we have anthropic/ and claude-code/, which is very confusing
    for PI ... consolidate back to 1"). Returns the three files as they should be and what changed. claude-code and cliproxy go from
    models.json; anthropic keeps its own endpoint, else takes the retired provider's (the machine's proxy); a model only a retired
    provider listed moves under anthropic. settings.json and auth.json lose every retired name. `catalog`: Pi's own anthropic model ids."""
    models, settings, auth = json.loads(json.dumps(models)), json.loads(json.dumps(settings)), json.loads(json.dumps(auth))
    changed: List[str] = []
    providers = models.get('providers') or {}
    gone = {name: providers.pop(name) for name in RETIRED_PROVIDERS if name in providers}
    if gone:
        one = providers.setdefault(ONE_PROVIDER, {})
        if not one.get('baseUrl'):
            source = next((p for p in gone.values() if p.get('baseUrl') and p.get('apiKey')), None)
            if source:
                one.update(baseUrl=source['baseUrl'], apiKey=source['apiKey'])
        have = set(catalog) | {m.get('id') for m in one.get('models') or []}
        for p in gone.values():
            for m in p.get('models') or []:
                if m.get('id') and m['id'] not in have:
                    one.setdefault('models', []).append({k: v for k, v in m.items() if k not in MODEL_DROP})
                    have.add(m['id'])
        if one.get('models') and not one.get('api'):
            one['api'] = 'anthropic-messages'
        changed.append(f'models.json: {", ".join(gone)} folded into {ONE_PROVIDER}')
    if settings.get('defaultProvider') in RETIRED_PROVIDERS:
        changed.append(f'settings.json: defaultProvider {settings["defaultProvider"]} -> {ONE_PROVIDER}')
        settings['defaultProvider'] = ONE_PROVIDER
    overrides = (settings.get('compaction') or {}).get('modelOverrides') or {}
    for key in [k for k in overrides if _retired_ref(k)]:
        value = overrides.pop(key)
        overrides.setdefault(_retired_ref(key), value)
        changed.append(f'settings.json: compaction override {key} -> {_retired_ref(key)}')
    if settings.get('enabledModels'):
        renamed = list(dict.fromkeys(_retired_ref(p) or p for p in settings['enabledModels']))
        if renamed != settings['enabledModels']:
            settings['enabledModels'] = renamed
            changed.append('settings.json: enabledModels renamed to anthropic/')
    for name, agent in ((settings.get('subagents') or {}).get('agentOverrides') or {}).items():
        if _retired_ref(agent.get('model')):
            changed.append(f'settings.json: subagent {name} {agent["model"]} -> {_retired_ref(agent["model"])}')
            agent['model'] = _retired_ref(agent['model'])
    packages = settings.get('packages') or []
    keep = [p for p in packages if RETIRED_PACKAGE not in str(p)]
    if keep != packages:
        settings['packages'] = keep
        changed.append(f'settings.json: {RETIRED_PACKAGE} package removed')
    for name in [n for n in RETIRED_PROVIDERS if n in auth]:
        auth.pop(name)
        changed.append(f'auth.json: {name} key removed')
    return models, settings, auth, changed


def pi_provider_items() -> List[Item]:
    """~/.pi/agent names Claude models only as anthropic/<model> (one_provider); a session saved on claude-code/ or cliproxy/ resumes on
    the same model through hooks/pi/one-anthropic.ts. The fix backs each file up as <name>.bak-<stamp>-one-anthropic first."""
    agent = Path(os.environ.get('PI_AGENT_DIR') or '~/.pi/agent').expanduser()
    files = {name: agent / f'{name}.json' for name in ('models', 'settings', 'auth')}
    try:
        data = {name: json.loads(path.read_text() or '{}') if path.exists() else {} for name, path in files.items()}
        store = json.loads((agent / 'models-store.json').read_text() or '{}') if (agent / 'models-store.json').exists() else {}
    except ValueError as err:
        return [('pi providers', f'a file in {agent} is not JSON ({err})', None)]
    catalog = [m.get('id') for m in ((store.get(ONE_PROVIDER) or {}).get('models') or [])]
    models, settings, auth, changed = one_provider(data['models'], data['settings'], data['auth'], catalog)
    items: List[Item] = []
    if changed:
        def fix():
            stamp = time.strftime('%Y%m%d%H%M%S')
            for name, new in (('models', models), ('settings', settings), ('auth', auth)):
                path = files[name]
                if new == data[name]:
                    continue
                if path.exists():
                    path.with_name(f'{path.name}.bak-{stamp}-one-anthropic').write_bytes(path.read_bytes())
                tmp = path.with_name(f'.{path.name}.sf-install')
                tmp.write_text(json.dumps(new, indent=2) + '\n')
                tmp.chmod(0o600)
                tmp.replace(path)
        items.append(('pi providers', '; '.join(changed), fix))
    script = agent / ALIAS_SCRIPT
    if script.exists():
        items.append(('pi providers', f'{script} re-adds claude-code', script.unlink))
    return items


DREAM_NAME = 'GOD dream'


def dream_command() -> list:
    """The nightly dream (dispatcher/feedback.py): an Orca automation, Sonnet, daily at 03:00, gated by a code precheck that exits 0
    only when there is new owner feedback (a quiet night is skipped_precheck and costs no tokens). Not a bot run, so nothing reaches
    the owner's chat; it works in a worktree of software-factory and opens no PR."""
    god = Path(os.environ.get('GOD_HOME') or '~/.orca/bots/god').expanduser()
    sf = sf_dir()
    py = god / 'venv' / 'bin' / 'python'
    dispatch = f'{py if py.exists() else "python3"} {sf}/bin/dispatch --state {god}'
    return ['orca', 'automations', 'create', '--name', DREAM_NAME, '--trigger', 'daily', '--time', '03:00', '--provider', 'pi',
            '--repo', f'path:{sf}', '--setup', 'skip', '--extra-agent-args=--model anthropic/claude-sonnet-5-5',
            '--precheck', f'{dispatch} dream --pending',
            '--prompt', f'Run `{dispatch} dream --brief` and do exactly what it prints. Open no PR.', '--enabled', '--json']


# Retired (owner, 6 Dec 2026: it posted a "nudge: needs-you sync" line into GOD's chat every minute something changed). The sync runs in
# GOD's router extension on a file watch (god/extensions/god-router.ts watchNeedsYou); a leftover automation of this name is removed.
RETIRED = ('GOD needs-you sync',)


def automation_items() -> List[Item]:
    """On the Mac only (GOD's home is there): the nightly dream exists, once; a retired automation (RETIRED) does not, and the router
    extension GOD runs carries the Needs-you watch that replaced it."""
    god = Path(os.environ.get('GOD_HOME') or '~/.orca/bots/god').expanduser()
    if not (god / '.pi' / 'extensions' / 'god-router.ts').exists():     # GOD's chat lives here (the Mac); brother-vm keeps only state
        return []
    done = subprocess.run(['orca', 'automations', 'list', '--json'], capture_output=True, text=True, check=False)
    try:
        listed = json.loads(done.stdout).get('result', {}).get('automations', [])
    except (ValueError, AttributeError):
        return [('orca automation GOD dream', f'cannot list automations ({(done.stderr or done.stdout).strip()[:120]})', None)]
    out: List[Item] = []
    for found in [a for a in listed if a.get('name') in RETIRED]:
        def remove(found=found):
            done = subprocess.run(['orca', 'automations', 'remove', '--id', str(found.get('id'))], capture_output=True, text=True, check=False)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout).strip()[-300:])
        out.append((f'orca automation {found.get("name")}', 'retired (it posted messages into GOD\'s chat; the router extension watches instead)', remove))
    if 'watchNeedsYou' not in (god / '.pi' / 'extensions' / 'god-router.ts').read_text():
        out.append(("GOD's router extension", 'has no Needs-you watch (run libexec/god-install, then start a new GOD chat session)', None))
    for name, why, command in ((DREAM_NAME, "nightly feedback into GOD's wiki", dream_command),):
        named = [a for a in listed if a.get('name') == name]
        if len(named) == 1:
            continue
        if len(named) > 1:
            out.append((f'orca automation {name}', f'{len(named)} automations carry the name; keep one (orca automations remove --id <id>)', None))
            continue

        def fix(command=command):
            made = subprocess.run(command(), capture_output=True, text=True, check=False)
            if made.returncode:
                raise RuntimeError((made.stderr or made.stdout).strip()[-300:])
        out.append((f'orca automation {name}', f'missing ({why})', fix))
    return out


GOD_FILES = {'SOUL.md': 'SOUL.md', 'SYSTEM.md': '.pi/SYSTEM.md', 'settings.json': '.pi/settings.json',
             'extensions/god-router.ts': '.pi/extensions/god-router.ts', 'router/core.mjs': '.pi/router/core.mjs',
             'router/tools.mjs': '.pi/router/tools.mjs', 'router/wait-rule.md': '.pi/router/wait-rule.md'}     # libexec/god-install's FILES


def god_items(sf: Path) -> List[Item]:
    """GOD's home carries the repo's god/ files (6 Dec 2026: a stale router.core.mjs sent the needs-you nudge to the model for a day).
    Only where GOD's chat lives. The fix runs god-install; a chat already open picks the new router up on its next session."""
    god = Path(os.environ.get('GOD_HOME') or '~/.orca/bots/god').expanduser()
    if not (god / '.pi' / 'extensions' / 'god-router.ts').exists():
        return []
    stale = [rel for src, rel in GOD_FILES.items() if (sf / 'god' / src).is_file()
             and (not (god / rel).is_file() or (god / rel).read_bytes() != (sf / 'god' / src).read_bytes())]
    if not stale:
        return []

    def fix():
        done = subprocess.run([sys.executable, str(sf / 'libexec' / 'god-install')], capture_output=True, text=True, check=False)
        if done.returncode:
            raise RuntimeError((done.stderr or done.stdout).strip()[-300:])
    return [("GOD's home", f'differs from god/ in the repo: {", ".join(stale)}', fix)]


OPENER_LABEL = 'com.god.orca-opener'


def opener_plist(sf: Path) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{OPENER_LABEL}</string>
  <key>ProgramArguments</key><array><string>/usr/bin/python3</string><string>{sf / 'libexec' / 'orca-opener'}</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:{Path.home()}/.local/bin</string></dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardErrorPath</key><string>{Path.home() / '.orca' / 'bots' / 'god' / 'orca-opener.log'}</string>
</dict></plist>
"""


def opener_items(sf: Path) -> List[Item]:
    """On the Mac only (owner, 7 Dec 2026, sf#831): libexec/orca-opener runs under launchd, so a page served on any machine can open its
    session in the Mac's Orca (only the Mac's app can move the owner's view)."""
    if sys.platform != 'darwin' or not (sf / 'libexec' / 'orca-opener').exists():
        return []
    plist = Path.home() / 'Library' / 'LaunchAgents' / f'{OPENER_LABEL}.plist'
    want = opener_plist(sf)
    loaded = subprocess.run(['launchctl', 'print', f'gui/{os.getuid()}/{OPENER_LABEL}'], capture_output=True, text=True, check=False).returncode == 0
    if plist.is_file() and plist.read_text() == want and loaded:
        return []

    def fix():
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text(want)
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{OPENER_LABEL}'], capture_output=True, check=False)
        done = subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(plist)], capture_output=True, text=True, check=False)
        if done.returncode:
            raise RuntimeError((done.stderr or done.stdout).strip()[-300:])
    return [('Open in Orca opener', 'not running under launchd' if not loaded else 'its launchd job differs', fix)]


def _worker_tool_files(sf: Path) -> List[Tuple[Path, str]]:
    """god/worker's files and where each goes in GOD's home: templates/ to templates/, everything else to bin/."""
    src = sf / 'god' / 'worker'
    out = []
    for f in sorted(p for p in src.rglob('*') if p.is_file()) if src.is_dir() else []:
        rel = f.relative_to(src).as_posix()
        if '__pycache__' in rel or rel.endswith('.test.mjs') or rel == 'README.md':
            continue
        out.append((f, rel if rel.startswith('templates/') else f'bin/{rel}'))
    return out


def worker_tool_items(sf: Path) -> List[Item]:
    """#697 (carehub#1216 q1 A): on every machine, not only where GOD's chat lives, ~/.orca/bots/god/{bin,templates} carry god/worker byte
    for byte (review-gate.mjs, queue.mjs, spawn-gate.sh, lib, ops, the reviewer templates): a build on brother-vm runs its critic with them.
    The fix copies what differs and keeps the mode, saving the file it replaces as <name>.pre-sf-install; a file only GOD's home has is
    never deleted. It installs only from a clean main checkout, after sf_current_items' fast-forward."""
    god = Path(os.environ.get('GOD_HOME') or '~/.orca/bots/god').expanduser()
    if not _worker_tool_files(sf):
        if (god / '.pi' / 'extensions' / 'god-router.ts').exists() and _live_worker_tools(god):
            return [("GOD's worker tools", 'god/worker is empty: run bin/sf-install --pull-worker-tools on this machine and commit '
                     'god/worker (the tools live only in this GOD home)', None)]
        return []
    def stale():
        return [(src, rel) for src, rel in _worker_tool_files(sf) if not (god / rel).is_file() or (god / rel).read_bytes() != src.read_bytes()]
    if not stale():
        return []
    if (sf / '.git').exists() and (_git(sf, 'rev-parse', '--abbrev-ref', 'HEAD') != 'main'
                                   or _git(sf, 'status', '--porcelain', '--', 'god/worker')):
        return [("GOD's worker tools", f'differ from god/worker, not installed: {sf} is not a clean main (the software-factory line says why)', None)]

    def fix():                                   # recomputed here: the fast-forward just before may have changed god/worker
        for src, rel in stale():
            dest = god / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_file():                   # an edit made in GOD's home stays recoverable (critic of #781)
                dest.with_name(f'{dest.name}.pre-sf-install').write_bytes(dest.read_bytes())
            tmp = dest.with_name(f'.{dest.name}.sf-install')
            tmp.write_bytes(src.read_bytes())
            tmp.chmod(src.stat().st_mode & 0o777)
            tmp.replace(dest)                    # a running queue.mjs never reads a half-written file
    return [("GOD's worker tools", f'differ from god/worker: {", ".join(rel for _, rel in stale())}', fix)]


WORKER_TOOLS = ('bin/review-gate.mjs', 'bin/queue.mjs', 'bin/spawn-gate.sh', 'bin/lib', 'bin/ops', 'templates')   # carehub#1216 q1


def _live_worker_tools(god: Path) -> List[Tuple[Path, str]]:
    """GOD home's worker tools and their place in god/worker (the reverse of _worker_tool_files); node_modules and caches are left out,
    and only Markdown templates go (the reviewer templates)."""
    out = []
    for top in WORKER_TOOLS:
        root = god / top
        files = [root] if root.is_file() else sorted(p for p in root.rglob('*') if p.is_file()) if root.is_dir() else []
        for f in files:
            rel = f.relative_to(god).as_posix()
            if ('node_modules' in f.parts or '__pycache__' in f.parts or f.name.endswith('.pre-sf-install') or f.name == '.DS_Store'
                    or (top == 'templates' and f.suffix != '.md')):
                continue
            out.append((f, rel if rel.startswith('templates/') else rel[len('bin/'):]))
    return out


def pull_worker_tools(checkout: Path) -> List[str]:
    """Run once on the Mac (#697): copy GOD home's live worker tools into <checkout>/god/worker, modes kept, for a commit. Returns the
    god/worker paths written."""
    god = Path(os.environ.get('GOD_HOME') or '~/.orca/bots/god').expanduser()
    wrote = []
    for src, rel in _live_worker_tools(god):
        dest = checkout / 'god' / 'worker' / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())
        dest.chmod(src.stat().st_mode & 0o777)
        wrote.append(rel)
    return wrote


FETCH_TIMEOUT = 120


def sf_current_items(sf: Path) -> List[Item]:
    """#697: the machine's software-factory checkout is on origin/main (brother-vm was 51 commits behind, so its bin/dispatch was old).
    The check fetches origin (it moves only origin's refs); the fix fast-forwards a clean main and nothing else: another branch, local
    commits or local edits are a drift line for a person."""
    if not (sf / '.git').exists():
        return []
    try:
        subprocess.run(['git', '-C', str(sf), 'fetch', '-q', 'origin', 'main'], capture_output=True, text=True, check=False, timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return [('software-factory', f'cannot fetch origin main: timed out after {FETCH_TIMEOUT}s', None)]
    except OSError as err:
        return [('software-factory', f'cannot fetch origin main: {err}', None)]
    if not _git(sf, 'rev-parse', '--verify', '-q', 'origin/main'):
        return [('software-factory', f'{sf} has no origin/main', None)]
    branch = _git(sf, 'rev-parse', '--abbrev-ref', 'HEAD')
    behind = int(_git(sf, 'rev-list', '--count', 'HEAD..origin/main') or 0)
    ahead = int(_git(sf, 'rev-list', '--count', 'origin/main..HEAD') or 0)
    if branch != 'main':
        return [('software-factory', f'on branch {branch}, not main', None)]
    if not behind and not ahead:
        return []
    why = ', '.join(([f'{behind} commit{"s" if behind != 1 else ""} behind origin/main'] if behind else [])
                    + ([f'{ahead} local commit{"s" if ahead != 1 else ""} not on origin/main'] if ahead else []))
    if ahead or _git(sf, 'status', '--porcelain', '--untracked-files=no'):
        return [('software-factory', why if ahead else f'{why}, with local changes', None)]

    def fix():
        done = subprocess.run(['git', '-C', str(sf), 'merge', '-q', '--ff-only', 'origin/main'], capture_output=True, text=True, check=False)
        if done.returncode:
            raise RuntimeError((done.stderr or done.stdout).strip()[-300:])
    return [('software-factory', why, fix)]


def god_path_lines(sf: Path) -> List[str]:
    from .doctor import god_paths_check
    return god_paths_check(sf=sf)


def rules_items() -> List[Item]:
    items: List[Item] = []
    for path in ('~/AGENTS.md', '~/.agents/skills'):
        if not Path(path).expanduser().exists():
            items.append((f'{path}', 'missing (the Mac copies it on each tick)', None))
    if Path('~/.agents/skills').expanduser().is_dir():      # a brief names these paths (workers.with_skill_paths)
        from .workers import SKILL_NAMES, SKILLS_HOME
        gone = [n for n in SKILL_NAMES if not (Path(SKILLS_HOME).expanduser() / n / 'SKILL.md').is_file()]
        if gone:
            items.append(('skills named in briefs', f'no SKILL.md for {", ".join(gone)} in {SKILLS_HOME}', None))
    return items


NODE_DIRS = ('review',)          # software-factory's own node packages a page build needs (shiki colours the diffs, owner 5 Dec 2026)


def node_items(sf: Path) -> List[Item]:
    """Each package.json dependency of NODE_DIRS present in its node_modules; the fix installs from the lockfile."""
    items: List[Item] = []
    for name in NODE_DIRS:
        pkg = sf / name / 'package.json'
        if not pkg.exists():
            continue
        deps = json.loads(pkg.read_text()).get('dependencies', {})
        missing = [d for d in deps if not (sf / name / 'node_modules' / d / 'package.json').exists()]
        if not missing:
            continue
        pnpm = (sf / name / 'pnpm-lock.yaml').exists()

        def fix(where=sf / name, pnpm=pnpm):
            cmd = ['pnpm', 'install', '--frozen-lockfile', '--prefer-offline'] if pnpm else ['npm', 'ci']
            done = subprocess.run(cmd, cwd=where, capture_output=True, text=True, check=False, timeout=600)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout).strip()[-300:])
        items.append((f'{name}/node_modules', f'missing {", ".join(missing)}', fix))
    return items


def grill_css_items(sf: Path) -> List[Item]:
    """review/grill.css is a copy of grill-with-ui's grill.css, the one stylesheet of every owner page; a difference is reported, never
    fixed here (which side is newer is a person's call)."""
    ours = sf / 'review' / 'grill.css'
    theirs = Path(os.environ.get('GRILL_WITH_UI') or '~/.agents/skills/grill-with-ui').expanduser() / 'grill.css'
    if not ours.exists() or not theirs.exists():
        return [('review/grill.css', f'missing: {ours if not ours.exists() else theirs}', None)] if ours.exists() != theirs.exists() else []
    if ours.read_bytes() == theirs.read_bytes():
        return []
    return [('review/grill.css', f'differs from {theirs}', None)]


SWEEP_UNIT = 'sf-sweep'                      # ADR 0035 item 7: each machine sweeps itself every 10 minutes (dispatcher/reap.py)
SWEEP_LABEL = 'com.software-factory.sweep'


def sweep_command(sf: Path) -> List[str]:
    return [sys.executable, str(sf / 'bin' / 'dispatch'), 'sweep']


def sweep_items(sf: Path) -> List[Item]:
    """The sweep's timer: a systemd user timer on Linux, a launchd agent on the Mac. It runs `dispatch sweep` every 10 minutes, with the
    PATH sf-install ran with (orca, gh, ps, lsof)."""
    path = os.environ.get('PATH', '/usr/bin:/bin')
    if sys.platform == 'darwin':
        import plistlib
        plist = Path('~/Library/LaunchAgents').expanduser() / f'{SWEEP_LABEL}.plist'
        log = str(Path('~/.orca/bots/god/sweep.log').expanduser())
        want = plistlib.dumps({'Label': SWEEP_LABEL, 'ProgramArguments': sweep_command(sf), 'RunAtLoad': True, 'StartInterval': 600,
                               'StandardOutPath': log, 'StandardErrorPath': log, 'EnvironmentVariables': {'PATH': path}})
        if plist.exists() and plist.read_bytes() == want:
            return []

        def fix_plist():
            plist.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}', str(plist)], capture_output=True, check=False)
            plist.write_bytes(want)
            done = subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(plist)], capture_output=True, text=True, check=False)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout).strip()[:200])
        return [('sweep timer', 'missing' if not plist.exists() else 'old', fix_plist)]
    import shutil
    if not shutil.which('systemctl'):
        return [('sweep timer', 'no systemd on this machine: run `dispatch sweep` from cron every 10 minutes', None)]
    units = Path('~/.config/systemd/user').expanduser()
    service = (f'[Unit]\nDescription=software-factory sweep (ADR 0035)\n\n[Service]\nType=oneshot\nEnvironment=PATH={path}\n'
               f'ExecStart={" ".join(sweep_command(sf))}\n')
    timer = (f'[Unit]\nDescription=software-factory sweep every 10 minutes (ADR 0035)\n\n[Timer]\nOnBootSec=2min\nOnUnitActiveSec=10min\n'
             f'Unit={SWEEP_UNIT}.service\n\n[Install]\nWantedBy=timers.target\n')
    files = {units / f'{SWEEP_UNIT}.service': service, units / f'{SWEEP_UNIT}.timer': timer}
    same = all(f.exists() and f.read_text() == text for f, text in files.items())
    enabled = same and subprocess.run(['systemctl', '--user', 'is-enabled', f'{SWEEP_UNIT}.timer'], capture_output=True, check=False).returncode == 0
    if enabled:
        return []

    def fix_units():
        units.mkdir(parents=True, exist_ok=True)
        for f, text in files.items():
            f.write_text(text)
        for cmd in (['daemon-reload'], ['enable', '--now', f'{SWEEP_UNIT}.timer']):
            done = subprocess.run(['systemctl', '--user', *cmd], capture_output=True, text=True, check=False)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout).strip()[:200])
    return [('sweep timer', 'missing' if not same else 'not enabled', fix_units)]


# ---- per repo

def _sdlc_sync():
    loader = importlib.machinery.SourceFileLoader('sdlc_sync_mod', str(sf_dir() / 'libexec' / 'sdlc-sync'))
    spec = importlib.util.spec_from_loader('sdlc_sync_mod', loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def orca_setups() -> Tuple[list, str]:
    try:
        done = subprocess.run(['orca', 'project', 'setups', '--json'], capture_output=True, text=True, check=False, timeout=60)
        if done.returncode:
            return [], (done.stderr or done.stdout).strip()[:120] or f'orca exit {done.returncode}'
        return json.loads(done.stdout)['result']['setups'], ''
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as err:
        return [], str(err)[:120]


def repo_items(slug: str, setups: list, setups_error: str) -> List[Item]:
    name, repo, items = slug.split('/')[-1], checkout(slug), []
    if not (repo / '.git').exists():
        return [(f'{name}', f'not checked out at {repo}', None)]
    common = Path(_git(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir') or repo / '.git')
    hooks_path = _git(repo, 'config', 'core.hooksPath')
    for hook_name, mark, text in HOOKS:
        hook = common / 'hooks' / hook_name
        if hooks_path and hook_name == 'prepare-commit-msg':     # git never runs .git/hooks there (carehub: scripts/hooks); never written into the repo
            items.append((f'{name} hooks/{hook_name}', f'core.hooksPath is {hooks_path}: git never runs .git/hooks, so agent commits there '
                          'are not marked and the metrics count none of its commits as the owner\'s', None))
            continue
        if not hook.exists() or mark in hook.read_text():
            if not hook.exists() or hook.read_text() != text:
                def fix_hook(hook=hook, text=text):
                    hook.parent.mkdir(parents=True, exist_ok=True)
                    hook.write_text(text)
                    hook.chmod(0o755)
                items.append((f'{name} hooks/{hook_name}', 'missing' if not hook.exists() else 'old', fix_hook))
        else:
            items.append((f'{name} hooks/{hook_name}', f'the clone has a {hook_name} hook of its own', None))
    if _git(repo, 'config', '--local', 'user.email') == TEST_EMAIL:
        # sf#768: a test run inside a hook wrote its throwaway author into the clone's own config; without it the owner's global one applies
        def fix_author(repo=repo):
            for key in ('user.name', 'user.email'):
                subprocess.run(['git', '-C', str(repo), 'config', '--local', '--unset-all', key], capture_output=True, check=False)
        who = _git(repo, 'config', '--local', 'user.name')
        items.append((f'{name} git author', f'the clone\'s own config sets {who} <{TEST_EMAIL}>, a test\'s throwaway author', fix_author))
    exclude = common / 'info' / 'exclude'
    if '/worktrees/' not in (exclude.read_text().split('\n') if exclude.exists() else []):
        def fix_exclude(exclude=exclude):
            exclude.parent.mkdir(parents=True, exist_ok=True)
            old = exclude.read_text() if exclude.exists() else ''
            exclude.write_text(old + ('' if old.endswith('\n') or not old else '\n') + '/worktrees/\n')
        items.append((f'{name} /worktrees/ in .git/info/exclude', 'missing', fix_exclude))
    base = str(repo / 'worktrees')
    if setups_error:
        items.append((f'{name} Orca worktree base', f'cannot read Orca: {setups_error}', None))
    else:
        found = next((s for s in setups if os.path.realpath(s.get('path', '')) == os.path.realpath(repo)), None)
        if found is None:
            items.append((f'{name} Orca worktree base', 'not an Orca project on this machine', None))
        elif ((found.get('hookSettings') or {}).get('commandSourcePolicy') == 'local-only'
              and ((found.get('hookSettings') or {}).get('scripts') or {}).get('setup')):
            items.append((f'{name} Orca setup command', f'Orca runs its own "{found["hookSettings"]["scripts"]["setup"]}" instead of orca.yaml '
                          'scripts.setup (#615: env files and Pi trust are skipped); set the project to use the repo\'s orca.yaml in Orca', None))
        if found is not None and found.get('worktreeBasePath') != base:
            def fix_base(sid=found['id']):
                done = subprocess.run(['orca', 'project', 'setup-update', '--setup', sid, '--worktree-base-path', base],
                                      capture_output=True, text=True, check=False, timeout=60)
                if done.returncode:
                    raise RuntimeError((done.stderr or done.stdout).strip()[:120])
            items.append((f'{name} Orca worktree base', f'is {found.get("worktreeBasePath")}, not {base}', fix_base))
    if not has_setup(repo):          # #615: every repo runs a setup script in each new worktree (env files, Pi trust, installs)
        items.append((f'{name} orca.yaml scripts.setup', 'missing: add `scripts: { setup: bash scripts/orca-setup.sh }` '
                       '(copy sdlc/orca-setup/orca-setup.sh to scripts/)', None))
    try:
        problem = _sdlc_sync().check(repo)
    except (OSError, SystemExit, KeyError) as err:
        problem = f'cannot check: {err}'
    if problem:
        items.append((f'{name} AGENTS.md SDLC block', 'differs (the sdlc-sync PR fixes it)', None))
    return items


def has_setup(repo: Path) -> bool:
    """orca.yaml has a scripts.setup entry (read as text: this runs on Pythons with no yaml)."""
    try:
        text = (repo / 'orca.yaml').read_text()
    except OSError:
        return False
    block = re.search(r'^scripts:[ \t]*(?:#.*)?\n((?:(?:[ \t]+.*|[ \t]*)\n?)*)', text, re.M)
    return bool(block and re.search(r'^[ \t]+setup:\s*\S', block.group(1), re.M))


# ---- this machine

def drift(slugs: List[str]) -> List[Item]:
    sf = sf_dir()
    items = [*pi_items(sf), *claude_items(sf), *rules_items(), *subagent_items(), *subagent_package_items(), *pi_provider_items(), *automation_items(), *god_items(sf),
             *opener_items(sf), *sf_current_items(sf), *worker_tool_items(sf), *node_items(sf), *grill_css_items(sf), *sweep_items(sf)]
    setups, error = orca_setups() if slugs else ([], '')
    for slug in slugs:
        items += repo_items(slug, setups, error)
    return items


def local_main(check: bool, repos: List[str]) -> int:
    """Print one line per drift; unless --check, fix what can be fixed here. Exit 1 when drift remains (always, with --check)."""
    slugs = repos or repo_slugs((sf_dir() / 'dispatcher.yaml').read_text())
    left = 0
    for what, why, fix in drift(slugs):
        if check or fix is None:
            print(f'drift: {what}: {why}')
            left += 1
            continue
        try:
            fix()
            print(f'fixed: {what}')
        except (OSError, RuntimeError, ValueError) as err:
            print(f'drift: {what}: fix failed: {err}')
            left += 1
    for line in god_path_lines(sf_dir()):           # #697: read after the fixes, so a path the worker tools just put in place counts
        print(f'drift: {line}')
        left += 1
    return 1 if left else 0


# ---- every machine, from the Mac

def command(machine: str, check: bool, repos: Optional[List[str]] = None) -> list:
    tail = (['--check'] if check else []) + [a for r in repos or [] for a in ('--repo', r)]
    override = os.environ.get('DISPATCH_SF_INSTALL')            # tests
    if override:
        return [override, '--machine', machine, *tail]
    if machine == 'local':
        return [str(ROOT / 'bin' / 'sf-install'), *tail]
    sf = os.environ.get('DISPATCH_REMOTE_SF', REMOTE_SF)
    return ['ssh', machine, ' '.join([f'{sf}/bin/sf-install', *tail])]


def _run(cmd) -> Tuple[int, str]:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=300)
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as err:
        return 1, str(err)


def check_all(config, skip=()) -> List[str]:
    """One line per drift on any machine, prefixed with the machine; an unreachable machine is a line too (an offline one is skipped)."""
    lines = []
    for machine in [m for m in config.machines if m not in skip]:
        code, text = _run(command(machine, True))
        lines += [f'{machine}: {l}' for l in text.splitlines() if l.startswith(('drift:', 'fixed:'))] or ([f'{machine}: cannot check: {text[:120] or "exit " + str(code)}'] if code else [])
    return lines


def run(config, dry_run: bool = False, skip=()) -> None:
    """Every tick: check each machine, fix the drift, say on stderr what is left. Never fails the tick."""
    for machine in [m for m in config.machines if m not in skip]:
        code, text = _run(command(machine, True))
        if not code:
            continue
        if not dry_run:
            code, text = _run(command(machine, False))
        if code:
            print(f'dispatch: sf-install {machine}: {" | ".join(l for l in text.splitlines() if l.startswith("drift:")) or text[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)
