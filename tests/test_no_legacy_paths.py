#!/usr/bin/env python3
"""No instruction an agent reads may describe a path ADR 0046 replaced (owner, 9 Dec 2026: "make sure you do clean up
on the old/dead or legacy paths, so no agents/GOD bot is ever going to make that the old path mistake again").

Agents kept following text that described the old paths: per-session page servers and file:// pages for the owner,
run-use, Needs-you quick-reply cards, claude-code/<model> ids, waiting for CI, GOD investigating by itself, the frozen
learning jobs, tasks pinned to the Mac. The current rules are ADR 0046 and its later sections.

The scan covers what agents load from this repo: god/ (GOD's SOUL, SYSTEM, tool descriptions, router, wiki README),
sdlc/, docs/ (not docs/adr, docs/research or the dated design records, docs/*-design.md and docs/design/, which are history), the skills kept here (skills/, .claude/skills/,
procedures/, pi/agent-skills/) and dispatcher.yaml. A line that must quote an old path (an owner quote, a rule that
names what it replaced) carries `legacy-ok:` and a reason on the same line.

    python3 tests/test_no_legacy_paths.py
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOTS = ['god', 'sdlc', 'docs', 'skills', '.claude/skills', 'procedures', 'pi/agent-skills', 'dispatcher.yaml']
HISTORY = ['docs/adr', 'docs/research', 'docs/pane-bugs']   # pane-bugs: dated bug reports filed upstream
# A design record (docs/<name>-design.md, docs/design/) is the dated spec of one past task, history like an ADR;
# the how-to pages (docs/agents/, docs/flows/, ...) are scanned.
def is_history(rel):
    return any(rel == h or rel.startswith(h + '/') for h in HISTORY + ['docs/design']) or (
        rel.startswith('docs/') and rel.count('/') == 1 and rel.endswith('-design.md'))
# Generated pages (.html, with their inlined runtime) are drawn from these sources, not read as instructions.
TEXT = {'.md', '.mjs', '.js', '.ts', '.py', '.sh', '.json', '.yaml', '.yml', '.txt', ''}
LONG = 2000  # a minified or data line is not an instruction
MARKER = 'legacy-ok:'

# (name, pattern, what the current rule is). Each pattern is narrow enough to name the old path, not a topic.
RULES = [
    ('run-use', r'\brun-use\b', 'nothing calls run-use; workers are linked to their item (ADR 0046, round 3)'),
    ('claude-code model id', r'claude-code/', 'models are anthropic/<model> through cliproxy'),
    ('claude -p', r'\bclaude -p\b', 'no claude -p in workflow scripts; workers are Pi in Orca'),
    ('sonnet reviewer', r'(?i)sonnet\b[^\n]{0,60}\breview|\breview\w*\b[^\n]{0,40}\bsonnet\b', 'the reviewer is Opus, never Sonnet'),
    ('file:// owner page', r'(--url |open )["\']?file://|file://<', 'owner pages are served by the one Mac page server, localhost:8765'),
    ('random-port page', r'127\.0\.0\.1:(?!(8765|8317|6768|16768)\b)(\d+|<)', 'owner pages are on localhost:8765, never a per-session port'),
    ('per-session page server', r'\breview-serve\b|\bask-serve\b|grill-with-ui/server\.mjs', 'one launchd page server (com.software-factory.pages) serves every page'),
    ('quick-reply card', r'(?i)quick[- ]reply|Needs[- ]you (card|cards|comment|comments|line|mirror)|bot item set[^\n]*--option', "Orca's own Needs-you items, no options or cards on them; decisions are Chrome pages"),
    ('CI as a blocker', r'(?i)\b(wait|waits|waiting|blocks?|blocked|hold|holds)\s+(for|on|until)\s+(a |the )?(green )?CI\b|\bCI (must|has to) (be )?(green|pass)|checks --watch|after (a )?green CI|until CI (is )?green', 'CI is never a blocker; run the same checks on the Mac or a VM at that head'),
    ('GOD investigates', r'(?i)check (it|things) yourself|look before you answer', 'GOD routes to god work; the worker investigates'),
    ('frozen job', r'(?i)\b(bin/)?dispatch (metrics|dream|bench|retro|judge|weekly|outcome|feedback|fold|fixes)\b|god-wiki lint|wiki-lint|\b(run|runs|starts?)[^\n]{0,30}\blint\b[^\n]{0,20}\bonce a week|\b(start|starts|run|runs) (a |the )?retro (worker|after)', 'retro, judge, weekly, metrics, outcome, feedback, wiki-lint, fixes and fold are frozen (ADR 0046)'),
    ('Pane', r'\brunpane\b|\bpane/setup\b', 'Pane is retired; work runs in Orca workers (owner, 29 Nov 2026: "WE ARE IN ORCA NOW")'),
    ('pinned to the Mac', r'\bon:local\b', 'placement picks the Mac, brother-vm or my-pc'),
    ('approve in chat', r'(?i)\bapprov\w*\b[^\n]{0,40}\bin (the )?(orca )?chat\b', 'the owner approves on a page (grill, review, one question), never in chat'),
]


# "The reviewer is never Sonnet" states the current rule; only a line that puts Sonnet on a review is old.
NEGATED = {'sonnet reviewer': re.compile(r'(?i)\b(never|not|no)\b[^\n]{0,30}\bsonnet\b')}


def hits(line):
    return [n for n, rx, _ in RULES if re.search(rx, line) and not (n in NEGATED and NEGATED[n].search(line))]


def scanned():
    for root in ROOTS:
        base = ROOT / root
        paths = [base] if base.is_file() else sorted(p for p in base.rglob('*') if p.is_file()) if base.is_dir() else []
        for p in paths:
            rel = p.relative_to(ROOT).as_posix()
            if is_history(rel):
                continue
            if 'node_modules' in p.parts or p.suffix not in TEXT or '.pre-' in p.name:
                continue
            yield rel, p


def findings():
    out = []
    why_of = {n: why for n, _, why in RULES}
    for rel, p in scanned():
        try:
            text = p.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if MARKER in line or len(line) > LONG:
                continue
            for name in hits(line):
                out.append(f'{rel}:{i}: {name}: {line.strip()[:160]}\n    now: {why_of[name]}')
    return out


class NoLegacyPaths(unittest.TestCase):
    def test_no_instruction_names_a_replaced_path(self):
        found = findings()
        self.assertEqual(found, [], f'{len(found)} line(s) describe a replaced path. Fix the text to the current rule, '
                         f'or add `{MARKER} <why>` on a line that quotes it:\n' + '\n'.join(found))

    def test_each_rule_catches_its_old_path(self):
        # The past mistakes, one line each, as they were written before 9 Dec 2026.
        past = {
            'run-use': 'orca orchestration run-use run_9846c507a3d5 before sending',
            'claude-code model id': '--model claude-code/claude-opus-5-5',
            'claude -p': 'the script runs claude -p "review this"',
            'sonnet reviewer': 'the reviewer runs on Sonnet when Opus is busy',
            'file:// owner page': 'orca tab create --url file://<path>/index.html --split right --focus',
            'random-port page': 'the page is at http://127.0.0.1:53121/',
            'per-session page server': 'start review-serve for the session',
            'quick-reply card': 'the owner answers on the Needs-you card with quick-reply options',
            'CI as a blocker': 'wait for CI before you merge',
            'GOD investigates': 'Check it yourself before answering the owner',
            'frozen job': 'After a merge the dispatcher starts a retro worker for every task with friction',
            'pinned to the Mac': 'label the task on:local',
            'Pane': 'End with runpane report --state ready --pr <n>',
            'approve in chat': 'ask the owner to approve the plan in chat',
        }
        for name, _, _ in RULES:
            self.assertIn(name, hits(past[name]), past[name])

    def test_marker_lets_a_quote_through(self):
        rx = re.compile(dict((n, r) for n, r, _ in RULES)['CI as a blocker'])
        line = 'Owner, 9 Dec: "WE already decided that CI isn\'t a blocker", replacing "wait for CI" (legacy-ok: quote)'
        self.assertTrue(rx.search(line) and MARKER in line)

    def test_current_rules_pass(self):
        ok = [
            'The reviewer is never Sonnet.',
            'Review pages are served at http://localhost:8765/ by com.software-factory.pages.',
            'CI is never a blocker: run the same checks on the Mac or a VM.',
            'The worker runs `god work` and links its item with --item.',
        ]
        for line in ok:
            self.assertEqual(hits(line), [], line)


if __name__ == '__main__':
    unittest.main()
