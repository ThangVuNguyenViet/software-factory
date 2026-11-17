"""bin/sdlc check: the per-PR stage table and the ready/merge gate read the artifacts each stage of sdlc/sdlc.json names."""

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
    def run_check(self, answers, *args, loop_ran=None):
        with tempfile.TemporaryDirectory() as tmp:
            for slug, record in (loop_ran or {}).items():  # the ticket loop's ledger records on the Mac (on_github.py)
                (Path(tmp) / 'ledger' / 'loop-ran').mkdir(parents=True, exist_ok=True)
                (Path(tmp) / 'ledger' / 'loop-ran' / f'{slug}.json').write_text(json.dumps(record))
            fake = Path(tmp) / 'answers.json'
            fake.write_text(json.dumps(answers))
            spec = json.loads((ROOT / 'sdlc' / 'sdlc.json').read_text())
            spec['repos'] = [r for r in spec['repos'] if r['slug'] == REPO]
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

    def test_a_pr_with_every_artifact_passes_the_ready_gate(self):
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
        self.assertIn('- research not saved: add a `Research:` line', done.stdout)
        self.assertNotIn('explainer', done.stdout, 'the explainer and grill are asked only of an idea')
        answers[f'repos/{REPO}/issues/10'] = {**TICKET, 'body': 'Do it.\n\nResearch: research/connectors-2026-11-12.md'}
        done, _ = self.run_check(answers, '--gate', 'start', '--repo', REPO, '--ticket', '10')
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_ui_ticket_starts_only_once_the_owner_judged_every_reference(self):
        # sf#221: the owner judges each UI reference on the references page; bin/sdlc reference-verdicts copies the verdicts onto the ticket.
        page = 'https://claude.ai/artifact/refs1'
        ui = {**TICKET, 'body': 'Do it.\n\nResearch: research/landing.md', 'labels': [{'name': 'ui'}], 'comments': 1}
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


if __name__ == '__main__':
    unittest.main()
