"""bin/sdlc check: the per-PR stage table and the ready/merge gate read the artifacts each stage of sdlc/sdlc.json names."""

import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / 'libexec' / 'sdlc-check'
FAKE = ROOT / 'tests' / 'fixtures' / 'sdlc' / 'fake_gh.py'
REPO = 'ThangVuNguyenViet/hackathon'
HEAD = 'a' * 40


def pull(n, body, draft=False, base='main', ref='feature', head=HEAD, merged_at=None, comments=0):
    return {
        'number': n,
        'title': f'PR {n}',
        'body': body,
        'draft': draft,
        'html_url': f'https://github.com/{REPO}/pull/{n}',
        'head': {'sha': head, 'ref': ref},
        'base': {'ref': base},
        'merged_at': merged_at,
        'comments': comments,
    }


GOOD_BODY = (
    'Closes #10\n\nResearch: research/connectors-2026-11-12.md\n'
    f'Review page: https://claude.ai/artifact/abc123 for `{HEAD[:9]}`\n'
    'Ship from a terminal: `node scripts/ship/merge.mjs 5`\n'
)
TICKET = {
    'number': 10,
    'title': 'ticket',
    'body': 'Do it.',
    'labels': [],
    'comments': 0,
    'parent_issue_url': f'https://api.github.com/repos/{REPO}/issues/1',
}
MAP = {
    'number': 1,
    'title': 'map',
    'body': 'Explainer: https://claude.ai/artifact/e1\nDecisions-so-far',
    'labels': [{'name': 'wayfinder:map'}],
    'comments': 0,
}


