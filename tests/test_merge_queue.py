"""T-72: the scripted merge queue, on the retro's 12-branch case with real git in temp repos (like tests/test_ship_merge.py): 12 open
branches, several touching the same files (profile YAMLs, tests/test_pane_setup.py, a review-page builder), some stacked. The queue merges
them one at a time in dependency order, runs the suite once per head, starts no model, and stops only the PR with a real conflict (and the
one stacked on it)."""

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import merge_queue

MAIN_FILES = {
    'pane/profiles/sf-ticket.profile.yaml': ''.join(f'step{i}: base\n' for i in range(40)),
    'pane/profiles/sf-matt.profile.yaml': ''.join(f'step{i}: base\n' for i in range(40)),
    'tests/test_pane_setup.py': ''.join(f'def test_{i}(): pass\n' for i in range(40)),
    'review/page.mjs': ''.join(f'export const s{i} = {i}\n' for i in range(40)),
}


def git(cwd, *args):
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise AssertionError(f'git {args}: {done.stderr}')
    return done.stdout.strip()


def edit(cwd, path, line, text):
    file = Path(cwd) / path
    file.parent.mkdir(parents=True, exist_ok=True)
    lines = file.read_text().splitlines(keepends=True) if file.exists() else []
    lines[line] = text + '\n'
    file.write_text(''.join(lines))


def load_command():
    loader = importlib.machinery.SourceFileLoader('merge_queue_cli', str(ROOT / 'libexec' / 'merge-queue'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('merge_queue_cli', loader))
    loader.exec_module(module)
    return module


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.origin = self.root / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.origin)], check=True)
        self.work = self.root / 'work'
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.work)], check=True, capture_output=True)
        git(self.work, 'checkout', '-q', '-b', 'main')
        for path, text in MAIN_FILES.items():
            (self.work / path).parent.mkdir(parents=True, exist_ok=True)
            (self.work / path).write_text(text)
        git(self.work, 'add', '-A')
        git(self.work, 'commit', '-q', '-m', 'base')
        git(self.work, 'push', '-q', 'origin', 'main')

    def branch(self, name, parent, changes):
        git(self.work, 'checkout', '-q', '-B', name, parent)
        for path, line, text in changes:
            edit(self.work, path, line, text)
        git(self.work, 'add', '-A')
        git(self.work, 'commit', '-q', '-m', name)
        git(self.work, 'push', '-q', '-f', 'origin', name)
        git(self.work, 'checkout', '-q', 'main')

    def twelve(self):
        """#1-#12. Same files, different lines, merge clean in any order; #5 is stacked on #4 and #8 on #5; #9 edits the same LINE as
        #3 (the one real conflict) and #12 is stacked on #9."""
        yaml, yaml2, tests, page = (
            'pane/profiles/sf-ticket.profile.yaml',
            'pane/profiles/sf-matt.profile.yaml',
            'tests/test_pane_setup.py',
            'review/page.mjs',
        )
        spec = {
            1: ('main', [(yaml, 1, 'step1: one')]),
            2: ('main', [(yaml, 5, 'step5: two'), (tests, 2, 'def test_2(): two')]),
            3: ('main', [(yaml2, 7, 'step7: three')]),
            4: ('main', [(tests, 9, 'def test_9(): four'), (page, 3, 'export const s3 = 4')]),
            5: ('b4', [(tests, 12, 'def test_12(): five')]),
            6: ('main', [(page, 20, 'export const s20 = 6'), (yaml, 22, 'step22: six')]),
            7: ('main', [(yaml2, 25, 'step25: seven'), (tests, 30, 'def test_30(): seven')]),
            8: ('b5', [(page, 30, 'export const s30 = 8')]),
            9: ('main', [(yaml2, 7, 'step7: NINE')]),
            10: ('main', [(yaml, 33, 'step33: ten')]),
            11: ('main', [(page, 36, 'export const s36 = 11'), (yaml2, 35, 'step35: eleven')]),
            12: ('b9', [(tests, 35, 'def test_35(): twelve')]),
        }
        prs = []
        for n, (parent, changes) in spec.items():
            self.branch(f'b{n}', parent, changes)
            prs.append({'number': n, 'head': f'b{n}', 'base': 'main' if parent == 'main' else parent, 'title': f'PR {n}'})
        return prs


