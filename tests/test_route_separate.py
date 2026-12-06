"""sf#686, ADR 0030: an issue labelled `separate`, or a planned child of a design issue, is never routed into a design session and never
folded into another task; it runs as its own task. The owner's reopen with `separate` is recorded as a redirect for the replay bench.
The routing model (docs/models/routing/Routing.tla) is checked by TLC here, and its states and paths are replayed against the code."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import fold, ledger, route  # noqa: E402
from test_dispatch_merge import block, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch, issue  # noqa: E402

MODEL = ROOT / 'docs' / 'models' / 'routing'


def task(n, title='An idea', body='', step='grill', separate=False, repo=REPO, workers=(), artifacts=None):
    return ledger.Task(id=f'{repo}#{n}', repo=repo, number=n, title=title, body=body, step=step, ui=False, approvals=frozenset(),
                       workers=tuple(workers), artifacts=dict(artifacts or {}), separate=separate)


# carehub#1201, 6 Dec 2026: the design issue that split the outbound work lists its children on list lines; they never say "parent #1201"
DESIGN = task(1201, 'Outbound campaigns: the whole flow', 'Design doc.\n\n- #1202 Outbound layer\n- #1203 Zalo sender\n* #1204 TikTok Broadcast '
              'preparation\n  - #1205 Campaign results\n', workers=[ledger.WorkerRef('ctx_aaaaaaaaaaaa', 'run_x', 'local', 'grill', 'grill')])


class Checks(unittest.TestCase):
    def test_a_separate_issue_is_never_routed(self):
        self.assertTrue(route.needs_intake(task(40)))
        self.assertFalse(route.needs_intake(task(40, separate=True)))
        self.assertFalse(fold.is_new(task(40, separate=True)))

    def test_a_child_naming_its_parent_is_a_planned_child(self):
        kid = task(41, body='Parent #1201: approved in its design session.')
        self.assertTrue(ledger.planned_child(kid, [DESIGN, kid]))
        self.assertFalse(route.needs_intake(kid, [DESIGN, kid]))
        self.assertFalse(fold.is_new(kid, [DESIGN, kid]))

    def test_an_issue_listed_on_an_open_issues_list_line_is_a_planned_child(self):
        for n in (1202, 1203, 1204, 1205):
            kid = task(n, 'Outbound work', 'No parent line.')
            tasks = [DESIGN, kid]
            self.assertTrue(ledger.planned_child(kid, tasks), n)
            self.assertFalse(route.needs_intake(kid, tasks), n)
            self.assertFalse(fold.is_new(kid, tasks), n)
        self.assertEqual(ledger.listed_children([DESIGN], REPO), {1202, 1203, 1204, 1205})

    def test_a_number_only_mentioned_in_prose_or_listed_elsewhere_is_not(self):
        kid = task(1202, 'Outbound layer')
        prose = task(1201, 'Outbound', 'See #1202 for the layer; #1202 is related.', workers=DESIGN.workers)
        other_repo = task(1201, 'Outbound', '- #1202 Outbound layer', repo='acme/other')
        itself = task(1202, 'Outbound layer', '- #1202 this very issue')
        for tasks in ([prose, kid], [other_repo, kid], [itself]):
            self.assertFalse(ledger.planned_child(tasks[-1], tasks))
            self.assertTrue(route.needs_intake(tasks[-1], tasks))
            self.assertTrue(fold.is_new(tasks[-1], tasks))


class SixDecember(Dispatch):
    """The 6 Dec replay: carehub#1201's session listed #1202-1205; the tick folded and routed them; the owner reopened them with `separate`
    and the next tick routed them again. A classifier that always picks #1201 now closes none of them."""

    def seeded(self, labels=(), listed=True):
        body = 'Design doc.\n' + ''.join(f'- #{n} part {n}\n' for n in (1202, 1203, 1204, 1205)) if listed else 'Design doc.'
        self.seed(issue(number=1201, step='grill', labels=['approved:grill'], title='Outbound campaigns', body=body,
                        extra=[{**block([worker('grill', 'grill')]), 'url': 'https://x/issues/1201#issuecomment-1'}]),
                  *[issue(number=n, title=f'Outbound part {n}', body='Prepare the outbound campaign.', labels=list(labels))
                    for n in (1202, 1203, 1204, 1205)])
        db = self.db()
        db['classifier_answer'] = '{"to": 1201, "task": 1201, "why": "both are outbound campaigns"}'
        (self.root / 'gh.json').write_text(json.dumps(db))

    def closed(self):
        return [i['number'] for i in self.db()['issues'] if i.get('closed')]

    def test_listed_children_are_neither_folded_nor_routed(self):
        self.seeded()
        done = self.run_cli('tick')
        self.assertEqual(self.closed(), [], done.stderr)
        self.assertEqual(route.load(self.home), [])

    def test_separate_issues_are_neither_folded_nor_routed(self):
        self.seeded(labels=['separate'], listed=False)
        done = self.run_cli('tick')
        self.assertEqual(self.closed(), [], done.stderr)
        self.assertEqual([r for r in route.load(self.home) if r['to'] != 'new'], [])

    def test_without_either_the_model_still_decides(self):
        self.seeded(listed=False)
        self.run_cli('tick')
        self.assertTrue(self.closed())             # nothing shields them: the guess and the routing check run as before


