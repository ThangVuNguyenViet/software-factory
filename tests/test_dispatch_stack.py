"""Stacked PRs (ADR 0028; owner, 6 Dec 2026): a blocked ticket starts when its blocker's PR is ready, not merged, on the blocker's branch;
the stack keeps itself current; the owner merges bottom-up."""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import ledger, stack, workers  # noqa: E402

REPO = 'o/carehub'


def task(n, step='build', body='', artifacts=None, seen=''):
    return ledger.Task(id=f'{REPO}#{n}', repo=REPO, number=n, title=f'T{n}', body=body, step=step, ui=False, approvals=frozenset(),
                       artifacts=dict(artifacts or {}), seen=seen)


class FakeGh:
    def __init__(self, prs=None, issues=None, native=None):
        self.prs, self.issues, self.native, self.calls, self.edits = prs or {}, issues or {}, native, [], []

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == 'api':
            if '/compare/' in args[-1]:       # GitHub's compare API: a blocker's branch even with main unless a test says otherwise
                return json.dumps({'behind_by': 0, 'base_commit': {'sha': 'm' * 40}})
            if self.native is None:
                raise RuntimeError('404')
            if 'POST' in args or args[1].endswith('/dependencies/blocked_by'):
                return json.dumps(self.native)
            return json.dumps({'id': 9000 + int(args[1].rsplit('/', 1)[1])})     # an issue's numeric id
        if args[:2] == ('issue', 'edit'):
            self.edits.append(args[args.index('--body') + 1])
            return ''
        if args[:2] == ('pr', 'view'):
            return json.dumps(self.prs[args[2]])
        if args[:2] == ('issue', 'view'):
            return self.issues.get(f'{args[4]}#{args[2]}', 'OPEN')
        if args[:2] == ('pr', 'edit'):
            return ''
        raise AssertionError(args)


class BehindGh(FakeGh):
    """GitHub's compare API says how far the base is behind main (`main`: its head sha and the count); update-branch is recorded."""

    def __init__(self, main, **kw):
        super().__init__(**kw)
        self.main, self.updates = main, []

    def __call__(self, *args):
        if args[:1] == ('api',) and '/compare/' in args[-1]:
            self.calls.append(args)
            return json.dumps({'behind_by': self.main['behind'], 'base_commit': {'sha': self.main['sha']}})
        if args[:3] == ('api', '-X', 'PUT'):
            self.calls.append(args)
            self.updates.append(args[3])
            return ''
        return super().__call__(*args)


BLOCKED = '## What to build\n\nThe inbox.\n\n## Blocked by\n\n- #10\n\n## Acceptance criteria\n\n- [ ] works'


class Edges(unittest.TestCase):
    def test_the_blocked_by_section_names_the_blockers(self):
        self.assertEqual(stack.from_body(task(11, body=BLOCKED)), [f'{REPO}#10'])
        self.assertEqual(stack.from_body(task(11, body='## Blocked by\n\nNone (can start immediately)')), [])
        self.assertEqual(stack.from_body(task(11, body='## Blocked by\n\n- o/other#3\n- https://github.com/o/x/issues/4')),
                         ['o/other#3', 'o/x#4'])
        self.assertEqual(stack.from_body(task(11, body='Fixes #9 in the text\n\n## Notes\n- #8')), [])

    def test_the_section_ends_at_its_list_so_prose_after_it_names_no_blocker(self):
        """7 Dec 2026: #706 and #707 ended "### Blocked by / None" and file-change appended "Parent #682: approved in its design session";
        the section ran to the end of the body, so the parent tracker (never a PR) blocked them and the whole #682 chain waited forever."""
        filed = '### Blocked by\n\nNone\n\nFrom: ctx_ef9ddac3cd9e.\n\nParent #682: approved in its design session (ADR 0026).\n'
        self.assertEqual(stack.from_body(task(11, body=filed)), [])
        listed = '### Blocked by\n\n- #706\n- #707\n\nParent #682: approved in its design session.\n'
        self.assertEqual(stack.from_body(task(11, body=listed)), [f'{REPO}#706', f'{REPO}#707'])
        self.assertEqual(stack.from_body(task(11, body='**Blocked by:** #5, #6\n\nParent #682.')), [f'{REPO}#5', f'{REPO}#6'])

    def test_every_blocker_the_ticket_names_counts_githubs_links_and_the_section(self):
        # sf#778: a GitHub link added to a ticket whose Blocked by section names another hid the section's blocker from the build start
        gh = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/12', 'state': 'open'}])
        self.assertEqual(stack.blockers(task(11, body=BLOCKED), gh), [f'{REPO}#12', f'{REPO}#10'])
        self.assertEqual(stack.blockers(task(11, body=BLOCKED), FakeGh()), [f'{REPO}#10'])
        both = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/10', 'state': 'open'}])
        self.assertEqual(stack.blockers(task(11, body=BLOCKED), both), [f'{REPO}#10'])

    def test_a_section_blocker_still_being_built_holds_the_start_when_github_links_another(self):
        gh = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/12', 'state': 'open'}], issues={f'{REPO}#12': 'CLOSED'})
        p = stack.plan(task(11, body=BLOCKED), [task(10, step='build'), task(11, body=BLOCKED)], gh)
        self.assertEqual(p.kind, 'wait')
        self.assertIn(f'{REPO}#10 (at build)', p.why)


