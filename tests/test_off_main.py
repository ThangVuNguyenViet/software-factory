"""Merged off main (owner, 9 Dec 2026): a merged PR whose base was not the default branch and whose change never reached it is flagged
once, whatever its task's state. The cases are the real ones: carehub#1074 and sf#861 merged into a base whose PR had already merged,
carehub#1071's base branch no longer holds it, paino's integration branch has no PR, carehub#841 re-landed by #844 (not flagged), and a
stack still open (ADR 0028, not flagged). GitHub is a fake: PR list, compare (commit containment), files, comments."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import off_main  # noqa: E402

REPO = 'acme/app'


def pr(n, base, head_ref, head, merge=None, state='MERGED', at='2026-12-01T00:00:10Z', body=''):
    return {'number': n, 'baseRefName': base, 'headRefName': head_ref, 'headRefOid': head, 'mergeCommit': {'oid': merge} if merge else None,
            'mergedAt': at if state == 'MERGED' else None, 'state': state, 'title': f'PR {n}', 'body': body}


class FakeGitHub:
    """`contains` maps a ref (branch or sha) to the commits it holds; `files` maps a PR to its paths; comments are kept per target."""

    def __init__(self, prs, contains, files=None, default='main'):
        self.prs, self.contains, self.files, self.default = prs, contains, files or {}, default
        self.comments, self.said = {}, []

    def __call__(self, *a):
        if a[0] == 'api' and a[1] == f'repos/{REPO}':
            return self.default
        if a[0] == 'api' and '/compare/' in a[1]:
            ref, sha = a[1].split('/compare/')[1].split('...')
            return json.dumps({'status': 'behind' if sha in self.contains.get(ref, ()) else 'diverged'})
        if a[:2] == ('pr', 'list'):
            return json.dumps(self.prs)
        if a[1] == 'view' and '--json' in a and a[a.index('--json') + 1] == 'files':
            return json.dumps({'files': [{'path': p} for p in self.files.get(int(a[2]), ())]})
        if a[1] == 'view':
            return json.dumps({'comments': [{'body': b} for b in self.comments.get((a[0], a[2]), [])]})
        if a[1] == 'comment':
            self.comments.setdefault((a[0], a[2]), []).append(a[a.index('--body') + 1])
            self.said.append((a[0], a[2]))
            return ''
        raise AssertionError(a)


def verdicts(gh, do_flag=False):
    return {r['pr']: r['verdict'] for r in off_main.check([REPO], None, do_flag, gh) if r['verdict'] != 'on-main'}


class OffMain(unittest.TestCase):
    def test_a_stacked_pr_merged_after_its_base_pr_merged_is_stranded(self):
        # carehub#1074: merged into #1073's branch 15 seconds after #1073 merged to main
        gh = FakeGitHub([pr(1073, 'main', 'b653', 'h1073', 'm1073', at='2026-11-30T04:04:43Z'),
                         pr(1074, 'b653', 'b682', 'h1074', 'm1074', at='2026-11-30T04:04:58Z', body='Closes #682')],
                        {'main': {'h1073', 'm1073'}})
        self.assertEqual(verdicts(gh), {1074: 'stranded'})

    def test_a_pr_the_base_pr_carried_to_main_is_on_main_even_after_a_squash(self):
        gh = FakeGitHub([pr(10, 'main', 'base', 'h10', 's10', at='2026-12-02T00:00:00Z'),
                         pr(11, 'base', 'top', 'h11', 'm11', at='2026-12-01T00:00:00Z')],
                        {'main': {'s10'}, 'h10': {'m11'}})           # squash: neither h10 nor m11 is on main, but h10 held m11
        self.assertEqual(verdicts(gh), {})

    def test_an_open_stack_that_holds_it_is_pending_and_never_flagged(self):
        gh = FakeGitHub([pr(20, 'main', 'base', 'h20', state='OPEN'), pr(21, 'base', 'top', 'h21', 'm21')], {'h20': {'m21'}})
        rows = off_main.check([REPO], None, True, gh)
        self.assertEqual([(r['pr'], r['verdict']) for r in rows], [(21, 'pending')])
        self.assertEqual(gh.said, [])

    def test_a_base_branch_that_no_longer_holds_it_and_a_branch_with_no_pr_are_stranded(self):
        # carehub#1071: #1070's branch was pushed over after the merge; paino#125: feat/find-a-song-109 has no PR to main
        gh = FakeGitHub([pr(1070, 'other', 'b782', 'h1070', state='OPEN'), pr(1071, 'b782', 'b787', 'h1071', 'm1071'),
                         pr(125, 'feat/find', 'b112', 'h125', 'm125')], {})
        self.assertEqual(verdicts(gh), {1071: 'stranded', 125: 'stranded'})

    def test_a_later_pr_into_main_that_redoes_the_files_is_relanded_but_naming_the_ticket_alone_is_not(self):
        # carehub#841 re-landed by #844 (same ticket, same files); carehub#1077 names #787 and touches none of #1071's files
        prs = [pr(833, 'main', 'b826', 'h833', 'm833', at='2026-11-15T15:49:44Z'),
               pr(841, 'b826', 'b838', 'h841', 'm841', at='2026-11-15T15:49:52Z', body='Closes #838'),
               pr(844, 'main', 'b838b', 'h844', 'm844', at='2026-11-15T16:00:00Z', body='Closes #838'),
               pr(1071, 'gone', 'b787', 'h1071', 'm1071', at='2026-12-04T00:00:00Z', body='Ticket #787'),
               pr(1077, 'main', 'b41', 'h1077', 'm1077', at='2026-12-09T00:00:00Z', body='refs #787')]
        gh = FakeGitHub(prs, {'main': {'h833', 'h844', 'h1077'}},
                        files={841: ['a.ts', 'b.ts'], 844: ['a.ts', 'b.ts', 'c.ts'], 1071: ['h.ts', 'w.ts'], 1077: ['x.ts']})
        self.assertEqual(verdicts(gh), {841: 'relanded', 1071: 'stranded'})

    def test_a_stranded_pr_is_said_once_on_its_ticket(self):
        gh = FakeGitHub([pr(1074, 'b653', 'b682', 'h1074', 'm1074', body='Closes #682')], {})
        off_main.check([REPO], None, True, gh)
        off_main.check([REPO], None, True, gh)
        self.assertEqual(gh.said, [('issue', '682')])
        self.assertIn('never reached `main`', gh.comments[('issue', '682')][0])

    def test_the_default_branch_is_the_repos_own(self):
        # nestle-vn's default branch is master: a PR into master is on the default branch, not merged elsewhere
        gh = FakeGitHub([pr(5, 'master', 'b5', 'h5', 'm5')], {}, default='master')
        self.assertEqual(verdicts(gh), {})


class KeepOpenRule(unittest.TestCase):
    def test_a_merge_into_a_repos_master_default_is_on_main_for_the_tick(self):
        # nestle-vn's default branch is master: ADR 0044's keep-open rule took 'main' and would have held every such task open for ever
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from dispatcher import prs
        answers = {'view': json.dumps({'state': 'MERGED', 'baseRefName': 'master', 'headRefOid': 'h', 'mergedAt': 't'}), 'api': 'master'}
        old, prs.gh = prs.gh, lambda *a: answers[a[1] if a[0] == 'pr' else 'api']
        prs.default_of.cache_clear()
        try:
            self.assertTrue(prs.landed('acme/nestle', 5, 'main')['on_main'])
        finally:
            prs.gh = old
            prs.default_of.cache_clear()


if __name__ == '__main__':
    unittest.main()
