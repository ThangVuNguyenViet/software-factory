"""The loop limit of sf-matt-pocock and sf-matt-ticket (owner, 2026-11-26): loop_limit 6, every grill round and every fix round goes
back through one `pane/steps/loop-guard` step, and at the limit that step ends the run with a note instead of Pane's "This loop ran
N times: go again, or stop?" card.

Pane's rule (Pane 2.4, flowMachine takeEdge): an edge to a step at or above its own in the file is a loop edge, counted per
`step › outcome` in the run's edgeCounts; taking one more than loop_limit times pauses the run on that card. The unit cases drive
the step with a fake runpane; the last case runs sf-matt-ticket in an isolated Pane with fake agents, and is skipped without Pane."""

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'pane' / 'steps' / 'loop-guard'
PROFILES = ROOT / 'pane' / 'profiles'
GUARD_RUN = '"${SOFTWARE_FACTORY:-$HOME/Workspace/software-factory}/pane/steps/loop-guard"'

FAKE_RUNPANE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    state_path = os.environ['FAKE_STATE']
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a != '--json']
    state['calls'].append(args)
    json.dump(state, open(state_path, 'w'))
    if args[:2] == ['profiles', 'runs']:
        print(json.dumps({'ok': True, 'runs': state['runs']}))
    elif args[:2] == ['profiles', 'show']:
        print(json.dumps({'ok': True, 'profile': {'profile': state['profile']}}))
    elif args[:1] == ['report']:
        print(json.dumps({'ok': True}))
    else:
        sys.exit(f'fake runpane: {args}')
