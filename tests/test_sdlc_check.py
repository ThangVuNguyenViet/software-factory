"""bin/sdlc check: the four merge checks of sdlc/merge-checks.json (review page names the head, the owner's Merge, local/gate, gaps)."""

import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / 'libexec' / 'sdlc-check'
FAKE = ROOT / 'tests' / 'fixtures' / 'sdlc' / 'fake_gh.py'
REPO = 'ThangVuNguyenViet/hackathon'
SF = 'ThangVuNguyenViet/software-factory'
HEAD = 'a' * 40


def pull(n, body, repo=REPO, ref='feature', head=HEAD, merged_at=None):
    return {
        'number': n,
        'title': f'PR {n}',
        'body': body,
        'draft': False,
        'html_url': f'https://github.com/{repo}/pull/{n}',
        'head': {'sha': head, 'ref': ref},
        'base': {'ref': 'main'},
        'merged_at': merged_at,
        'comments': 0,
    }


GOOD_BODY = f'Closes #10\n\nReview page: https://claude.ai/artifact/abc123 for `{HEAD[:9]}`\n'


def orca_db(path, question=None, resolution='Merge'):
    conn = sqlite3.connect(path)
    conn.execute(
        'CREATE TABLE decision_gates (id TEXT PRIMARY KEY, run_id TEXT, task_id TEXT, question TEXT, options TEXT, status TEXT, '
        'resolution TEXT, created_at TEXT, resolved_at TEXT)'
    )
    if question:
        conn.execute(
            "INSERT INTO decision_gates VALUES ('g1', 'r', 't', ?, '[]', 'resolved', ?, '2026-11-29', '2026-11-29')", (question, resolution)
        )
    conn.commit()
    conn.close()


class MergeChecks(unittest.TestCase):
    def run_check(self, answers, *args, gate=None, resolution='Merge', repo=REPO):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / 'answers.json'
            fake.write_text(json.dumps(answers))
            db = Path(tmp) / 'orchestration.db'
            orca_db(db, gate, resolution)
            env = {
                **os.environ,
                'SDLC_GH': str(FAKE),
                'SDLC_FAKE': str(fake),
                'SDLC_FAKE_LOG': str(Path(tmp) / 'log'),
                'SHIP_LEDGER_DIR': str(Path(tmp) / 'ledger'),
                'SHIP_ORCA_DB': str(db),
            }
            done = subprocess.run([str(CHECK), *args], capture_output=True, text=True, env=env, cwd=tmp, check=False)
            out_json = Path(tmp) / 'report.json'
            return done, json.loads(out_json.read_text()) if out_json.exists() else None

    def answers(self, *pulls, repo=REPO, statuses=None, files=()):
        out = {
            f'repos/{repo}/pulls?state=open&per_page=100': [p for p in pulls if not p['merged_at']],
            f'repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=50': [p for p in pulls if p['merged_at']],
            f'repos/{repo}/commits/{HEAD}/statuses?per_page=100': [{'context': 'local/gate', 'state': 'success'}]
            if statuses is None
            else statuses,
        }
        for p in pulls:
            out[f'repos/{repo}/pulls/{p["number"]}'] = p
            out[f'repos/{repo}/pulls/{p["number"]}/files?per_page=100'] = list(files)
        return out

    def merge(self, answers, **kwargs):
        repo = kwargs.get('repo', REPO)
        return self.run_check(answers, '--gate', 'merge', '--repo', repo, '--pr', '5', **kwargs)[0]

    GATE = f'{REPO}#5 at {HEAD}: Merge, Send back or Hold?'

    def test_all_four_checks_pass(self):
        done = self.merge(self.answers(pull(5, GOOD_BODY)), gate=self.GATE)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('all 4 merge checks pass', done.stdout)

    def test_the_table_shows_the_four_checks(self):
        _, report = self.run_check(self.answers(pull(5, GOOD_BODY)), '--repo', REPO, '--json', 'report.json', gate=self.GATE)
        self.assertEqual(report['rows'][0]['checks'], {'page': 'ok', 'answer': 'ok', 'gate': 'ok', 'gaps': 'ok'})

    def test_no_review_page_naming_the_head_warns_check_1(self):
        for body in ('Closes #10\n', 'Closes #10\nReview page: https://claude.ai/artifact/abc123\n'):
            with self.subTest(body=body):
                done = self.merge(self.answers(pull(5, body)), gate=self.GATE)
                self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): says what is missing, exits 0
                self.assertIn('advisory', done.stdout)
                self.assertIn('Review page names the head', done.stdout)

    def test_no_resolved_gate_for_the_head_warns_check_2(self):
        done = self.merge(self.answers(pull(5, GOOD_BODY)))
        self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): says what is missing, exits 0
        self.assertIn('advisory', done.stdout)
        self.assertIn("Owner's Merge answer", done.stdout)
        other = f'{REPO}#5 at {"b" * 40}: Merge, Send back or Hold?'
        self.assertIn('advisory', self.merge(self.answers(pull(5, GOOD_BODY)), gate=other).stdout, 'a gate for another head does not count')

    def test_a_gate_resolved_send_back_is_not_a_merge(self):
        done = self.merge(self.answers(pull(5, GOOD_BODY)), gate=self.GATE, resolution='Send back')
        self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): says what is missing, exits 0
        self.assertIn('advisory', done.stdout)
        self.assertIn('Send back', done.stdout)

    def test_a_resolved_merge_gate_is_recorded_in_the_ship_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'o.db'
            orca_db(db, self.GATE)
            env = {**os.environ, 'SHIP_LEDGER_DIR': str(Path(tmp) / 'ledger'), 'SHIP_ORCA_DB': str(db)}
            code = (
                "import sys; sys.path.insert(0, 'libexec'); import merge_checks as m; "
                f"print(m.merge_answer('{REPO}', 5, '{HEAD}')); print(m.merge_answer('{REPO}', 5, '{HEAD}'))"
            )
            done = subprocess.run(['python3', '-c', code], capture_output=True, text=True, env=env, cwd=ROOT, check=False)
            first, second = done.stdout.splitlines()
            self.assertEqual(first, "('Merge', 'Orca gate g1')")
            self.assertEqual(second, "('Merge', 'ship ledger')")

    def test_a_warnsed_local_gate_fails_check_3(self):
        done = self.merge(self.answers(pull(5, GOOD_BODY), statuses=[{'context': 'local/gate', 'state': 'failure'}]), gate=self.GATE)
        self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): says what is missing, exits 0
        self.assertIn('advisory', done.stdout)
        self.assertIn('local/gate passed on the head', done.stdout)

    def test_software_factory_has_no_merge_answer_but_still_gets_the_page_check(self):
        body = 'Closes #10\n'
        done = self.merge(self.answers(pull(5, body, repo=SF), repo=SF), repo=SF)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('Review page names the head', done.stdout)
        self.assertNotIn("Owner's Merge answer for the head", done.stdout)

    def test_preserved_wip_is_listed_apart_and_never_gated_through(self):
        _, report = self.run_check(self.answers(pull(5, 'x', ref='wip/old')), '--repo', REPO, '--json', 'report.json')
        self.assertIn('not_in_cycle', report['rows'][0])

    def test_open_lists_only_the_open_prs(self):
        answers = self.answers(pull(5, GOOD_BODY), pull(6, GOOD_BODY, merged_at='2999-01-01T00:00:00+00:00'))
        _, report = self.run_check(answers, '--repo', REPO, '--open', '--json', 'report.json')
        self.assertEqual([row['pr'] for row in report['rows']], [5])


