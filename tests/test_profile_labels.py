"""Every step of every profile is labelled by what runs it (owner, 2026-11-25, sf#374): a step that needs no judgement is code (`run:`), the
owner's choice is an `ask:`, and a model step (`agent:`) carries the judgement it needs on the line above it, as `# judgement: <what only a
model can decide here>`. A step that cannot name one belongs in code."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILES = sorted((ROOT / 'pane' / 'profiles').glob('*.profile.yaml'))
STEP = re.compile(r'^  ([\w-]+):(.*)$')
KINDS = ('run', 'agent', 'ask')
JUDGEMENT = re.compile(r'^\s*# judgement: (\S.{11,})$')


def flow_steps(path):
    """[(step id, kinds it names, the comment line above it)] for the flow section."""
    text = re.split(r'\n(?:samples|runs):', path.read_text())[0]
    lines = [line for line in text.split('\nflow:', 1)[1].split('\n') if not line.startswith('  start:')]
    found = []
    for index, line in enumerate(lines):
        match = STEP.match(line)
        if not match or match.group(1) in ('start',) or match.group(2).strip() == 'null':
            continue
        body = line
        for follow in lines[index + 1 :]:
            if STEP.match(follow) or not follow.strip():
                break
            if follow.startswith('   '):
                body += '\n' + follow
        kinds = [k for k in KINDS if re.search(rf'(?:^\s+|{{\s*|,\s*){k}:', body, re.MULTILINE)]
        above = lines[index - 1] if index else ''
        found.append((match.group(1), kinds, above))
    return found


class EveryStepIsLabelled(unittest.TestCase):
    def test_a_step_is_exactly_one_of_run_agent_or_ask(self):
        checked = 0
        for path in PROFILES:
            for step, kinds, _ in flow_steps(path):
                checked += 1
                self.assertEqual(len(kinds), 1, f'{path.name}: step {step} must be one of run:, agent: or ask:, found {kinds}')
        self.assertGreaterEqual(checked, 50)

    def test_an_agent_step_names_the_judgement_it_needs(self):
        agents = 0
        for path in PROFILES:
            for step, kinds, above in flow_steps(path):
                if kinds == ['agent']:
                    agents += 1
                    self.assertRegex(
                        above,
                        JUDGEMENT,
                        f'{path.name}: agent step {step} needs a `# judgement: <what only a model can decide>` line above it',
                    )
        self.assertGreaterEqual(agents, 15)


if __name__ == '__main__':
    unittest.main()
