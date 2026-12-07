"""A red twin for every model rule (sf#755, ADR 0034): a rule no twin breaks proves nothing.

Every checked TLA+ model folder under models/ and docs/models/ has red/twins.json: for each checked config (`<main>.cfg`), a map from each
INVARIANT it names to its red twin, a config that puts the guarded bug back (usually `CONSTANT Red = "<Rule>"` on the same .tla, or the
folder's before-config such as today.cfg), or {"tla": ..., "cfg": ...} for a before-model in its own .tla. "before" names configs of the
folder that are themselves before-models, with why. For every rule this test checks, with TLC:
  - the checked config holds;
  - a twin exists, and TLC on it, checking that one rule only, reports it violated. A twin that breaks only another rule fails.
Out of the scan: docs/research/ (sf-744-model's Guard is a design-session sketch no suite checks; docs/models/workspace's flow is
models/workspace). TLC needs Java and tla2tools.jar (~/.dsh/tools; JAVA and TLA2TOOLS override them); without them the test skips."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNED = (ROOT / 'models', ROOT / 'docs' / 'models')
FIXTURE = ROOT / 'tests' / 'fixtures' / 'red-twins'


def tools():
    """(tla2tools.jar, java), found as tests/test_lifecycle_model.py finds them."""
    jar = Path(os.environ.get('TLA2TOOLS') or Path.home() / '.dsh' / 'tools' / 'tla2tools.jar')
    java = os.environ.get('JAVA') or next((str(p) for p in (Path.home() / '.dsh' / 'tools' / 'jre' / 'bin' / 'java', Path('/usr/bin/java'))
                                           if p.exists()), None) or shutil.which('java')
    return jar, java


def model_folders():
    return sorted({cfg.parent for root in SCANNED for cfg in root.rglob('*.cfg') if 'red' not in cfg.relative_to(root).parts})


def invariants(cfg: Path):
    names = []
    for line in cfg.read_text().splitlines():
        m = re.match(r'\s*INVARIANTS?\s+(.*)', line)
        if m:
            names += m.group(1).split()
    return names


def tla_of(cfg: Path):
    same = cfg.with_suffix('.tla')
    if same.exists():
        return same
    found = sorted(cfg.parent.glob('*.tla'))
    return found[0] if len(found) == 1 else None


def tlc(tla: Path, cfg_text: str):
    """TLC on `tla` with a config; (holds, printed)."""
    jar, java = tools()
    with tempfile.TemporaryDirectory(prefix='red-twin-') as tmp:
        cfg = Path(tmp) / 'run.cfg'
        cfg.write_text(cfg_text)
        done = subprocess.run([java, '-XX:+UseParallelGC', '-cp', str(jar), 'tlc2.TLC', '-config', str(cfg), '-workers', '1',
                               '-metadir', str(Path(tmp) / 'meta'), tla.name], cwd=tla.parent, capture_output=True, text=True,
                              timeout=300)
    printed = done.stdout + done.stderr
    return done.returncode == 0 and 'No error has been found' in printed, printed


def only(cfg: Path, rule: str):
    """The twin's config checking `rule` alone."""
    kept = [line for line in cfg.read_text().splitlines() if not re.match(r'\s*(INVARIANTS?|PROPERTY|PROPERTIES)\b', line)]
    return '\n'.join(kept + [f'INVARIANT {rule}']) + '\n'


def problems(folder: Path):
    """What is wrong with `folder`'s red twins, one line each."""
    name = folder.relative_to(ROOT) if folder.is_relative_to(ROOT) else folder
    index = folder / 'red' / 'twins.json'
    if not index.exists():
        return [f'{name}: no red/twins.json naming a red twin for each rule']
    twins = json.loads(index.read_text())
    before = set(twins.pop('before', {}))
    named = {str(v if isinstance(v, str) else v['cfg']) for rules in twins.values() for v in rules.values()}
    mains = [c for c in sorted(folder.glob('*.cfg')) if c.name not in before and c.name not in named]
    out, runs = [], []
    for main in mains:
        tla = tla_of(main)
        if tla is None:
            out.append(f'{name}/{main.name}: no .tla of the same name and not one .tla in the folder')
            continue
        runs.append((f'{name}/{main.name}: does not hold', tla, main.read_text(), True))
        mine = twins.get(main.name, {})
        for rule in invariants(main):
            twin = mine.get(rule)
            if twin is None:
                out.append(f'{name}/{main.name}: {rule} has no red twin in red/twins.json')
                continue
            ttla, tcfg = (tla, twin) if isinstance(twin, str) else (folder / twin['tla'], twin['cfg'])
            if not (folder / tcfg).exists():
                out.append(f'{name}/{main.name}: {rule} twin {tcfg} does not exist')
                continue
            runs.append((f'{name}/{main.name}: {rule} holds on its red twin {tcfg}, so nothing shows it can fail', ttla,
                         only(folder / tcfg, rule), False))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda r: tlc(r[1], r[2]), runs))
    for (why, _, _, want_hold), (held, printed) in zip(runs, results):
        rule_broke = not want_hold and re.search(r'Invariant \w+ is violated', printed)
        if want_hold and not held:
            out.append(f'{why}\n{printed[-1500:]}')
        if not want_hold and not rule_broke:
            out.append(why + ('' if held else f'\n{printed[-1500:]}'))
    return out


def tlc_here():
    jar, java = tools()
    return jar.exists() and bool(java)


@unittest.skipUnless(tlc_here(), 'TLC is not installed on this machine (Java and ~/.dsh/tools/tla2tools.jar)')
class RedTwins(unittest.TestCase):
    def test_every_rule_of_every_model_has_a_red_twin_that_breaks_it(self):
        folders = model_folders()
        self.assertGreaterEqual(len(folders), 5, folders)
        found = [p for folder in folders for p in problems(folder)]
        self.assertEqual(found, [], '\n'.join(found))

    def test_a_rule_on_a_capped_counter_is_caught(self):
        # #717's Clicks before 087f38e: carried was capped at 1, so AnswerCarriedOutOnce held whatever the code did
        found = problems(FIXTURE / 'capped-counter')
        self.assertEqual(len(found), 1, found)
        self.assertIn('AnswerCarriedOutOnce holds on its red twin', found[0])

    def test_a_rule_without_a_twin_is_named(self):
        found = problems(FIXTURE / 'no-twin')
        self.assertEqual(found, ['tests/fixtures/red-twins/no-twin/Clicks.cfg: HandledMeansCarriedOut has no red twin in red/twins.json'])


if __name__ == '__main__':
    unittest.main()
