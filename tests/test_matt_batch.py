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
    elif args[:2] == ['panes', 'list']:
        print(json.dumps({'ok': True, 'panes': state.get('panes', [])}))
    elif args[:2] == ['panels', 'open']:
        state['opened'] = args[3]
        json.dump(state, open(state_path, 'w'))
        print(json.dumps({'ok': True}))
    elif args[:2] == ['pr', 'watch']:
        state.setdefault('watches', []).append(args[2:])
        json.dump(state, open(state_path, 'w'))
        if os.environ.get('FAKE_WATCH_FAILS'):
            sys.exit('runpane: the daemon is not running')
        print(json.dumps({'ok': True}))
    elif args[:1] == ['notify']:
        state.setdefault('cards', []).append(args[1:])
        answers = state.get('answers', [])
        result = answers.pop(0) if answers else {'unavailable': True, 'next': 'Pane is not running'}
        json.dump(state, open(state_path, 'w'))
        print(json.dumps(result))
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
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'headRefName' in args:
        print(json.dumps({'headRefName': state.get('branches', {}).get(args[2], 'pr-' + args[2])}))
    elif args[:2] == ['pr', 'view'] and len(args) > 2 and args[2].isdigit() and 'mergeable' in args:
        print(json.dumps({'mergeable': 'CONFLICTING' if args[2] in state.get('conflicting', []) else 'MERGEABLE'}))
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

    def add_run(self, pane, prompt, history=(), harness=None):
        state = self.state()
        state['runs'].append({'id': f'own-{pane}', 'paneId': pane, 'prompt': prompt, 'state': 'running', 'repoId': 4,
                              'sessionId': 'session-1', 'history': list(history), 'updatedAt': '2026-11-20T00:00:00Z',
                              'profile': 'sf-matt-pocock', 'harness': harness or {}})  # fmt: skip
        self.save(state)

    def step(self, name, pane, scratch=None, **files):
        scratch = scratch or self.root / f'scratch-{pane}'
        scratch.mkdir(exist_ok=True)
        for file, content in files.items():
            (scratch / f'{file}.json').write_text(json.dumps(content))
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'SF_PANE_PATH_PREFIX': str(self.bin),
               'SHIP_LEDGER_DIR': str(self.root / 'ledger'), 'MERGE_EVENT_COMMAND': 'true',
               'PANE_RUNPANE_BIN': str(self.bin / 'runpane'), 'PANE_SESSION_ID': pane, 'PANE_SCRATCH_DIR': str(scratch),
               'PANE_SESSION_DIR': str(self.session), 'PANE_WORKSPACE_PATH': str(self.root)}  # fmt: skip
        return subprocess.run([str(STEP), name], env=env, capture_output=True, text=True, check=False)

    def batch(self):
        (path,) = (self.session / 'matt-batches').glob('*.json')
        return json.loads(path.read_text())

    def launch_four(self, harness=None):
        self.add_run('entry', 'Build the map in #401', harness=harness)
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403, 404, 405)]
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.batch()

    def finish(self, ref, pr, head, review_step='review'):
        state = self.state()
        run = next(r for r in state['runs'] if f'Member: {ref}' in r['prompt'])
        run['history'] = [
            {'step': 'build', 'took': 'PR ready', 'summary': f'Built {ref} test-first'},
            {'step': review_step, 'took': 'approved', 'summary': f'## Spec\n\n- None for {ref}.'},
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

    def test_a_ui_ticket_reviewed_by_the_ui_reviewer_joins_with_that_review(self):
        self.launch_four()
        self.assertEqual(self.finish('o/r#402', 10, 'a' * 40, review_step='review-ui').returncode, 0)
        self.assertEqual(self.batch()['members'][0]['review'], '## Spec\n\n- None for o/r#402.')

    def test_done_registers_a_pr_watch_pinned_to_the_recorded_head(self):
        # sf#343: Pane watches every member PR from the moment the batch records its head; nothing of ours polls GitHub.
        self.launch_four()
        self.assertEqual(self.finish('o/r#402', 10, 'a' * 40).returncode, 0)
        pane = next(r['paneId'] for r in self.state()['runs'] if 'Member: o/r#402' in r['prompt'])
        self.assertEqual(self.state()['watches'], [['--pane', pane, '--url', 'https://github.com/o/r/pull/10', '--head', 'a' * 40]])

    def test_a_watch_pane_refuses_stops_done_before_the_batch_records_the_member(self):
        self.launch_four()
        os.environ['FAKE_WATCH_FAILS'] = '1'
        self.addCleanup(os.environ.pop, 'FAKE_WATCH_FAILS', None)
        done = self.finish('o/r#402', 10, 'a' * 40)
        self.assertEqual(done.returncode, 1)
        self.assertIn('the daemon is not running', done.stderr)
        self.assertEqual(self.batch()['members'][0]['status'], 'building')

    def reviewed_batch(self, harness=None):
        self.launch_four(harness)
        for ref, pr, head in (('o/r#402', 10, 'a' * 40), ('o/r#403', 11, 'b' * 40), ('o/r#404', 12, 'c' * 40), ('o/r#405', 13, 'd' * 40)):
            self.finish(ref, pr, head)
        review = next(r for r in self.state()['runs'] if r.get('profile') == 'sf-matt-batch-review')
        return review['paneId']

    def answer(self, pane, reply):
        state = self.state()
        run = next(r for r in state['runs'] if r['paneId'] == pane)
        run['history'].append({'step': 'reply', 'took': 'answered', 'answer': reply})
        self.save(state)

    def test_the_page_is_the_batch_diff_drawn_by_code(self):
        pane = self.reviewed_batch()
        state = self.state()
        state['conflicting'] = ['12']
        self.save(state)
        scratch = self.root / 'scratch-page'
        done = self.step('page', pane, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        page = (scratch / 'batch-review.html').read_text()
        self.assertIn('id="system"', page)
        for number in (10, 11, 12, 13):
            self.assertIn(f'id="pr-{number}"', page)
            self.assertIn(f'f{number}.ts', page)
            self.assertIn(f'<span class="tok-num">{number}</span>', page)
        self.assertIn('Conflicts with main', page[page.index('id="pr-12"') : page.index('id="pr-13"')])
        self.assertNotIn('<script', page)
        self.assertNotIn('opened', self.state(), "the page is the cards' Summary, not a tab of its own")
        self.assertEqual([m['conflicts'] for m in self.batch()['members']], [False, False, True, False])

    def decide(self, pane, answers, scratch, conflicting=()):
        state = self.state()
        state['conflicting'] = list(conflicting)
        self.save(state)
        self.assertEqual(self.step('page', pane, scratch=scratch).returncode, 0)
        state = self.state()
        state['answers'] = answers
        self.save(state)
        return self.step('decide', pane, scratch=scratch)

    def five_ready(self):
        """Five PRs: two cards, of three and two, never four and one."""
        self.add_run('entry', 'Build the map in #401')
        members = [{'ref': f'o/r#{n}', 'kind': 'build', 'note': ''} for n in (402, 403, 404, 405, 406)]
        self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        for ref, pr in (('o/r#402', 10), ('o/r#403', 11), ('o/r#404', 12), ('o/r#405', 13), ('o/r#406', 14)):
            self.finish(ref, pr, str(pr % 10) * 40)
        return next(r for r in self.state()['runs'] if r.get('profile') == 'sf-matt-batch-review')['paneId']

    def questions(self, card):
        return json.loads(card[card.index('--questions') + 1])

    def test_the_decision_is_one_button_question_per_pr_with_the_page_as_summary(self):
        pane = self.five_ready()
        scratch = self.root / 'scratch-decide'
        answers = [{'answers': ['Merge', 'Send back', 'Hold'], 'note': 'handle the timeout'}, {'answers': ['Merge', 'Merge']}]
        done = self.decide(pane, answers, scratch, conflicting=['11'])
        self.assertEqual(done.returncode, 0, done.stderr)
        cards = self.state()['cards']
        self.assertEqual([len(self.questions(c)) for c in cards], [3, 2])
        page = str(scratch / 'batch-review.html')
        for card in cards:
            self.assertEqual(card[card.index('--ui') + 1], 'options')
            context = json.loads(card[card.index('--context') + 1])
            self.assertEqual(context['needs_you']['summary'], page, "the batch diff is the card's Summary")
            links = json.loads(card[card.index('--links') + 1])
            self.assertEqual(links[0], {'label': 'Batch diff', 'path': page})
            self.assertLessEqual(len(card[card.index('--title') + 1]), 160)
            for q in self.questions(card):
                self.assertEqual([c['label'] for c in q['choices']], ['Merge', 'Send back', 'Hold'])
                self.assertEqual(sum(1 for c in q['choices'] if c.get('recommended')), 1)
        first = self.questions(cards[0])
        self.assertTrue(first[0]['title'].startswith('#10 '))
        self.assertEqual([c['label'] for c in first[0]['choices'] if c.get('recommended')], ['Merge'])
        self.assertEqual([c['label'] for c in first[1]['choices'] if c.get('recommended')], ['Send back'], 'a conflict goes back')
        self.assertIn('no longer merges cleanly', first[1]['why'])
        self.assertIn('0' * 7, first[0]['choices'][0]['detail'])
        self.assertEqual(
            json.loads((scratch / 'merge.json').read_text()),
            {'merge': [10, 13, 14], 'fixes': [{'pr': 11, 'ref': 'o/r#403', 'note': 'handle the timeout'}], 'hold': [12]},
        )

    def test_a_pr_with_must_fix_items_is_recommended_back_with_them_as_its_note(self):
        pane = self.reviewed_batch()
        batch_file = next((self.session / 'matt-batches').glob('*.json'))
        batch = json.loads(batch_file.read_text())
        batch['members'][0]['review'] = '## Spec\n\n- Must-Fix: a late timeout can answer twice.'
        batch_file.write_text(json.dumps(batch))
        scratch = self.root / 'scratch-mustfix'
        done = self.decide(pane, [{'answers': ['Send back', 'Merge', 'Merge', 'Merge']}], scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.state()['cards']
        first = self.questions(card)[0]
        self.assertEqual([c['label'] for c in first['choices'] if c.get('recommended')], ['Send back'])
        self.assertIn('a late timeout can answer twice', first['why'])
        plan = json.loads((scratch / 'merge.json').read_text())
        self.assertEqual(plan['fixes'], [{'pr': 10, 'ref': 'o/r#402', 'note': 'fix the Must-Fix list: a late timeout can answer twice.'}])
        self.assertEqual(plan['merge'], [11, 12, 13])

    def test_a_typed_reply_with_no_picks_holds_every_pr_on_the_card(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-typed'
        done = self.decide(pane, [{'reply': 'not sure yet', 'id': 'Q-1'}], scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads((scratch / 'merge.json').read_text()), {'merge': [], 'fixes': [], 'hold': [10, 11, 12, 13]})

    def test_a_card_pane_stopped_waiting_on_is_posted_again_and_waiting_resumes(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-wait'
        answers = [{'waiting': True, 'id': 'Q-1'}, {'unavailable': True}, {'waiting': True, 'id': 'Q-2'},
                   {'answers': ['Merge', 'Merge', 'Merge', 'Merge']}]  # fmt: skip
        done = self.decide(pane, answers, scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c[0] for c in self.state()['cards']], ['--ui', '--resume', '--ui', '--resume'])
        self.assertEqual(json.loads((scratch / 'merge.json').read_text())['merge'], [10, 11, 12, 13])

    def test_with_notify_unavailable_the_page_opens_and_the_typed_reply_takes_over(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-off'
        done = self.decide(pane, [], scratch)
        self.assertEqual(done.returncode, 1)
        self.assertIn('notify is unavailable', done.stderr)
        self.assertEqual(self.state()['opened'], str(scratch / 'batch-review.html'))
        self.assertFalse((scratch / 'merge.json').exists())

    def test_a_card_pane_refuses_says_so_and_is_not_called_approvals_off(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-refused'
        refused = {'ok': False, 'error': {'code': 'ERR_NOTIFY_TITLE', 'message': 'title over 160 characters'}}
        done = self.decide(pane, [refused], scratch)
        self.assertEqual(done.returncode, 1)
        self.assertIn('Pane refused the card: title over 160 characters', done.stderr)
        self.assertNotIn('notify is unavailable', done.stderr)
        self.assertFalse((scratch / 'merge.json').exists())

    def test_a_note_naming_prs_goes_to_each_pr_it_names(self):
        pane = self.reviewed_batch()
        scratch = self.root / 'scratch-notes'
        note = '#10: handle the timeout\n#12: drop the retry'
        done = self.decide(pane, [{'answers': ['Send back', 'Merge', 'Send back', 'Send back'], 'note': note}], scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        fixes = json.loads((scratch / 'merge.json').read_text())['fixes']
        self.assertEqual(
            [(f['pr'], f['note']) for f in fixes],
            [(10, 'handle the timeout'), (12, 'drop the retry'), (13, 'sent back from the batch review; see the PR')],
        )

    def test_cards_answered_before_notify_went_away_are_kept_for_the_typed_reply(self):
        pane = self.five_ready()
        scratch = self.root / 'scratch-partial'
        done = self.decide(pane, [{'answers': ['Merge', 'Send back', 'Hold'], 'note': 'rename it'}], scratch)
        self.assertEqual(done.returncode, 1)
        self.assertIn('#10, #11, #12 are decided on cards', done.stderr)
        self.assertIn('reply for 4 (#13), 5 (#14)', done.stderr)
        self.answer(pane, 'merge all')
        done = self.step('apply', pane, scratch=scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        plan = json.loads((scratch / 'merge.json').read_text())
        self.assertEqual(plan['merge'], [10, 13, 14], 'merge all is every PR the cards left open')
        self.assertEqual(plan['fixes'], [{'pr': 11, 'ref': 'o/r#403', 'note': 'rename it'}])
        self.assertEqual(plan['hold'], [12])
        self.answer(pane, 'merge 2; 5: one more test')
        self.step('apply', pane, scratch=scratch)
        plan = json.loads((scratch / 'merge.json').read_text())
        self.assertEqual(plan['merge'], [10, 11], 'a PR the reply names takes the reply over its card')
        self.assertEqual(plan['fixes'], [{'pr': 14, 'ref': 'o/r#406', 'note': 'one more test'}])
        self.assertEqual(plan['hold'], [12, 13])

    def test_one_pr_is_one_card_with_its_choices(self):
        self.add_run('entry', 'Build #402')
        self.step('launch', 'entry', batch={'map': '#401', 'members': [{'ref': 'o/r#402', 'kind': 'build'}]})
        self.finish('o/r#402', 10, 'a' * 40)
        pane = next(r for r in self.state()['runs'] if r.get('profile') == 'sf-matt-batch-review')['paneId']
        scratch = self.root / 'scratch-one'
        done = self.decide(pane, [{'answer': 'Merge'}], scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        (card,) = self.state()['cards']
        self.assertNotIn('--questions', card)
        self.assertEqual([c['label'] for c in json.loads(card[card.index('--choices') + 1])], ['Merge', 'Send back', 'Hold'])
        self.assertEqual(json.loads((scratch / 'merge.json').read_text())['merge'], [10])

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
                         {'merge': [10, 12], 'fixes': [{'pr': 11, 'ref': 'o/r#403', 'note': 'handle the timeout'}], 'hold': [13]})  # fmt: skip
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

    def fired(self):
        log = self.root / 'ledger' / 'merge-events.log'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_each_merge_fires_the_ticket_loops_merge_event(self):
        # sf#343: with the reactor gone, the batch merge itself fires the loop's merge event, once per PR it merged.
        pane = self.reviewed_batch()
        state = self.state()
        state['refuse'] = ['12']
        self.save(state)
        self.step('merge', pane, merge={'merge': [10, 11, 12], 'fixes': []})
        self.assertEqual([(f['repo'], f['pr']) for f in self.fired()], [('o/r', 10), ('o/r', 11)])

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

    def pane_on_branch(self, branch, run_state):
        """A Pane whose worktree has `branch` checked out, pushed and clean, with a run in `run_state`."""
        origin, folder = self.root / 'origin.git', self.root / 'wt-fix'
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(folder)], check=True, capture_output=True)
        for args in (['-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '--allow-empty', '-m', 'x'],
                     ['checkout', '-q', '-b', branch], ['push', '-q', '-u', 'origin', branch]):  # fmt: skip
            subprocess.run(['git', '-C', str(folder), *args], check=True, capture_output=True)
        state = self.state()
        state['panes'] = [{'id': 'pane-fix', 'name': 'o/r#403: build', 'worktreePath': str(folder)}]
        state['runs'].append({'id': 'old', 'paneId': 'pane-fix', 'prompt': 'o/r#403', 'state': run_state, 'history': []})
        self.save(state)
        return folder

    def test_a_fix_run_opens_on_the_prs_branch_handed_over_by_its_finished_pane(self):
        folder = self.pane_on_branch('pr-11', 'ended')
        self.add_run('entry', 'Fix PR #11')
        members = [{'ref': 'o/r#403', 'kind': 'fix', 'note': 'handle the timeout', 'pr': 11}]
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        launched = self.state()['launched'][-1]
        self.assertIn('PR: #11 (check out its branch with gh pr checkout 11)', launched['prompt'])
        branch = subprocess.run(['git', '-C', str(folder), 'branch', '--show-current'], capture_output=True, text=True, check=True).stdout
        self.assertEqual(branch.strip(), '', 'the old Pane let go of the branch, so the fix run holds it alone')

    def test_a_fix_whose_branch_a_working_pane_keeps_is_held_and_carried_to_the_next_batch(self):
        self.pane_on_branch('pr-11', 'running')
        self.add_run('entry', 'Fix PR #11 and build #402')
        members = [{'ref': 'o/r#403', 'kind': 'fix', 'note': 'fix PR #11: handle the timeout'},
                   {'ref': 'o/r#402', 'kind': 'build', 'note': ''}]  # fmt: skip
        done = self.step('launch', 'entry', batch={'map': '#401', 'members': members})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([l['prompt'].split(':')[0] for l in self.state()['launched']], ['o/r#402'], 'no second branch for #11')
        held = self.batch()['members'][0]
        self.assertEqual(held['status'], 'held')
        self.assertIn('already has Pane "o/r#403: build" (pane-fix)', held['held'])
        self.finish('o/r#402', 10, 'a' * 40)
        review = next(r for r in self.state()['runs'] if r.get('profile') == 'sf-matt-batch-review')
        scratch = self.root / 'scratch-held'
        self.step('merge', review['paneId'], scratch=scratch, merge={'merge': [10], 'fixes': []})
        self.assertEqual(self.step('next', review['paneId'], scratch=scratch).returncode, 0)
        self.assertIn('fix PR #11 (o/r#403): fix PR #11: handle the timeout (held: ', self.state()['launched'][-1]['prompt'])

    def test_a_batch_with_every_ticket_held_fails_saying_why(self):
        self.pane_on_branch('pr-11', 'running')
        self.add_run('entry', 'Fix PR #11')
        done = self.step('launch', 'entry', batch={'members': [{'ref': 'o/r#403', 'kind': 'fix', 'note': '', 'pr': 11}]})
        self.assertEqual(done.returncode, 1)
        self.assertIn('every ticket of the batch is held back; o/r#403: ', done.stderr)

    def test_every_run_the_batch_starts_runs_on_the_harness_it_was_launched_with(self):
        pane = self.reviewed_batch({'router': 'pi', 'griller': 'pi', 'planner': 'pi'})
        self.step('merge', pane, scratch=self.root / 'scratch-pi', merge={'merge': [], 'fixes': []})
        self.assertEqual(self.step('next', pane, scratch=self.root / 'scratch-pi').returncode, 0)
        launched = self.state()['launched']
        self.assertEqual(sorted({l['profile'] for l in launched}), ['sf-matt-batch-review', 'sf-matt-pocock', 'sf-matt-ticket'])
        for each in launched:
            self.assertEqual(each['args'][each['args'].index('--harness') + 1], 'pi', each['profile'])

    def test_a_mixed_harness_carries_per_agent_only_to_the_profile_that_named_those_agents(self):
        pane = self.reviewed_batch({'router': 'pi', 'griller': 'claude/claude-opus-5-5', 'planner': 'pi'})
        self.step('merge', pane, scratch=self.root / 'scratch-mix', merge={'merge': [], 'fixes': []})
        self.assertEqual(self.step('next', pane, scratch=self.root / 'scratch-mix').returncode, 0)
        launched = self.state()['launched']
        for each in launched[:-1]:
            self.assertNotIn('--harness', each['args'])
            self.assertNotIn('--agent-harness', each['args'])
        last = launched[-1]
        self.assertEqual(last['profile'], 'sf-matt-pocock')
        given = [last['args'][i + 1] for i, a in enumerate(last['args']) if a == '--agent-harness']
        self.assertEqual(given, ['griller=claude/claude-opus-5-5', 'planner=pi', 'router=pi'])

    def test_a_batch_launched_on_the_files_harness_passes_none(self):
        self.reviewed_batch()
        for each in self.state()['launched']:
            self.assertNotIn('--harness', each['args'])
            self.assertNotIn('--agent-harness', each['args'])


if __name__ == '__main__':
    unittest.main()
