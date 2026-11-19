<!-- Adapted from mattpocock/skills (MIT, see NOTICE): engineering/code-review/SKILL.md v1.2.3, edited for one unattended reviewer that
reads both axes in turn instead of two sub-agents. -->
Two-axis review of the diff between the run's head and its base:

- **Standards**: does the code conform to this repo's documented coding standards?
- **Spec**: does the code faithfully implement the originating ticket?

Review the two axes one after the other and report them apart: finish the Standards pass and write it down before you start the Spec
pass, so one axis does not colour the other.

## Process

### 1. Pin the fixed point

The fixed point is the base the run handoff names. The diff is `git diff <base>...HEAD` (three-dot, so the comparison is against the
merge-base) and the commits are `git log <base>..HEAD --oneline`. The report folder's `diff.patch`, `diffstat.txt` and `commits.txt` hold
the same. An empty diff fails here: say so as your only finding.

### 2. The spec source

The ticket in the run handoff, its title, body and acceptance criteria, is the spec. When it names a spec or a parent issue, the run
handoff's text is still the one you check against; you have no tracker access.

### 3. The standards sources

Anything in the repo that documents how code should be written: `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `docs/agents/*.md`,
`CODING_STANDARDS.md`.

On top of whatever the repo documents, the Standards axis always carries the **smell baseline** below: a fixed set of Fowler code smells
(_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **The repo overrides.** A documented repo standard always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation. Like any standard
  here, skip anything tooling already enforces.

Each smell reads _what it is_ → _how to fix_; match it against the diff:

- **Mysterious Name**: a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code**: the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy**: a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps**: the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession**: a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches**: the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery**: one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change**: one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality**: abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains**: long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man**: a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest**: a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.

### 4. The Standards pass

Report, per file/hunk where relevant, (a) every place the diff violates a documented standard: cite the standard (file + the rule); and
(b) any baseline smell you spot: name it and quote the hunk. Distinguish hard violations from judgement calls: documented-standard
breaches can be hard, but baseline smells are always judgement calls, and a documented repo standard overrides the baseline. Skip
anything tooling enforces. Under 400 words.

### 5. The Spec pass

Report: (a) requirements the ticket asked for that are missing or partial; (b) behaviour in the diff that wasn't asked for (scope creep);
(c) requirements that look implemented but where the implementation looks wrong. Quote the ticket line for each finding. Under 400 words.

### 6. Aggregate

Present the two reports under `## Standards` and `## Spec` headings. Do **not** merge or rerank findings, because the two axes are
deliberately separate. End with a one-line summary: total findings per axis, and the worst issue _within each axis_ (if any). Don't pick
a single winner across axes.

## Why two axes

A change can pass one axis and fail the other:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the ticket asked but breaks the project's conventions → **Spec pass, Standards fail.**

Reporting them separately stops one axis from masking the other.