class Order(unittest.TestCase):
    def test_a_stacked_pr_goes_after_the_pr_it_is_stacked_on_then_number_order(self):
        prs = [
            {'number': 7, 'head': 'c', 'base': 'b'},
            {'number': 5, 'head': 'b', 'base': 'a'},
            {'number': 3, 'head': 'a', 'base': 'main'},
            {'number': 9, 'head': 'z', 'base': 'main'},
        ]
        got = merge_queue.order(prs, {})
        self.assertEqual(got, [3, 5, 7, 9] if got.index(3) < got.index(5) < got.index(7) else None)
        self.assertEqual(got, merge_queue.order(list(reversed(prs)), {}), 'the same input in any order gives one order')

    def test_among_ready_prs_the_one_sharing_the_most_files_goes_first(self):
        prs = [{'number': n, 'head': f'h{n}', 'base': 'main'} for n in (1, 2, 3, 4)]
        files = {1: {'x'}, 2: {'a'}, 3: {'a', 'b'}, 4: {'b'}}
        self.assertEqual(merge_queue.order(prs, files), [3, 1, 2, 4], '3 shares a file with 2 and one with 4; then number order')

    def test_a_cycle_of_bases_still_ends(self):
        prs = [{'number': 1, 'head': 'a', 'base': 'b'}, {'number': 2, 'head': 'b', 'base': 'a'}]
        self.assertEqual(sorted(merge_queue.order(prs, {})), [1, 2])


