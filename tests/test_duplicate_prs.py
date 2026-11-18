"""Never duplicate work an open PR already carries (software-factory#228). The fixtures are the PRs a triage closed on 2026-11-17,
their titles, bodies and branches cut to the lines that name a ticket:

- hackathon#754 duplicated #737 (ticket 615); #357 was superseded by #350 (ticket 393); #316 by software-factory#208 (ticket 311,
  named only as a bare `#311`); #721's ticket 717 was closed not planned.
- hackathon#374 (`Ticket: 471`, a legacy file number while hackathon#471 is another, open issue) was superseded by a change of
  approach, not by a PR for its ticket: no check here can see that, and the loop does not guess.
"""

import sys
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pr_tickets
from test_sdlc_check import HEAD, MAP, REPO, SdlcCheck, pull

import loop

URL = 'https://github.com/ThangVuNguyenViet/hackathon'
HK = {
    754: (
        'CareHub: answer each customer in the language they wrote in',
        f"Closes {URL}/issues/615\n\n## What changes\n- **The bot's instructions**",
        'ao/hackathon-187/reply-language',
    ),
    737: (
        'CareHub: English customers get English replies, and the attack suite checks reply language (#615)',
        'Ticket: #615\n\n**What changes for customers:** a customer who writes in English gets an English reply',
        'claude/project-thread-2s1eq5-615',
    ),
    357: (
        'Add product source import, listing checks, and document Q&A features',
        '## Key Changes\n\n### Product Source Management (Ticket #393)\n- Added `product-source-import.ts`',
        'claude/project-thread-r7363j',
    ),
    350: (
        'feat(carehub-inbox): SAP import, listing check, document answers and TikTok partial edit for FOOD-2',
        'It puts tickets 393 (SAP import), 394 (listing check), 402 (answers from documents) and 403 on current `main`',
        'agent/build-food-2-path-5afec92855c3',
    ),
    316: (
        'feat(ship): the gate runs once for what waits, and only the checks a diff can affect',
        'This is by an automated agent, not a human.\n\nWork in progress for #311.',
        'agent/cheaper-ship-gate-4b6fb7e1156c',
    ),
    721: (
        'Ship review: build the review page and draft PR before the gate',
        f'Closes {URL}/issues/717\n\nThe ship procedure now shows the owner the review page',
        'ao/hackathon-186/ship-gate-after-page',
    ),
    374: (
        'Every ship review page is built by the script, and a page written by hand can no longer be published or shipped',
        'Reviewed on its visual review page, linked in the thread.\n\nTicket: 471',
        'claude/project-thread-evq7m0',
    ),
}
SF208 = (
    'The ship gate runs only what a change needs and reuses passed gates',
    'Closes #207\nCloses #149\nCloses #150\n\nMap: #94\nResearch: /mnt/project-files/research/ship-gates.md',
    'claude/project-thread-ak6b8q',
)


def loop_pull(number, state):
    title, body, branch = HK[number]
    return {
        'number': number,
        'state': state,
        'title': title,
        'body': body,
        'headRefName': branch,
        'repo': 'hackathon',
        'url': f'{URL}/pull/{number}',
    }


def gh_pull(number, base='main', head_sha=HEAD):
    title, body, branch = HK[number]
    return {**pull(number, body, base=base, ref=branch, head=head_sha), 'title': title}


class GhCheck(unittest.TestCase):
    """bin/sdlc-check against the fake gh, with test_sdlc_check's helper (its own tests run there, not here)."""

    run_check = SdlcCheck.run_check