""")

FLOW = {
    'start': 'build',
    'steps': [
        {'kind': 'agent', 'id': 'build', 'outcomes': [{'name': 'PR ready', 'to': 'review'}]},
        {'kind': 'agent', 'id': 'review', 'outcomes': [{'name': 'approved', 'to': 'ready'}, {'name': 'findings', 'to': 'again'}]},
        {'kind': 'command', 'id': 'again', 'run': GUARD_RUN,
         'outcomes': [{'name': 'next round', 'to': 'build'}, {'name': 'limit reached', 'to': 'end'}]},
        {'kind': 'command', 'id': 'ready', 'run': 'true', 'outcomes': []},
    ],
}  # fmt: skip


def history(rounds):
    """build, review › findings, again › next round, repeated: `rounds` reviews sent the build back."""
    entries = []
    for n in range(1, rounds + 1):
        entries.append({'step': 'build', 'took': 'PR ready', 'by': 'agent', 'summary': f'PR #7 ready, try {n}'})
        entries.append({'step': 'review', 'took': 'findings', 'by': 'agent', 'summary': f'## Spec\n\n- Must-Fix: finding {n}'})
        if n < rounds:
            entries.append({'step': 'again', 'took': 'next round', 'by': 'command', 'summary': 'exit 0'})
    return entries


class LoopGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        (self.bin / 'runpane').write_text(FAKE_RUNPANE)
        (self.bin / 'runpane').chmod(0o755)
        self.scratch = self.root / 'scratch'
        self.state_path = self.root / 'state.json'

    def guard(self, rounds, limit=6, runs=None):
        run = {'id': 'r1', 'profile': 'sf-matt-ticket', 'paneId': 'pane-1', 'state': 'running', 'step': 'again',
               'updatedAt': '2026-11-26T00:00:00Z', 'edgeCounts': {'again › next round': rounds - 1} if rounds > 1 else {},
               'history': history(rounds)}  # fmt: skip
        profile = {'name': 'sf-matt-ticket', 'version': '0.4.0', 'loopLimit': limit, 'flow': FLOW}
        self.state_path.write_text(json.dumps({'calls': [], 'runs': [run] if runs is None else runs, 'profile': profile}))
        env = {**os.environ, 'FAKE_STATE': str(self.state_path), 'PANE_RUNPANE_BIN': str(self.bin / 'runpane'),
               'PANE_SCRATCH_DIR': str(self.scratch), 'PANE_WORKSPACE_PATH': str(self.root), 'PANE_SESSION_ID': 'pane-1'}  # fmt: skip
        return subprocess.run([sys.executable, str(STEP)], env=env, capture_output=True, text=True, check=False, timeout=60)

    def reports(self):
        return [c for c in json.loads(self.state_path.read_text())['calls'] if c[0] == 'report']

    def test_under_the_limit_it_goes_round_again_and_asks_no_one(self):
        for rounds in (1, 3, 6):
            done = self.guard(rounds)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(self.reports(), [])
            self.assertFalse((self.scratch / 'loop-stopped.md').exists())

    def test_it_carries_what_sent_the_round_back_to_the_next_step(self):
        self.guard(2)
        carry = (self.scratch / 'loop-carry.md').read_text()
        self.assertIn('review › findings', carry)
        self.assertIn('Must-Fix: finding 2', carry)

    def test_at_the_limit_it_ends_the_run_with_a_note_of_what_looped_how_often_and_where(self):
        done = self.guard(7)
        self.assertEqual(done.returncode, 1, done.stderr)  # the second outcome, limit reached → end
        note = (self.scratch / 'loop-stopped.md').read_text()
        self.assertIn('sf-matt-ticket stopped at its loop limit', note)
        self.assertIn('the loop back to build ran 6 times (loop_limit 6)', note)
        self.assertIn('ended at again rather than start build a 8th time', note)
        self.assertIn('it asked no one', note)
        for n in range(1, 8):
            self.assertIn(f'{n}. review › findings: ## Spec - Must-Fix: finding {n}', note)
        self.assertIn(note.strip(), done.stdout)
        (report,) = self.reports()
        self.assertEqual(report[:3], ['report', '--state', 'failed'])
        self.assertEqual(report[report.index('--summary-file') + 1], str(self.scratch / 'loop-stopped.md'))

    def test_a_lower_limit_stops_sooner(self):
        self.assertEqual(self.guard(3, limit=2).returncode, 1)
        self.assertIn('ran 2 times (loop_limit 2)', (self.scratch / 'loop-stopped.md').read_text())

    def test_a_run_it_cannot_read_goes_round_again_and_leaves_pane_s_card_as_the_backstop(self):
        done = self.guard(9, runs=[])
        self.assertEqual(done.returncode, 0)
        self.assertIn("Pane's own loop card stays the backstop", done.stderr)


def flow_section(name):
    text = (PROFILES / f'{name}.profile.yaml').read_text()
    return re.split(r'\n(?:samples|runs):', text.split('\nflow:', 1)[1])[0]


def steps_of(name):
    """{step id: (its order, its text)} in file order."""
    chunks = re.split(r'^  (?=[\w-]+:)', flow_section(name), flags=re.MULTILINE)[1:]
    return {
        chunk.split(':', 1)[0]: (index, chunk) for index, chunk in enumerate(chunk for chunk in chunks if not chunk.startswith('start:'))
    }


def targets(chunk):
    """[(label, step)] the step's edges go to (outcomes, choices or next)."""
    found = []
    for key in ('outcomes', 'choices'):
        block = re.search(rf'{key}:\s*\{{(.*?)\}}', chunk, re.DOTALL)
        if block:
            found += [(a.strip().strip('"'), b) for a, b in re.findall(r'("[^"]*"|[^,{}:]+?)\s*:\s*([\w-]+)', block.group(1))]
    nxt = re.search(r'^\s*next:\s*([\w-]+)', chunk, re.MULTILINE)
    if nxt:
        found.append(('answered', nxt.group(1)))
    return found