class Redirect(unittest.TestCase):
    def setUp(self):
        self.state = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.state, True)

    def test_a_reopened_separate_issue_records_one_redirect_against_its_route(self):
        routed = route.record(self.state, 'Outbound layer\nbody', REPO, 1201, 'outbound', 'intake of #1202', facts=[])
        reopened = task(1202, 'Outbound layer', separate=True)
        row = route.record_redirect(self.state, reopened)
        self.assertIsNotNone(row)
        self.assertEqual((row['redirect_of'], row['to'], row['why']), (routed['id'], 'new', 'owner reopened with separate'))
        self.assertIsNone(route.record_redirect(self.state, reopened))
        self.assertIsNone(route.record_redirect(self.state, task(1202, separate=True, artifacts={'redirect-recorded': routed['id']})))
        self.assertEqual(len([r for r in route.load(self.state) if r.get('redirect_of')]), 1)

    def test_a_reopened_separate_issue_records_one_redirect_against_its_fold_guess(self):
        guessed = route.record(self.state, 'TikTok Broadcast preparation\nbody', REPO, 1159, 'both outbound', 'fold guess of #1204',
                               facts=[{'number': 1159, 'title': 'Seller MCP agent skills', 'body': 'MCP tools.'}], kind='fold')
        row = route.record_redirect(self.state, task(1204, 'TikTok Broadcast preparation', separate=True, artifacts={'fold-guess': '#1159'}))
        self.assertIsNotNone(row)
        self.assertEqual((row['redirect_of'], row['to']), (guessed['id'], 'new'))
        self.assertIsNone(route.record_redirect(self.state, task(1204, separate=True, artifacts={'fold-guess': '#1159'})))

    def test_nothing_to_redirect(self):
        route.record(self.state, 'x', REPO, 'new', 'its own', 'intake of #50', facts=[])
        self.assertIsNone(route.record_redirect(self.state, task(50, separate=True)))      # it was never closed
        self.assertIsNone(route.record_redirect(self.state, task(51, separate=True)))      # no decision on record
        route.record(self.state, 'x', REPO, 1201, 'y', 'intake of #52', facts=[])
        self.assertIsNone(route.record_redirect(self.state, task(52)))                     # not labelled separate

    def test_the_replay_reports_fold_guesses_and_counts_the_redirect_as_right(self):
        guessed = route.record(self.state, 'TikTok Broadcast preparation\nbody', REPO, 1159, 'both outbound', 'fold guess of #1204',
                               facts=[{'number': 1159, 'title': 'Seller MCP agent skills', 'body': 'MCP tools.'}], kind='fold')
        route.record(self.state, 'TikTok Broadcast preparation\nbody', REPO, 'new', 'owner reopened with separate', 'owner',
                     redirect_of=guessed['id'])
        asked = []
        got = route.replay(self.state, lambda text: asked.append(text) or {'task': None, 'why': 'a different change'})
        self.assertEqual(got, {'fold': {'cases': 1, 'right': 1, 'misses': []}})
        self.assertIn('New issue #1204: TikTok Broadcast preparation', asked[0])
        self.assertIn('#1159: Seller MCP agent skills', asked[0])
        missed = route.replay(self.state, lambda text: {'task': 1159})
        self.assertEqual(missed['fold']['misses'][0]['got'], '1159')


