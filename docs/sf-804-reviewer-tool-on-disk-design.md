# sf#804: the critic's reviewer tool counts as there only when it is on disk

A dispatcher worker in Pi had no pi-subagents reviewer tool (sf#731's verify, 7 Dec 2026), so the critic brief could not be followed and the critic ran as a fresh Orca child worker. sf#755 (ADR 0034, decision 1) already decided the remedy and its PR #788 builds it: `bin/sf-install` adds `npm:pi-subagents` to Pi's packages on the Mac and brother-vm, `dispatch doctor` names a machine without it, and `critic-decide` queues GOD's reviewer when an implementor has no reviewer tool. This design adds the one thing #788 misses: #788 counts the package as there when it is listed in Pi's settings, and Pi starts a session without a listed package whose install failed. Here the package counts only when it is on disk, and setup installs it with Pi's own install command. It is one small ticket, blocked by sf#755. Visual: `docs/sf-804-reviewer-tool-on-disk-visual.html`; Today: how a big PR gets its critic now (grill session `today.html`).

## Terms

- **Reviewer tool**: the pi-subagents `subagent` tool in a Pi session, which runs the `reviewer` agent (pinned to Opus in `~/.pi/agent/settings.json` `subagents.agentOverrides`) as the critic of a big PR. _Avoid_: critic worker, review bot.
- **Installed** (a Pi package): on disk in Pi's npm folder (`~/.pi/agent/npm/node_modules/<name>`), so a new Pi session loads it. Being listed in Pi's settings `packages` is only a request to install. _Avoid_: configured, listed.

## Why

The issue, in the reporter's words: "~/.pi/agent/settings.json lists npm:pi-subagents but the package is not under ~/.pi/agent/npm, so the verify brief's 'use the pi-subagents reviewer, never an Orca worker' cannot be followed; the critic ran as a fresh Orca child worker instead. Install it (ADR 0034 decision 1) or give the brief the fallback."

Pi's docs (`docs/packages.md`): "If a configured package fails to install at startup, for example because npm cannot reach the registry, Pi warns about it, skips that package's resources, and keeps running." So listed and on disk can differ, and #788's check (`doctor.reviewer_tool_installed`, which reads `packages` only) would call such a machine fine: doctor stays quiet, `critic-decide` does not queue GOD's reviewer, and the implementor is told to use a tool it does not have.

## Locked decisions

### Q1: where the fix lands

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: close sf#804 as covered by sf#755; one child ticket for the on-disk gap, blocked by sf#755** | good | good | good | good |
| B: build sf#804 on its own, separate from PR #788 | mixed | poor | poor | good |
| C: close as a duplicate, nothing more | mixed | mixed | mixed | good |

**Decision: A** (owner, 7 Dec 2026: "agree on your recommendations"). B lost: it rebuilds the same lines as PR #788 and conflicts with it. C lost: leaves "listed" counting as installed, the exact case of this issue.

### Q2: when a machine counts as having the reviewer tool

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A: on disk; setup runs `pi install` and fails loudly; doctor and critic-decide read the disk; a session started before the install still says so itself** | good | good | good | good |
| B: listed in Pi's settings (PR #788 as it stands) | mixed | poor | mixed | good |
| C: only the session's own say-so (`--no-subagent-tool`) | mixed | mixed | mixed | good |

**Decision: A** (owner, 7 Dec 2026). B lost: Pi skips a listed package whose install failed with only a warning. C lost: the dispatcher and doctor could then never see a machine missing the tool before a critic is needed.

## Routine choices

- Q3: install the reviewer tool on brother-vm now, before PR #788 merges (owner, 7 Dec 2026, accepted A). Done by this design session at 06:2x UTC 7 Dec: `pi install npm:pi-subagents` exit 0; `~/.pi/agent/npm/node_modules/pi-subagents` 0.90.0 on disk; `npm:pi-subagents` now in `packages`; `pi list` shows it. The Mac gets it from `bin/sf-install` once #788 and this ticket merge.

## What to build (one ticket, after PR #788 merges)

1. `dispatcher/doctor.py` `reviewer_tool_installed()`: true only when `npm:pi-subagents` is listed in Pi's settings `packages` **and** `<pi npm dir>/node_modules/pi-subagents/package.json` exists. The npm dir is `~/.pi/agent/npm`, overridable with `PI_NPM_DIR` for tests (beside the existing `PI_SETTINGS`). Every caller (`critic-decide`'s `reviewer_tool_missing`, doctor's line, sf-install's item) gets the on-disk answer through this one function.
2. Doctor's line when missing stays one line and says which half is missing: "not listed in Pi's packages" or "listed but not on disk (Pi could not install it)"; both end with "run bin/sf-install".
3. `dispatcher/install.py` `subagent_package_items()` fix: run `pi install npm:pi-subagents` (Pi writes the settings entry and installs the package); a non-zero exit or a package still missing from disk afterwards is a failed item with Pi's last output line, never a silent pass. When `pi` is not on PATH, the item says so and falls back to adding the settings entry (today's #788 behaviour).
4. `--no-subagent-tool` stays: a session started before the install has no tool even when the disk now has it, and only the session knows.