class Plan(unittest.TestCase):
    def test_a_ticket_waits_while_its_blocker_is_still_being_built(self):
        p = stack.plan(task(11, body=BLOCKED), [task(10, step='build', artifacts={'pr': '20'}), task(11, body=BLOCKED)], FakeGh())
        self.assertEqual(p.kind, 'wait')
        self.assertIn(f'{REPO}#10 (at build)', p.why)

    def test_it_starts_stacked_when_the_blocker_is_ready_not_merged(self):
        gh = FakeGh(prs={'20': {'headRefName': 'me/carehub-10-build', 'headRefOid': 'a' * 40, 'state': 'OPEN'}})
        p = stack.plan(task(11, body=BLOCKED), [task(10, step='merge-gate', artifacts={'pr': 'https://x/pull/20'})], gh)
        self.assertEqual((p.kind, p.on, p.branch, p.pr), ('stack', f'{REPO}#10', 'me/carehub-10-build', '20'))

    def test_a_closed_blocker_or_none_starts_on_main(self):
        self.assertEqual(stack.plan(task(11, body=BLOCKED), [], FakeGh(issues={f'{REPO}#10': 'CLOSED'})).kind, 'main')
        self.assertEqual(stack.plan(task(11), [], FakeGh()).kind, 'main')

    def test_a_ready_blocker_in_another_repo_holds_the_ticket_until_it_closes(self):
        """sf#895: baron#231, blocked by software-factory#782 at merge-gate with an open PR, was stacked on sf's branch and its worker
        start failed (a baron worktree cannot start from a software-factory branch). ADR 0028: another repo's blocker never stacks."""
        sf = ledger.Task(id='o/factory#782', repo='o/factory', number=782, title='T', body='', step='merge-gate', ui=False,
                         approvals=frozenset(), artifacts={'pr': 'https://x/pull/794'})
        body = '## Blocked by\n\n- o/factory#782\n'
        gh = FakeGh(prs={'794': {'headRefName': 'o/factory-782-build', 'headRefOid': 'a' * 40, 'state': 'OPEN'}})
        p = stack.plan(task(231, body=body), [sf, task(231, body=body)], gh)
        self.assertEqual(p.kind, 'wait')
        self.assertIn('o/factory#782', p.why)
        closed = FakeGh(issues={'o/factory#782': 'CLOSED'})
        self.assertEqual(stack.plan(task(231, body=body), [task(231, body=body)], closed).kind, 'main')

    def test_a_blocker_named_with_other_letter_case_is_the_same_repo_and_stacks(self):
        gh = FakeGh(prs={'20': {'headRefName': 'me/carehub-10-build', 'headRefOid': 'a' * 40, 'state': 'OPEN'}})
        body = '## Blocked by\n\n- O/CareHub#10\n'
        p = stack.plan(task(11, body=body), [task(10, step='merge-gate', artifacts={'pr': 'https://x/pull/20'})], gh)
        self.assertEqual((p.kind, p.on, p.branch), ('stack', f'{REPO}#10', 'me/carehub-10-build'))

    def test_the_stacked_brief_and_start_use_the_base_branch(self):
        t = task(11, artifacts=stack.artifacts(stack.Plan('stack', on=f'{REPO}#10', branch='me/b', head='a' * 40, pr='20')))
        self.assertIn('--base me/b', stack.brief(t))
        self.assertIn('origin/me/b', stack.brief(t))
        self.assertIn('stacked on', workers.brief(t, 'build', 'build'))