def as_task(state, n=1202):
    """A model state as the code sees it: the issue, labelled separate or not, listed on its design issue's list line or not."""
    kid = task(n, 'Outbound layer', separate=state['separate'])
    design = task(1201, 'Outbound', f'- #{n} Outbound layer' if state['planned'] else 'Design doc.', workers=DESIGN.workers)
    return kid, [design, kid]


class Model(unittest.TestCase):
    """The checked model, tied to the code (statechart skill): every new-issue state's way out is what needs_intake and is_new decide,
    every path replays, and the bug paths of the model without the fix are refused by the code."""

    def load(self, name, part):
        return json.loads((MODEL / name / part).read_text())

    def test_every_state_decides_as_the_model(self):
        m = self.load('proposed', 'model.json')
        for sid, s in m['states'].items():
            if s['status'] != 'new':
                continue
            out = {st['action'] for st in m['steps'] if st['from'] == sid}
            kid, tasks = as_task(s)
            self.assertEqual(fold.is_new(kid, tasks), 'Fold' in out, s)
            self.assertEqual(route.needs_intake(kid, tasks), 'Route' in out, s)

    def test_every_path_replays(self):
        for path in self.load('proposed', 'paths.json'):
            for before, step in zip(path['steps'], path['steps'][1:]):
                kid, tasks = as_task(before['state'])
                if step['action'] == 'Fold':
                    self.assertTrue(fold.is_new(kid, tasks), path['covers'])
                elif step['action'] == 'Route':
                    self.assertTrue(route.needs_intake(kid, tasks), path['covers'])

    def test_the_bug_paths_without_the_fix_are_refused(self):
        bugs = [p for p in self.load('today', 'paths.json') if p['kind'] == 'rule']
        self.assertEqual({p['covers'] for p in bugs}, {'SeparateIsNeverRouted', 'PlannedChildIsNeverRouted'})
        for path in bugs:
            before, last = path['steps'][-2], path['steps'][-1]
            kid, tasks = as_task(before['state'])
            check = fold.is_new if last['action'] == 'Fold' else route.needs_intake
            self.assertFalse(check(kid, tasks), path['covers'])

    @unittest.skipUnless((Path.home() / '.agents/skills/statechart/scripts/statechart').is_file() and shutil.which('node'),
                         'the statechart skill is not installed on this machine')
    def test_every_function_that_closes_an_issue_is_in_the_model(self):
        done = subprocess.run([str(Path.home() / '.agents/skills/statechart/scripts/statechart'), 'handlers',
                               str(MODEL / 'proposed' / 'model.json'), '--root', str(ROOT), '--writes', "issue', 'close'",
                               'bin/dispatch', 'dispatcher/'], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    @unittest.skipUnless(Path(os.environ.get('TLA2TOOLS', Path.home() / '.dsh/tools/tla2tools.jar')).is_file() and shutil.which('java'),
                         'TLC is not installed on this machine')
    def test_tlc_holds_with_the_fix_and_breaks_without_it(self):
        jar = os.environ.get('TLA2TOOLS', str(Path.home() / '.dsh/tools/tla2tools.jar'))

        def tlc(cfg):
            done = subprocess.run(['java', '-XX:+UseParallelGC', '-cp', jar, 'tlc2.TLC', '-config', cfg, '-workers', '1',
                                   '-metadir', tempfile.mkdtemp(), 'Routing.tla'],
                                  cwd=MODEL, capture_output=True, text=True, timeout=300)
            return done.stdout
        proposed = tlc('proposed.cfg')
        self.assertIn('No error has been found', proposed)
        today = tlc('today.cfg')
        self.assertIn('is violated', today)


if __name__ == '__main__':
    unittest.main()
