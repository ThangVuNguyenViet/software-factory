"""Replay benchmarks (#661, after Warp's benchmarks; docs/research/warp-factories.md section 3). Plain code around one model call per case.

The suite (benchmarks/replay.jsonl) holds fixed past decisions the factory made with a model, each with its right answer:
  - route: an idea GOD (in its chat, with the SOUL) or the intake check routed to an open design session or to a new one. The right
    answer is the owner's redirect when he made one, else the decision (dispatch replay-routes reads it the same way). The case keeps
    the facts the decision saw.
  - fold: the cheap model's fold guess (sf#686): is a new issue that names no file the same code change as an open task. The right
    answer is the owner's redirect (his reopen with `separate`) when he made one, else the guess.
  - same-cause: file-change's check whether a change repeats an open issue (sf#920). The right answer is the recorded decision.
  - ui: the cheap model's guess whether an issue changes screens. The right answer is whether the merged PR changed UI files; `pin` is
    the PR head the files were read at.
`dispatch bench freeze` adds the cases the record holds (routes.jsonl, the done tasks' artifacts) and never rewrites one.

A run builds every case's prompt, system prompt and model with the factory's own code at one pinned commit (git archive of dispatcher/
and god/ at that sha, imported in a child python), asks the model, and scores the answers. `compare` runs the commit before a change
and the change itself, and names the cases the change broke and fixed. Answers are kept by (model, system, prompt), so a case whose
prompt is the same at both commits is asked once, and a second run of the same commit asks nothing.

Run it before a change to dispatcher.yaml, a brief or the SOUL merges (WATCHED): `dispatch bench compare --task <task> --pr <n>`
records the result on the task for its PR head.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

from . import ledger, route

# what a change must touch to need a replay: the prompts, briefs and models the factory's decisions and workers run on
WATCHED = ('dispatcher.yaml', 'dispatcher/classify.py', 'dispatcher/route.py', 'dispatcher/workers.py', 'dispatcher/fold.py',
           'god/SOUL.md', 'god/SYSTEM.md', 'god/settings.json', 'sdlc/roles/*')

# runs in the child python, inside the tree of the pinned commit: the prompt, system prompt and model each case gets there
PROMPTS = r'''
import json, sys, types
from pathlib import Path
root = Path.cwd()
cases = json.load(sys.stdin)
problems = {}
try:
    from dispatcher import classify
except Exception as e:
    classify = None; problems['classify'] = f'{type(e).__name__}: {e}'
try:
    from dispatcher import route
except Exception as e:
    route = None; problems['route'] = f'{type(e).__name__}: {e}'
soul = (root / 'god' / 'SOUL.md').read_text() if (root / 'god' / 'SOUL.md').is_file() else None
try:
    s = json.loads((root / 'god' / 'settings.json').read_text())
    god_model = f"{s['defaultProvider']}/{s['defaultModel']}"
except Exception:
    god_model = None
out = []
for c in cases:
    try:
        if c['kind'] == 'route':
            title, _, body = c['idea'].partition('\n')
            prompt = route.prompt(title, body, c['facts'])
            if c.get('from', '').startswith('GOD') and soul and god_model:
                system, model = soul, god_model         # GOD routes in its chat: its SOUL and its model
            else:
                system, model = classify.SYSTEM, classify.MODEL
        elif c['kind'] == 'fold':
            prompt = route.fold_prompt_for(c) if hasattr(route, 'fold_prompt_for') else classify.fold_prompt(
                types.SimpleNamespace(number=int(c['from'].rsplit('#', 1)[1]), title=c['idea'].partition('\n')[0], body=c['idea'].partition('\n')[2]),
                [types.SimpleNamespace(**f) for f in c['facts']])
            system, model = classify.SYSTEM, classify.MODEL
        elif c['kind'] == 'same-cause':
            prompt = route.same_cause_prompt_for(c)
            system, model = classify.SYSTEM, classify.MODEL
        elif c['kind'] == 'ui':
            prompt = classify.ui_prompt(types.SimpleNamespace(repo=c['repo'], title=c['title'], body=c['body']))
            system, model = classify.SYSTEM, classify.MODEL
        else:
            raise ValueError(f"unknown kind {c['kind']}")
        out.append({'id': c['id'], 'prompt': prompt, 'system': system, 'model': model})
    except Exception as e:
        out.append({'id': c['id'], 'error': problems.get('route' if c['kind'] in ('route', 'fold', 'same-cause') else 'classify') or f'{type(e).__name__}: {e}'})
print(json.dumps(out))
'''


class BenchError(RuntimeError):
    pass


def watched(files) -> list:
    return [f for f in files if any(fnmatch.fnmatch(f, g) for g in WATCHED)]


def load(suite: Path) -> list:
    try:
        return [json.loads(x) for x in Path(suite).read_text().splitlines() if x.strip()]
    except OSError:
        return []


def _git(factory: Path, *args, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', str(factory), *args], capture_output=True, check=False, **kw)


def resolve(factory: Path, ref: str) -> str:
    done = _git(factory, 'rev-parse', '--verify', f'{ref}^{{commit}}', text=True)
    if done.returncode != 0:
        raise BenchError(f'{ref} is not a commit in {factory}: {done.stderr.strip()}')
    return done.stdout.strip()


def tree(state: Path, factory: Path, sha: str) -> Path:
    """dispatcher/ and god/ as they were at the commit (kept under <state>/bench/trees/<sha>); never a worktree."""
    dest = Path(state) / 'bench' / 'trees' / sha
    if dest.is_dir():
        return dest
    paths = [p for p in ('dispatcher', 'god') if _git(factory, 'cat-file', '-e', f'{sha}:{p}').returncode == 0]
    if 'dispatcher' not in paths:
        raise BenchError(f'{sha[:10]} has no dispatcher/')
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=dest.parent))
    archive = _git(factory, 'archive', '--format=tar', sha, *paths)
    if archive.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        raise BenchError(f'git archive {sha[:10]} failed: {archive.stderr.decode(errors="replace").strip()}')
    try:
        subprocess.run(['tar', '-x', '-C', str(tmp)], input=archive.stdout, check=True, capture_output=True)
        tmp.rename(dest)
    except (subprocess.CalledProcessError, OSError) as err:
        shutil.rmtree(tmp, ignore_errors=True)
        if not dest.is_dir():           # another run built the same commit meanwhile: use its tree
            raise BenchError(f'unpacking {sha[:10]} failed: {err}') from err
    return dest


def prompts(where: Path, cases: list) -> dict:
    try:
        done = subprocess.run([sys.executable, '-c', PROMPTS], cwd=where, input=json.dumps(cases), capture_output=True, text=True,
                              check=False, timeout=300)
    except subprocess.TimeoutExpired as err:
        raise BenchError(f'building the prompts at {where.name[:10]} took over 300 s') from err
    if done.returncode != 0:
        raise BenchError(f'building the prompts at {where.name[:10]} failed: {done.stderr.strip()[-500:]}')
    return {p['id']: p for p in json.loads(done.stdout)}


def _key(p: dict) -> str:
    return hashlib.sha256('\0'.join((p['model'], p['system'], p['prompt'])).encode()).hexdigest()


def _answers_path(state: Path) -> Path:
    return Path(state) / 'bench' / 'answers.jsonl'


def _answers(state: Path) -> dict:
    out = {}
    try:
        for line in _answers_path(state).read_text().splitlines():
            row = json.loads(line)
            out[row['key']] = row['answer']
    except (OSError, ValueError, KeyError):
        pass
    return out


def score(case: dict, answer: Optional[dict]) -> tuple:
    """(what the model said, right or not), against the case's right answer."""
    answer = answer or {}
    if case['kind'] in ('route', 'fold', 'same-cause'):
        got = str(answer.get({'route': 'to', 'fold': 'task'}.get(case['kind'], 'issue')) or 'new').lstrip('#')
        return got, got == str(case['expected'])
    got = answer.get('ui') is True
    return got, got == bool(case['expected'])


