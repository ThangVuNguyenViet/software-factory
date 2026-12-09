"""ADR 0046's three invariants (owner, 8 Dec 2026), checked in CI on the factory's own code:

1. One store: a task's state lives on its GitHub issue only. No module writes task state to a file of its own.
2. No cleaners: no module's job is to clean up, re-serve or reconcile after another module.
3. Line budget: the core (dispatcher/*.py and bin/dispatch) stays at or under LINE_BUDGET.

Each allow-list holds what is there today and may only shrink: a new offender fails, and so does an entry that no longer offends (remove
it). These limit the factory's code, never a request: no worker or command reads them (principle 3 of docs/simple-factory-design.md).
Delete PRs shrink the lists and lower the budget; the target is 3,500 lines (Done when)."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LINE_BUDGET = 14594    # #953 (owner, 9 Dec 2026): one page server, the minute check, instant clicks; dead code and page tunnels deleted. +39 from main (red check names, per-request pass, Orca-run wt-cap), merged in. +107 for review round 1 (same-origin POSTs, answered pages kept, one delivery at a time, the backlog Merge through review-answer), +36 for round 2 (Orca timeouts, retries on answered pages, the save lock), +15 for round 3 and the second merge of main. The PR body lists what replaces the rest

# modules that write a file of their own today (task state, pages, caches, logs): each goes or moves its state to the issue
WRITERS_ALLOWED = {
    'bin/dispatch',
    'dispatcher/askgrill.py',
    'dispatcher/askpage.py',
    'dispatcher/askrelay.py',
    'dispatcher/bench.py',
    'dispatcher/doctor.py',
    'dispatcher/dryrun.py',
    'dispatcher/feedback.py',
    'dispatcher/focus.py',
    'dispatcher/gate.py',
    'dispatcher/grillpages.py',     # page files only (rule 4: an owner page is a file); replaces the per-session servers' files
    'dispatcher/host.py',
    'dispatcher/hotfiles.py',
    'dispatcher/install.py',
    'dispatcher/itemthread.py',
    'dispatcher/launchd.py',
    'dispatcher/ledger.py',
    'dispatcher/needsyou.py',
    'dispatcher/pageserver.py',     # review-page inputs built from the pushed PR (rule 4); replaces pagekeeper's and askpage's server files
    'dispatcher/place.py',
    'dispatcher/reach.py',
    'dispatcher/reap.py',
    'dispatcher/reviewsession.py',
    'dispatcher/route.py',
    'dispatcher/sessions.py',
    'dispatcher/testevidence.py',
    'dispatcher/trust.py',
    'dispatcher/workers.py',
    'dispatcher/wtcap.py',
    'god/extensions/god-router.ts',
    'god/router/tools.mjs',
    'god/worker/lib/provider-health.mjs',
    'god/worker/ops/step-tokens.mjs',
    'god/worker/ops/wt-wip.mjs',
    'god/worker/queue.mjs',
    'god/worker/review-gate.mjs',
    'libexec/archify_graph.py',
    'libexec/carry.py',
    'libexec/fast-checks',
    'libexec/file-tickets',
    'libexec/find-prior-research',
    'libexec/god-install',
    'libexec/god_wiki.py',
    'libexec/grill-log',
    'libexec/lifecycle-events',
    'libexec/orca-opener',
    'libexec/push-guard',
    'libexec/reference-verdicts',
    'libexec/review_graphs.py',
    'libexec/sdlc-check',
    'libexec/sdlc-sync',
    'libexec/session-spend',
    'libexec/wayfinder-frontier',
    'libexec/wt-cap',
}

# GOD's home files that copy a task's state (docs/simple-factory-design.md, rule 1), and the modules that name them today
STATE_FILES = ('items.json', 'needs-you.json', 'filed.json', "'asks'", "'bounced'", "'leftovers'", 'item-links.json')
STATE_FILES_ALLOWED = {
    'dispatcher/frontdesk.py',
    'bin/dispatch',
    'dispatcher/askpage.py',
    'dispatcher/askrelay.py',
    'dispatcher/doctor.py',
    'dispatcher/itemthread.py',
}

# modules whose job is to clean up, re-serve or reconcile after another module
CLEANERS_ALLOWED = {
    'bin/dispatch',
    'dispatcher/contain.py',
    'dispatcher/focus.py',
    'dispatcher/install.py',
    'dispatcher/proc.py',
    'dispatcher/reap.py',
    'dispatcher/resume.py',
    'dispatcher/steps.py',
    'dispatcher/workers.py',
    'dispatcher/wtcap.py',
    'god/worker/ops/wt-prune-set.mjs',
    'libexec/contain',
    'libexec/proc-reap',
    'libexec/wt-cap',
}

WRITE = re.compile(r'\.write_text\(|\.write_bytes\(|json\.dump\(|open\([^)]*[\'"][wa]b?\+?[\'"]|writeFileSync\(|appendFileSync\(|'
                   r'writeFile\(|appendFile\(|createWriteStream\(')
CLEANER_MODULES = {'contain', 'proc', 'focus'}    # sweepers and keepers by job (docs/simple-factory-design.md, "What goes"), whatever their names
CLEANER_NAME = re.compile(r'sweep|keeper|reap|orphan|wt.?cap|resume|tidy|prune|reconcile|cleanup|clean_up', re.IGNORECASE)


def sources():
    """The factory's own code: bin/dispatch, dispatcher/, libexec/ and god/ (no tests, no node_modules)."""
    files = [ROOT / 'bin' / 'dispatch']
    files += sorted((ROOT / 'dispatcher').glob('*.py'))
    files += sorted(p for p in (ROOT / 'libexec').iterdir() if p.is_file() and p.suffix in ('', '.py', '.mjs', '.sh'))
    files += sorted(p for p in (ROOT / 'god').rglob('*') if p.is_file() and p.suffix in ('.py', '.mjs', '.ts', '.js')
                    and 'node_modules' not in p.parts and '.test.' not in p.name and not p.name.startswith('test_'))
    return [p for p in files if p.is_file()]


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def text(p: Path) -> str:
    try:
        return p.read_text(errors='replace')
    except OSError:
        return ''