class FreshBase(unittest.TestCase):
    """sf#896 (ADR 0045; owner, 8 Dec 2026, Q1 A: "keep stacking, on a fresh base"): a stacked build starts only on a blocker's branch
    that is not behind main. A branch behind main is first updated by GitHub, once per main head per blocker (Q5 A); a clash there is
    the blocker's implementor's, and the stacked build waits."""
    BASE = {'headRefName': 'me/b', 'headRefOid': 'a' * 40, 'state': 'OPEN', 'baseRefName': 'main'}

    def start(self, gh, **artifacts):
        return stack.plan(task(11, body=BLOCKED, artifacts=artifacts), [task(10, step='merge-gate', artifacts={'pr': '20'})], gh)

    def test_a_base_behind_main_takes_main_before_the_stacked_build_starts(self):
        main = {'sha': 'm' * 40, 'behind': 2}
        gh = BehindGh(main, prs={'20': dict(self.BASE)})
        p = self.start(gh)
        self.assertEqual((p.kind, gh.updates), ('wait', [f'repos/{REPO}/pulls/20/update-branch']))
        self.assertIn('taking main', p.why)
        p = self.start(gh, **p.marks)                     # the next tick, GitHub's update not landed yet: no second update
        self.assertEqual((p.kind, len(gh.updates)), ('wait', 1))
        main['behind'] = 0                                # it landed: the branch has a new head and nothing of main is missing
        gh.prs['20']['headRefOid'] = 'e' * 40
        p = self.start(gh, **{'stack-base-main': f'20@{"m" * 40}', 'stack-base-update': 'updated'})
        self.assertEqual((p.kind, p.branch, p.head, len(gh.updates)), ('stack', 'me/b', 'e' * 40, 1))

    def test_main_moving_again_while_the_base_waits_asks_once_more(self):
        main = {'sha': 'm' * 40, 'behind': 2}
        gh = BehindGh(main, prs={'20': dict(self.BASE)})
        p = self.start(gh)
        self.assertEqual((p.kind, len(gh.updates)), ('wait', 1))
        marks = p.marks
        main['sha'] = 'n' * 40
        self.assertEqual(self.start(gh, **marks).kind, 'wait')
        self.assertEqual(len(gh.updates), 2)

    def test_a_base_that_clashes_with_main_holds_the_stacked_build_for_its_implementor(self):
        class Clash(BehindGh):
            def __call__(self, *args):
                if args[:3] == ('api', '-X', 'PUT'):
                    self.updates.append(args[3])
                    raise RuntimeError('gh: Merge conflict between base and head (HTTP 422)')
                return super().__call__(*args)
        gh = Clash({'sha': 'm' * 40, 'behind': 2}, prs={'20': dict(self.BASE)})
        p = self.start(gh)
        self.assertEqual((p.kind, p.base_state, p.on, p.head), ('wait', 'conflict', f'{REPO}#10', 'a' * 40))
        self.assertIn('clashes with main', p.why)
        again = self.start(gh, **p.marks)                 # the same main head: GitHub is not asked again, the wait still names the clash
        self.assertEqual((again.kind, again.base_state, len(gh.updates)), ('wait', 'conflict', 1))

    def test_a_base_even_with_main_stacks_at_once_without_an_update(self):
        gh = BehindGh({'sha': 'm' * 40, 'behind': 0}, prs={'20': dict(self.BASE)})
        p = self.start(gh)
        self.assertEqual((p.kind, p.head, gh.updates), ('stack', 'a' * 40, []))

    def test_an_unreadable_compare_waits_and_asks_nothing(self):
        class Down(BehindGh):
            def __call__(self, *args):
                if args[:1] == ('api',) and '/compare/' in args[-1]:
                    raise RuntimeError('HTTP 502')
                return super().__call__(*args)
        gh = Down({'sha': 'm' * 40, 'behind': 2}, prs={'20': dict(self.BASE)})
        p = self.start(gh)
        self.assertEqual((p.kind, gh.updates), ('wait', []))

    def test_the_795_replay_waits_for_main_then_stacks_on_the_fresh_head(self):
        """7 Dec 2026 04:45: sf#698 ("Blocked by #697") was ready to build; #697's PR #781 was at the merge gate with head 887091e, 18
        commits behind main 9bafa15 (among them #736, which edits bin/critic-decide as #698 did). The build started on 887091e, and after
        the owner's Merge the clash with #736 sent PR #795 back to build for 28 hours. Now it waits, GitHub updates #781, and the build
        starts on the head that has #736."""
        sf, main = 'ThangVuNguyenViet/software-factory', {'sha': '9bafa1572bf99f681d3d82b1a7e47c226c61ea22', 'behind': 18}
        base = {'headRefName': 'ThangVuNguyenViet/software-factory-697-build', 'headRefOid': '887091e2eeaecc7e6493451454e3a62e0d2d93db',
                'state': 'OPEN', 'baseRefName': 'main'}
        gh = BehindGh(main, prs={'781': base})
        t698 = ledger.Task(id=f'{sf}#698', repo=sf, number=698, title='critic-decide', body='## Blocked by\n\n- #697\n', step='build',
                           ui=False, approvals=frozenset({'grill'}), artifacts={})
        t697 = ledger.Task(id=f'{sf}#697', repo=sf, number=697, title='sf-install', body='', step='merge-gate', ui=False,
                           approvals=frozenset({'grill'}), artifacts={'pr': f'https://github.com/{sf}/pull/781'})
        p = stack.plan(t698, [t697, t698], gh)
        self.assertEqual(p.kind, 'wait', 'the build must not start on 887091e, which lacks #736')
        self.assertEqual(gh.updates, [f'repos/{sf}/pulls/781/update-branch'])
        self.assertEqual(p.marks, {'stack-base-main': '781@9bafa1572bf99f681d3d82b1a7e47c226c61ea22', 'stack-base-update': 'updated'})
        main['behind'], base['headRefOid'] = 0, 'f' * 40       # GitHub merged main into #781's branch
        p = stack.plan(replace(t698, artifacts=dict(p.marks)), [t697, t698], gh)
        self.assertEqual((p.kind, p.on, p.pr, p.head), ('stack', f'{sf}#697', '781', 'f' * 40))
        self.assertEqual(len(gh.updates), 1)