def _run(state: Path, cases: list, factory: Path, ref: str, ask: Callable, cache: dict) -> dict:
    sha = resolve(factory, ref)
    built = prompts(tree(state, factory, sha), cases)
    results, skipped, calls = {}, [], 0
    for case in cases:
        p = built.get(case['id']) or {'error': 'no prompt'}
        if p.get('error'):
            skipped.append({'id': case['id'], 'why': p['error']})
            continue
        key = _key(p)
        if key not in cache:
            answer = ask(case['kind'], p['model'], p['system'], p['prompt'])
            calls += 1
            if answer is not None:
                cache[key] = answer
                _answers_path(state).parent.mkdir(parents=True, exist_ok=True)
                with _answers_path(state).open('a') as f:
                    f.write(json.dumps({'key': key, 'kind': case['kind'], 'sha': sha, 'answer': answer}) + '\n')
        if cache.get(key) is None:      # no answer (a timeout, no JSON): neither right nor wrong
            skipped.append({'id': case['id'], 'why': 'the model gave no answer'})
            continue
        got, right = score(case, cache.get(key))
        results[case['id']] = {'got': got, 'right': right, 'key': key}
    kinds = {}
    for case in cases:
        if case['id'] in results:
            k = kinds.setdefault(case['kind'], {'cases': 0, 'right': 0})
            k['cases'] += 1
            k['right'] += results[case['id']]['right']
    return {'sha': sha, 'cases': len(results), 'right': sum(r['right'] for r in results.values()), 'kinds': kinds,
            'misses': [{'id': c['id'], 'expected': c['expected'], 'got': results[c['id']]['got']} for c in cases
                       if c['id'] in results and not results[c['id']]['right']],
            'skipped': skipped, 'model_calls': calls, 'results': results}