class Gaps(unittest.TestCase):
    """sf#206: nestle-vn PR #83 said "not yet written by the model" with no ticket, and merged; a stated gap or a stub needs one."""

    def check(self, body, files=(), issues=None):
        case = MergeChecks()
        answers = case.answers(pull(5, GOOD_BODY + body), files=files)
        for n, state in (issues or {}).items():
            answers[f'repos/{REPO}/issues/{n}'] = {'number': n, 'state': state, 'body': '', 'labels': []}
        return case.merge(answers, gate=MergeChecks.GATE)

    def test_a_still_missing_bullet_with_no_ticket_link_warns(self):
        done = self.check('\n## Still missing\n\n- Replies are not yet written by the model.\n')
        self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): says what is missing, exits 0
        self.assertIn('advisory', done.stdout)
        self.assertIn(
            'Every stated gap and STUB has an open ticket: "Replies are not yet written by the model." (under Not done', done.stdout
        )

    def test_with_a_link_to_an_open_ticket_it_passes(self):
        done = self.check('\n## Still missing\n\n- Replies are not yet written by the model (#104).\n', issues={104: 'open'})
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn('advisory', done.stdout)

    def test_a_closed_ticket_or_the_one_this_pr_closes_does_not_count(self):
        for body in ('\n**Not done here**\n- model replies, #104\n', '\nNot done:\n- model replies, see #10\n'):
            with self.subTest(body=body):
                self.assertIn('advisory', self.check(body, issues={104: 'closed'}).stdout)

    def test_bullets_after_the_gap_section_are_not_gaps(self):
        done = self.check('\n## Not done\n\n- model replies (#104)\n\n## Tests\n\n- 12 pass\n', issues={104: 'open'})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_stub_the_pr_adds_needs_an_open_ticket_on_its_line(self):
        stub = {'filename': 'agent.ts', 'patch': '@@ -1 +1,2 @@\n+// STUB(SALES-1.L09): replies composed in code\n context'}
        done = self.check('', files=[stub])
        self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner): says what is missing, exits 0
        self.assertIn('advisory', done.stdout)
        self.assertIn('declares a stub with no open ticket', done.stdout)
        stub['patch'] = stub['patch'].replace('in code', 'in code, #104')
        self.assertEqual(self.check('', files=[stub], issues={104: 'open'}).returncode, 0)
        removed = {'filename': 'agent.ts', 'patch': '-// STUB(SALES-1.L09): replies composed in code'}
        self.assertEqual(self.check('', files=[removed]).returncode, 0, 'a stub the PR removes is not a new gap')


if __name__ == '__main__':
    unittest.main()