class Upkeep(unittest.TestCase):
    def stacked(self, **more):
        return task(11, step='verify', artifacts={'pr': '21', 'stack-on': f'{REPO}#10', 'stack-base': 'me/b', 'stack-base-head': 'a' * 40,
                                                   'stack-base-pr': '20', **more})

    def test_a_merged_base_retargets_the_pr_to_main_once(self):
        gh = FakeGh(prs={'20': {'headRefOid': 'a' * 40, 'state': 'MERGED'}})
        up = stack.upkeep(self.stacked(), [], gh)
        self.assertEqual(up.kind, 'retarget')
        self.assertIn(('pr', 'edit', '21', '-R', REPO, '--base', 'main'), gh.calls)
        self.assertIn('Merge origin/main', up.text)
        self.assertEqual(stack.upkeep(self.stacked(**up.artifacts), [], gh).kind, 'none')

    def test_a_moved_base_head_tells_the_implementor_to_merge_it_once_per_head(self):
        gh = FakeGh(prs={'20': {'headRefOid': 'b' * 40, 'state': 'OPEN'}})
        up = stack.upkeep(self.stacked(), [], gh)
        self.assertEqual(up.kind, 'rebase')
        self.assertIn('origin/me/b', up.text)
        self.assertEqual(stack.upkeep(self.stacked(**up.artifacts), [], gh).kind, 'none')

    def test_a_base_behind_main_is_updated_with_main_once_per_main_head(self):
        """sf#873: the stack takes main bottom-up. The base PR takes main (GitHub's branch update), never the PR above it; once per main
        head per base (owner, 8 Dec 2026: "Keep the limit"). Its new head then reaches the PR above as a 'rebase'."""
        main = {'sha': 'm' * 40, 'behind': 3}
        gh = BehindGh(main, prs={'20': {'headRefOid': 'a' * 40, 'state': 'OPEN', 'baseRefName': 'main', 'headRefName': 'me/b'}})
        up = stack.upkeep(self.stacked(), [], gh)
        self.assertEqual(up.kind, 'base-behind')
        self.assertEqual(gh.updates, [f'repos/{REPO}/pulls/20/update-branch'])
        self.assertEqual(stack.upkeep(self.stacked(**up.artifacts), [], gh).kind, 'none')     # the same main head: not again
        self.assertEqual(len(gh.updates), 1)
        main['sha'] = 'n' * 40                                                                 # main moves: once more
        self.assertEqual(stack.upkeep(self.stacked(**up.artifacts), [], gh).kind, 'base-behind')
        self.assertEqual(len(gh.updates), 2)
        main['behind'] = 0
        self.assertEqual(stack.upkeep(self.stacked(), [], gh).kind, 'none')                    # a base level with main is left alone

    def test_a_merged_base_is_never_updated(self):
        gh = BehindGh({'sha': 'm' * 40, 'behind': 3}, prs={'20': {'headRefOid': 'a' * 40, 'state': 'MERGED', 'baseRefName': 'main',
                                                                  'headRefName': 'me/b'}})
        self.assertEqual(stack.upkeep(self.stacked(), [], gh).kind, 'retarget')
        self.assertEqual(gh.updates, [])

    def test_the_owner_merges_bottom_up(self):
        base = task(10, step='merge-gate')
        self.assertIn('merge that one first', stack.merge_waits(self.stacked(), [base]))
        self.assertIsNone(stack.merge_waits(self.stacked(), []))
        self.assertIsNone(stack.merge_waits(self.stacked(**{'stack-retargeted': '1'}), [base]))

    def test_a_waiting_task_is_looked_at_again_when_its_blocker_changes(self):
        t = task(11, body=BLOCKED)
        self.assertNotEqual(stack.fingerprint_part(t, [task(10, seen='a')]), stack.fingerprint_part(t, [task(10, seen='b')]))


