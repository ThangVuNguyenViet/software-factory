"""bin/harness merge-guard: agents never merge around the ship gate (sf#165). The hook is fed Claude Code's PreToolUse JSON."""

import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load():
    loader = importlib.machinery.SourceFileLoader('merge_guard', str(ROOT / 'libexec' / 'merge-guard'))
    spec = importlib.util.spec_from_loader('merge_guard', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


guard = load()


def hook(event):
    said = io.StringIO()
    with redirect_stderr(said):
        code = guard.claude_hook(io.StringIO(json.dumps(event)))
    return code, said.getvalue()


def bash(command):
    return hook({'tool_name': 'Bash', 'tool_input': {'command': command}})


class MergeGuard(unittest.TestCase):
    def test_the_direct_merges_of_sf_165_are_noticed_and_the_ship_command_is_named_but_nothing_is_refused(self):
        for command in (
            'gh pr merge 156 --squash',
            'gh pr merge 156 --repo ThangVuNguyenViet/software-factory --merge --match-head-commit abc',
            '/opt/homebrew/bin/gh pr merge 3',
            'bin/gh-agent pr merge 3 --auto',
            'bin/harness gh-agent pr merge 3 --auto',
            'ao pr merge 12',
            'cd sf && gh api -X PUT repos/ThangVuNguyenViet/software-factory/pulls/156/merge -f sha=abc',
            'gh api --method PUT repos/o/r/pulls/5/merge',
            'gh api repos/o/r/pulls/5/merge -f merge_method=squash',
            'curl -s -X PUT -H "Authorization: token x" https://api.github.com/repos/o/r/pulls/3/merge',
            'git push origin main',
            'git push origin HEAD:main',
            'GH_TOKEN=x git push -f origin master',
        ):
            with self.subTest(command=command):
                code, said = bash(command)
                self.assertEqual(code, 0)  # advisory since 2026-12-03 (owner): the call runs
                self.assertIn('Advisory (not blocked)', said)
                self.assertIn('bin/ship merge <pr>', said)
                self.assertIn('ship <n>', said)

    def test_reading_and_the_gated_paths_pass(self):
        for command in (
            'gh pr view 3 --json state',
            'gh api repos/o/r/pulls/5/merge',
            'gh api -X GET repos/o/r/pulls/5/merge',
            'bin/ship-merge 5 --repo o/r --commit abc',
            'ship merge 5 --commit abc',
            'bin/ship merge 5 --repo o/r --commit abc',
            'node scripts/ship/merge.mjs 5 --repo o/r --commit abc',
            'git push -u origin claude/project-thread-ee3bez',
            'git push --force-with-lease=claude/x:abc origin claude/x',
            'echo "never run gh pr merge"',
            'git merge --ff-only origin/main',
        ):
            with self.subTest(command=command):
                self.assertEqual(bash(command), (0, ''))

    def test_the_github_mcp_merge_tools_are_noticed_and_allowed(self):
        for tool in ('mcp__github__merge_pull_request', 'mcp__plugin_engineering_github__enable_pr_auto_merge'):
            code, said = hook({'tool_name': tool, 'tool_input': {'owner': 'o', 'repo': 'r', 'pullNumber': 1}})
            self.assertEqual(code, 0)
            self.assertIn('SDLC merge gate', said)
        self.assertEqual(hook({'tool_name': 'mcp__github__pull_request_read', 'tool_input': {}}), (0, ''))

    def test_check_and_check_shim_report_and_exit_zero(self):
        # Advisory since 2026-12-03 (owner): a missing install is said, never a failure. Nothing is installed by checking.
        with tempfile.TemporaryDirectory() as tmp:
            said = io.StringIO()
            with mock.patch.dict(os.environ, {'CLAUDE_SETTINGS': str(Path(tmp) / 'none.json'), 'PATH': tmp}), redirect_stderr(said):
                self.assertEqual(guard.main(['check']), 0)
                self.assertEqual(guard.main(['check-shim']), 0)
            self.assertIn('advisory', said.getvalue())
            self.assertFalse((Path(tmp) / 'none.json').exists())

    def test_install_adds_the_hook_once_beside_the_owners_other_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            path.write_text(
                json.dumps(
                    {
                        'permissions': {'defaultMode': 'bypassPermissions'},
                        'hooks': {'PreToolUse': [{'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': '/f/bin/other-hook'}]}]},
                    }
                )
            )
            with redirect_stdout(io.StringIO()):
                self.assertEqual(guard.install(path), 0)
                self.assertEqual(guard.install(path), 0)
            settings = json.loads(path.read_text())
            self.assertEqual(settings['permissions'], {'defaultMode': 'bypassPermissions'})
            commands = [(e['matcher'], h['command']) for e in settings['hooks']['PreToolUse'] for h in e['hooks']]
            self.assertEqual(len(commands), 3)
            self.assertIn(('Bash', f'{guard.ROOT}/bin/harness merge-guard claude-hook'), commands)
            self.assertIn((guard.MCP_MATCHER, f'{guard.ROOT}/bin/harness merge-guard claude-hook'), commands)
            self.assertTrue(guard.installed(path))

    def test_install_rewrites_the_hook_installed_under_its_old_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            old = f'{guard.ROOT}/bin/merge-guard claude-hook'
            path.write_text(
                json.dumps(
                    {
                        'hooks': {
                            'PreToolUse': [
                                {'matcher': m, 'hooks': [{'type': 'command', 'command': old}]} for m in ('Bash', guard.MCP_MATCHER)
                            ]
                        }
                    }
                )
            )
            self.assertTrue(guard.installed(path), 'the old name still runs the guard for one release')
            with redirect_stdout(io.StringIO()):
                self.assertEqual(guard.install(path), 0)
            commands = [(e['matcher'], h['command']) for e in json.loads(path.read_text())['hooks']['PreToolUse'] for h in e['hooks']]
            new = f'{guard.ROOT}/bin/harness merge-guard claude-hook'
            self.assertEqual(commands, [('Bash', new), (guard.MCP_MATCHER, new)])

    def test_the_repository_settings_run_the_git_guardrail_for_cloud_sessions(self):
        # The merge guard is advisory since 2026-12-03 and left the repository settings; the git guardrail is the block that stays.
        settings = json.loads((ROOT / '.claude' / 'settings.json').read_text())
        commands = [(e['matcher'], h['command']) for e in settings['hooks']['PreToolUse'] for h in e['hooks']]
        self.assertIn(('Bash', '"$CLAUDE_PROJECT_DIR"/hooks/claude/git-guardrail'), commands)


if __name__ == '__main__':
    unittest.main()