class TheProfilesRoundThroughTheGuard(unittest.TestCase):
    LOOPS: ClassVar[dict] = {'sf-matt-pocock': ('grill-again', 'grill'), 'sf-matt-ticket': ('again', 'build')}

    def test_both_profiles_allow_six_rounds(self):
        for name in self.LOOPS:
            self.assertRegex((PROFILES / f'{name}.profile.yaml').read_text(), r'(?m)^loop_limit: 6$', name)

    def test_every_edge_back_to_the_looped_step_is_the_guard_s_next_round(self):
        for name, (guard, looped) in self.LOOPS.items():
            steps = steps_of(name)
            order, chunk = steps[guard]
            self.assertIn(GUARD_RUN, chunk)
            self.assertEqual(targets(chunk), [('next round', looped), ('limit reached', 'end')], name)
            self.assertLess(steps[looped][0], order, f'{name}: {guard} must sit below {looped}, so Pane counts its edge as the loop')
            back = [
                (step, label)
                for step, (index, text) in steps.items()
                for label, to in targets(text)
                if to == looped and index >= steps[looped][0]
            ]
            # Only the guard goes back to the looped step, so Pane never counts a round anywhere else.
            # The person's own answer, retry and Send back are their decisions, made on a card, so they keep their edges; so does
            # ui-research's return, which the person started from the unblock card.
            allowed = {
                ('sf-matt-ticket', 'unblock', 'Retry the build'),
                ('sf-matt-ticket', 'answer', 'answered'),
                ('sf-matt-ticket', 'ui-research', 'done'),
                ('sf-matt-ticket', 'decision', 'Send it back with my note'),
                ('sf-matt-ticket', 'do-recommended', 'send back'),
                ('sf-matt-ticket', 'is-send-back', 'yes'),
                # fix 7: every card offers 3 to 5 answers, so these cards gained the person's own way back to the build
                ('sf-matt-ticket', 'sign-in', 'Build without the trial'),
                ('sf-matt-ticket', 'page-failed', 'Send it back to the builder'),
                ('sf-matt-ticket', 'stopped', 'Send it back to the builder'),
            }
            self.assertEqual([b for b in back if (name, *b) not in allowed], [(guard, 'next round')], name)

    def test_the_rounds_that_come_back_go_through_the_guard(self):
        sends = {
            'sf-matt-pocock': [('post-round', 'answered')],
            # A reviewer's findings go through `keep` (token retro 3: stored per patch-id), a reused review's through `seen-verdict`.
            'sf-matt-ticket': [('retest', 'failed'), ('keep', 'findings'), ('seen-verdict', 'findings'), ('gate', 'failed')],
        }
        for name, edges in sends.items():
            steps = steps_of(name)
            guard = self.LOOPS[name][0]
            for step, label in edges:
                self.assertIn((label, guard), targets(steps[step][1]), f'{name}: {step} › {label}')
                self.assertGreater(steps[guard][0], steps[step][0], f'{name}: {step} › {label} must not be a loop edge itself')


sys.path.insert(0, str(ROOT / 'pane' / 'testing'))
from isolated_pane import IsolatedPane, pane_installed


@unittest.skipUnless(pane_installed(), 'needs the Pane app (set SF_PANE_APP)')
class TheLimitEndsTheRunInPane(unittest.TestCase):
    """sf-matt-ticket in an isolated Pane, loop_limit lowered to 2 so the case is short: the reviewer sends the build back every time,
    and the run ends at `again` with the note and no card at all."""

    def test_review_findings_past_the_limit_end_the_run_with_a_note_and_no_card(self):
        with IsolatedPane(env={'MATT_TICKET_FAST_CHECKS': '/usr/bin/true', 'SF_FAKE_AGENT_COMMITS': 'build'}) as pane:
            profile = (PROFILES / 'sf-matt-ticket.profile.yaml').read_text().replace('\nloop_limit: 6\n', '\nloop_limit: 2\n')
            target = pane.pane_dir / 'profiles' / 'sf-matt-ticket.profile.yaml'
            target.parent.mkdir(exist_ok=True)
            target.write_text(profile)
            for skill in re.findall(r'skills: \[(.*?)\]', profile):
                for one in skill.split(','):
                    folder = target.parent / 'skills' / one.strip()
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / 'SKILL.md').write_text(f'---\nname: {one.strip()}\ndescription: stand-in\n---\n')
            repo = pane.fixture_repo('fixture')
            run = pane.launch('sf-matt-ticket', 'Make the widget.\nBase: none (new: a test widget)', repo,
                              script={'build': ['PR ready'] * 3, 'deslop': ['cleaned'] * 3, 'review': ['findings'] * 3})  # fmt: skip
            run = pane.wait(run['id'], lambda r: r['state'] in ('ended', 'failed') or r['wait'].get('kind') == 'card', timeout=240)
            self.assertEqual(run['state'], 'ended', json.dumps(run, indent=1))
            self.assertNotIn('pending', run)
            self.assertFalse([e for e in run['history'] if e['by'] == 'you'])  # nobody was asked anything
            steps = [(e['step'], e.get('took')) for e in run['history']]
            self.assertEqual(steps.count(('review', 'findings')), 3)
            self.assertEqual(steps.count(('again', 'next round')), 2)
            self.assertEqual(steps[-1], ('again', 'limit reached'))
            self.assertEqual(run['edgeCounts'], {'again › next round': 2})
            (note,) = (pane.root / 'fixture' / 'worktrees').glob('*/.pane/scratch/loop-stopped.md')
            self.assertIn('the loop back to build ran 2 times (loop_limit 2)', note.read_text())
            # The second build was told what sent it back.
            builds = [text for name, text in pane.briefs().items() if name.endswith('-build.brief.txt')]
            self.assertIn('loop-carry.md', builds[1])


if __name__ == '__main__':
    unittest.main()
