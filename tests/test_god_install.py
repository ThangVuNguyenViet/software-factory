"""#594: god-install puts the front desk into GOD's real Pi config (<home>/.pi/), backs up what was there once, undoes it with
--restore, and migrates MEMORY.md into the wiki. The extension itself is tested as Pi loads it in tests/test_god_frontdesk.mjs."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / 'libexec' / 'god-install'
INSTALLED = {                      # repo file -> place in the bot home
    'god/SOUL.md': 'SOUL.md',
    'god/SYSTEM.md': '.pi/SYSTEM.md',
    'god/settings.json': '.pi/settings.json',
    'god/extensions/god-router.ts': '.pi/extensions/god-router.ts',
    'god/router/core.mjs': '.pi/router/core.mjs',
    'god/router/tools.mjs': '.pi/router/tools.mjs',
}
MEMORY = '# Memory\n\n- Deploys go through ship merge (owner, 2026-11-02)\n- Prefer small PRs.\n'


class GodInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'god'
        pi = self.home / '.pi'
        for rel, text in {'SOUL.md': 'old soul', '.pi/SYSTEM.md': 'old router prompt', '.pi/settings.json': '{"old": true}',
                          '.pi/extensions/god-router.ts': 'old ext', '.pi/router/core.mjs': 'old core',
                          '.pi/extensions/skill-passthrough.ts': 'kept'}.items():
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.home / rel).write_text(text)
        (self.home / 'MEMORY.md').write_text(MEMORY)
        self.pi = pi

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), '--dest', str(self.home), *args], capture_output=True, text=True, check=False)

    def test_installs_into_dot_pi_and_soul_into_the_home(self):
        out = self.run_cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        for src, dest in INSTALLED.items():
            self.assertEqual((self.home / dest).read_bytes(), (ROOT / src).read_bytes(), dest)
        self.assertFalse((self.home / 'extensions').exists(), 'nothing outside .pi/ but SOUL.md')
        self.assertFalse((self.home / 'router').exists())
        self.assertEqual((self.pi / 'extensions/skill-passthrough.ts').read_text(), 'kept')

    def test_backs_up_once_and_restore_undoes_it(self):
        self.run_cli()
        self.assertEqual((self.pi / 'SYSTEM.md.pre-cutover').read_text(), 'old router prompt')
        self.assertEqual((self.home / 'SOUL.md.pre-cutover').read_text(), 'old soul')
        (self.pi / 'SYSTEM.md').write_text('edited after install')
        self.run_cli()
        self.assertEqual((self.pi / 'SYSTEM.md.pre-cutover').read_text(), 'old router prompt', 'a second run keeps the first backup')
        out = self.run_cli('--restore')
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual((self.pi / 'SYSTEM.md').read_text(), 'old router prompt')
        self.assertEqual((self.pi / 'settings.json').read_text(), '{"old": true}')
        self.assertEqual((self.pi / 'extensions/god-router.ts').read_text(), 'old ext')
        self.assertEqual((self.pi / 'router/core.mjs').read_text(), 'old core')
        self.assertEqual((self.home / 'SOUL.md').read_text(), 'old soul')
        self.assertFalse((self.pi / 'router/tools.mjs').exists(), 'a file the install created is removed')

    def test_dry_run_changes_nothing(self):
        before = {p: p.read_bytes() for p in self.home.rglob('*') if p.is_file()}
        out = self.run_cli('--dry-run')
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('install .pi/SYSTEM.md', out.stdout)
        self.assertIn('wiki', out.stdout)
        after = {p: p.read_bytes() for p in self.home.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_migrates_memory_into_the_wiki_once(self):
        out = self.run_cli()
        self.assertIn('2 entries', out.stdout)
        self.assertTrue((self.home / 'wiki/index.md').exists())
        self.assertEqual((self.home / 'MEMORY.md').read_text(), MEMORY, 'MEMORY.md is never edited')
        (self.home / 'wiki/index.md').write_text('# kept')
        out = self.run_cli()
        self.assertIn('wiki exists', out.stdout)
        self.assertEqual((self.home / 'wiki/index.md').read_text(), '# kept', 'a second run never rewrites the wiki')

    def test_restore_leaves_the_wiki(self):
        self.run_cli()
        self.run_cli('--restore')
        self.assertTrue((self.home / 'wiki/index.md').exists())

    def test_a_fresh_home_gets_the_files_and_no_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, str(CLI), '--dest', tmp], capture_output=True, text=True, check=False)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertTrue((Path(tmp) / '.pi/extensions/god-router.ts').is_file())
            self.assertEqual(list(Path(tmp).rglob('*.pre-cutover')), [])
            subprocess.run([sys.executable, str(CLI), '--dest', tmp, '--restore'], capture_output=True, check=True)
            self.assertFalse((Path(tmp) / 'SOUL.md').exists())

# brother-vm's reading on 7 Dec 2026 (sf#790), as the gate reads it over ssh: /proc/meminfo, '---', then the one-second vmstat sample.
# 12% of memory available, swap 8186 of 8191 MB full. GOD's home copy of the gate, which ignored swap, said ALLOW to it.
DROP_READING = '\n'.join([
    'MemTotal:       15559492 kB', 'MemAvailable:    1867139 kB', 'SwapTotal:        8388604 kB', 'SwapFree:           5120 kB', '---',
    ' 1  0 8381248 1445232 1080464 3035156    0    0  2567   380 2087    1  1  1 13  0  0  0'])
HOME_GATE = '#!/bin/sh\necho "ALLOW target=$1 mem_free=12% (min 10%) cpu_idle=13%"\n'   # the old home copy: no swap check


class SpawnGate(unittest.TestCase):
    """sf#802: GOD's queue runs <home>/bin/spawn-gate.sh. After the install that is the software-factory checkout's libexec/spawn-gate.sh
    (ADR 0035 item 5: HOLD on swap above 50%), never a copy outside git."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / 'god'
        (self.home / 'bin').mkdir(parents=True)
        self.gate = self.home / 'bin' / 'spawn-gate.sh'
        self.gate.write_text(HOME_GATE)
        self.gate.chmod(0o755)

    def cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), '--dest', str(self.home), *args], capture_output=True, text=True, check=False)

    def ask_gate(self, reading):
        fake = self.tmp / 'fake-bin'
        fake.mkdir(exist_ok=True)
        (fake / 'reading').write_text(reading + '\n')
        (fake / 'ssh').write_text(f'#!/bin/sh\nexec /bin/cat {fake / "reading"}\n')
        (fake / 'ssh').chmod(0o755)
        env = {'PATH': f'{fake}:/usr/bin:/bin'}
        return subprocess.run([str(self.gate), 'brother-vm'], capture_output=True, text=True, check=False, env=env)

    def test_the_queue_gate_holds_the_reading_brother_vm_dropped_at(self):
        self.assertEqual(self.ask_gate(DROP_READING).returncode, 0, 'the old home copy allows it: the bug')
        out = self.cli('--checkout', str(ROOT))
        self.assertEqual(out.returncode, 0, out.stderr)
        r = self.ask_gate(DROP_READING)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r'^HOLD target=brother-vm mem_free=12% \(min 20%\) swap_used=99% \(max 50%\)')

    def test_one_install_brings_the_wait_rule_and_the_gate_and_restore_takes_both_back(self):
        # sf#802 meets sf#877 in god-install: the router's wait-rule.md (read by tools.mjs) and the queue's gate pointer in one run.
        out = self.cli('--checkout', str(ROOT))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual((self.home / '.pi/router/wait-rule.md').read_bytes(), (ROOT / 'god/router/wait-rule.md').read_bytes())
        self.assertEqual(self.ask_gate(DROP_READING).returncode, 1)
        self.assertEqual(self.cli('--restore').returncode, 0)
        self.assertFalse((self.home / '.pi/router/wait-rule.md').exists(), 'the install created it, so restore removes it')
        self.assertEqual(self.gate.read_text(), HOME_GATE)

    def test_restore_puts_the_home_copy_back(self):
        self.cli('--checkout', str(ROOT))
        self.assertEqual(self.cli('--restore').returncode, 0)
        self.assertEqual(self.gate.read_text(), HOME_GATE)

    def test_by_default_the_gate_is_the_main_checkouts_not_a_worktrees(self):
        main = subprocess.run(['git', 'worktree', 'list', '--porcelain'], cwd=ROOT, capture_output=True, text=True, check=False)
        if main.returncode != 0:
            self.skipTest('not a git checkout (a materialized tree): no main working tree to point at')
        main_tree = main.stdout.splitlines()[0].split(' ', 1)[1]
        out = self.cli('--dry-run')
        self.assertIn(f'{main_tree}/libexec/spawn-gate.sh', out.stdout)


class FrontDeskAsPiLoadsIt(unittest.TestCase):
    def test_node_suites(self):
        out = subprocess.run(['node', '--test', 'tests/test_god_frontdesk.mjs', 'tests/test_god_router.mjs', 'tests/test_god_tools.mjs', 'tests/test_god_watch.mjs'],
                             cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stdout[-4000:] + out.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
