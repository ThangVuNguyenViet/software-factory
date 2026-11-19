"""The idea run (sf#253), through its one seam: a real `durable-run idea` run of procedures/idea, with fake `gh`, `runpane`, `pi` and
`claude` on a PATH that holds nothing else, asserting only what the owner sees: the run's result, the research brief, the approval
card, the GitHub writes that place a bug on its map, the outcome record and the status page."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DURABLE = ROOT / 'libexec' / 'durable-run'
UV = shutil.which('uv') or str(Path.home() / '.local/bin/uv')

# The issue the owner filed is `issue.json`; the repository's open maps are `maps.json`. Every call is logged; a write is answered as
# GitHub answers it.
GH = """\
#!{python}
import json, os, sys
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
args = sys.argv[1:]
with open(fixture / 'gh.log', 'a') as log:
    log.write(json.dumps(args) + '\\n')
if args[:2] == ['issue', 'view']:
    print((fixture / 'issue.json').read_text())
elif args[:2] == ['issue', 'list']:
    print((fixture / 'maps.json').read_text())
elif args[:2] == ['issue', 'create']:
    print('https://github.com/o/r/issues/90')
elif args[:2] == ['issue', 'edit']:
    if '--body-file' in args:
        (fixture / 'body.md').write_text(sys.stdin.read())
elif args[:1] == ['api'] and any(arg.endswith('/sub_issues') for arg in args):
    pass
elif args[:1] == ['api']:
    number = int(args[-1].rsplit('/', 1)[-1])
    issue = json.loads((fixture / 'issue.json').read_text())
    print(json.dumps({{'id': 1000 + number, 'number': number, 'parent_issue_url': issue.get('parent_issue_url')}}))
else:
    sys.exit('fake gh: ' + ' '.join(args))
"""

# `notify` logs its card and blocks until `answer.json` exists, as a card waits for the owner; `pane-down` answers unavailable.
RUNPANE = """\
#!{python}
import json, os, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
args = sys.argv[1:]
if (fixture / 'pane-down').exists():
    print(json.dumps({{'unavailable': 'Pane is not running', 'next': 'Ask in the terminal instead.'}}))
    sys.exit(0)
if args[:1] == ['notify']:
    count = len(list(fixture.glob('card-*.json')))
    (fixture / f'card-{{count}}.json').write_text(json.dumps(args))
    answer = fixture / 'answer.json'
    while not answer.exists():
        time.sleep(0.1)
    print(answer.read_text())
    answer.rename(fixture / f'answered-{{count}}.json')
    sys.exit(0)
print(json.dumps({{'ok': True, 'panes': []}}))
"""

# A fake research agent: it records its brief, waits while `hold` exists, writes what the ui-research procedure writes into
# $UI_RESEARCH_HOME (unless `no-shots` says to leave out the screenshot) and answers with the folder and a summary.
AGENT = """\
#!{python}
import json, os, sys, time
from pathlib import Path
fixture = Path(os.environ['FAKE_DIR'])
brief = sys.stdin.read()
count = len(list(fixture.glob('brief-*.txt')))
(fixture / f'brief-{{count}}.txt').write_text(brief)
while (fixture / 'hold').exists():
    time.sleep(0.1)
folder = Path(os.environ['UI_RESEARCH_HOME']) / f'topic-{{count}}'
(folder / 'shots' / 'acme').mkdir(parents=True, exist_ok=True)
(folder / 'research.md').write_text('# Research\\n')
(folder / 'crawl.json').write_text('{{}}')
(folder / 'walkthrough.json').write_text('{{}}')
if not (fixture / 'no-shots').exists():
    (folder / 'shots' / 'acme' / '01.png').write_bytes(b'png')
