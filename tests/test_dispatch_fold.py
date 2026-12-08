"""Related fixes are one task (owner, 5 Dec 2026): the tick folds a new issue into an open task in the same repo that changes the same
files. Decided by code from the issues and PRs, whoever filed the issue."""

import sys
import unittest
from types import SimpleNamespace as NS
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import fold  # noqa: E402
from test_dispatch_merge import block, pr, worker  # noqa: E402
from test_dispatch_tracer import Dispatch, issue  # noqa: E402

OPEN = dict(number=7, step='build', labels=['approved:grill'], title='Verify runs inside the primary thread',
            body='Change dispatcher/steps.py so verify resumes the thread.')


class Fold(Dispatch):
    def open_task(self, **kw):
        return issue(**{**OPEN, **kw}, extra=[block([worker('build', 'build')], {'pr': '12'})])

    def closed(self, number):
        return next(i for i in self.db()['issues'] if i['number'] == number).get('closed')

    def test_a_new_issue_on_the_same_files_is_folded_into_the_open_task(self):
        self.seed(self.open_task(), issue(number=8, title='Retro only on request', body='In steps.py and bin/dispatch, drop the retro.'),
                  prs={'12': pr(files=('bin/dispatch',))})
        done = self.run_cli('tick')
        acts = [a for a in self.actions(done) if a.get('task', '').endswith('#8')]
        self.assertEqual([a['action'] for a in acts], ['fold'], done.stderr)
        self.assertEqual(acts[0]['files'], ['steps.py'])          # no checkout of acme/app here: only names with an extension count
        self.assertTrue(self.closed(8))
        seven = next(i for i in self.db()['issues'] if i['number'] == 7)
        self.assertTrue(any('Folded in from #8' in c['body'] for c in seven['comments']))
        sends = self.calls('orca', 'orchestration', 'send')
        self.assertTrue(any('dispatch:ctx_aaaaaaaaaaaa' in c for c in sends))
        self.assertEqual([c for c in self.starts() if '8' in c[c.index('--name') + 1]], [])

    def test_a_new_issue_on_other_files_is_its_own_task(self):
        self.seed(self.open_task(), issue(number=8, title='New pricing table', body='Add web/src/Pricing.tsx.'), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertNotIn('fold', [a['action'] for a in self.actions(done)])
        self.assertFalse(self.closed(8))

    def test_the_owner_keeps_it_separate_with_a_label(self):
        self.seed(self.open_task(), issue(number=8, labels=['separate'], body='Also dispatcher/steps.py.'), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertNotIn('fold', [a['action'] for a in self.actions(done)])

    def test_a_task_past_build_takes_no_more_scope(self):
        self.seed(self.open_task(step='merge-gate'), issue(number=8, body='Also dispatcher/steps.py.'), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertNotIn('fold', [a['action'] for a in self.actions(done)])


    def test_a_task_takes_at_most_two_folds(self):
        full = issue(**OPEN, extra=[block([worker('build', 'build')], {'pr': '12', 'folded': '5,6'})])
        self.seed(full, issue(number=8, body='Also dispatcher/steps.py.'), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertNotIn('fold', [a['action'] for a in self.actions(done)])


class Paths(unittest.TestCase):
    def test_only_paths_in_the_repo_count(self):
        known = lambda p: p in ('dispatcher/steps.py', 'steps.py')
        t = lambda n, body, **kw: type('T', (), dict(id=f'o/r#{n}', repo='o/r', number=n, title='', body=body, step=kw.get('step', 'build'),
                                                     stopped=False, workers=kw.get('workers', ('w',)), artifacts={}))()
        open_ = t(7, 'Edit dispatcher/steps.py; see braise-lab/carehub.')
        self.assertIsNone(fold.target(t(8, 'Like braise-lab/carehub does.', workers=()), [open_], known=known))
        self.assertEqual(fold.target(t(8, 'Change steps.py.', workers=()), [open_], known=known)[1], {'steps.py'})

    def test_paths_and_overlap(self):
        self.assertEqual(fold.paths('Fix bin/dispatch and ./dispatcher/workers.py; https://x.io/a/b.py, ~/tmp/x and server.mjs.'),
                         {'bin/dispatch', 'dispatcher/workers.py', 'server.mjs'})
        self.assertEqual(fold.shared({'dispatcher/workers.py'}, {'workers.py'}), {'workers.py'})
        self.assertEqual(fold.shared({'README.md'}, {'docs/README.md'}), set())       # a generic name is no overlap
        self.assertEqual(fold.shared({'apps/web'}, {'apps/web/src/App.tsx'}), {'apps/web'})


if __name__ == '__main__':
    unittest.main()


class Wording(unittest.TestCase):
    """Acceptance, 5 Dec 2026: a guessed fold said 'it already changes the same change (...)'."""
    def test_files_and_a_guessed_reason_read_as_sentences(self):
        from dispatcher import fold as f
        into, new = NS(number=10), NS(number=11, title='t', body='b')
        self.assertIn('(it changes the same files: src/a.mjs)', f.note_for_new(into, {'src/a.mjs'}))
        got = f.note_for_new(into, {'the same change (both touch the history list)'})
        self.assertIn('(it is the same change: both touch the history list)', got)
        self.assertIn('(it is the same change: both touch', f.note_for_target(new, {'the same change (both touch the history list)'}))