class SdlcCheck(unittest.TestCase):
    def run_check(self, answers, *args, loop_ran=None, driven=False, pane=(), pane_check=None):
        with tempfile.TemporaryDirectory() as tmp:
            for slug, record in (loop_ran or {}).items():  # the ticket loop's ledger records on the Mac (on_github.py)
                (Path(tmp) / 'ledger' / 'loop-ran').mkdir(parents=True, exist_ok=True)
                (Path(tmp) / 'ledger' / 'loop-ran' / f'{slug}.json').write_text(json.dumps(record))
            fake = Path(tmp) / 'answers.json'
            fake.write_text(json.dumps(answers))
            spec = json.loads((ROOT / 'sdlc' / 'sdlc.json').read_text())
            spec['repos'] = [{**r, 'driven': driven} for r in spec['repos'] if r['slug'] == REPO]
            spec_path = Path(tmp) / 'sdlc.json'
            spec_path.write_text(json.dumps(spec))
            log = Path(tmp) / 'log'
            env = {
                **os.environ,
                'SDLC_GH': str(FAKE),
                'SDLC_FAKE': str(fake),
                'SDLC_FAKE_LOG': str(log),
                'SDLC_SPEC': str(spec_path),
                'SHIP_LEDGER_DIR': str(Path(tmp) / 'ledger'),
                'SDLC_PANE_CHECK': pane_check or str(ROOT / 'tests' / 'fixtures' / 'pane' / 'pane-check'),
                'SF_FAKE_PANE_PROBLEMS': json.dumps(list(pane)),
            }
            done = subprocess.run([str(CHECK), *args], capture_output=True, text=True, env=env, cwd=tmp, check=False)
            out_json = Path(tmp) / 'report.json'
            report = json.loads(out_json.read_text()) if out_json.exists() else None
            return done, report

    def base_answers(self, *pulls, statuses=None, ticket=TICKET):
        answers = {
            f'repos/{REPO}/pulls?state=open&per_page=100': [p for p in pulls if not p['merged_at']],
            f'repos/{REPO}/pulls?state=closed&sort=updated&direction=desc&per_page=50': [p for p in pulls if p['merged_at']],
            f'repos/{REPO}/issues/10': ticket,
            f'repos/{REPO}/issues/1': MAP,
            f'repos/{REPO}/commits/{HEAD}/statuses?per_page=100': statuses
            if statuses is not None
            else [{'context': 'local/gate', 'state': 'success'}],
        }
        for p in pulls:
            answers[f'repos/{REPO}/pulls/{p["number"]}'] = p
        return answers

    def test_a_pr_with_every_artifact_passes_the_ready_stage(self):
        answers = self.base_answers(pull(5, GOOD_BODY, draft=True))
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_one_ship_command_counts_as_the_terminal_command(self):
        for command in (f'ship merge 5 --commit {HEAD[:9]}', f'$SOFTWARE_FACTORY/bin/ship merge 5 --repo {REPO} --commit {HEAD}'):
            with self.subTest(command=command):
                body = GOOD_BODY.replace('node scripts/ship/merge.mjs 5', command)
                done, _ = self.run_check(self.base_answers(pull(5, body)), '--gate', 'ready', '--repo', REPO, '--pr', '5')
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_open_lists_only_the_open_prs(self):
        answers = self.base_answers(pull(5, GOOD_BODY), pull(6, GOOD_BODY, merged_at='2999-01-01T00:00:00+00:00'))
        _, report = self.run_check(answers, '--repo', REPO, '--open', '--json', 'report.json')
        self.assertEqual([row['pr'] for row in report['rows']], [5])

    def test_the_gate_names_the_missing_review_page_and_ship_command(self):
        # The 2026-11-13 mistake: a PR with only a description and a graph, no linked review page and no terminal command.
        answers = self.base_answers(
            pull(5, 'Closes #10\n\nResearch: research/x.md\n## Visual review\n```mermaid\ngraph LR\n```', draft=True)
        )
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Linked ship review page', done.stdout)
        self.assertIn('Terminal ship command', done.stdout)

    def test_the_ship_command_counts_on_the_page_when_the_page_is_readable_here(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / 'review.html'
            body = GOOD_BODY.replace('https://claude.ai/artifact/abc123', f'file://{page}').replace('Review page:', '**Review page:**')
            answers = self.base_answers(pull(5, body, draft=True))
            # The description carries the command, the page does not: the owner reads the page, so the stage is missing.
            page.write_text('<html><body>Review</body></html>')
            done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
            self.assertEqual(done.returncode, 1)
            self.assertIn('Terminal ship command', done.stdout)
            page.write_text('<html><body><code class="command">node scripts/ship/merge.mjs 5</code></body></html>')
            done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_page_for_an_older_commit_does_not_count(self):
        body = GOOD_BODY.replace(HEAD[:9], 'b' * 9)
        done, _ = self.run_check(self.base_answers(pull(5, body)), '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Linked ship review page', done.stdout)

    def test_merge_needs_the_reviewed_status_unless_the_caller_proves_it(self):
        answers = self.base_answers(pull(5, GOOD_BODY), statuses=[{'context': 'local/gate', 'state': 'success'}])
        done, _ = self.run_check(answers, '--gate', 'merge', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Reviewed head', done.stdout)
        done, _ = self.run_check(answers, '--gate', 'merge', '--repo', REPO, '--pr', '5', '--skip', 'gate,reviewed')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_an_idea_needs_its_explainer_and_grill_to_start_never_on_the_pr(self):
        # Owner, 2026-11-15: the start items are checked on the ticket at `start <n>`; the PR table shows them but they never block.
        idea = {**TICKET, 'labels': [{'name': 'needs-explainer'}]}
        answers = self.base_answers(pull(5, GOOD_BODY), ticket=idea)
        answers[f'repos/{REPO}/issues/1'] = {**MAP, 'body': 'no notes yet'}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1)
        self.assertIn('no use-case explainer', done.stdout)
        self.assertIn('the ask is not pinned down', done.stdout)
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, done.stdout)
        done, report = self.run_check(answers, '--json', 'report.json')
        stages = report['rows'][0]['stages']
        self.assertEqual((stages['explainer'], stages['grill']), ('missing', 'missing'))

    def test_a_ticket_with_no_research_may_not_start(self):
        answers = self.base_answers(pull(5, GOOD_BODY))
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1)
        self.assertIn('- research not saved: run the research procedure (procedures/ui-research)', done.stdout)
        self.assertNotIn('explainer', done.stdout, 'the explainer and grill are asked only of an idea')
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'body': 'Do it.\n\nResearch: research/connectors-2026-11-12.md'}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_research_md_is_linked_with_its_visited_url_list_and_walkthrough(self):
        """The research procedure writes research.md beside crawl.json and walkthrough.json; a ticket linking the write-up without both
        may not start."""
        answers = self.base_answers(pull(5, GOOD_BODY))
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'body': 'Do it.\n\nResearch: docs/research/ui/acme/research.md'}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1)
        self.assertIn('research.md is linked without its visited-url list', done.stdout)
        _, report = self.run_check(answers, '--repo', REPO, '--open', '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['research'], 'bad', 'the table marks it too')
        crawled = (
            'Research: docs/research/ui/acme/research.md (3 products, 120 pages read; visited-url list docs/research/ui/acme/crawl.json'
        )
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'body': f'Do it.\n\n{crawled})'}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1, 'crawled but never used: the walkthrough is missing')
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'body': f'Do it.\n\n{crawled}, walkthrough docs/research/ui/acme/walkthrough.json)'}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_ui_ticket_starts_only_once_the_owner_judged_every_reference(self):
        # sf#221: the owner judges each UI reference on the references page; bin/sdlc reference-verdicts copies the verdicts onto the ticket.
        page = 'https://claude.ai/artifact/refs1'
        ui = {**TICKET, 'body': 'Do it.\n\nResearch: research/landing.md', 'labels': [{'name': 'needs-ui-references'}], 'comments': 1}
        answers = self.base_answers(pull(5, GOOD_BODY), ticket=ui)
        comments = f'repos/{REPO}/issues/10/comments?per_page=100'
        answers[comments] = [{'body': 'Looks good.'}]
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1)
        self.assertIn('the UI references are not judged', done.stdout)
        self.assertIn('no `References page:` link', done.stdout)

        def verdicts(*rows):
            return (
                '<!-- ui-reference-verdicts -->\nReferences page: '
                + page
                + '\n\n| Verdict | Reference | Note |\n| --- | --- | --- |\n'
                + ''.join(f'| {v} | [{name}](https://{name}.example) | |\n' for v, name in rows)
            )

        answers[comments] = [{'body': verdicts(('good', 'Delirium'), ('pending', 'Hopduvel'), ('bad', 'Stone'))}]
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1)
        self.assertIn('the owner has not judged 1 of 3 references: Hopduvel', done.stdout)
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['references'], 'missing')
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, 'the verdicts gate start, never ready: ' + done.stdout)

        answers[comments].append({'body': verdicts(('good', 'Delirium'), ('neutral', 'Hopduvel'), ('bad', 'Stone'))})
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, 'the newest verdicts count: ' + done.stdout)
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['references'], 'ok')

    def test_the_start_gate_passes_with_verdicts_given_on_pane_cards(self):
        # sf#346: the page opens in Pane (a file:// link) and the verdicts come from Approvals cards, not a claude.ai artifact.
        ui = {**TICKET, 'body': 'Do it.\n\nResearch: research/landing.md', 'labels': [{'name': 'needs-ui-references'}], 'comments': 1}
        answers = self.base_answers(pull(5, GOOD_BODY), ticket=ui)
        rows = '| good | [Delirium](https://delirium.example) | the totals |\n| neutral | [Hopduvel](https://hopduvel.example) | |\n'
        answers[f'repos/{REPO}/issues/10/comments?per_page=100'] = [
            {
                'body': '<!-- ui-reference-verdicts -->\nReferences page: file:///work/docs/research/ui/acme/references.html\n\n'
                '| Verdict | Reference | Note |\n| --- | --- | --- |\n' + rows
            }
        ]
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, done.stdout)

    def references_stage(self, files, ui=None):
        answers = self.base_answers(pull(5, GOOD_BODY))
        ship = {'ui': ui or {'globs': ['web/**/*.tsx']}}
        answers[f'repos/{REPO}/contents/ship.json'] = {'content': base64.b64encode(json.dumps(ship).encode()).decode()}
        answers[f'repos/{REPO}/pulls/5/files?per_page=100'] = files
        _, report = self.run_check(answers, '--json', 'report.json')
        return report['rows'][0]['stages']['references']

    def test_a_small_ui_edit_needs_no_references_but_big_ui_does(self):
        # owner, 2026-11-26: references are for BIG UI work only; big is ship.json ui.big (new UI file, 4 files, 150 lines by default).
        edit = {'filename': 'web/a.tsx', 'status': 'modified', 'additions': 15, 'deletions': 5}
        self.assertEqual(self.references_stage([edit]), 'n/a')
        self.assertEqual(self.references_stage([{**edit, 'status': 'added'}]), 'missing', 'a new UI file is big')
        four = [{**edit, 'filename': f'web/{i}.tsx'} for i in range(4)]
        self.assertEqual(self.references_stage(four), 'missing', 'four UI files are big')
        self.assertEqual(self.references_stage(four[:3]), 'n/a')
        self.assertEqual(self.references_stage([{**edit, 'additions': 150, 'deletions': 0}]), 'missing', '150 lines are big')
        self.assertEqual(self.references_stage([{**edit, 'additions': 149, 'deletions': 0}]), 'n/a')
        self.assertEqual(
            self.references_stage([edit], {'globs': ['web/**/*.tsx'], 'big': {'lines': 20}}), 'missing', 'ui.big is read from ship.json'
        )

    def test_a_ticket_that_builds_no_ui_needs_no_judged_references(self):
        answers = self.base_answers(pull(5, GOOD_BODY), ticket={**TICKET, 'body': 'Research: research/connectors.md'})
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, done.stdout)
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['references'], 'n/a')

    def test_a_ticket_on_no_map_may_not_start_and_a_pr_is_not_a_ticket(self):
        answers = self.base_answers(pull(5, GOOD_BODY))
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'body': 'Research: none needed, a typo', 'parent_issue_url': None}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 1)
        self.assertIn('the ticket is on no map', done.stdout)
        answers[f'repos/{REPO}/issues/5'] = {'number': 5, 'pull_request': {'url': 'x'}}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '5')
        self.assertEqual(done.returncode, 1)
        self.assertIn('is a pull request, not a ticket', done.stdout)

    def test_a_pr_with_no_research_line_still_passes_ready_and_merge(self):
        body = GOOD_BODY.replace('Research: research/connectors-2026-11-12.md\n', '')
        statuses = [{'context': 'local/gate', 'state': 'success'}, {'context': 'ship/reviewed', 'state': 'success'}]
        answers = self.base_answers(pull(5, body), statuses=statuses)
        for which in ('ready', 'merge'):
            done, _ = self.run_check(answers, '--gate', which, '--repo', REPO, '--pr', '5')
            self.assertEqual(done.returncode, 0, done.stdout)
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['research'], 'missing', 'the table still shows it')

    def test_the_started_worker_claiming_the_ticket_marks_it_started(self):
        answers = self.base_answers(pull(5, GOOD_BODY))
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['start'], 'missing')
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'assignees': [{'login': 'worker'}]}
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(report['rows'][0]['stages']['start'], 'ok')

    def test_a_ticket_named_by_its_url_counts(self):
        body = GOOD_BODY.replace('Closes #10', f'Closes https://github.com/{REPO}/issues/10')
        done, _ = self.run_check(self.base_answers(pull(5, body)), '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_the_unfilled_pr_template_proves_nothing(self):
        template = subprocess.run(
            [str(ROOT / 'libexec' / 'sdlc-sync'), 'template', REPO], capture_output=True, text=True, check=True
        ).stdout
        done, _ = self.run_check(
            self.base_answers(pull(5, template.replace('Closes #', 'Closes #10'))), '--gate', 'ready', '--repo', REPO, '--pr', '5'
        )
        self.assertEqual(done.returncode, 1)
        for stage in ('Linked ship review page', 'Terminal ship command'):
            self.assertIn(stage, done.stdout)
        self.assertNotIn('Research', done.stdout, 'research is checked on the ticket at start, never on the PR')
        filled = (
            template.replace('Closes #', 'Closes #10')
            .replace('<link to saved research, or "none needed: why">', 'research/x.md')
            .replace(
                '<link to the published review page for the head commit, named by its sha>',
                f'https://claude.ai/artifact/r for `{HEAD[:9]}`',
            )
            .replace('<this PR number>', '5')
        )
        done, _ = self.run_check(self.base_answers(pull(5, filled)), '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_no_ticket_no_ready(self):
        done, _ = self.run_check(
            self.base_answers(pull(5, GOOD_BODY.replace('Closes #10', 'Follow-up of PR 4'))), '--gate', 'ready', '--repo', REPO, '--pr', '5'
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn('Ticket', done.stdout)

    def test_the_table_marks_a_merge_with_no_review_on_record(self):
        merged = pull(6, GOOD_BODY, merged_at='2999-01-01T00:00:00Z', comments=1)
        answers = self.base_answers(pull(5, GOOD_BODY), merged)
        answers[f'repos/{REPO}/issues/5/comments?per_page=100'] = []
        answers[f'repos/{REPO}/issues/6/comments?per_page=100'] = [
            {'body': 'Merged. The ticket loop ran for PR 6.\n**No review page is on record for this PR.**\n\n**Ready to start**, in order:'}
        ]
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = {r['pr']: r for r in report['rows']}
        self.assertEqual(rows[6]['stages']['ship'], 'bad')
        self.assertEqual(rows[6]['stages']['startable'], 'ok')
        self.assertEqual(rows[5]['stages']['ship'], 'n/a')
        self.assertIn('| hackathon | [#6]', done.stdout)

    def test_the_loops_ledger_record_is_the_merge_artifact_with_no_comment_on_github(self):
        # Owner, 2026-11-14: the loop posts nothing on the merged PR; on_github.py's ledger record proves the merge and startable stages.
        merged = pull(6, GOOD_BODY, merged_at='2999-01-01T00:00:00Z', comments=0)
        slug = REPO.replace('/', '__') + '#6'
        good = {slug: {'notes': ['It merged the commit you reviewed (`aaaaaaaaa`).'], 'proposal': 2, 'to_close': 0}}
        done, report = self.run_check(self.base_answers(pull(5, GOOD_BODY), merged), '--json', 'report.json', loop_ran=good)
        self.assertEqual(done.returncode, 0, done.stderr)
        stages = {r['pr']: r for r in report['rows']}[6]['stages']
        self.assertEqual((stages['ship'], stages['startable']), ('ok', 'ok'))
        moved = {
            slug: {
                'notes': ['It merged `bbbbbbbbb`, not the reviewed `aaaaaaaaa`: the commits after the review merged unreviewed.'],
                'proposal': 0,
            }
        }
        done, report = self.run_check(self.base_answers(pull(5, GOOD_BODY), merged), '--json', 'report.json', loop_ran=moved)
        stages = {r['pr']: r for r in report['rows']}[6]['stages']
        self.assertEqual((stages['ship'], stages['startable']), ('bad', 'ok'))
        done, report = self.run_check(self.base_answers(pull(5, GOOD_BODY), merged), '--json', 'report.json')
        stages = {r['pr']: r for r in report['rows']}[6]['stages']
        self.assertEqual((stages['ship'], stages['startable']), ('missing', 'missing'))

    def test_preserved_wip_is_listed_apart_and_never_gated_through(self):
        answers = self.base_answers(pull(7, '', ref='wip/hackathon-main-2026-11-11'))
        done, _ = self.run_check(answers, '--json', 'report.json')
        self.assertIn('not in cycle', done.stdout)
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '7')
        self.assertEqual(done.returncode, 1)

    def test_an_unreadable_repo_is_a_row_not_a_crash(self):
        done, report = self.run_check({}, '--json', 'report.json')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(REPO, report['unreadable'])
        self.assertIn('could not be read', done.stdout)


LEDGER = {
    'case': 'SALES-1',
    'lines': [
        {'id': 'SALES-1.L01', 'quote': 'ranks next best moves by ROI', 'status': 'part', 'tickets': []},
        {'id': 'SALES-1.L02', 'quote': 'across Traffic, CR and AOV', 'status': 'not', 'tickets': []},
        {'id': 'SALES-1.L03', 'quote': 'Creator portfolios rebalanced monthly', 'status': 'not', 'tickets': []},
        {'id': 'SALES-1.L04', 'quote': 'Pilot: TikTok Shop', 'status': 'parked', 'tickets': [], 'decision': {'by': 'owner'}},
        {'id': 'SALES-1.L05', 'quote': 'Investment tracked to contribution', 'status': 'built', 'tickets': [3]},
    ],
}


def with_ledger(answers, ledger=LEDGER, open_issues=()):
    """The repository keeps requirements/<case>.json on its default branch (bin/brief-ledger), read over the contents API."""
    answers[f'repos/{REPO}/contents/requirements'] = [{'name': f'{ledger["case"]}.json', 'type': 'file'}]
    answers[f'repos/{REPO}/contents/requirements/{ledger["case"]}.json'] = {
        'content': base64.b64encode(json.dumps(ledger).encode()).decode()
    }
    answers[f'repos/{REPO}/issues?state=open&per_page=100'] = list(open_issues)
    return answers


def use_case_ticket(body):
    return {**TICKET, 'title': 'SALES-1: rank moves across Traffic, CR and AOV', 'body': f'Research: research/x.md\n\n{body}'}


CONFIGS = ROOT / 'tests' / 'fixtures' / 'project-config'


class ProjectConfig(unittest.TestCase):
    """sf#257: a driven project's one config, its ship.json read from its default branch, is checked by the start gate, so a
    misconfigured project fails at `start <n>`, not mid-run. The step order is software-factory's; a project overrides the harness of an agent
    only."""

    run_check = SdlcCheck.run_check
    base_answers = SdlcCheck.base_answers

    def start(self, config, driven=True, pane=(), pane_check=None):
        answers = self.base_answers(ticket={**TICKET, 'body': 'Do it.\n\nResearch: research/x.md'})
        if config is not None:
            text = (CONFIGS / config).read_text()
            answers[f'repos/{REPO}/contents/ship.json'] = {'content': base64.b64encode(text.encode()).decode()}
        done, _ = self.run_check(
            answers, '--gate', 'start', '--repo', REPO, '--ticket', '10', driven=driven, pane=pane, pane_check=pane_check
        )
        return done

    def test_a_valid_config_starts(self):
        done = self.start('valid.json')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('every start item is on the ticket', done.stdout)

    def test_missing_ui_globs_may_not_start(self):
        done = self.start('missing-ui-globs.json')
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- ship.json has no ui.globs', done.stdout)

    def test_an_unknown_agent_may_not_start(self):
        done = self.start('unknown-agent.json')
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- ship.json agents.planner is not an agent of the sf-ticket profile', done.stdout)
        self.assertIn('implementer, code-reviewer, qa-lead', done.stdout)

    def test_a_project_overrides_only_the_harness_of_a_profile_agent_never_the_steps_or_their_order(self):
        done = self.start('step-order.json')
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- ship.json gateMode is "nightly"', done.stdout)
        self.assertIn('- ship.json agents.deploy is not an agent of the sf-ticket profile', done.stdout)
        for key in ('after', 'model'):
            self.assertIn(f'- ship.json agents.implementer.{key}: a project sets only the harness', done.stdout)

    def test_a_driven_project_with_no_config_may_not_start(self):
        done = self.start(None)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- no ship.json on the default branch', done.stdout)

    def test_a_project_not_yet_driven_is_not_checked(self):
        done = self.start(None, driven=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class PaneRequired(unittest.TestCase):
    """sf#287: Pane is required to run a driven ticket, so its start gate fails when this Mac's Pane is unreachable or one of
    software-factory's profiles is missing or invalid in it, each said by pane/setup check --start."""

    run_check = SdlcCheck.run_check
    base_answers = SdlcCheck.base_answers
    start = ProjectConfig.start

    def test_a_driven_ticket_may_not_start_while_pane_is_unreachable(self):
        done = self.start('valid.json', pane=['Pane is not reachable for /p (ENOENT): open the Pane app or start its headless daemon'])
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- Pane: Pane is not reachable for /p (ENOENT)', done.stdout)

    def test_a_driven_ticket_may_not_start_with_a_profile_missing_or_invalid(self):
        done = self.start(
            'valid.json',
            pane=[
                'profile sf-ticket is not installed in Pane: run pane/setup install',
                'profile sf-idea is invalid in Pane: SKILL_MISSING',
            ],
        )
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- Pane: profile sf-ticket is not installed in Pane: run pane/setup install', done.stdout)
        self.assertIn('- Pane: profile sf-idea is invalid in Pane: SKILL_MISSING', done.stdout)

    def test_a_check_that_prints_no_answer_blocks_the_start(self):
        done = self.start('valid.json', pane_check='true')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('- Pane could not be checked', done.stdout)

    def test_a_ticket_in_a_project_not_driven_needs_no_pane(self):
        done = self.start(None, driven=False, pane=['Pane is not reachable for /p (ENOENT)'])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn('Pane', done.stdout)


class Trace(unittest.TestCase):
    """sf#205: a use-case ticket names the brief lines it covers and its acceptance quotes them (the nestle-vn #76 mistake, 14 Nov)."""

    run_check = SdlcCheck.run_check
    base_answers = SdlcCheck.base_answers

    def start(self, ticket, open_issues=()):
        answers = with_ledger(self.base_answers(pull(5, GOOD_BODY), ticket=ticket), open_issues=open_issues)
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        return done

    def test_a_use_case_ticket_with_no_covers_line_may_not_start(self):
        # nestle-vn #76: the acceptance tested cards and roles, not the brief, and the build met it with template replies.
        done = self.start(use_case_ticket('## Accepted when\n- The cards render for each role.'))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('- the use-case ticket names no brief lines: add `Covers:', done.stdout)
        self.assertIn('this ticket is about SALES-1', done.stdout)

    def test_a_valid_covers_line_quoted_in_accepted_when_passes(self):
        done = self.start(use_case_ticket('Covers: SALES-1.L02\n\n## Accepted when\n- Moves rank "across Traffic, CR and AOV".'))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('every start item is on the ticket', done.stdout)

    def test_an_unknown_line_id_fails(self):
        done = self.start(use_case_ticket('Covers: SALES-1.L02, SALES-1.L99\n\n## Accepted when\n- across Traffic, CR and AOV'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('`Covers:` names SALES-1.L99, which no ledger has', done.stdout)

    def test_a_covered_line_missing_from_accepted_when_fails(self):
        done = self.start(use_case_ticket('Covers: SALES-1.L02\n\nacross Traffic, CR and AOV\n\n## Accepted when\n- Cards render.'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('Accepted when does not quote SALES-1.L02 from the brief: "across Traffic, CR and AOV"', done.stdout)

    def test_start_lists_the_lines_no_open_ticket_covers(self):
        other = {'number': 11, 'body': 'Covers: SALES-1.L03'}
        done = self.start(use_case_ticket('Covers: SALES-1.L02\n\n## Accepted when\n- across Traffic, CR and AOV'), open_issues=[other])
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('Left out of SALES-1: 2 lines no open ticket covers and the owner has not parked', done.stdout)
        self.assertIn('  · SALES-1.L01: ranks next best moves by ROI', done.stdout)
        self.assertIn('  · SALES-1.L02: across Traffic, CR and AOV', done.stdout)
        self.assertNotIn('SALES-1.L03', done.stdout.split('Left out')[1], 'ticket 11 covers it')
        self.assertNotIn('SALES-1.L04', done.stdout, 'the owner parked it')

    def test_a_ticket_about_no_case_or_a_repo_with_no_ledger_needs_no_trace(self):
        done = self.start({**TICKET, 'body': 'Research: none needed, a typo'})
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn('Left out', done.stdout)
        answers = self.base_answers(pull(5, GOOD_BODY), ticket=use_case_ticket('no covers'))
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_the_pr_table_shows_the_trace_but_ready_never_asks_for_it(self):
        answers = with_ledger(self.base_answers(pull(5, GOOD_BODY), ticket=use_case_ticket('no covers')))
        done, report = self.run_check(answers, '--json', 'report.json')
        self.assertEqual(report['rows'][0]['stages']['trace'], 'missing')
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, done.stdout)


class Gaps(unittest.TestCase):
    """sf#206: nestle-vn PR #83 said "not yet written by the model" with no ticket, and merged; a stated gap or a stub needs one."""

    run_check = SdlcCheck.run_check
    base_answers = SdlcCheck.base_answers

    def ready(self, body, files=(), issues=None):
        answers = self.base_answers(pull(5, GOOD_BODY + body))
        answers[f'repos/{REPO}/pulls/5/files?per_page=100'] = list(files)
        for n, state in (issues or {}).items():
            answers[f'repos/{REPO}/issues/{n}'] = {'number': n, 'state': state, 'body': '', 'labels': []}
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        return done

    def test_a_still_missing_bullet_with_no_ticket_link_fails_the_ready_stage(self):
        done = self.ready('\n## Still missing\n\n- Replies are not yet written by the model.\n')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Every stated gap and stub has a ticket: "Replies are not yet written by the model." (under Not done', done.stdout)

    def test_with_a_link_to_an_open_ticket_it_passes(self):
        done = self.ready('\n## Still missing\n\n- Replies are not yet written by the model (#104).\n', issues={104: 'open'})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_closed_ticket_or_the_one_this_pr_closes_does_not_count(self):
        for body in ('\n**Not done here**\n- model replies, #104\n', '\nNot done:\n- model replies, see #10\n'):
            with self.subTest(body=body):
                done = self.ready(body, issues={104: 'closed'})
                self.assertEqual(done.returncode, 1, done.stdout)

    def test_two_open_prs_for_one_ticket_are_pane_s_to_prevent_not_the_ready_gate_s(self):
        # sf#342: one Pane per branch stops a second branch at the start; the ready gate no longer parses PRs for duplicates.
        answers = self.base_answers(pull(5, GOOD_BODY), pull(6, GOOD_BODY, ref='another'))
        done, _ = self.run_check(answers, '--gate', 'ready', '--repo', REPO, '--pr', '5')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_bullets_after_the_gap_section_are_not_gaps(self):
        done = self.ready('\n## Not done\n\n- model replies (#104)\n\n## Tests\n\n- 12 pass\n', issues={104: 'open'})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_stub_the_pr_adds_needs_an_open_ticket_on_its_line(self):
        stub = {'filename': 'agent.ts', 'patch': '@@ -1 +1,2 @@\n+// STUB(SALES-1.L09): replies composed in code\n context'}
        done = self.ready('', files=[stub])
        self.assertEqual(done.returncode, 1)
        self.assertIn('agent.ts: `// STUB(SALES-1.L09): replies composed in code` declares a stub with no open ticket', done.stdout)
        stub['patch'] = stub['patch'].replace('in code', 'in code, #104')
        self.assertEqual(self.ready('', files=[stub], issues={104: 'open'}).returncode, 0)
        removed = {'filename': 'agent.ts', 'patch': '-// STUB(SALES-1.L09): replies composed in code'}
        self.assertEqual(self.ready('', files=[removed]).returncode, 0, 'a stub the PR removes is not a new gap')


if __name__ == '__main__':
    unittest.main()
