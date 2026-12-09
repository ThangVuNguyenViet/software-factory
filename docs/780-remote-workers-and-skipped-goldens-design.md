# sf#780: remote workers read GOD's wiki, placement refuses a machine missing GOD's tools, skipped goldens fail

Design doc and spec for ThangVuNguyenViet/software-factory#780 (leftovers of #759, folded into #697 and not built there). Grilled on 7 Dec 2026 in two rounds; every recommendation was accepted except Q3, where the owner picked platform-free goldens (C) over per-platform goldens (A). Decisions are recorded in [ADR 0047](adr/0047-remote-workers-get-gods-wiki-and-placement-refuses-a-machine-missing-gods-tools.md). The proposed flow is drawn in [780-remote-workers-and-skipped-goldens-visual.html](780-remote-workers-and-skipped-goldens-visual.html).

Size: **large** (four tickets in two repositories: three in software-factory, one in Braise-Lab/paino). Each ticket is small on its own; the breakdown is at the end.

## Terms

- **GOD path**: a file under `~/.orca/bots/god/` that a brief, a role file or a script tells a worker to use (`bin/review-gate.mjs`, `templates/`, `wiki/`). _Avoid_: Mac path, GOD home file.
- **Remote worker**: a worker placed on a machine other than the Mac (brother-vm, my-pc). _Avoid_: VM worker, server worker.
- **Wiki copy**: the read-only copy of GOD's wiki that housekeeping syncs to the same path on every other machine. _Avoid_: wiki mirror, synced wiki.
- **Post-red skip**: a `skip`, `only` or `xfail` added to a test in a commit after the PR's red commit. _Avoid_: loosened test.
- **Golden bricks**: flutter_test_goldens' test font that draws every text glyph as a box, so a golden checks layout and not font rendering. _Avoid_: Ahem, block font.

## Why

From the retro of Braise-Lab/paino#173 (#759): "workers placed on brother-vm run without the Mac-only pieces the flow depends on: review-gate.mjs (critic manifest could not be verified on paino#173/PR #180, verify ran later on the Mac) and the owner-preferences wiki (unreadable from brother-vm)". And for paino, "a mistake class that recurs: test loosened after the red commit (fingertip_on_key_test b7fe368 skips off-key frames) and platform-only goldens that silently skip". #697 (PR #781) installs GOD's worker tools on every machine and has the doctor name every missing GOD path, but left out (#780): "(1) a worker brief on another machine carries a read-only copy of GOD's wiki/owner-preferences.md (brother-vm cannot read the Mac's wiki); (2) placement refuses a machine whose sf-install GOD-path check is red (dispatcher preflight in place); (3) paino: a CI rule fails when a golden test skips for lack of a platform folder, and the critic's Tests rubric flags a post-red edit that adds skips."

This design session itself ran on brother-vm and got a brief naming `/Users/vietthangvunguyen/.orca/bots/god/wiki/owner-preferences.md`, which did not exist there.

## Locked decisions

### Q1. A remote worker reads a read-only wiki copy at the same path

| Option | UX | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Housekeeping syncs the wiki read-only to the same path; brief names `~` paths** | good | good | mixed | good |
| B. The brief carries the pages' text inline | mixed | good | mixed | poor |
| C. Copy the pages at placement over ssh | good | mixed | mixed | mixed |

**A** (owner accepted). The brief is identical wherever the worker lands, and the copy rides the sync that already carries `~/AGENTS.md` and the skills. Its weak axis is risk: the copy can be up to 10 minutes behind, and a remote edit would be lost; read-only files and `god-wiki` refusing to write a read-only page cover the second. B lost because the wiki only grows (the nightly dream adds claims); C because it adds a second copy path beside the sync.

### Q2. Placement refuses a machine only for a missing GOD path or differing worker tools

| Option | UX | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Only missing GOD paths and GOD's worker tools differing from god/worker** | good | good | good | good |
| B. Any sf-install red line | poor | mixed | mixed | good |
| C. Per role, only the paths that role's brief names | good | good | mixed | good |

**A** (owner accepted). These are what failed on paino#173 and what a worker reads. B lost: an old checkout or a hook would hold work for nothing. C lost: every role reads the same tools through AGENTS.md, so a per-role table buys little.

### Q3. paino: one platform-free set of goldens with golden bricks; no real text fonts

| Option | UX | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| A. No skip; record goldens per platform; a missing folder fails | mixed | good | good | mixed |
| B. A Linux GitHub Actions job fails on skips; local runs keep skipping | good | mixed | mixed | mixed |
| **C. One platform-free set (text as bricks), no platform folders** | good | mixed | mixed | good |

