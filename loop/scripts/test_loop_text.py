"""The loop's own words match its settings: loop.yaml's comments, its assets, runner.md and loop.py's docstring.

The owner's explainer (2026-11-12) found the header still saying nothing starts without the owner's `start <n>` and that the owner's
`ship` merges, while autostart.launch was true and the owner merges from the review page's local Merge link. This fails on that again.
"""

import re
import unittest
from pathlib import Path

import yaml

LOOP = Path(__file__).resolve().parent.parent
TEXTS = [LOOP / 'loop.yaml', LOOP / 'runner.md', LOOP / 'scripts' / 'loop.py', *sorted((LOOP / 'assets').glob('*.md'))]

# Claims that are true only while autostart.launch is false. A line may still describe that case ("with `launch: false` ...").
MANUAL_ONLY = re.compile(
    r"nothing starts without the owner|only (?:on|after) the owner's `start|the owner answered `start <n>` for this ticket, and", re.I
)
# The owner no longer types a verdict word: the review page's local Merge link merges (bin/ship merge-button).
OLD_SHIP_VERDICT = re.compile(r"owner'?s `ship` merges|`ship merge` merged|reply `ship`|answers? `ship`", re.I)
CONDITIONAL = re.compile(r'launch: false|launch` is false|with `launch: false`', re.I)


def lines():
    for path in TEXTS:
        for number, text in enumerate(path.read_text().splitlines(), 1):
            yield path, number, text


def contradictions(launch):
    found = []
    for path, number, text in lines():
        if launch and MANUAL_ONLY.search(text) and not CONDITIONAL.search(text):
            found.append(f'{path.relative_to(LOOP)}:{number}: says starts wait for the owner, but autostart.launch is true: {text.strip()}')
        if OLD_SHIP_VERDICT.search(text):
            found.append(
                f'{path.relative_to(LOOP)}:{number}: says the owner merges with a `ship` word; the local Merge link merges: {text.strip()}'
            )
    return found


class LoopText(unittest.TestCase):
    def test_the_text_matches_the_autostart_setting(self):
        launch = bool(yaml.safe_load((LOOP / 'loop.yaml').read_text())['autostart'].get('launch'))
        self.assertEqual(contradictions(launch), [])

    def test_the_check_fails_on_the_old_header(self):
        old = "# Nothing starts without the owner's `start <n>`: run_loop.py --start <n> spawns those tickets in AO."
        self.assertTrue(MANUAL_ONLY.search(old) and not CONDITIONAL.search(old))
        self.assertTrue(OLD_SHIP_VERDICT.search("then: AO's review and merge   # the owner's `ship` merges through AO"))
        self.assertFalse(
            MANUAL_ONLY.search('with `launch: false` nothing starts without the owner')
            and not CONDITIONAL.search('with `launch: false` nothing starts without the owner')
        )


if __name__ == '__main__':
    unittest.main()
