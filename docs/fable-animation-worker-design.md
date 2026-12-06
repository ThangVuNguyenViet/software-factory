# Fable worker for code-heavy animation (sf#648)

Design sessions and implementors start a **Fable worker** (an Orca worker on pi with `anthropic/claude-fable-5-2`) for code-heavy animation instead of building it themselves, and they brief it with a **goal brief** written with the `be-ambitious` skill. The session judges when work is code-heavy animation from one line in its brief; the model comes from `dispatcher.yaml` `roles.animation`; the Fable worker commits on the starter's branch and the starter owns the result. Owner's request, 6 Dec 2026; grilled on 6 Dec 2026 (grill-with-ui session `20261206-140238`). Size: small, one PR, no tickets.

## Terms

- **Fable worker**: an Orca worker on pi with the model in `roles.animation` (today `anthropic/claude-fable-5-2`), started by a design session or an implementor to build code-heavy animation. Avoid: animation agent, Fable subagent.
- **Goal brief**: the Fable worker's prompt, written with the `be-ambitious` skill: the goal beyond the goal, the raw material a top expert starts from, outside judges with what counts as a pass, and the missing access named instead of faked; never step-by-step guidance. Avoid: spec, instructions.
- **Code-heavy animation**: motion that is mostly code: 2D/2.5D rigs, bones, procedural motion, canvas, CustomPainter, Rive or three.js animation. A CSS transition or a stock widget animation is not. Avoid: motion design.

## Why

Owner, 6 Dec 2026: "Code-heavy animation work goes to a Fable worker: `orca orchestration worker-start --agent pi --model anthropic/claude-fable-5-2`. Its prompt states the goal, not step-by-step guidance, written with /be-ambitious." Today no brief says so: the Opus session builds rigs and painters itself, and Fable was used once, by hand, for the paino#146 guide hand (the owner called the earlier hand "so bad").

## Locked decisions

### Q1. The session judges what is code-heavy animation

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The session judges, from one line in every design-session and implementor brief** | good | good | mixed | good |
| B. Code spots animation words or files and adds the line only then | good | mixed | mixed | good |
| C. A separate dispatcher step starts the Fable worker | mixed | poor | poor | mixed |

**Decided: A** (owner accepted, 6 Dec 2026). A word match misses "make the hand look real" and fires on a CSS fade; the owner's rule of 6 Dec puts judgement calls with the model. B returns if sessions skip the Fable worker on clear animation tasks; C if animation becomes a separable stage of many tasks. Weakest axis: a session can ignore the line, seen in retros, not a check.

### Q3. The Fable worker works in the starter's worktree; the starter owns the result

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Starter's worktree and branch (`--worktree current`), commits, no push; starter judges and owns the PR** | good | good | mixed | good |
| B. Own child worktree and branch, merged in by the starter | mixed | good | good | mixed |

**Decided: A** (owner accepted, 6 Dec 2026). How paino#146 ran; one branch, one PR, one implementor (ADR 0024). The starter does not touch the Fable worker's files until its worker_done. B returns if the starter must keep editing the same files meanwhile.

## Routine choices

- Q2: the model lives in `dispatcher.yaml` `roles.animation: { agent: pi, model: anthropic/claude-fable-5-2, effort: null }`; the brief line is written from it, as research's is (owner accepted, 6 Dec 2026).

- Q4: when the Fable worker cannot do the job (stops without a result, or fails its outside judges), the starter retries Fable once with the judges' findings added to the goal brief; if that fails too, the starter builds it itself on Opus and says so in the issue's state comment. A refused start (no model, quota, account) skips the retry. No owner page for a Fable failure (owner accepted, 6 Dec 2026).
- Q5: the test changes `roles.animation` in a test config and checks that the design-session and implementor briefs follow it and that retro and verifier briefs do not carry the line; no text match on 'fable' (ADR 0029 rubric) (owner accepted, 6 Dec 2026).

## Verified facts

- `pi --list-models` lists `anthropic/claude-fable-5-2` on the Mac and on brother-vm; `~/.pi/agent/settings.json` has entries for it.
- `dispatcher/steps.py` `Config.worker_for(role)` reads `roles.<role>` from `dispatcher.yaml`; `dispatcher/workers.py` `research_line()` already writes a brief line from `roles.research`.
- Briefs: `PRIMARY_BRIEF` (design session, roles grill and prototype) carries `SKILLS_BRIEF`; `IMPLEMENTOR_BRIEF` (roles build and verifier); `brief()` composes them. The retro brief is separate.
- `~/AGENTS.md` is not in a repo; `dispatcher/sync.py` copies it to every machine (#578).
- The per-repo sdlc block is `sdlc/merge-checks.json` `review_blocks.required`, written into each repo with `bin/sdlc sync write <repo>`.
- Worked example of a goal brief: `~/tmp/paino-146/spec-fable.md` (paino#146 guide hand), copied into the repo by this change.

## Interfaces and seams

```python
# dispatcher.yaml
roles:
  animation: { agent: pi, model: anthropic/claude-fable-5-2, effort: null }

# dispatcher/workers.py
ANIMATION_BRIEF = ('Code-heavy animation (2D/2.5D rigs, bones, procedural motion, canvas, CustomPainter, Rive, three.js; not a CSS '
                   'transition) is never yours to build: start a Fable worker, `orca orchestration worker-start --agent {agent} --model {model} '
                   '--worktree current --spec-file <goal brief>`, ... (goal brief with the be-ambitious skill; example: sdlc/roles/fable-goal-brief-example.md; '
                   'wait for its worker_done before touching its files; judge it against its outside judges; when it fails, retry once with the '
                   'judges\' findings, then build it yourself on Opus and say so in the state comment; a refused start skips the retry)\n')

def animation_line(config=None) -> str:
    """The Fable worker line, written from roles.animation (falls back to the issue's model when the config cannot load)."""

# brief(): roles grill, prototype, build carry animation_line(); verifier and retro do not.
```

Other edits: `~/AGENTS.md` "Models and review" gets one bullet (Fable worker for code-heavy animation, goal brief with be-ambitious); `sdlc/merge-checks.json` `review_blocks.required` step 4 gets one sentence, then `bin/sdlc sync write` for each repo in `dispatcher.yaml`; `sdlc/roles/fable-goal-brief-example.md` is the paino#146 brief; `GLOSSARY.md` gets the three terms above.

## Test plan

Kind a (unit test at the public seam `workers.brief()`, red first per /tdd), in `tests/test_dispatch_animation.py`:

1. With a config whose `roles.animation` is `{agent: pi, model: test/fable-x}`, `brief(task, 'grill', 'grill')` and `brief(task, 'build', 'build')` contain the `worker-start --agent pi --model test/fable-x` command; with another model they follow it (the model is read from config, not written in the text).
2. `brief(task, 'retro', ...)` and `brief(task, 'verifier', 'verify')` do not carry the animation line.
3. With no `roles.animation` in the config, the line falls back to `anthropic/claude-fable-5-2`.
4. `python3 tests/run_all.py` stays green; `bin/sdlc sync check` reports the new block line in each repo until its sync PR lands.

Verification run: none (no user-facing flow changes). Formal model: none (no state machine, retries in code or parser; the fallback is a brief instruction, judged by the session).

## Out of scope

- Code that detects animation work (Q1 B) or a dispatcher step for it (Q1 C).
- Fable for anything but code-heavy animation.
- A check that a goal brief has the be-ambitious sections.

## Risks

- A session ignores the line; seen only in retros and owner redirects (accepted with Q1 A).
- Fable refuses a start (quota, account); the fallback (Q4) covers it.

## Deferred

None.

## Open threads

None.