## Interfaces and seams

```python
# dispatcher/doctor.py
def pi_npm_dir() -> Path: ...            # PI_NPM_DIR or ~/.pi/agent/npm
def reviewer_tool_state(settings=None, npm_dir=None) -> str:
    """'ok' | 'unlisted' | 'not-on-disk' (listed, but Pi could not install it)."""
def reviewer_tool_installed(settings=None, npm_dir=None) -> bool:   # reviewer_tool_state(...) == 'ok'

# dispatcher/install.py
def subagent_package_items() -> List[Item]: ...   # fix runs `pi install npm:pi-subagents`; failure is reported
```

## Test plan

Red first, in `tests/test_sf_install.py` and `tests/test_critic_decide.py` (PR #788's files), with temp `PI_SETTINGS` and `PI_NPM_DIR`:

- settings list `npm:pi-subagents`, no package folder: doctor's line says "listed but not on disk"; `critic-decide --decision big` on a dispatcher task says QUEUED (GOD's reviewer), not BIG/child. This is the sf#804 case and fails on #788 as merged.
- listed and on disk: no doctor line; critic-decide says BIG (child critic).
- the sf-install fix with a fake `pi` on PATH that exits 1: the item fails and names Pi's output; with a fake `pi` that creates the folder: the item passes and the other packages are kept.
- no `pi` on PATH: the item says so and the settings entry is added.

No time budget is stated, so no perf run.

**Verification run: none.** The change is machine setup and a check the dispatcher reads; no screen or user flow changes, and the tests above drive the real functions on temp folders. **Formal model: none.** There is no new state or retry: one boolean becomes a three-valued read of two files.

## Risks

- `pi install` needs the npm registry; on a machine with no network, sf-install now fails where #788 would pass silently. That is the point: the miss is named, and critic-decide queues GOD's reviewer meanwhile.
- A new Pi package loads into every new Pi session on the machine (accepted in ADR 0034).

## Out of scope

- Everything else in PR #788 (red twins, page session lock, rubric): sf#755.
- Reloading Pi sessions already running when the package lands: they use `--no-subagent-tool`.
- Installing on the Mac by hand: sf-install does it after merge.

## Verified facts

- brother-vm before this session: `npm:pi-subagents` neither in `~/.pi/agent/settings.json` `packages` nor in `~/.pi/agent/npm` (its `package.json` lists 8 other packages).
- PR #788 (sf#755): `doctor.reviewer_tool_installed()` reads `packages` only; `critic-decide` `reviewer_tool_missing()` returns `--no-subagent-tool or not reviewer_tool_installed()`; `CRITIC_CHILD` tells a session without the tool to pass `--no-subagent-tool`.
- pi-subagents 0.90.0 is on npm.

## Deferred

None.

## Open threads

None.
