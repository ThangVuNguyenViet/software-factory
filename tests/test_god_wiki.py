"""#562: GOD's memory as a dated wiki: migration of a flat MEMORY.md, the lint, and the weekly lint worker."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
sys.path.insert(0, str(ROOT / 'tests'))
import god_wiki  # noqa: E402
from test_dispatch_tracer import Dispatch  # noqa: E402

MEMORY = '''# Project memory

- Tenant-agnostic (owner, 2026-10-08): one runtime serves every tenant.
- [correction] Chatbot cost rule (owner, 2026-10-08): ONE luna call per message,
  no reviewer loop.
- [correction] Caching (owner, 2026-10-09): caching stays ON.

## Deploys

- Deploys go through ship merge (owner, 2026-11-02) @abc1234 {key: deploy}
- Deploys go by hand (owner, 2026-10-01) {key: deploy}
- Prefer small PRs, nothing else known.
'''


class Wiki(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.memory = self.root / 'MEMORY.md'
        self.memory.write_text(MEMORY)
        self.wiki = self.root / 'wiki'

    def migrate(self):
        return god_wiki.migrate(self.memory, self.wiki)

    def test_every_entry_lands_on_a_dated_page_and_in_the_index(self):
        out = self.migrate()
        self.assertEqual(out['entries'], 6)
        pages = god_wiki.read_wiki(self.wiki)
        found = [e for p in pages.values() for e in p]
        self.assertEqual(len(found), 6)
        self.assertEqual(sorted(e.id for e in found), [f'e{n:03d}' for n in range(1, 7)])
        index = (self.wiki / 'index.md').read_text()
        for name in pages:
            self.assertIn(f'({name}.md)', index)
        for e in found:
            self.assertIn(e.id, index)
        self.assertIn('2026-11-02', (self.wiki / 'deploys.md').read_text())

    def test_the_original_is_kept_once_and_the_entry_text_survives(self):
        self.migrate()
        self.memory.write_text('changed')
        self.assertEqual((self.root / 'MEMORY.md.pre-wiki').read_text(), MEMORY)
        text = ' '.join(p.read_text() for p in self.wiki.glob('*.md'))
        self.assertIn('no reviewer loop', text)

    def test_multiline_entry_is_one_entry(self):
        self.migrate()
        e = next(e for p in god_wiki.read_wiki(self.wiki).values() for e in p if 'reviewer loop' in e.text)
        self.assertIn('ONE luna call per message', e.text)
        self.assertEqual(e.date, '2026-10-08')

    def test_lint_flags_undated_and_superseded_and_contradiction(self):
        self.migrate()
        kinds = {(f.kind, f.entry) for f in god_wiki.lint(self.wiki)}
        self.assertIn(('undated', 'e006'), kinds)
        self.assertIn(('contradiction', 'e005'), kinds)   # two live claims with key deploy; the older one is named
        # supersede the old one: the contradiction goes, a superseded note stays
        god_wiki.supersede(self.wiki, 'e005', 'e004')
        kinds = {(f.kind, f.entry) for f in god_wiki.lint(self.wiki)}
        self.assertIn(('superseded', 'e005'), kinds)
        self.assertNotIn(('contradiction', 'e005'), kinds)

    def test_lint_flags_orphan_page_and_dangling_supersede(self):
        self.migrate()
        god_wiki.supersede(self.wiki, 'e001', 'e002')
        (self.wiki / 'stray.md').write_text('# Stray\n\n- [e100] 2026-11-01: lost claim · superseded by e999\n')
        kinds = {f.kind for f in god_wiki.lint(self.wiki)}
        self.assertIn('orphan', kinds)
        self.assertIn('dangling', kinds)

    def test_lint_flags_claim_older_than_its_source(self):
        self.migrate()
        src = self.root / 'doc.md'
        src.write_text('new')
        god_wiki.add(self.wiki, 'rules', 'Docs say X {src: %s}' % src, date='2000-01-01')
        self.assertIn('stale', {f.kind for f in god_wiki.lint(self.wiki)})

    def test_add_ingests_into_a_page_with_next_id_and_index(self):
        self.migrate()
        e = god_wiki.add(self.wiki, 'deploys', 'Deploys need a green gate', date='2026-12-04')
        self.assertEqual(e.id, 'e007')
        self.assertIn('e007', (self.wiki / 'index.md').read_text())
        self.assertEqual(god_wiki.lint(self.wiki)[0].kind != '', True)

    def test_cli_migrate_then_lint_exit_codes(self):
        cli = str(ROOT / 'libexec' / 'god-wiki')
        run = lambda *a: subprocess.run([sys.executable, cli, *a], capture_output=True, text=True, check=False)
        self.assertEqual(run('migrate', str(self.memory), '--wiki', str(self.wiki)).returncode, 0)
        done = run('lint', '--wiki', str(self.wiki))
        self.assertEqual(done.returncode, 1)
        self.assertIn('undated', done.stdout)


class WeeklyLint(Dispatch):
    def test_a_tick_lints_the_wiki_once_a_week_as_code_and_starts_no_worker(self):
        self.seed()
        env_home = self.home
        (env_home / 'wiki').mkdir(parents=True)
        (env_home / 'wiki' / 'index.md').write_text('# index\n')
        for _ in range(2):
            self.assertEqual(self.run_cli('tick').returncode, 0)
        self.assertEqual(self.starts(), [])                      # owner, 5 Dec 2026: lint is code, not an agent run
        self.assertTrue((env_home / 'wiki-lint.txt').exists())
        first = (env_home / 'wiki-lint.stamp').read_text()
        self.run_cli('tick')
        self.assertEqual((env_home / 'wiki-lint.stamp').read_text(), first)   # not again inside the week
        (env_home / 'wiki-lint.stamp').write_text('0')        # a week and more ago
        self.run_cli('tick')
        self.assertNotEqual((env_home / 'wiki-lint.stamp').read_text(), '0')


if __name__ == '__main__':
    unittest.main()