# ADR 0030: a dependency written in words becomes a blocked-by link before the build. The fixtures are the real texts.
RECSYS16_COMMENT = ("Builds on #15's embeddings capability and model choice: start after #15's PR merges, or rebase on it.")
SF649_BODY = ("Retro Braise-Lab/recsys#16: the dependency 'Builds on #15 ... start after #15's PR merges' was a prose comment, so stack.py "
              "(reads only GitHub blocked-by links or a 'Blocked by' section) never saw it. #16 started the same minute as #15, found no #15 "
              "worker or PR, idled ~8h (Pi session 21:03 to 04:49 UTC) and then built without #15; PR #21 merged 07:05 before #15's PR #23 "
              "(still open). Fix: when an issue body or comment says 'builds on/after/depends on #N' without a link, create the native "
              "blocked-by link or a 'Blocked by' section and hold the build until #N merges or stack it (ADR 0028). Look wider: grep "
              "dispatcher/*.py, the to-tickets and grill skills and briefs for other prose-only dependency phrases ('Builds on', 'start "
              "after', 'rebase on'); add a deterministic check (dispatcher test/lint) that fails when issue text names #N as a dependency "
              "with no blocked-by edge. Highest level that stops it: a code check at issue-filing time, not AGENTS.md prose.\n\n"
              "From: retro:Braise-Lab/recsys#16.\n\nFiled with `dispatch file-change`; the dispatcher starts it with a design session.\n")


def parsed(repo, number, body='', comments=(), labels=('step:build',)):
    return ledger.parse_task(repo, {'number': number, 'title': 'T', 'body': body, 'labels': [{'name': l} for l in labels],
                                    'comments': [{'body': c, 'url': f'https://x/issues/{number}#issuecomment-{i + 1}'} for i, c in enumerate(comments)]})


class ProseDependencies(unittest.TestCase):
    def test_the_recsys16_comment_names_its_blocker(self):
        t = parsed('Braise-Lab/recsys', 16, body='Similar items for the catalogue.', comments=[RECSYS16_COMMENT])
        self.assertEqual(stack.prose_blockers(t), ['Braise-Lab/recsys#15'])

    def test_quoted_text_and_retro_or_fix_issues_name_no_blocker(self):
        self.assertEqual(stack.prose_blockers(parsed('ThangVuNguyenViet/software-factory', 649, body=SF649_BODY)), [])
        plain = SF649_BODY.replace('From: retro:Braise-Lab/recsys#16.', 'From: GOD chat.')
        self.assertEqual(stack.prose_blockers(parsed('ThangVuNguyenViet/software-factory', 649, body=plain)), [])
        self.assertEqual(stack.prose_blockers(parsed(REPO, 16, body=RECSYS16_COMMENT, labels=('step:build', 'fix'))), [])
        self.assertEqual(stack.prose_blockers(parsed(REPO, 16, body=RECSYS16_COMMENT, labels=('step:build', 'retro'))), [])
        self.assertEqual(stack.prose(f'> {RECSYS16_COMMENT}\n\n`builds on #15`\n\n"depends on #15"', REPO, f'{REPO}#16'), [])

    def test_the_dispatchers_own_comments_name_no_blocker(self):
        own = ['<!-- dispatch:state -->\nState at grill, 2026-12-06.\nNext: Build from the issue body, after #15.',
               'dispatch: grill -> build: grill approved', 'Approved grill by owner on 2026-12-06:\n\n> start after #15',
               '<!-- dispatch:workers -->\n```json\n{"workers": [], "artifacts": {"note": "builds on #15"}}\n```']
        self.assertEqual(stack.prose_blockers(parsed(REPO, 16, comments=own)), [])

    def test_a_fold_note_is_the_dispatchers_own(self):
        from dispatcher import fold
        folded = fold.note_for_target(task(17, body=RECSYS16_COMMENT), ['a.py'])
        self.assertEqual(stack.prose_blockers(parsed(REPO, 16, comments=[folded])), [])

    def test_the_verb_list_and_refs(self):
        self.assertEqual(stack.prose('Depends on o/other#3. Stacked on https://github.com/o/x/issues/4, needs #5 first; requires #6. '
                                     "Ship after #7's PR lands. Builds on #16 itself.", REPO, f'{REPO}#16'),
                         ['o/other#3', 'o/x#4', f'{REPO}#5', f'{REPO}#6', f'{REPO}#7'])
        self.assertEqual(stack.prose('Fixes #9. Merged after #8. Closes #7, see #6.', REPO, f'{REPO}#16'), [])

    def test_a_ref_that_is_already_an_edge_is_not_named_again(self):
        t = parsed(REPO, 16, body='## Blocked by\n\n- #15\n', comments=[RECSYS16_COMMENT.replace('#15', 'o/carehub#15')])
        self.assertEqual(stack.prose_blockers(t), [])
        t = parsed(REPO, 16, comments=[RECSYS16_COMMENT])
        gh = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/15', 'state': 'open'}])
        self.assertEqual(stack.prose_blockers(t, gh), [])
        self.assertEqual(stack.prose_blockers(replace(t, artifacts={f'prose-linked-{REPO}#15': 'native'})), [])

    def test_a_prose_link_joins_an_existing_blocked_by_section_so_neither_hides_the_other(self):
        gh = FakeGh(native=[])
        t = task(16, body=BLOCKED)
        self.assertEqual(stack.link(t, f'{REPO}#12', gh), 'section')
        self.assertEqual(stack.blockers(replace(t, body=gh.edits[-1]), gh), [f'{REPO}#10', f'{REPO}#12'])
        self.assertFalse([c for c in gh.calls if 'POST' in c])
        linked = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/9', 'state': 'open'}])
        self.assertEqual(stack.link(t, f'{REPO}#12', linked), 'native')

    def test_link_writes_githubs_link_else_a_blocked_by_section(self):
        t = parsed(REPO, 16, body='Similar items.', comments=[RECSYS16_COMMENT])
        gh = FakeGh(native=[])
        self.assertEqual(stack.link(t, f'{REPO}#15', gh), 'native')
        self.assertIn(('api', '-X', 'POST', f'repos/{REPO}/issues/16/dependencies/blocked_by', '-F', 'issue_id=9015'), gh.calls)
        refused = FakeGh()
        self.assertEqual(stack.link(t, f'{REPO}#15', refused), 'section')
        self.assertEqual(stack.from_body(replace(t, body=refused.edits[-1])), [f'{REPO}#15'])
        self.assertEqual(stack.link(replace(t, body=BLOCKED), 'o/other#3', refused), 'section')
        self.assertEqual(stack.from_body(replace(t, body=refused.edits[-1])), [f'{REPO}#10', 'o/other#3'])