**C** (owner's pick; A was recommended). Owner, 7 Dec 2026: "I believe in the https://pub.dev/packages/flutter_test_goldens package there is a golden brick fonts that's better than the alchemist one. also having real font loaded was against best practices for golden, so let's remove those part as well". The cause of the silent skip (a platform folder that can be missing) is gone, and goldens stop depending on font rendering. A lost: every change to the hand's look would need a recording run on both the Mac and Linux. B lost: paino has no test CI and the runner's rendering may differ from brother-vm's. C's weak axis is correctness: text drawn as boxes no longer checks real glyphs, which is accepted (best practice) for text; Q5 keeps the glyphs that are the picture.

## Routine choices

- **Q4 (A).** `bin/dispatch test-evidence` flags a test that gains `skip`, `only` or `xfail` in a commit after its red commit, naming that commit; the critic's Tests rubric (Bent to pass) names the flag. A flag, never a hard problem: legitimate skips exist (paino's accuracy tests skip benchmark pieces not fetched). B (hard fail) would send those back; C (rubric text only) adds nothing the rubric does not already say.
- **Q5 (A).** Only the text fonts (Sora, Plus Jakarta Sans) become golden bricks. Material Icons and Bravura stay real glyphs: Bravura's glyphs are the notes and clefs a score golden exists to check.
- **Q6 (A).** One set of goldens, re-recorded once with bricks, compared with a small pixel tolerance per test file, starting at the measured Mac-to-Linux difference; the measured number is written in the test.
- **Q7 (B).** `tools/test_all.sh` fails when any golden test reports skipped, naming it, so a skip is caught on PRs that have no critic.

## Verified facts

- `dispatcher/feedback.py` `pointers(repo)` resolves `~/.orca/bots/god/wiki` on the Mac with `expanduser` and writes the absolute Mac path into every brief (grill, prototype, build, verifier, retro), for every machine.
- `dispatcher/sync.py` rsyncs every `dispatcher.yaml` `sync:` path from the Mac to every other machine each housekeeping round (every 10 minutes); today `~/AGENTS.md` and `~/.agents/skills`.
- `dispatcher/place.py` opens a machine on ssh reach, the spawn gate (RAM, CPU, disk) and an optional worker cap; nothing about tools. Placement keeps no state for a held task.
- `dispatcher/install.py` `check_all` and `run` run `sf-install --check` over ssh on every machine each housekeeping round; the lines are printed and shown by the doctor, never kept.
- PR #781 (#697, open on 7 Dec 2026) adds to `sf-install --check`: `drift: GOD's worker tools: differ from god/worker: ...`, `drift: GOD path ~/.orca/bots/god/<path>: missing (named in <file>)`, and `drift: software-factory: N commits behind origin/main`; it exempts `wiki` ("only where GOD's chat lives").
- `dispatcher/redcheck.py` `check` finds each Red-section test's adding commit (`adding_commit`); `dispatcher/testrules.py` `scan` writes the static flags the critic reads.
- paino (origin/main b5d42af) has no CI that runs tests; `tools/test_all.sh` is the full run. `paino_flutter/test/ui/guide_hand_goldens_test.dart` looks for `goldens/guide_hand/<platform>/` and skips when missing; only `linux/` is recorded. `paino_flutter/test/support/test_fonts.dart` loads Sora, Plus Jakarta Sans and Material Icons (and more) for the app goldens; `packages/paino_engraving/test/paino_engraving_golden_test.dart` loads Bravura. 13 golden PNGs are committed.
- brother-vm's OOM killer took this session's grill page server down twice on 7 Dec 2026 (journalctl, 04:36Z); not in scope here.

## Interfaces and seams

### T1, wiki copy (software-factory; #697 is merged, so no blocker)

```yaml
# dispatcher.yaml
sync:
  - ~/AGENTS.md
  - ~/.agents/skills
  - ~/.orca/bots/god/wiki        # sf#780: the wiki copy, read-only on every other machine
```

```python
# dispatcher/sync.py
READ_ONLY = ('~/.orca/bots/god/wiki',)       # synced with --chmod=Da-w,Fa-w: a copy is never edited there
def _argv(machine: str, path: str, dry_run: bool, itemize: bool) -> list: ...   # adds --chmod for READ_ONLY paths

# dispatcher/feedback.py
WIKI_SHOWN = '~/.orca/bots/god/wiki'          # what the brief names: resolves on whichever machine the worker runs
def pointers(repo: str, wiki: Optional[Path] = None) -> str: ...   # checks existence in the Mac's wiki, names '~/...' paths

# libexec/god_wiki.py: add / supersede on a page that is not writable exit 1 with
#   "this is GOD's wiki copy (read-only); the wiki is written on the Mac"
# dispatcher/install.py (after #697): the GOD-path check stops exempting wiki/, so a machine without the copy is red
```

### T2, placement refuses a red machine (software-factory, blocked by #697)

```python
# dispatcher/install.py
REFUSES = ('drift: GOD path ', "drift: GOD's worker tools")   # the only kinds of line that close a machine (Q2 A)
def keep(state: Path, machine: str, lines: List[str], now: float = None) -> None: ...  # <state>/state/install-check.json
def refusing(state: Path, machine: str, now: float = None) -> List[str]: ...           # REFUSES lines from the last check;
                                                                                        # [] when none is kept or it is older than 1 h
# run(): after the fix attempt, keep() what is still drift on that machine (green: keep [])

# dispatcher/place.py, read(): a machine with refusing() lines is closed
Capacity(False, running, max_workers, f'HOLD target={name} GOD tools: {lines[0]}')
```