class Names(unittest.TestCase):
    def test_a_pr_names_its_ticket_by_closes_url_ticket_line_and_branch(self):
        self.assertEqual(pr_tickets.named(*HK[754], 'hackathon'), [('hackathon', 615)])
        self.assertEqual(pr_tickets.named(*HK[737], 'hackathon'), [('hackathon', 615)])
        self.assertEqual(pr_tickets.named(*HK[357], REPO), [('hackathon', 393)])
        self.assertEqual(pr_tickets.named('t', 'b', 'loop/hackathon/858', 'software-factory'), [('hackathon', 858)])
        self.assertEqual(pr_tickets.named('t', 'Closes software-factory#469', 'x', 'hackathon'), [('software-factory', 469)])

    def test_a_map_line_a_bare_number_and_an_ao_session_number_are_not_tickets(self):
        self.assertEqual(pr_tickets.named(*SF208, 'software-factory'), [('software-factory', n) for n in (207, 149, 150)])
        self.assertEqual(pr_tickets.named(*HK[316], 'hackathon'), [])
        self.assertEqual(pr_tickets.named(*HK[350], 'hackathon'), [])
        self.assertEqual(pr_tickets.first_bare(*HK[316][:2], 'hackathon'), ('hackathon', 311))
        self.assertIsNone(pr_tickets.first_bare('t', 'Map: #94', 'hackathon'))

    def test_prs_in_one_stack_are_one_stack_and_siblings_are_not(self):
        by_head = {'a': ('a', 'main'), 'b': ('b', 'a'), 'c': ('c', 'b'), 'd': ('d', 'main')}
        self.assertTrue(pr_tickets.stacked(by_head['c'], by_head['a'], by_head))
        self.assertTrue(pr_tickets.stacked(by_head['a'], by_head['c'], by_head))
        self.assertFalse(pr_tickets.stacked(by_head['c'], by_head['d'], by_head))


class StartContinuesTheOpenPr(GhCheck):
    """Check 1: starting a ticket an open PR carries works on that PR's branch, never a new one."""

    def test_the_start_gate_names_the_open_pr_and_its_branch(self):
        answers = {
            f'repos/{REPO}/issues/615': {
                'number': 615,
                'title': 'reply language',
                'body': 'Research: none needed, a bug',
                'labels': [],
                'comments': 0,
                'parent_issue_url': f'https://api.github.com/repos/{REPO}/issues/1',
            },
            f'repos/{REPO}/issues/1': MAP,
            f'repos/{REPO}/pulls?state=open&per_page=100': [gh_pull(754), gh_pull(357)],
        }
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '615')
        self.assertIn(f'continue: {REPO_URL(754)} carries it; work on its branch ao/hackathon-187/reply-language', done.stdout)
        self.assertNotIn('357', done.stdout)

    def test_a_loop_start_carries_the_open_prs_branch(self):
        ticket = {'source': 'github', 'repo': 'hackathon', 'number': 615, 'own': False}
        pulls = [loop_pull(737, 'MERGED'), loop_pull(754, 'OPEN'), loop_pull(357, 'OPEN')]
        self.assertEqual(
            loop.continuation(ticket, pulls)['continue_pr'],
            {'number': 754, 'repo': 'hackathon', 'branch': 'ao/hackathon-187/reply-language', 'url': REPO_URL(754)},
        )
        self.assertEqual(loop.continuation({**ticket, 'number': 999}, pulls), {})
        self.assertIn('continue_pr', loop.with_signals(ticket, pulls, 1, None))

    def test_the_harness_hands_the_branch_to_the_started_session(self):
        import harness

        task = {
            'step': 'start',
            'ticket': {
                'source': 'github',
                'repo': 'hackathon',
                'number': 615,
                'title': 't',
                'continue_pr': {'number': 754, 'branch': 'ao/hackathon-187/reply-language'},
            },
        }
        entry = harness.ClaudeProject.request(harness.ClaudeProject.__new__(harness.ClaudeProject), task, 'n', {})
        self.assertEqual(entry['ticket']['continue_pr']['number'], 754)


def REPO_URL(number):
    return f'https://github.com/{REPO}/pull/{number}'