def run(state: Path, suite: Path, factory: Path, ref: str, ask: Callable) -> dict:
    got = _run(state, load(suite), factory, ref, ask, _answers(state))
    got.pop('results')
    return got


def compare(state: Path, suite: Path, factory: Path, base: str, head: str, ask: Callable) -> dict:
    cases = load(suite)
    cache = _answers(state)
    b = _run(state, cases, factory, base, ask, cache)
    h = _run(state, cases, factory, head, ask, cache)
    both = [c for c in cases if c['id'] in b['results'] and c['id'] in h['results']]
    line = lambda c: {'id': c['id'], 'kind': c['kind'], 'expected': c['expected'], 'base': b['results'][c['id']]['got'],
                      'head': h['results'][c['id']]['got']}
    out = {'cases': len(both),
           'changed_prompts': sum(b['results'][c['id']]['key'] != h['results'][c['id']]['key'] for c in both),
           'regressions': [line(c) for c in both if b['results'][c['id']]['right'] and not h['results'][c['id']]['right']],
           'fixed': [line(c) for c in both if h['results'][c['id']]['right'] and not b['results'][c['id']]['right']]}
    for name, r in (('base', b), ('head', h)):
        out[name] = {k: r[k] for k in ('sha', 'cases', 'right', 'kinds', 'skipped', 'model_calls')}
    return out


def summary(got: dict) -> str:
    """One line for the task's artifacts, the state comment and the review page."""
    b, h, n = got['base'], got['head'], got['cases']
    return (f'replay {n} cases: {b["sha"][:8]} {b["right"]}/{b["cases"]} -> {h["sha"][:8]} {h["right"]}/{h["cases"]}; '
            f'{len(got["regressions"])} worse, {len(got["fixed"])} better, {got["changed_prompts"]} prompts changed')


def freeze(state: Path, suite: Path, repos, done_tasks=None) -> int:
    """Add to the suite the decisions the record holds and the suite lacks; returns how many were added. done_tasks: the closed done
    tasks to read ui cases from (default: read from GitHub for each repo)."""
    repos = set(repos or ())
    known = {c['id'] for c in load(suite)}
    rows = route.load(state, folds=True)
    fixed = {r['redirect_of']: r['to'] for r in rows if r.get('redirect_of')}
    new = []
    for r in rows:
        if r.get('redirect_of') or r.get('facts') is None or r['id'] in known or (repos and r['repo'] not in repos):
            continue
        new.append({'id': r['id'], 'kind': r.get('kind') or 'route', 'repo': r['repo'], 'from': r.get('from', ''), 'idea': r['idea'], 'facts': r['facts'],
                    'expected': str(fixed.get(r['id'], r['to'])).lstrip('#'), 'at': r.get('at'),
                    'source': 'routes.jsonl' + (' (owner redirect)' if r['id'] in fixed else '')})
    for t in (done_tasks if done_tasks is not None else _done_tasks(sorted(repos))):
        a = t.artifacts
        cid = f'ui:{t.id}'
        if cid in known or 'ui-guess' not in a or 'ui-files' not in a or str(a.get('ui-guess-why', '')).endswith('(code)'):
            continue            # no model guess (code decided), or the PR's files were never read
        new.append({'id': cid, 'kind': 'ui', 'repo': t.repo, 'title': t.title, 'body': t.body, 'expected': bool(a['ui-files']),
                    'pr': a.get('pr'), 'pin': a.get('test-evidence'), 'source': 'the merged PR\'s files'})
    if new:
        Path(suite).parent.mkdir(parents=True, exist_ok=True)
        with Path(suite).open('a') as f:
            for c in new:
                f.write(json.dumps(c) + '\n')
    else:
        Path(suite).touch()
    return len(new)


def _done_tasks(repos) -> list:
    out = []
    for repo in repos:
        try:
            got = json.loads(ledger.gh('issue', 'list', '-R', repo, '--state', 'closed', '--label', 'step:done', '--limit', '200',
                                       '--json', ledger.FIELDS) or '[]')
        except (ledger.GhError, ValueError):
            continue
        for issue in got:
            t = ledger.parse_task(repo, issue)
            if t is not None and t.step == 'done':
                out.append(t)
    return out
