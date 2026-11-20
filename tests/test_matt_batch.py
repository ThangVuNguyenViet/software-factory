"""pane/steps/matt-batch (sf#336) joins Matt Pocock's flow across Pane runs: a batch launches its tickets 3 at a time, the last
ticket to finish launches exactly one batch review, the merge pins each PR to the head the batch recorded and stops at the first
refusal, and the next batch carries the PRs sent back. runpane and gh are fakes on PATH that log what they were asked."""

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'matt-batch'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a != '--json']
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': state['runs']}))
    elif args[:2] == ['panels', 'open']:
        state['opened'] = args[3]
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True}))
    elif args[:2] == ['profiles', 'launch']:
        profile, prompt = args[2], args[args.index('--prompt') + 1]
        run = {'id': f'run-{len(state["runs"]) + 1}', 'profile': profile, 'prompt': prompt, 'state': 'running',
               'paneId': f'pane-{len(state["runs"]) + 1}', 'sessionId': args[args.index('--session') + 1] if '--session' in args else None,
               'history': [], 'updatedAt': '2026-11-20T00:00:00Z'}
        state['runs'].append(run)
        state['launched'].append({'profile': profile, 'prompt': prompt, 'args': args})
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True, 'run': run}))
    elif args[:2] == ['todos', 'list']:
        print(json.dumps({'ok': True, 'todos': state.get('todos', [])}))
    elif args[:2] == ['todos', 'attach']:
        state.setdefault('attached', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True}))
    else:
        sys.exit(f'fake runpane: {args}')
""")

FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = sys.argv[1:]
    DIFF = 'diff --git a/f{0}.ts b/f{0}.ts\\n--- a/f{0}.ts\\n+++ b/f{0}.ts\\n@@ -1 +1 @@\\n-old\\n+new {0}\\n'
    if args[:2] == ['pr', 'diff']:
        print(state.get('diffs', {}).get(args[2], DIFF.format(args[2])))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'headRefOid' in args:
        print(json.dumps({'headRefOid': state.get('heads', {}).get(args[2], '')}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit():
        n = args[2]
        print(json.dumps({'additions': 30, 'deletions': 4, 'files': [
            {'path': f'services/inbox/src/f{n}.ts', 'additions': 20, 'deletions': 4},
            {'path': 'README.md', 'additions': 10, 'deletions': 0}],
            'commits': [{'oid': 'abcdef1234', 'messageHeadline': f'feat: change {n}'}]}))
    elif args[:2] == ['pr', 'view']:
        print(json.dumps(state['pr']))
    elif args[:2] == ['pr', 'merge']:
        state['merges'].append(args[2:])
        json.dump(state, open(state_path, 'w'))
        if args[2] in state.get('refuse', []):
            sys.exit('head moved')
    else:
        sys.exit(f'fake gh: {args}')
""")


class MattBatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        for name, text in (('runpane', FAKE_RUNPANE), ('gh', FAKE_GH)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        self.state_path = self.root / 'state.json'
        self.session = self.root / 'session'
        self.save({'runs': [], 'launched': [], 'merges': [], 'pr': {}})
        self.bin = bin_dir

    def save(self, state):
        self.state_path.write_text(json.dumps(state))

    def state(self):
        return json.loads(self.state_path.read_text())

    def add_run(self, pane, prompt, history=()):
        state = self.state()
        state['runs'].append({'id': f'own-{pane}', 'paneId': pane, 'prompt': prompt, 'state': 'running', 'repoId': 4,
                              'sessionId': 'session-1', 'history': list(history), 'updatedAt': '2026-11-20T00:00:00Z'})  # fmt: skip
        self.save(state)

    def step(self, name, pane, scratch=None, **files):
        scratch = scratch or self.root / f'scratch-{pane}'
        scratch.mkdir(exist_ok=True)
        for file, content in files.items():
            (scratch / f'{file}.json').write_text(json.dumps(content))
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'SF_PANE_PATH_PREFIX': str(self.bin),
               'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'PANE_SESSION_ID': pane, 'PANE_SCRATCH_DIR': str(scratch),
               'PANE_SESSION_DIR': str(self.session), 'PANE_WORKSPACE_PATH': str(self.root)}  # fmt: skip
        return subprocess.run([str(STEP), name], env=env, capture_output=True, text=True, check=False)

    def batch(self):
        (path,) = (self.session / 'matt-batches').glob('*.json')
        return json.loads(path.read_text())

    def launch_four(self):
        self.add_run('entry', 'Build the map in #401')
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403, 404, 405)]
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.batch()

    def finish(self, ref, pr, head):
        state = self.state()
        run = next(r for r in state['runs'] if f'Member: {ref}' in r['prompt'])
        run['history'] = [
            {'step': 'build', 'took': 'PR ready', 'summary': f'Built {ref} test-first'},
            {'step': 'review', 'took': 'approved', 'summary': f'## Spec\n\n- None for {ref}.'},
        ]
        state['pr'] = {'number': pr, 'url': f'https://github.com/o/r/pull/{pr}', 'headRefOid': head, 'title': ref}
        self.save(state)
        return self.step('done', run['paneId'])

    def test_a_batch_builds_three_tickets_at_a_time(self):
        batch = self.launch_four()
        launched = self.state()['launched']
        self.assertEqual([l['profile'] for l in launched], ['sf-matt-ticket'] * 3)
        self.assertIn(f'Batch: {batch["id"]}\nMember: o/r#402', launched[0]['prompt'])
        self.assertIn('session-1', launched[0]['args'])
        self.assertEqual([m['status'] for m in batch['members']], ['building', 'building', 'building', 'queued'])

    def test_the_last_ticket_launches_one_review_and_a_finished_one_frees_a_slot(self):
        self.launch_four()
        self.assertEqual(self.finish('o/r#402', 10, 'a' * 40).returncode, 0)
        self.assertEqual([l['profile'] for l in self.state()['launched']], ['sf-matt-ticket'] * 4)
        for ref, pr in (('o/r#403', 11), ('o/r#404', 12)):
            self.assertEqual(self.finish(ref, pr, 'b' * 40).returncode, 0)
        self.assertNotIn('sf-matt-batch-review', [l['profile'] for l in self.state()['launched']])
        self.assertEqual(self.finish('o/r#405', 13, 'c' * 40).returncode, 0)
        reviews = [l for l in self.state()['launched'] if l['profile'] == 'sf-matt-batch-review']
        self.assertEqual(len(reviews), 1)
        batch = self.batch()
        self.assertEqual({m['status'] for m in batch['members']}, {'ready'})
        self.assertEqual(batch['members'][0]['review'], '## Spec\n\n- None for o/r#402.')
        self.assertEqual(self.finish('o/r#405', 13, 'c' * 40).returncode, 0)
        self.assertEqual(len([l for l in self.state()['launched'] if l['profile'] == 'sf-matt-batch-review']), 1)

    def reviewed_batch(self):
        self.launch_four()
        for ref, pr, head in (('o/r#402', 10, 'a' * 40), ('o/r#403', 11, 'b' * 40), ('o/r#404', 12, 'c' * 40), ('o/r#405', 13, 'd' * 40)):
            self.finish(ref, pr, head)
        review = next(r for r in self.state()['runs'] if r.get('profile') == 'sf-matt-batch-review')
        return review['paneId']

    def answer(self, pane, reply):
        state = self.state()
        run = next(r for r in state['runs'] if r['paneId'] == pane)
        run['history'].append({'step': 'decide', 'took': 'answered', 'answer': reply})
        self.save(state)

    def test_the_page_is_built_by_code_and_opened_beside_the_run(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-page'
        done = self.step('page', pane, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        source = (scratch / 'batch-review.md').read_text()
        for expected in (
            '## 1. [#10]',
            '## 4. [#13]',
            'Built o/r#402 test-first',
            '- None for o/r#403.',
            '"services" : 24',
            '`aaaaaaaaaaaa`',
        ):
            self.assertIn(expected, source)
        self.assertTrue((scratch / 'batch-review.html').is_file())
        self.assertEqual(self.state()['opened'], str(scratch / 'batch-review.html'))

    def test_the_page_is_attached_to_the_batchs_todo_when_there_is_one(self):
        pane = self.reviewed_batch()
        batch_id = self.batch()['id']
        state = self.state()
        state['todos'] = [{'ref': 'T-3', 'title': 'Another', 'summary': 'unrelated', 'state': 'started'},
                          {'ref': 'T-9', 'title': f'Matt batch {batch_id}', 'summary': '', 'state': 'started'}]  # fmt: skip
        self.save(state)
        scratch = self.root / 'scratch-attach'
        self.assertEqual(self.step('page', pane, scratch=scratch).returncode, 0)
        self.assertEqual(
            self.state()['attached'], [['T-9', str(scratch / 'batch-review.html'), '--label', f'Batch {batch_id} review page']]
        )

    def test_no_todo_means_nothing_is_attached_and_the_page_still_builds(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-none'
        self.assertEqual(self.step('page', pane, scratch=scratch).returncode, 0)
        self.assertNotIn('attached', self.state())

    def test_the_reply_is_read_by_code_into_merges_and_fixes(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-reply'
        self.answer(pane, 'merge 1,3; 2: handle the timeout')
        done = self.step('apply', pane, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads((scratch / 'merge.json').read_text()),
                         {'merge': [10, 12], 'fixes': [{'pr': 11, 'ref': 'o/r#403', 'note': 'handle the timeout'}]})  # fmt: skip
        self.answer(pane, 'merge all')
        self.step('apply', pane, scratch=scratch)
        self.assertEqual(json.loads((scratch / 'merge.json').read_text())['merge'], [10, 11, 12, 13])

    def test_a_reply_it_cannot_read_is_refused_never_guessed(self):
        pane = self.reviewed_batch()
        for reply, says in (('looks good', 'could not read'), ('merge 7', 'not 7'), ('merge 2; 2: redo', 'both merge and go back')):
            self.answer(pane, reply)
            done = self.step('apply', pane, scratch=self.root / 'scratch-bad')
            self.assertNotEqual(done.returncode, 0, reply)
            self.assertIn(says, done.stderr)

    def test_merge_pins_each_pr_to_its_reviewed_head(self):
        pane = self.reviewed_batch()
        done = self.step('merge', pane, merge={'merge': [10, 12], 'fixes': []})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.state()['merges'], [['10', '--merge', '--match-head-commit', 'a' * 40], ['12', '--merge', '--match-head-commit', 'c' * 40]]
        )
        self.assertEqual([m['status'] for m in self.batch()['members']], ['merged', 'ready', 'merged', 'ready'])

    def test_merge_stops_at_the_first_refusal_and_says_which(self):
        pane = self.reviewed_batch()
        state = self.state()
        state['refuse'] = ['11']
        self.save(state)
        done = self.step('merge', pane, merge={'merge': [10, 11, 12], 'fixes': []})
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual([m[0] for m in self.state()['merges']], ['10', '11'])
        self.assertIn('#11 did not merge', self.batch()['stopped'])

    def test_a_rebased_pr_with_the_reviewed_patch_merges_at_its_new_head(self):
        pane = self.reviewed_batch()
        self.assertTrue(self.batch()['members'][0]['patch'])
        state = self.state()
        state['heads'] = {'10': 'e' * 40, '11': 'f' * 40}
        state['diffs'] = {'11': 'diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+a new line\n'}
        self.save(state)
        done = self.step('merge', pane, merge={'merge': [10, 11], 'fixes': []})
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.state()['merges'], [['10', '--merge', '--match-head-commit', 'e' * 40]])
        self.assertIn('#11 changed since you reviewed it', self.batch()['stopped'])

    def test_next_batch_carries_an_approved_pr_the_merge_stopped_at(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-stopped'
        state = self.state()
        state['refuse'] = ['11']
        self.save(state)
        self.step('merge', pane, scratch=scratch, merge={'merge': [10, 11, 12], 'fixes': []})
        done = self.step('next', pane, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        prompt = self.state()['launched'][-1]['prompt']
        self.assertIn('fix PR #11 (o/r#403): approved but did not merge (#11 did not merge', prompt)
        self.assertIn('fix PR #12 (o/r#404): approved but did not merge (the merge stopped before it)', prompt)
        self.assertNotIn('PR #10', prompt)

    def test_next_batch_carries_the_prs_sent_back(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-review'
        self.step(
            'merge', pane, scratch=scratch, merge={'merge': [10], 'fixes': [{'pr': 11, 'ref': 'o/r#403', 'note': 'handle the timeout'}]}
        )
        done = self.step('next', pane, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        last = self.state()['launched'][-1]
        self.assertEqual(last['profile'], 'sf-matt-pocock')
        self.assertIn('on map #401', last['prompt'])
        self.assertIn('fix PR #11 (o/r#403): handle the timeout', last['prompt'])


if __name__ == '__main__':
    unittest.main()