class ReadyRefusesASecondPr(GhCheck):
    """Check 2: the ready gate refuses a PR when another open PR outside its stack names the same ticket, naming both."""

    def answers(self, *pulls):
        issue = {'number': 615, 'title': 'reply language', 'body': '', 'labels': [], 'comments': 0}
        answers = {
            f'repos/{REPO}/pulls?state=open&per_page=100': list(pulls),
            f'repos/{REPO}/issues/615': issue,
            f'repos/{REPO}/commits/{HEAD}/statuses?per_page=100': [],
        }
        for p in pulls:
            answers[f'repos/{REPO}/pulls/{p["number"]}'] = p
        return answers

    def test_hackathon_754_and_737_both_carry_615_so_each_is_refused_naming_both(self):
        for number, other in ((737, 754), (754, 737)):
            with self.subTest(pr=number):
                done, _ = self.run_check(self.answers(gh_pull(754), gh_pull(737)), '--gate', 'ready', '--repo', REPO, '--pr', str(number))
                self.assertEqual(done.returncode, 1)
                self.assertIn(f'another open PR carries {REPO}#615: {REPO_URL(other)} and {REPO_URL(number)}', done.stdout)

    def test_a_stack_may_carry_one_ticket_in_several_prs(self):
        stacked = gh_pull(754, base='claude/project-thread-2s1eq5-615')
        done, _ = self.run_check(self.answers(stacked, gh_pull(737)), '--gate', 'ready', '--repo', REPO, '--pr', '754')
        self.assertNotIn('another open PR carries', done.stdout)

    def test_a_pr_alone_on_its_ticket_is_not_refused_for_it(self):
        done, _ = self.run_check(self.answers(gh_pull(737), gh_pull(357)), '--gate', 'ready', '--repo', REPO, '--pr', '737')
        self.assertNotIn('another open PR carries', done.stdout)

    def test_the_merge_gate_is_unchanged(self):
        done, _ = self.run_check(self.answers(gh_pull(754), gh_pull(737)), '--gate', 'merge', '--repo', REPO, '--pr', '737')
        self.assertNotIn('another open PR carries', done.stdout)


class NeedsReviewListsSupersededPrs(unittest.TestCase):
    """Check 3: needs-review.md lists every open PR whose ticket is closed or was carried by another merged PR, to close it."""

    ISSUES: ClassVar = {
        615: ('closed', 'completed'),
        393: ('closed', 'completed'),
        311: ('closed', 'completed'),
        717: ('closed', 'not_planned'),
        471: ('open', None),
    }

    def issue_of(self, repo, number):
        if repo != 'hackathon' or number not in self.ISSUES:
            return None
        state, reason = self.ISSUES[number]
        return {'number': number, 'state': state, 'state_reason': reason}

    def found(self):
        pulls = [
            loop_pull(754, 'OPEN'),
            loop_pull(737, 'MERGED'),
            loop_pull(357, 'OPEN'),
            loop_pull(350, 'MERGED'),
            loop_pull(316, 'OPEN'),
            loop_pull(721, 'OPEN'),
            loop_pull(374, 'OPEN'),
        ]
        return {p['number']: p['reason'] for p in loop.superseded(pulls, self.issue_of)}

    def test_the_real_cases(self):
        found = self.found()
        self.assertEqual(found[754], f'its ticket hackathon#615 was carried by merged PR {URL}/pull/737')
        self.assertEqual(found[357], 'its ticket hackathon#393 is closed (completed)')
        self.assertEqual(found[316], 'its ticket hackathon#311 is closed (completed)')
        self.assertEqual(found[721], 'its ticket hackathon#717 is closed (not_planned)')
        self.assertNotIn(374, found)

    def test_an_open_pr_on_an_open_ticket_nobody_merged_is_not_listed(self):
        self.assertEqual(loop.superseded([loop_pull(754, 'OPEN')], lambda repo, n: {'state': 'open'}), [])
        self.assertEqual(loop.superseded(None, self.issue_of), [])

    def test_the_list_tells_the_owner_to_close_not_rebase(self):
        pulls = [loop_pull(754, 'OPEN'), loop_pull(737, 'MERGED')]
        text = loop.review_list([], [], superseded_pulls=loop.superseded(pulls, self.issue_of))
        self.assertIn('### Superseded PRs', text)
        self.assertIn('close each one, never rebase it', text)
        self.assertIn(
            f'- [hackathon#754]({URL}/pull/754): CareHub: answer each customer in the language they wrote in. '
            f'Its ticket hackathon#615 was carried by merged PR {URL}/pull/737.',
            text,
        )
        self.assertNotIn('Superseded', loop.review_list([], []))


del SdlcCheck  # imported for its helper; discovery runs its tests from test_sdlc_check only

if __name__ == '__main__':
    unittest.main()