class TwelveBranches(Repo):
    def run_queue(self, prs, gate_ok=lambda n: True):
        started, gated, merged_with_gh, pushes = [], [], [], []

        def run(args, cwd):
            started.append(args[0])
            if args[0] == 'gh':
                # The fake GitHub: `gh pr merge <n> --merge --match-head-commit <sha>` fast-forwards the bare origin's main to that sha,
                # but only when the PR branch on origin is already at it (what --match-head-commit checks).
                merged_with_gh.append(args)
                number, sha = args[3], args[args.index('--match-head-commit') + 1]
                branch = git(self.origin, 'rev-parse', f'b{number}')
                if branch != sha:
                    return 1, f'head branch is at {branch}, not {sha}'
                done = subprocess.run(
                    ['git', 'update-ref', 'refs/heads/main', sha], cwd=self.origin, capture_output=True, text=True, check=False
                )
                return done.returncode, done.stdout + done.stderr
            if args[:2] == ['git', 'push']:
                pushes.append(args[-1])
            done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
            return done.returncode, done.stdout + done.stderr

        def gate(tree, number):
            gated.append((number, git(tree, 'rev-parse', 'HEAD')))
            main_has = (Path(tree) / 'tests/test_pane_setup.py').exists()
            return main_has and gate_ok(number), ''

        queue = merge_queue.Queue(self.work, gate, merge_queue.land_local(run), run=run)
        self.merged_with_gh, self.pushes = merged_with_gh, pushes
        return queue, queue.go(prs), started, gated

    def test_twelve_branches_merge_in_order_one_gate_per_head_no_model_one_real_conflict(self):
        prs = self.twelve()
        _, report, started, gated = self.run_queue(prs)
        self.assertEqual(sorted(report['merged']), [1, 2, 3, 4, 5, 6, 7, 8, 10, 11])
        self.assertEqual([s['pr'] for s in report['stopped']], [9])
        self.assertIn('real conflict in pane/profiles/sf-matt.profile.yaml', report['stopped'][0]['why'])
        self.assertEqual([s['pr'] for s in report['skipped']], [12], 'only the PR stacked on the conflicting one is left')
        order = report['order']
        self.assertLess(order.index(4), order.index(5))
        self.assertLess(order.index(5), order.index(8))
        self.assertLess(order.index(9), order.index(12))
        self.assertEqual(report['gates'], 10, 'the suite ran once per head that merged cleanly; the conflicting PR never reached it')
        self.assertEqual(len(gated), 10)
        self.assertEqual(len({head for _, head in gated}), 10, 'each gate ran on its own distinct head')
        self.assertEqual(set(started), {'git', 'gh'}, 'nothing but git and gh was started: no model')
        self.assertEqual(len(self.merged_with_gh), 10)
        for args in self.merged_with_gh:
            self.assertEqual(args[:3] + args[4:5], ['gh', 'pr', 'merge', '--merge'])
            self.assertEqual(
                args[args.index('--match-head-commit') + 1], git(self.origin, 'rev-parse', f'b{args[3]}'), 'the sha is the PR branch head'
            )
        self.assertNotIn('HEAD:refs/heads/main', self.pushes, 'nothing is pushed to main')
        self.assertEqual(
            sorted(self.pushes),
            sorted(f'HEAD:refs/heads/b{n}' for n in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11)),
            'each head goes to its own PR branch',
        )
        for n in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11):
            ancestor = subprocess.run(['git', 'merge-base', '--is-ancestor', f'b{n}', 'main'], cwd=self.origin, check=False)
            self.assertEqual(ancestor.returncode, 0, f'b{n} is in main')
        for n in (9, 12):
            ancestor = subprocess.run(['git', 'merge-base', '--is-ancestor', f'b{n}', 'main'], cwd=self.origin, check=False)
            self.assertEqual(ancestor.returncode, 1, f'b{n} is not in main')
        final = git(self.origin, 'show', 'main:pane/profiles/sf-matt.profile.yaml')
        self.assertIn('step7: three', final)
        self.assertNotIn('NINE', final)

    def test_a_failing_suite_is_a_warning_and_the_pr_still_merges(self):
        # Advisory since 2026-12-03 (owner): a failing suite no longer stops a PR.
        prs = [p for p in self.twelve() if p['number'] in (1, 2, 3, 4, 5)]
        _, report, _, gated = self.run_queue(prs, gate_ok=lambda n: n != 2)
        self.assertEqual(sorted(report['merged']), [1, 2, 3, 4, 5])
        self.assertEqual(report['stopped'], [])
        self.assertEqual([w['pr'] for w in report['warnings']], [2])
        self.assertIn('the suite failed', report['warnings'][0]['why'])
        self.assertEqual(len(gated), 5)

    def test_the_work_tree_checkout_is_left_clean_and_no_worktree_is_left_behind(self):
        prs = self.twelve()
        self.run_queue(prs)
        self.assertEqual(git(self.work, 'worktree', 'list').count('\n'), 0)
        self.assertEqual(git(self.work, 'for-each-ref', 'refs/queue'), '')

    def test_the_command_orders_a_dry_run_with_the_same_order(self):
        prs = self.twelve()
        command = load_command()
        command.open_prs = lambda repo, only=(): prs
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            command.main(['--repo', 'o/software-factory', '--checkout', str(self.work), '--dry-run'])
        got = json.loads(out.getvalue())['order']
        self.assertEqual(sorted(got), list(range(1, 13)))
        self.assertLess(got.index(4), got.index(5))

    def test_landing_is_gh_pr_merge_with_the_head_never_a_push_to_main(self):
        calls = []
        land = merge_queue.land_local(run=lambda args, cwd: (calls.append(args), (0, ''))[1], repo='o/software-factory')
        self.assertEqual(land('/t', 7, 'abc', 'feat/x'), (True, ''))
        self.assertEqual(
            calls,
            [
                ['git', 'push', '-q', 'origin', 'HEAD:refs/heads/feat/x'],
                ['gh', 'pr', 'merge', '7', '--merge', '--match-head-commit', 'abc', '--repo', 'o/software-factory'],
            ],
        )
        self.assertFalse([c for c in calls if 'main' in ' '.join(c)])

    def test_a_refused_gh_merge_stops_that_pr(self):
        def run(args, cwd):
            return (1, 'head branch was modified') if args[0] == 'gh' else (0, '')

        self.assertEqual(merge_queue.land_local(run=run)('/t', 7, 'abc', 'b'), (False, 'head branch was modified'))

    def test_a_repo_other_than_software_factory_lands_through_ship_merge(self):
        calls = []
        land = merge_queue.land_ship('/x/bin/ship', 'o/hackathon', run=lambda args, cwd: (calls.append(args), (0, ''))[1])
        self.assertEqual(land('/t', 7, 'abc'), (True, ''))
        self.assertEqual(calls, [['/x/bin/ship', 'merge', '7', '--commit', 'abc', '--repo', 'o/hackathon']])


if __name__ == '__main__':
    unittest.main()