A machine with no kept result, or one older than an hour (housekeeping stopped), is not refused: placement fails open and the doctor shows why. A task labelled `on:<machine>` whose machine is refused holds, as for any closed machine; nothing re-routes it.

### T3, post-red skip flag (software-factory)

```python
# dispatcher/testrules.py
SKIP_ADDED = re.compile(r'\bskip:\s*(?!null\b|false\b)|\b(test|it|describe|group|testWidgets)\.(skip|only)\(|@pytest\.mark\.(skip|skipif|xfail)|'
                        r'@unittest\.skip|\.skipTest\(|\bxit\(|\bfit\(|\bxfail\(')
def post_red_skips(repo_dir: str, slices: list, head: str) -> list: ...
    # for each Red-section slice {file, commit}: lines matching SKIP_ADDED added to that file in commit..head;
    # finding('post-red-skip', file, line, f'{commit_after[:9]} adds {text} after the red commit {red[:9]}')

# dispatcher/testevidence.py gather(): rules.flags += testrules.post_red_skips(repo_dir, red.slices, head)
# sdlc/roles/review.md, Bent to pass: "... (test-evidence flags a skip added after the red commit as post-red-skip)"
```

### T4, paino platform-free goldens (Braise-Lab/paino)

```dart
// paino_flutter/test/support/test_fonts.dart: no Sora / Plus Jakarta Sans loading; golden bricks from flutter_test_goldens
//   for text; Material Icons still loaded. packages/paino_engraving keeps Bravura.
// paino_flutter/test/ui/guide_hand_goldens_test.dart: no platform folder, no skip; goldens/guide_hand/<name>.png
// Every golden comparison: flutter_test_goldens' tolerance, the measured Mac-to-Linux difference written beside it.
```

```sh
# tools/test_all.sh: after the suites, fail when any golden test reports skipped
#   "golden test skipped: <file> <test name>: goldens never skip (sf#780); record them with --update-goldens"
```

All 13 goldens are re-recorded once with bricks (on either machine), and the run passes on both the Mac and brother-vm.

## Test plan

- **T1.** `tests/test_dispatch_feedback.py`: a brief's pointer names `~/.orca/bots/god/wiki/<page>.md`, never the Mac's home. `tests/test_dispatch_sync.py`: the wiki path is synced with the read-only chmod, the other paths are not. `tests/test_god_wiki.py`: `add` on a read-only page exits 1 and leaves it unchanged. Verification run (a user-level flow: what a remote worker reads): after one housekeeping round, on brother-vm the copy exists, is read-only, and the pointer in a brief written for brother-vm resolves there.
- **T2.** `tests/test_dispatch_place*.py` (or the existing place tests): a machine whose kept check has a GOD-path line holds; a software-factory-behind line does not; no kept result, or an hour-old one, does not; a green check after a fix opens it again; `on:<machine>` on a refused machine holds. No formal model: placement is one pure function per tick with no stored state for a held task, so there is no lifecycle to check; unit tests cover every branch.
- **T3.** `tests/test_test_evidence.py` against a real git repo: a Red-section test that gains `skip:` in a later commit is flagged with both commits; a skip present in the red commit itself is not; a Dart `.skip(9)` on a list is not; a pytest `xfail` added later is.
- **T4.** paino: `tools/test_all.sh` green on the Mac and on brother-vm with no golden test skipped (verification run on both, its output in the PR); a temporary `skip:` on one golden makes `test_all.sh` fail naming it (shown in the PR, not committed).

The time-budget rule (sf#747) does not apply: no ticket states a time budget.

## Risks

- The wiki copy is up to 10 minutes behind the Mac; a claim the dream adds just before a start is missing from that one brief.
- A tolerance hides changes smaller than itself (T4); it starts at the measured difference, not a round number.
- T2 holds every task on a red machine until housekeeping fixes it; `on:brother-vm` tasks wait. The doctor line and the HOLD line say why.
- T1 and T2 change briefs and placement: `bin/dispatch bench compare` runs on both PRs (BENCH_BRIEF).

## Deferred

None.

## Out of scope

- brother-vm running out of memory (the OOM killer took the grill page down twice during this session).
- A test CI for paino.
- Any other platform-specific behaviour in paino tests (the native LiteRT tests are macOS-only by design).

## Open threads

None.

## Tickets

1. **T1 (software-factory): remote workers read a read-only wiki copy.** #697 (its GOD-path check is where `wiki` stops being exempt) is merged. Verification run named above.
2. **T2 (software-factory): placement refuses a machine whose GOD-path or worker-tools check is red.** #697 is merged.
3. **T3 (software-factory): test-evidence flags a skip added after the red commit; the rubric names it.** No blocker.
4. **T4 (Braise-Lab/paino): one platform-free set of goldens with golden bricks; test_all.sh fails on a skipped golden.** No blocker (T3 is the review side of the same mistake class but neither waits on the other).