class MergeWaitsForEveryBlocker(unittest.TestCase):
    def test_an_unstacked_pr_waits_while_its_blocker_is_open(self):
        t = task(11, step='merge-gate', artifacts={'pr': '21'})
        native = FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/10', 'state': 'open'}])
        self.assertIn(f'merge {REPO}#10 first', stack.merge_waits(t, [task(10, step='build')], native) or '')
        self.assertIsNone(stack.merge_waits(t, [], FakeGh(native=[{'url': f'https://api.github.com/repos/{REPO}/issues/10', 'state': 'closed'}])))
        sectioned = task(11, step='merge-gate', body=BLOCKED, artifacts={'pr': '21'})
        self.assertIn(f'merge {REPO}#10 first', stack.merge_waits(sectioned, [], FakeGh()) or '')
        self.assertIsNone(stack.merge_waits(sectioned, [], FakeGh(issues={f'{REPO}#10': 'CLOSED'})))

sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_tracer import Dispatch, issue as tracer_issue  # noqa: E402
from test_dispatch_merge import block, worker as merge_worker  # noqa: E402


class ThroughTheTick(Dispatch):
    def blocked(self):
        return tracer_issue(number=11, step='build', labels=['approved:grill'], body='## Blocked by\n\n- #10\n')

    def blocker(self, step):
        made = tracer_issue(number=10, step=step, labels=['approved:grill'], body='The base.')
        made['comments'].append(block([merge_worker('build', 'build')], {'pr': 'https://x/pull/20', 'review-page': '/tmp/p'}))
        return made

    def test_it_waits_while_the_blocker_builds_and_starts_stacked_once_ready(self):
        self.seed(self.blocker('build'), self.blocked(), prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b'}})
        done = self.run_cli('tick')
        self.assertIn('blocked by', done.stderr + done.stdout)
        self.assertFalse([c for c in self.starts() if any('-11-' in x for x in c)])
        db = self.db()
        next(i for i in db['issues'] if i['number'] == 10)['labels'] = [{'name': 'step:merge-gate'}, {'name': 'approved:grill'}]
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        start = [c for c in self.starts() if any('-11-' in x for x in c)]
        self.assertEqual(len(start), 1, self.starts())
        self.assertIn('origin/me/b', start[0][start[0].index('--base-branch') + 1])

    def test_a_build_start_drops_a_stale_stack_base_and_starts_from_main(self):
        """sf#895: baron#231 kept stack-base o/software-factory-782-build after its start failed, and every later tick retried the dead
        base; sf#782 is closed now, so the next start re-plans, clears the four stack artifacts and starts from main."""
        stale = {'stack-on': 'ThangVuNguyenViet/software-factory#782', 'stack-base': 'ThangVuNguyenViet/software-factory-782-build',
                 'stack-base-head': 'a' * 40, 'stack-base-pr': '794'}
        blocked = tracer_issue(number=11, step='build', labels=['approved:grill'],
                               body='## Blocked by\n\n- ThangVuNguyenViet/software-factory#782\n', extra=[block([], stale)])
        closed = {**tracer_issue(number=782, step='done', body='The base.'), 'closed': True}
        self.seed(blocked, closed)
        done = self.run_cli('tick')
        start = [c for c in self.starts() if any('-11-' in x for x in c)]
        self.assertEqual(len(start), 1, done.stdout + done.stderr)
        self.assertNotIn('--base-branch', start[0])
        left = ledger.parse_task(REPO, next(i for i in self.db()['issues'] if i['number'] == 11)).artifacts
        self.assertFalse({k for k in stale if k in left}, left)


class FreshBaseThroughTheTick(Dispatch):
    """sf#896 through the real loop: the stacked build waits while GitHub brings the blocker's branch up to date with main, and a clash
    there sends the blocker's PR back to its implementor (the existing hand-back, once per head) while the stacked build waits."""
    blocked, blocker = ThroughTheTick.blocked, ThroughTheTick.blocker

    def behind(self, update):
        self.seed(self.blocker('merge-gate'), self.blocked(),
                  prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b', 'update': update}})
        db = self.db()
        db['behind'] = {'me/b': 3}
        self.state_file.write_text(json.dumps(db))

    def stacked_starts(self):
        return [c for c in self.starts() if any('-11-' in x for x in c)]

    def test_a_base_behind_main_is_updated_first_and_the_build_starts_on_its_new_head(self):
        self.behind('ok')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.stacked_starts(), [], done.stdout)
        self.assertEqual([c for c in self.calls('gh', 'api', '-X', 'PUT')], [['gh', 'api', '-X', 'PUT', 'repos/acme/app/pulls/20/update-branch']])
        self.run_cli('tick')
        start = self.stacked_starts()
        self.assertEqual(len(start), 1, self.starts())
        artifacts = ledger.parse_task(REPO, next(i for i in self.db()['issues'] if i['number'] == 11)).artifacts
        self.assertEqual(artifacts.get('stack-base-head'), 'e' * 40)
        self.assertEqual(len(self.calls('gh', 'api', '-X', 'PUT')), 1)

    def test_two_tickets_waiting_on_one_blocker_ask_github_once_per_main_head(self):
        """Critic of PR #917: the limit is per blocker (owner, 8 Dec 2026, Q5 A), so a second ticket on the same blocker asks nothing."""
        second = tracer_issue(number=12, step='build', labels=['approved:grill'], body='## Blocked by\n\n- #10\n')
        self.seed(self.blocker('merge-gate'), self.blocked(), second,
                  prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b', 'update': 'slow'}})
        db = self.db()
        db['behind'] = {'me/b': 3}
        self.state_file.write_text(json.dumps(db))
        for _ in range(2):
            done = self.run_cli('tick')
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.calls('gh', 'api', '-X', 'PUT')), 1, done.stdout)
        self.assertEqual([c for c in self.starts() if any('-11-' in x or '-12-' in x for x in c)], [])

    def test_a_clash_goes_back_to_the_blockers_implementor_once_and_the_stacked_build_waits(self):
        self.behind('conflict')
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.stacked_starts(), [], done.stdout)
        self.assertIn('step:build', self.labels(10), done.stdout)
        moved = [c['body'] for i in self.db()['issues'] if i['number'] == 10 for c in i['comments']
                 if c['body'].startswith('dispatch: merge-gate -> build')]
        self.assertTrue(moved and 'conflicts' in moved[0], moved)
        for _ in range(2):
            self.run_cli('tick')
        self.assertEqual(self.stacked_starts(), [])
        self.assertEqual(len([i for i in self.db()['issues'] if i['number'] == 10 for c in i['comments']
                              if c['body'].startswith('dispatch: merge-gate -> build')]), 1)