def writers() -> set:
    return {rel(p) for p in sources() if WRITE.search(text(p))}


def state_file_users() -> set:
    return {rel(p) for p in sources() if any(name in text(p) for name in STATE_FILES)}


def cleaners() -> set:
    """A module named for cleaning, or defining a function or class named for it."""
    out = set()
    for p in sources():
        if p.stem in CLEANER_MODULES or CLEANER_NAME.search(p.stem) or re.search(r'^\s*(def|class|function|export function|async function)\s+\w*('
                                                     + CLEANER_NAME.pattern + r')', text(p), re.IGNORECASE | re.MULTILINE):
            out.add(rel(p))
    return out


def core_lines() -> int:
    return sum(len(text(p).splitlines()) for p in [ROOT / 'bin' / 'dispatch', *sorted((ROOT / 'dispatcher').glob('*.py'))])


class Invariants(unittest.TestCase):
    def check(self, found: set, allowed: set, what: str):
        new, gone = sorted(found - allowed), sorted(allowed - found)
        self.assertEqual(new, [], f'{what}: new offenders. Keep the state on the issue, or let release(task) end it, instead (ADR 0046)')
        self.assertEqual(gone, [], f'{what}: no longer offend; remove them from the allow-list so it only shrinks')

    def test_one_store(self):
        self.check(writers(), WRITERS_ALLOWED, 'modules that write files')
        self.check(state_file_users(), STATE_FILES_ALLOWED, "modules that keep GOD's copies of task state")

    def test_no_cleaners(self):
        self.check(cleaners(), CLEANERS_ALLOWED, 'cleaners, keepers and reconcilers')

    def test_line_budget(self):
        n = core_lines()
        self.assertLessEqual(n, LINE_BUDGET, f'the core is {n} lines, over its budget of {LINE_BUDGET}: delete before adding (ADR 0046)')
        self.assertGreater(n, LINE_BUDGET - 500, f'the core is {n} lines: lower LINE_BUDGET to it so the budget follows each delete')


if __name__ == '__main__':
    unittest.main()
