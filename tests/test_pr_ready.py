"""bin/ship pr-ready and every producer that shows a PR to the owner: a PR GitHub cannot merge as it is never gets shown.

A fake gh serves the PR GitHub would return. It answers one JSON document per call from a queue, so UNKNOWN can turn CLEAN, and it
logs every argv so the tests can see that only GET requests were made.
"""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PR_READY = ROOT / 'libexec' / 'pr-ready'
REPORT_REVIEW = ROOT / 'libexec' / 'report-review'
HEAD = 'a' * 40


def pull(state='clean', head=HEAD, status='open', merged=False, base='main'):
    return {
        'state': status,
        'merged': merged,
        'mergeable_state': state,
        'head': {'sha': head},
        'base': {'ref': base, 'repo': {'default_branch': 'main'}},
    }


class Fakes:
    """A temporary folder with a fake gh (a queue of answers) and a fake ao (logs its calls)."""

    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.queue = self.root / 'queue.json'
        self.calls = self.root / 'calls.jsonl'
        self.gh = self.root / 'gh'
        self.gh.write_text(
            f'#!{sys.executable}\n'
            'import json, sys\n'
            f'q = json.load(open({str(self.queue)!r}))\n'
            f'open({str(self.calls)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
            'answer = q.pop(0) if len(q) > 1 else q[0]\n'
            f'json.dump(q, open({str(self.queue)!r}, "w"))\n'
            'if answer is None:\n    sys.stderr.write("HTTP 404: Not Found\\n"); sys.exit(1)\n'
            'print(json.dumps(answer))\n'
        )
        self.gh.chmod(0o755)
        self.ao = self.root / 'ao'
        self.ao.write_text(f'#!/bin/sh\necho "$@" >> {self.root / "ao.log"}\n')
        self.ao.chmod(0o755)
        # A fake bin/ship review-page: logs its arguments, exits with page-check.txt's first line and prints the rest.
        self.page_check = self.root / 'page-check.txt'
        self.page_check.write_text('0\n1 diagram parses\n')
        self.review_page = self.root / 'review-page'
        self.review_page.write_text(
            f'#!/bin/sh\necho "$@" >> {self.root / "review-page.log"}\ntail -n +2 {self.page_check}\nexit $(head -1 {self.page_check})\n'
        )
        self.review_page.chmod(0o755)
        self.env = {
            **os.environ,
            'PR_READY_GH': str(self.gh),
            'PR_READY_POLL_SECONDS': '0',
            'PR_READY_CACHE': str(self.root / 'cache'),
            'REPORT_REVIEW_AO': str(self.ao),
            'REPORT_REVIEW_PAGE': str(self.review_page),
        }

    def review_page_calls(self):
        log = self.root / 'review-page.log'
        return log.read_text().splitlines() if log.exists() else []

    def answers(self, *answers):
        self.queue.write_text(json.dumps(list(answers)))
        self.calls.unlink(missing_ok=True)

    def gh_calls(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def ao_calls(self):
        log = self.root / 'ao.log'
        return log.read_text().splitlines() if log.exists() else []

    def page(self, text):
        page = self.root / 'page.html'
        page.write_text(text)
        return page


def load_pr_ready():
    loader = importlib.machinery.SourceFileLoader('pr_ready', str(PR_READY))
    spec = importlib.util.spec_from_loader('pr_ready', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class RateAware(unittest.TestCase):
    """bin/ship pr-ready reads GitHub through REST with gh api -i, keeps the ETag, and backs off; it never spends quota on an unchanged PR."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script = self.root / 'responses.json'
        self.log = self.root / 'calls.jsonl'
        gh = self.root / 'gh'
        gh.write_text(
            f'#!{sys.executable}\n'
            'import json, sys\n'
            f'q = json.load(open({str(self.script)!r}))\n'
            f'open({str(self.log)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
            'status, headers, body = q.pop(0)\n'
            f'json.dump(q, open({str(self.script)!r}, "w"))\n'
            'print(f"HTTP/2.0 {status} X")\n'
            'for k, v in headers.items(): print(f"{k}: {v}")\n'
            'print()\n'
            'print(body)\n'
            'sys.exit(0 if status < 400 else 1)\n'
        )
        gh.chmod(0o755)
        self.env = {'PR_READY_GH': str(gh), 'PR_READY_CACHE': str(self.root / 'cache')}
        self.saved = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self.addCleanup(self.restore)
        self.module = load_pr_ready()

    def restore(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def respond(self, *responses):
        self.script.write_text(json.dumps(list(responses)))

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_an_unchanged_pr_is_a_304_answered_from_the_cache(self):
        body = json.dumps(pull('clean'))
        self.respond(
            [200, {'ETag': '"e1"', 'X-RateLimit-Remaining': '4000', 'X-RateLimit-Reset': '0'}, body],
            [304, {'X-RateLimit-Remaining': '4000'}, ''],
        )
        first = self.module.gh_api('repos/o/r/pulls/7')
        second = self.module.gh_api('repos/o/r/pulls/7')
        self.assertEqual(first, second)
        self.assertEqual(self.calls()[1][-2:], ['-H', 'If-None-Match: "e1"'])

    def test_below_the_rate_floor_it_asks_nothing_and_uses_the_cache_or_says_when_it_resets(self):
        import time

        body = json.dumps(pull('clean'))
        reset = int(time.time()) + 600
        self.respond([200, {'ETag': '"e1"', 'X-RateLimit-Remaining': '10', 'X-RateLimit-Reset': str(reset)}, body])
        self.module.gh_api('repos/o/r/pulls/7')
        self.assertEqual(self.module.gh_api('repos/o/r/pulls/7'), json.loads(body))
        self.assertEqual(len(self.calls()), 1, 'the second read made no request')
        with self.assertRaises(self.module.Unreadable) as raised:
            self.module.gh_api('repos/o/r/pulls/8')
        self.assertIn('quota is below', str(raised.exception))

    def test_a_secondary_rate_limit_backs_off_and_tries_again(self):
        pauses = []
        self.respond(
            [403, {'Retry-After': '7', 'X-RateLimit-Remaining': '100'}, '{"message":"secondary rate limit"}'],
            [200, {}, json.dumps(pull('clean'))],
        )
        self.assertEqual(self.module.gh_api('repos/o/r/pulls/7', sleep=pauses.append)['mergeable_state'], 'clean')
        self.assertEqual(pauses, [7.0])

    def test_an_exhausted_quota_is_not_retried(self):
        self.respond([403, {'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '0'}, '{"message":"API rate limit exceeded"}'])
        with self.assertRaises(self.module.Unreadable):
            self.module.gh_api('repos/o/r/pulls/7', sleep=lambda s: self.fail('slept on an exhausted quota'))
        self.assertEqual(len(self.calls()), 1)


class PrReady(unittest.TestCase):
    def setUp(self):
        self.fake = Fakes(self)

    def ready(self, *extra):
        return subprocess.run(
            [sys.executable, str(PR_READY), 'o/r', '7', *extra], env=self.fake.env, text=True, capture_output=True, check=False
        )

    def test_a_clean_open_pr_is_ready(self):
        self.fake.answers(pull('clean'))
        done = self.ready()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('CLEAN', done.stdout)

    def test_has_hooks_is_clean_with_hooks(self):
        self.fake.answers(pull('has_hooks'))
        self.assertEqual(self.ready().returncode, 0)

    def test_a_conflicting_pr_is_refused_with_one_line(self):
        self.fake.answers(pull('dirty'))
        done = self.ready()
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1)
        self.assertIn('DIRTY', done.stderr)

    def test_behind_blocked_unstable_and_draft_are_refused(self):
        for state in ('behind', 'blocked', 'unstable', 'draft'):
            self.fake.answers(pull(state), {'check_runs': [{'name': 'tests', 'conclusion': 'failure'}]}, {'statuses': []})
            done = self.ready()
            self.assertEqual(done.returncode, 1, state)
            self.assertIn(state.upper(), done.stderr)

    def test_unstable_only_from_the_review_gate_is_ready_for_its_page(self):
        runs = {'check_runs': [{'name': 'static / static', 'conclusion': 'success'}, {'name': 'not-reviewed-yet', 'conclusion': 'failure'}]}
        status = {'statuses': [{'context': 'ship/reviewed', 'state': 'pending'}]}
        self.fake.answers(pull('unstable'), runs, status)
        done = self.ready()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('only the review gate', done.stdout)

    def test_unstable_from_another_check_is_still_refused(self):
        runs = {'check_runs': [{'name': 'repository', 'conclusion': 'failure'}, {'name': 'not-reviewed-yet', 'conclusion': 'failure'}]}
        self.fake.answers(pull('unstable'), runs, {'statuses': []})
        done = self.ready()
        self.assertEqual(done.returncode, 1)
        self.assertIn('UNSTABLE', done.stderr)

    def test_unstable_from_a_job_github_never_started_is_ci_not_run_and_ready(self):
        # software-factory PR 121, 2026-11-12: Actions refused both jobs for billing; zero steps, conclusion failure.
        refused = {
            'id': 9,
            'name': 'static / static',
            'status': 'completed',
            'conclusion': 'failure',
            'app': {'slug': 'github-actions'},
            'output': {'annotations_count': 1},
        }
        billing = [
            {'message': 'The job was not started because recent account payments have failed or your spending limit needs to be increased.'}
        ]
        self.fake.answers(pull('unstable'), {'check_runs': [refused]}, billing, {'statuses': []})
        done = self.ready()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('CI not run', done.stdout)

    def test_a_job_that_ran_and_failed_still_refuses(self):
        ran = {
            'id': 9,
            'name': 'static / static',
            'status': 'completed',
            'conclusion': 'failure',
            'app': {'slug': 'github-actions'},
            'output': {'annotations_count': 1},
        }
        self.fake.answers(pull('unstable'), {'check_runs': [ran]}, [{'message': 'Process completed with exit code 1.'}], {'statuses': []})
        done = self.ready()
        self.assertEqual(done.returncode, 1)
        self.assertIn('UNSTABLE', done.stderr)

    def test_a_pr_stacked_on_another_branch_is_never_ready(self):
        # PRs 91 and 92 (2026-11-12): merged into a stack branch, they never reached main.
        self.fake.answers(pull('clean', base='ao/ship-process-move/ship-local'))
        done = self.ready('--page', str(self.fake.page(f'<meta name="pr-head" content="{HEAD}">')))
        self.assertEqual(done.returncode, 1)
        self.assertIn('stacked on ao/ship-process-move/ship-local, not main', done.stderr)
        self.assertIn('retarget it to main', done.stderr)
        self.assertEqual(len(self.fake.gh_calls()), 1, 'the base is read from the same PR request')

    def test_a_pr_on_the_default_branch_is_judged_as_before(self):
        self.fake.answers(pull('clean', base='main'))
        self.assertEqual(self.ready().returncode, 0)

    def test_closed_and_merged_prs_are_refused(self):
        self.fake.answers(pull('clean', status='closed'))
        self.assertIn('closed', self.ready().stderr)
        self.fake.answers(pull('unknown', status='closed', merged=True))
        self.assertIn('already merged', self.ready().stderr)

    def test_unknown_is_asked_again_until_github_decides(self):
        self.fake.answers(pull('unknown'), pull('unknown'), pull('clean'))
        done = self.ready()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.fake.gh_calls()), 3)

    def test_unknown_past_the_timeout_is_not_ready(self):
        self.fake.answers(pull('unknown'))
        done = self.ready('--timeout', '0')
        self.assertEqual(done.returncode, 1)
        self.assertIn('UNKNOWN', done.stderr)

    def test_it_only_reads_github(self):
        self.fake.answers(pull('unknown'), pull('clean'))
        self.ready()
        for call in self.fake.gh_calls():
            self.assertEqual(call[:4], ['api', '-X', 'GET', '-i'], call)
            self.assertEqual(call[4], 'repos/o/r/pulls/7')

    def test_a_page_at_the_head_is_ready_in_every_stamp(self):
        for stamp in (
            f'<meta name="pr-head" content="{HEAD}">',
            f'<meta name="ship-review" content="commit={HEAD}">',
            f'<div data-head-sha="{HEAD[:9]}">',
            f'# Title\n\nCommit `{HEAD[:9]}`\n',
        ):
            self.fake.answers(pull('clean'))
            done = self.ready('--page', str(self.fake.page(stamp)))
            self.assertEqual(done.returncode, 0, f'{stamp}: {done.stderr}')

    def test_a_page_of_an_older_head_is_refused(self):
        self.fake.answers(pull('clean'))
        done = self.ready('--page', str(self.fake.page(f'<meta name="pr-head" content="{"b" * 40}">')))
        self.assertEqual(done.returncode, 1)
        self.assertIn('bbbbbbbbb', done.stderr)
        self.assertIn('aaaaaaaaa', done.stderr)

    def test_a_page_without_a_head_is_refused(self):
        self.fake.answers(pull('clean'))
        done = self.ready('--page', str(self.fake.page('<h1>No stamp</h1>')))
        self.assertEqual(done.returncode, 1)
        self.assertIn('no head commit', done.stderr)

    def test_github_unreadable_exits_two(self):
        self.fake.answers(None)
        done = self.ready()
        self.assertEqual(done.returncode, 2)
        self.assertIn('404', done.stderr)


class ReportReview(unittest.TestCase):
    """bin/ship report-review is the report wrapper for review artifacts: it reports a page only when pr-ready passes."""

    def setUp(self):
        self.fake = Fakes(self)

    def report(self, page):
        return subprocess.run(
            [sys.executable, str(REPORT_REVIEW), 'o/r', '7', '--page', str(page), '--note', 'page for 7'],
            env=self.fake.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_a_conflicting_pr_is_not_reported(self):
        self.fake.answers(pull('dirty'))
        done = self.report(self.fake.page(f'<meta name="pr-head" content="{HEAD}">'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('DIRTY', done.stderr)
        self.assertEqual(self.fake.ao_calls(), [])

    def test_a_clean_pr_is_registered_and_reported_with_its_page(self):
        self.fake.answers(pull('clean'))
        page = self.fake.page(f'<meta name="pr-head" content="{HEAD}">')
        done = self.report(page)
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.fake.ao_calls()
        self.assertEqual(calls[0], f'artifact add {page.resolve()}')
        self.assertIn('report --checkpoint --artifact', calls[1])
        self.assertIn('https://github.com/o/r/pull/7', calls[1])
        self.assertEqual(self.fake.review_page_calls(), [f'mermaid {page.resolve()}', 'pr 7 --repo o/r'])

    def test_a_page_whose_mermaid_does_not_parse_is_not_reported(self):
        self.fake.answers(pull('clean'))
        self.fake.page_check.write_text('1\npage.html:12: Parse error on line 3\n')
        done = self.report(self.fake.page(f'<meta name="pr-head" content="{HEAD}">'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('page.html:12', done.stderr)
        self.assertIn('Mermaid in the page does not parse', done.stderr)
        self.assertIn('Mermaid in the PR description does not parse', done.stderr)
        self.assertEqual(self.fake.ao_calls(), [])

    def test_a_conflicting_pr_with_broken_mermaid_names_both_reasons(self):
        self.fake.answers(pull('dirty'))
        self.fake.page_check.write_text('1\npage.html:4: stray state from ";"\n')
        done = self.report(self.fake.page(f'<meta name="pr-head" content="{HEAD}">'))
        self.assertEqual(done.returncode, 1)
        self.assertIn('DIRTY', done.stderr)
        self.assertIn('page.html:4', done.stderr)

    def test_without_bin_review_page_the_mermaid_checks_are_skipped_out_loud(self):
        self.fake.env['REPORT_REVIEW_PAGE'] = str(self.fake.root / 'missing-review-page')
        self.fake.answers(pull('clean'))
        done = self.report(self.fake.page(f'<meta name="pr-head" content="{HEAD}">'))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('Mermaid checks were skipped', done.stderr)


def load_loop():
    scripts = ROOT / 'loop' / 'scripts'
    sys.path.insert(0, str(scripts))
    try:
        loader = importlib.machinery.SourceFileLoader('loop_for_pr_ready', str(scripts / 'loop.py'))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(scripts))


class ReadyList(unittest.TestCase):
    """The owner's list (loop/scripts/needs_review.py) offers to ship only pages whose PR pr-ready passes."""

    def test_a_blocked_page_is_listed_apart_and_never_as_ship(self):
        loop = load_loop()
        with tempfile.TemporaryDirectory() as root:
            for name, pr in (('ship-a', 1), ('ship-b', 2)):
                folder = Path(root, 'plans/reports', name)
                folder.mkdir(parents=True)
                (folder / 'request.json').write_text(json.dumps({'pr': pr, 'summary': name, 'commit': 'abc'}))
            asked = []

            def ready(folder, pr, page):
                asked.append(pr)
                return 'PR 2 is DIRTY: it conflicts with its base' if pr == 2 else None

            pages = loop.pending_pages(Path(root), everywhere=False, pulls=[], ready=ready)
            self.assertEqual(sorted(asked), [1, 2])
            text = loop.review_list([], pages)
        self.assertIn('**Ship?** ship-a', text)
        self.assertNotIn('**Ship?** ship-b', text)
        self.assertIn('Not ready to ship', text)
        self.assertIn('ship-b (PR 2): PR 2 is DIRTY', text)
        self.assertIn('1 review page to ship', text)


if __name__ == '__main__':
    unittest.main()