refs = [{{'name': 'Acme', 'job': 'triage', 'url': 'https://acme.test', 'screenshot': 'shots/acme/01.png', 'takeaway': 't', 'avoid': 'a'}}]
(folder / 'references.json').write_text(json.dumps({{'topic': 'bugs', 'references': refs}}))
print('Researched.')
print(json.dumps({{'folder': str(folder), 'summary': f'Acme triages bugs best (pass {{count}}).', 'page': 'https://claude.ai/artifact/r1'}}))
"""


def git(folder, *args):
    return subprocess.run(
        ['git', '-C', str(folder), '-c', 'user.email=t@t', '-c', 'user.name=t', *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@unittest.skipUnless(Path(UV).exists(), 'durable-run runs on uv')
class IdeaRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.fake = self.tmp / 'fake'
        self.fake.mkdir()
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        for tool, source in (('git', shutil.which('git')), ('python3', sys.executable), ('uv', UV)):
            (self.bin / tool).symlink_to(source)
        for tool, text in (('gh', GH), ('runpane', RUNPANE), ('pi', AGENT), ('claude', AGENT)):
            self.tool(tool, text)
        self.issue('bug')
        (self.fake / 'maps.json').write_text(json.dumps([{'number': 40, 'title': 'Bugs'}, {'number': 41, 'title': 'Other map'}]))

        # software-factory at commit A: the idea procedure and the agent config the run is pinned to.
        self.sf = self.tmp / 'sf'
        (self.sf / 'procedures').mkdir(parents=True)
        (self.sf / 'libexec').mkdir()
        shutil.copytree(ROOT / 'procedures' / 'idea', self.sf / 'procedures' / 'idea')
        shutil.copy(ROOT / 'libexec' / 'durable-agents.json', self.sf / 'libexec' / 'durable-agents.json')
        git(self.sf, 'init', '-q')
        git(self.sf, 'add', '.')
        git(self.sf, 'commit', '-q', '-m', 'A')
        self.commit_a = git(self.sf, 'rev-parse', 'HEAD')

        self.env = {
            'PATH': str(self.bin),
            'HOME': os.environ['HOME'],
            'LANG': 'en_US.UTF-8',
            'DURABLE_DB': str(self.tmp / 'state' / 'runs.sqlite'),
            'DURABLE_WAIT': '60',
            'FAKE_DIR': str(self.fake),
            'SOFTWARE_FACTORY': str(self.sf),
        }
        self.workers = []

    def tearDown(self):
        for worker in self.workers:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tool(self, name, text):
        path = self.bin / name
        path.write_text(text.format(python=sys.executable))
        path.chmod(0o755)

    def issue(self, label, parent=None):
        issue = {
            'title': 'Bug list loses its sort' if label == 'bug' else 'A board of every run',
            'body': 'Sorting resets after a reload.',
            'url': 'https://github.com/o/r/issues/7',
            'labels': [{'name': label}],
            'state': 'OPEN',
            'parent_issue_url': parent,
        }
        (self.fake / 'issue.json').write_text(json.dumps(issue))

    def worker(self, env=None):
        worker = subprocess.Popen(
            [str(DURABLE), 'worker'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env or self.env, start_new_session=True
        )
        self.workers.append(worker)
        return worker

    def kill(self, worker):
        os.killpg(worker.pid, signal.SIGKILL)
        worker.wait()

    def idea(self, *extra):
        return subprocess.run(
            [str(DURABLE), 'idea', 'o/r#7', *extra], check=False, capture_output=True, text=True, env=self.env, timeout=120
        )

    def answer(self, run, value):
        path = self.tmp / 'answer.json'
        path.write_text(json.dumps(value))
        return subprocess.run(
            [str(DURABLE), 'answer', run, '--input', str(path)], check=False, capture_output=True, text=True, env=self.env, timeout=120
        )

    def card_answer(self, value):
        (self.fake / 'answer.json').write_text(json.dumps(value))

    def briefs(self):
        return [path.read_text() for path in sorted(self.fake.glob('brief-*.txt'))]

    def cards(self):
        return [json.loads(path.read_text()) for path in sorted(self.fake.glob('card-*.json'))]

    def gh_calls(self):
        path = self.fake / 'gh.log'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def writes(self):
        return [c for c in self.gh_calls() if c[:2] in (['issue', 'edit'], ['issue', 'create']) or '--method' in c]

    def run_dir(self, run):
        return self.tmp / 'state' / 'runs' / run

    def outcome(self, run):
        path = self.run_dir(run) / 'outcome.json'
        return json.loads(path.read_text()) if path.exists() else {}

    def wait_for(self, check, seconds=90):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if check():
                return
            time.sleep(0.2)
        self.fail(f'timed out; cards {len(self.cards())}, briefs {len(self.briefs())}')

    def latest_run(self):
        found = sorted((self.tmp / 'state' / 'runs').glob('*/outcome.json'), key=lambda path: path.stat().st_mtime)
        return found[-1].parent.name

    def start(self):
        started = self.idea('--no-wait')
        self.assertEqual(started.returncode, 0, started.stderr)
        return started.stdout.strip()

    def test_a_bug_is_researched_approved_on_its_card_and_placed_on_the_bugs_map(self):
        self.worker()
        run = self.start()
        self.wait_for(lambda: len(self.cards()) == 1)

        # The research brief follows the ui-research procedure at the pinned commit, for this issue.
        [brief] = self.briefs()
        for seen in ('Bug list loses its sort', 'Sorting resets after a reload.', 'procedures/ui-research', 'crawl.json'):
            self.assertIn(seen, brief)
        self.assertIn(str(self.tmp / 'state' / 'pins' / self.commit_a), brief)

        # The driver's own card: an approval with the summary, one recommended choice, and links to the research.
        [card] = self.cards()
        self.assertEqual(card[:3], ['notify', '--ui', 'options'])
        title = card[card.index('--title') + 1]
        self.assertIn('Bug list loses its sort', title)
        self.assertLessEqual(len(title), 160)
        self.assertIn('Acme triages bugs best', card[card.index('--context') + 1])
        choices = json.loads(card[card.index('--choices') + 1])
        self.assertEqual([c.get('recommended', False) for c in choices].count(True), 1)
        links = card[card.index('--links') + 1]
        self.assertIn('research.md', links)
        self.assertIn('https://claude.ai/artifact/r1', links)
        self.assertEqual(self.outcome(run)['outcome'], 'waiting')
        self.assertEqual(self.writes(), [])  # nothing is placed before the owner approves

        self.card_answer({'answer': choices[0]['label']})
        self.wait_for(lambda: self.outcome(run).get('outcome') == 'done')
        result = self.outcome(run)['result']
        self.assertEqual(result['placed']['map'], 40)
        self.assertEqual(result['placed']['number'], 7)

        # Placed as wayfinder does it: a sub-issue of the Bugs map, labelled for the loop, its research linked on the ticket.
        writes = self.writes()
        self.assertIn(['api', '--method', 'POST', 'repos/o/r/issues/40/sub_issues', '-F', 'sub_issue_id=1007'], writes)
        labels = next(c for c in writes if '--add-label' in c)
        self.assertIn('ready-for-agent', labels[labels.index('--add-label') + 1])
        self.assertIn('wayfinder:task', labels[labels.index('--add-label') + 1])
        body = (self.fake / 'body.md').read_text()
        self.assertIn('Sorting resets after a reload.', body)
        self.assertRegex(body, r'Research: \S*research\.md .*crawl\.json .*walkthrough\.json')

        steps = [row['step'] for row in self.outcome(run)['steps'] if row['state'] == 'finished']
        self.assertEqual(steps, ['issue', 'research', 'check', 'approval', 'place'])
        page = (self.run_dir(run) / 'index.html').read_text()
        for seen in ('o/r#7', self.commit_a[:7], 'research', 'approval', 'place', 'done'):
            self.assertIn(seen, page)

    def test_a_second_event_attaches_and_a_restarted_driver_posts_its_card_again_and_goes_on_from_the_answer(self):
        (self.fake / 'hold').touch()
        first = self.worker()
        run = self.start()
        self.assertEqual(self.start(), run)  # a second event for the same issue attaches
        self.wait_for(lambda: len(self.briefs()) == 1)
        (self.fake / 'hold').unlink()
        self.wait_for(lambda: len(self.cards()) == 1)

        # The driver dies while its card waits: the card dies with it (Pane expires it), so the restarted driver posts it again.
        self.kill(first)
        self.worker()
        self.wait_for(lambda: len(self.cards()) == 2)
        self.assertEqual(len(self.briefs()), 1)  # the finished research step never runs again
        self.assertEqual(self.idea('--no-wait').stdout.strip(), run)

        choices = json.loads(self.cards()[-1][self.cards()[-1].index('--choices') + 1])
        self.card_answer({'answer': choices[0]['label']})
        self.wait_for(lambda: self.outcome(run).get('outcome') == 'done')
        self.assertEqual(len(self.briefs()), 1)
        self.assertEqual(self.outcome(run)['result']['placed']['map'], 40)
        # A later event for the finished issue still names its run and starts nothing.
        self.assertEqual(self.start(), run)
        self.assertEqual(len(self.briefs()), 1)

    def test_sending_research_back_with_a_note_reruns_fresh_research_with_the_note_and_an_idea_stops_at_the_explainer(self):
        self.issue('idea')
        self.worker()
        run = self.start()
        self.wait_for(lambda: len(self.cards()) == 1)
        choices = json.loads(self.cards()[0][self.cards()[0].index('--choices') + 1])
        back = next(c['label'] for c in choices if not c.get('recommended'))
        self.card_answer({'answer': back, 'note': 'Try Linear and Height too.'})
        self.wait_for(lambda: len(self.cards()) == 2)
        briefs = self.briefs()
        self.assertEqual(len(briefs), 2)
        self.assertNotIn('Try Linear and Height too.', briefs[0])
        self.assertIn('Try Linear and Height too.', briefs[1])
        self.assertIn('(pass 1)', self.cards()[1][self.cards()[1].index('--context') + 1])

        # A typed reply instead of a pick is a note, never an approval.
        self.card_answer({'reply': 'Also Jira.', 'id': 'Q-1', 'replyId': 'r-1'})
        self.wait_for(lambda: len(self.cards()) == 3)
        self.assertIn('Also Jira.', self.briefs()[2])

        self.card_answer({'answer': choices[0]['label']})
        self.wait_for(lambda: self.outcome(run).get('outcome') == 'done')
        outcome = self.outcome(run)
        self.assertEqual(outcome['step'], 'explainer')
        self.assertEqual(outcome['result']['kind'], 'idea')
        self.assertEqual(self.writes(), [])  # an idea is not placed: the explainer comes next (sf#260)

    def test_pane_down_waits_for_the_answer_in_the_terminal_and_missing_screenshots_fail_the_check(self):
        (self.fake / 'pane-down').touch()
        (self.fake / 'no-shots').touch()
        self.worker()
        shown = self.idea()
        self.assertEqual(shown.returncode, 0, shown.stderr + shown.stdout)
        self.assertIn('Step check failed', shown.stdout)
        self.assertIn('shots/acme/01.png', shown.stdout)
        run = self.latest_run()

        (self.fake / 'no-shots').unlink()
        folder = next((self.tmp / 'state').rglob('topic-0'))
        (folder / 'shots' / 'acme' / '01.png').write_bytes(b'png')
        retried = subprocess.run([str(DURABLE), 'answer', run], check=False, capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertIn('Acme triages bugs best', retried.stdout)
        self.assertIn('Answer as JSON with', retried.stdout)
        self.assertEqual(self.outcome(run)['outcome'], 'waiting')

        done = self.answer(run, {'verdict': 'approve', 'note': ''})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['result']['placed']['map'], 40)

    def test_a_bug_already_on_a_map_keeps_it_and_a_repository_without_a_bugs_map_gets_one(self):
        self.issue('bug', parent='https://api.github.com/repos/o/r/issues/41')
        (self.fake / 'pane-down').touch()
        self.worker()
        shown = self.idea()
        run = self.latest_run()
        self.assertIn('Answer as JSON with', shown.stdout)
        done = self.answer(run, {'verdict': 'approve', 'note': ''})
        self.assertEqual(json.loads(done.stdout)['result']['placed']['map'], 41)
        self.assertFalse(any(arg.endswith('/sub_issues') for c in self.writes() for arg in c))

        # A repository with no Bugs map: the run files one, labelled wayfinder:map, and places the bug on it.
        (self.fake / 'maps.json').write_text('[]')
        self.issue('bug')
        (self.fake / 'gh.log').unlink()
        subprocess.run([str(DURABLE), 'idea', 'o/r#8', '--no-wait'], check=True, capture_output=True, text=True, env=self.env, timeout=120)
        self.wait_for(lambda: len(list((self.tmp / 'state' / 'runs').glob('*/outcome.json'))) == 2)
        other = next(p.parent.name for p in (self.tmp / 'state' / 'runs').glob('*/outcome.json') if p.parent.name != run)
        self.wait_for(lambda: self.outcome(other).get('outcome') == 'waiting')
        done = self.answer(other, {'verdict': 'approve', 'note': ''})
        self.assertEqual(json.loads(done.stdout)['result']['placed']['map'], 90)
        create = next(c for c in self.writes() if c[:2] == ['issue', 'create'])
        self.assertIn('wayfinder:map', create)


if __name__ == '__main__':
    unittest.main()
