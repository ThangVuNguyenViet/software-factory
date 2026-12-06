# Red check runs each test where it lives (sf#657)

The red check (`bin/dispatch test-evidence`, `dispatcher/redcheck.py`, ADR 0029) runs every test a PR names in its Red section at the commit that added it and at the head. On carehub PR #1192 it sent the implementor back for failures that were the check's own: it ran a nested package's tests from the repository root, and it could not find a test whose name has an apostrophe. This doc is the spec for the fix. Visual: the proposed flow (`docs/red-check-nested-packages-visual.html`); Today: the current flow with the broken parts marked.

Status: approved. The owner accepted every recommendation on the grill page (6 Dec 2026, 16:23 UTC, session `20261206-142619`): q1 A, q2 A, q3 A, and "Approve spec" on q4.

## Terms

- **Package folder**: the nearest folder at or above a test file, inside the repository, that holds the file its language's runner reads: `package.json` (JS/TS), `pubspec.yaml` (Dart), `pyproject.toml`, `setup.cfg`, `pytest.ini` or `tox.ini` (Python). The repository root when none is found. _Avoid_: workspace, project (both mean other things here).
- **Red evidence**: unchanged (GLOSSARY.md).
- **Not checked**: a slice whose red could not be run because the check's own setup was missing (the test runner itself is not installed in the package folder). _Avoid_: skipped, passed.

## Why

Issue #657, from worker ctx_c0348504319a on carehub PR #1192 (#1190): "test-evidence cannot check a Red test in a nested package: it runs vitest/node from the repo root and links only the root node_modules, so carehub's services/carehub-inbox tests fail at the red commit with ERR_MODULE_NOT_FOUND 'vitest' instead of their assertion." And: "adding_commit's git -S pickaxe searches the test name as shown, so a name with an apostrophe written as \' in the source is never found."

## Verified facts (6 Dec, reproduced)

- Running `redcheck.check` on carehub PR #1192 (base 1c5ea46, head 9003cba) gives four problems. Three tests ran as `node --test services/carehub-inbox/test/....test.ts` from the copy's root (carehub has no root `package.json`, so `runner_for` fell back to `node --test`) and failed with `Cannot find package 'vitest'`, which `WRONG_REASON` reads as "fails for a missing import"; the message tells the implementor to "give the behaviour a stub", which he cannot act on.
- The fourth, `lets each tenant read and switch a connector's reads for its own shops only`, is written `connector\'s` in the source (tenant-scope.test.ts line 101), so `git log -S"connector's"` finds no commit and the check says the PR did not add it.
- `services/carehub-inbox` has its own `package.json` (vitest 3.2.4, `"test": "vitest run"`), `vitest.config.ts` and `node_modules`; `materialize` links only the root's `node_modules`, `.venv` and `.dart_tool`.

## Decisions

1. **Where each test runs** (q1). Owner accepted A: from its package folder, for JS/TS, Dart and Python alike. The runner is read from that folder's manifest (vitest when its `package.json` names it, else `node --test`; `flutter test` when its `pubspec.yaml` has `sdk: flutter`; pytest when the test file imports it), the test path is given relative to that folder, and the copy links that folder's `node_modules`, `.venv` and `.dart_tool` from the live checkout as well as the root's. Rejected: a per-repo list of package folders in `ship.json` (one more setting to keep in step with the tree); JS only (Dart and Python monorepos hit the same wall).
2. **Finding a test whose name has a quote** (q2). Owner accepted A: search the name as shown, then its source-escaped forms (`'` as `\'`, `"` as `\"`, `` ` `` as `` \` ``), and take the earliest commit any of them finds. Rejected: asking implementors to copy the escapes into the PR body (the Red section is for people).
3. **When the check's own runner is missing** (q3). Owner accepted A: the slice is marked **not checked** with the reason ("vitest is not installed in services/carehub-inbox"), listed in the check's notes, shown on the review page's Red panel and given to the critic; it is not a problem and does not send the PR back. A test that fails on a missing import of the code under test is still a problem, as today. Rejected: keep it a problem (sends the implementor back for something only the factory can fix); stop the task and file a factory bug (stalls a good PR on a setup gap).

## Interfaces and seams

```python
# dispatcher/redcheck.py
MANIFESTS = {'js': ('package.json',), 'dart': ('pubspec.yaml',), 'py': ('pyproject.toml', 'setup.cfg', 'pytest.ini', 'tox.ini')}

def package_folder(root: Path, file: str) -> Path:
    """The nearest folder at or above `file`, inside `root`, holding its language's manifest; `root` when none."""

def runner_for(root: Path, test: str) -> Optional[tuple[list, Path]]:
    """(argv, cwd): the command that runs one test and the folder it runs from; paths in argv are relative to cwd."""

def materialize(repo: str, sha: str, into: Path, packages: Iterable[str] = ()) -> Path:
    """The tree at `sha`; node_modules, .venv and .dart_tool linked in at the root and at each package folder (repo-relative)."""

def adding_commit(repo, base, head, file, name) -> Optional[str]:
    """Earliest commit of base..head that brings the name, or one of its source-escaped forms, into the file."""

RUNNER_MISSING = re.compile(r"Cannot find package '(vitest|jest|@playwright/test)'|No module named '?pytest|Could not find package \"test\"|command not found", re.I)
# Result.slices[i]['red'] = 'not checked: <why>' when RUNNER_MISSING matches; the reason goes to Result.notes, not Result.problems.
```

`check()` keeps its signature; `testevidence.gather` and `bin/dispatch test-evidence` are unchanged. `mutation.py` calls `redcheck.sh` only and is untouched.

## Test plan

Tests in `tests/test_red_check.py`, on real git repos built in a temp folder as the existing tests do:

- A JS repo with no root `package.json` and a package in `pkg/a` whose `package.json` names vitest: the runner is `npx vitest run test/x.test.ts -t <leaf>` with cwd `<copy>/pkg/a` (assert argv and cwd through the injected `run`).
- The copy links `pkg/a/node_modules` from the live checkout when it exists.
- A Python test under a folder with its own `pyproject.toml` runs from that folder.
- A test named `it('reads a connector\'s data')`, named in the body as `a connector's data`, is found at the commit that added it.
- An output with `Cannot find package 'vitest'` gives a `not checked` slice and a note, no problem; an output with `Cannot find module '../src/x.js'` is still a problem.
- The existing tests keep passing (single-package repos unchanged).

## Verification

No formal model: this is a path lookup and a string search, with no state machine or retries; a bug costs one wrong red verdict, caught by the critic. User-level verification run: rerun `bin/dispatch test-evidence Braise-Lab/carehub#1190 --pr 1192 --repo-dir ~/Workspace/carehub` (or `redcheck.check` on base 1c5ea46, head 9003cba) after the change: all four Red tests must fail on their assertions at 439102add, pass at the head, and the problem list must be empty. The review page shows that run's `red.json`.

## Size

Small: one file of code (`dispatcher/redcheck.py`) and its test file, built as one ticket (this issue). No `/to-tickets` breakdown.

## Out of scope

- Dependencies installed for the head while the red commit's lockfile differs (the check links what the live checkout has, as today).
- Jest, Mocha, Playwright and Go runners (only vitest, node --test, pytest/unittest and dart/flutter test, as today).
- Installing anything into a product repo.

## Risks

- A package folder whose `node_modules` was never installed in the live checkout gives "not checked", not a red; the review page shows it, so the critic and the owner see the gap.
- Escaped forms could, in theory, match a different test with the same words; the search is limited to the named file, so this needs two tests with the same name in one file.