class ProseThroughTheTick(Dispatch):
    """recsys#16 through the real loop: its dependency is a comment, and the build must not start before #10 is ready."""
    blocker = ThroughTheTick.blocker

    def prose_blocked(self, *more, step='build'):
        said = {'body': RECSYS16_COMMENT.replace('#15', '#10'), 'url': 'https://x/issues/11#issuecomment-7'}
        return tracer_issue(number=11, step=step, labels=['approved:grill'], body='Similar items.', extra=[said, *more])

    def test_a_ticket_approved_this_tick_is_linked_before_its_build_starts(self):
        self.seed(self.blocker('build'), self.prose_blocked(step='grill'), prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b'}})
        done = self.run_cli('tick')
        self.assertFalse([c for c in self.starts() if any('-11-' in x for x in c)], done.stdout)
        self.assertIn('blocked by acme/app#10', done.stdout)

    def told(self):
        return [c for c in self.db()['calls'] if c[:3] == ['orca', 'orchestration', 'send'] and 'now depends on' in c[c.index('--subject') + 1]]

    def test_a_comment_that_names_a_dependency_holds_the_build_and_writes_the_link(self):
        self.seed(self.blocker('build'), self.prose_blocked(), prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b'}})
        done = self.run_cli('tick')
        self.assertIn('blocked by acme/app#10', done.stdout)
        self.assertFalse([c for c in self.starts() if any('-11-' in x for x in c)])
        body = next(i for i in self.db()['issues'] if i['number'] == 11)['body']
        self.assertEqual(stack.from_body(task(11, body=body)), [f'{REPO}#10'])
        self.run_cli('tick')
        self.assertEqual(len([c for c in self.db()['calls'] if c[:2] == ['gh', 'issue'] and c[2] == 'edit' and c[3] == '11' and '--body' in c]), 1)

    def test_a_running_implementor_is_told_once(self):
        self.seed(self.blocker('build'), self.prose_blocked(dict(block([{**merge_worker('build', 'build'), 'dispatch': 'ctx_bbbbbbbbbbbb'}]), url='https://x/issues/11#issuecomment-56')),
                  prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b'}})
        self.run_cli('tick')
        self.run_cli('tick')
        self.assertEqual(len(self.told()), 1, self.db()['calls'])

    def test_a_running_build_stacks_on_its_blocker_once_that_is_ready(self):
        self.seed(self.blocker('merge-gate'), self.prose_blocked(dict(block([{**merge_worker('build', 'build'), 'dispatch': 'ctx_bbbbbbbbbbbb'}]),
                                                                    url='https://x/issues/11#issuecomment-56')),
                  prs={'20': {'head': 'a' * 40, 'files': ['a.py'], 'diff': '', 'branch': 'me/b'}})
        self.run_cli('tick')
        self.run_cli('tick')
        stacked = [c for c in self.db()['calls'] if c[:3] == ['orca', 'orchestration', 'send'] and 'stack on' in c[c.index('--subject') + 1]]
        self.assertEqual(len(stacked), 1)
        self.assertIn('--base me/b', Path(stacked[0][stacked[0].index('--body-file') + 1]).read_text())


class FileChangeStatesItsEdges(Dispatch):
    CHANGE = "Similar items for the catalogue. Builds on #10's embeddings: start after #10's PR merges."

    def test_prose_without_blocked_by_is_refused_and_the_flag_writes_the_edge(self):
        self.seed(tracer_issue(number=10, step='build', body='The base.'))
        refused = self.run_cli('file-change', self.CHANGE, '--repo', 'acme/app', '--from', 'ctx_aaaaaaaaaaaa')
        self.assertEqual(refused.returncode, 1)
        self.assertIn('--blocked-by #10', refused.stdout)
        self.assertEqual(len(self.db()['issues']), 1)
        filed = self.run_cli('file-change', self.CHANGE, '--repo', 'acme/app', '--from', 'ctx_aaaaaaaaaaaa', '--blocked-by', '#10')
        self.assertEqual(filed.returncode, 0, filed.stderr)
        made = self.db()['issues'][-1]
        self.assertEqual(stack.from_body(ledger.Task(id='acme/app#11', repo='acme/app', number=11, title='', body=made['body'], step='grill',
                                                     ui=False, approvals=frozenset())), ['acme/app#10'])

    def test_a_ticket_filed_under_a_parent_states_its_blockers_or_none(self):
        # sf#778: paino#177 (Guide hand 6/8) was filed under #146 with its order only in the design doc, and its build started first
        self.seed(tracer_issue(number=10, step='build', body='Tracker.'))
        change = 'Guide hand 6/8, right finger after a wrong note.'
        refused = self.run_cli('file-change', change, '--repo', 'acme/app', '--from', 'ctx_aaaaaaaaaaaa', '--parent', '10')
        self.assertEqual(refused.returncode, 1)
        self.assertIn('--blocked-by none', refused.stdout)
        self.assertEqual(len(self.db()['issues']), 1)
        filed = self.run_cli('file-change', change, '--repo', 'acme/app', '--from', 'ctx_aaaaaaaaaaaa', '--parent', '10', '--blocked-by', 'none')
        self.assertEqual(filed.returncode, 0, filed.stderr)
        made = self.db()['issues'][-1]
        self.assertRegex(made['body'], r'## Blocked by\n\nNone')
        self.assertEqual(stack.from_body(ledger.Task(id='acme/app#11', repo='acme/app', number=11, title='', body=made['body'], step='grill',
                                                     ui=False, approvals=frozenset())), [])
        mixed = self.run_cli('file-change', change, '--repo', 'acme/app', '--from', 'ctx_aaaaaaaaaaaa', '--parent', '10',
                             '--blocked-by', 'none', '--blocked-by', '#10')
        self.assertEqual(mixed.returncode, 1)

    def test_blocked_by_also_writes_githubs_link(self):
        self.seed(tracer_issue(number=10, step='build', body='The base.'))
        db = self.db()
        db['deps_api'] = True
        self.state_file.write_text(json.dumps(db))
        filed = self.run_cli('file-change', self.CHANGE, '--repo', 'acme/app', '--from', 'ctx_aaaaaaaaaaaa', '--blocked-by', '#10')
        self.assertEqual(filed.returncode, 0, filed.stderr)
        self.assertEqual(self.db()['deps'], [['repos/acme/app/issues/11/dependencies/blocked_by', 'issue_id=9010']])

if __name__ == '__main__':
    unittest.main()
