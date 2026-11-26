"""The screens of a UI PR's review page, cheap by default (owner D-2, 2026-11-26): the UI reviewer captures the AFTER image of each
screen the PR changes; code shrinks it and commits it in the repository; the BEFORE is the image of that screen committed by the last
merged PR. `scripts/ship/capture-pairs.mjs` (a server, a temporary checkout and a headless Chrome) runs only as the fallback, when a
screen has no committed before or the reviewer captured no after.

    prepare(repo, base, scratch, folder, globs) -> report
        UI PRs only (a changed path under ship.json ui.globs, the same rule as `matt-ticket kind`); a PR that is not UI gets no screens.
        Each $PANE_SCRATCH_DIR/screens/<pair>.png the reviewer wrote is an after; the before is <store>/<pair>.png at `base`. A pair
        with no committed before, or a screens.yaml with no after, runs capture-pairs once. Every after is shrunk; it is committed only
        when it differs from its before (changed screens only). Writes folder/pairs/<pair>-before.png and -after.png for the page and
        returns {'pairs', 'committed': {pair: bytes}, 'fallback': bool, 'why'}.

The store is ship.json `ui.screens`, else `<ui.research>/screens`, else docs/research/ui/screens. Shrinking: at most 1024 px wide, 128
colours, PNG8, no metadata (measured on CareHub screens: 20 to 60 KB each, from 60 to 170 KB). Code, no model call; needs ImageMagick
for the shrink and the compare. The module parses on Python 3.9.
"""

import json
import subprocess
import tempfile
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'libexec'))
import carry
import review_assets

WIDTH = 1024
COLOURS = 128
FUZZ = '2%'  # the rounding of font and image rendering between two captures of the same screen
DEFAULT_STORE = 'docs/research/ui/screens'


def git(repo, *args, data=False):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, check=False)
    if done.returncode != 0:
        return None
    return done.stdout if data else done.stdout.decode().strip()


def ship_ui(repo):
    try:
        return json.loads((Path(repo) / 'ship.json').read_text()).get('ui') or {}
    except (OSError, ValueError):
        return {}


def store(repo):
    ui = ship_ui(repo)
    if ui.get('screens'):
        return ui['screens'].rstrip('/')
    if ui.get('research'):
        return ui['research'].rstrip('/') + '/screens'
    return DEFAULT_STORE


def is_ui(changed, globs):
    """The one rule for a UI PR: a changed path under ship.json ui.globs. A repo with none has no UI PRs."""
    return bool(globs) and any(carry.ui_path(path, globs) for path in changed)


def shrink(source, dest):
    """The image as committed: at most WIDTH wide, COLOURS colours, PNG8, no metadata. Returns its size in bytes."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ['magick', str(source), '-strip', '-resize', f'{WIDTH}x>', '-colors', str(COLOURS), '-define', 'png:compression-level=9', f'PNG8:{dest}'],
        check=True, capture_output=True,
    )  # fmt: skip
    return dest.stat().st_size


def same(a, b):
    """True when two images show the same pixels, give or take rendering noise. The before is brought to the after's size first (an
    older before may be wider), and an image ImageMagick cannot compare counts as changed."""
    size = subprocess.run(['magick', 'identify', '-format', '%wx%h', str(b)], capture_output=True, text=True).stdout.strip()
    if not size:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        sized = [Path(tmp) / 'a.png', Path(tmp) / 'b.png']
        for source, out in zip((a, b), sized):
            subprocess.run(
                ['magick', str(source), '-resize', f'{size}!', '-colorspace', 'sRGB', '-type', 'TrueColor', f'PNG24:{out}'],
                capture_output=True,
            )
        done = subprocess.run(
            ['magick', 'compare', '-fuzz', FUZZ, '-metric', 'AE', *map(str, sized), 'null:'], capture_output=True, text=True
        )
    try:
        return done.returncode in (0, 1) and float((done.stderr or done.stdout).split()[0]) == 0
    except (ValueError, IndexError):
        return False


def committed_before(repo, base, pair):
    """The committed image of `pair` at `base` (the last merged PR's after), as bytes, or None."""
    return git(repo, 'show', f'{base}:{store(repo)}/{pair}.png', data=True) if base else None


def prepare(repo, base, scratch, folder, globs, changed, capture=review_assets.capture):
    repo, scratch, folder = Path(repo), Path(scratch), Path(folder)
    report = {'pairs': [], 'committed': {}, 'fallback': False, 'why': ''}
    if not is_ui(changed, globs):
        report['why'] = 'not a UI PR: no screens'
        return report
    shots = folder / 'pairs'
    shots.mkdir(parents=True, exist_ok=True)
    afters = {p.stem: p for p in sorted((scratch / 'screens').glob('*.png'))} if (scratch / 'screens').is_dir() else {}
    befores = {pair: committed_before(repo, base, pair) for pair in afters}
    missing = [pair for pair, data in befores.items() if data is None]
    screens_yaml = scratch / 'screens.yaml'
    if missing or (not afters and screens_yaml.is_file()):
        report['fallback'] = True
        report['why'] = f'no committed before for {", ".join(missing)}' if missing else 'the reviewer captured no after'
        ok, said = capture(repo, screens_yaml, folder, base) if screens_yaml.is_file() else (False, 'no screens.yaml to capture')
        if not ok:
            report['why'] += f'; capture-pairs: {said}'
        for after in sorted(shots.glob('*-after.png')):
            afters.setdefault(after.name[: -len('-after.png')], after)
    target = repo / store(repo)
    for pair, after in sorted(afters.items()):
        small = shots / f'{pair}-after.png'
        tmp = small.with_name(f'{pair}-shrunk.png')
        shrink(after, tmp)
        tmp.replace(small)
        before = shots / f'{pair}-before.png'
        if befores.get(pair) is not None:
            before.write_bytes(befores[pair])
        if before.is_file() and same(before, small):
            continue  # unchanged screen: nothing committed
        (target / f'{pair}.png').parent.mkdir(parents=True, exist_ok=True)
        (target / f'{pair}.png').write_bytes(small.read_bytes())
        report['committed'][pair] = small.stat().st_size
    report['pairs'] = sorted(
        p.name[: -len('-after.png')] for p in shots.glob('*-after.png') if (shots / p.name.replace('-after', '-before')).is_file()
    )
    if report['committed']:
        paths = [f'{store(repo)}/{pair}.png' for pair in report['committed']]
        git(repo, 'add', '--', *paths)
        total = sum(report['committed'].values())
        message = f'screens: {len(paths)} changed screen(s), {total // 1024} KB, for the review page'
        committed = subprocess.run(
            ['git', '-C', str(repo), 'commit', '-q', '-m', message, '--', *paths], capture_output=True, text=True, check=False
        )
        if committed.returncode != 0:
            report['why'] += f'; the screens were not committed: {committed.stderr.strip()[-300:]}'
            report['committed'] = {}
    return report


def size_line(report):
    """How much the run adds to the repository, per screen and in all."""
    if not report['committed']:
        return 'adds no image to the repository'
    each = ', '.join(f'{pair} {size // 1024} KB' for pair, size in sorted(report['committed'].items()))
    return f'adds {sum(report["committed"].values()) // 1024} KB to the repository ({each})'
