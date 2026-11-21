# software-factory

The factory that takes a request to merged PRs, run as Pane profiles (sf-matt-pocock, sf-matt-ticket, sf-matt-batch-review, sf-ticket).

## Language

**Owner**:
The person who runs the factory and makes every merge and taste decision.
_Avoid_: user, human, reviewer

**Run**:
One run of a Pane profile, from its start step to its end.

**Review page**:
A page built by script for one PR or one batch of PRs, shown in Pane beside its run.
_Avoid_: artifact, hosted page

**Decision card**:
An Approvals card whose answer moves a run: merge, send back, hold, a verdict on a reference or an explainer.
_Avoid_: approval link, merge button, typed reply

**Run's harness**:
The agent CLI (claude, codex, pi) a run was launched with; every child run and every reviewer or resolver it starts uses the same one.
_Avoid_: the agent, the model

**Hold**:
The owner's per-PR choice to leave a PR open and unchanged. It comes back as it is on the next batch's page and cards, with no fix run.

**Send back**:
The owner's per-PR choice to have a PR changed. The note becomes a fix run in the next batch.
_Avoid_: reject, changes requested

## Relationships

- A **Run** shows the **Owner** its **Review pages** in Pane and asks for decisions on **Decision cards** (ADR 0001).
- One **Decision card** asks about up to four items (PRs or references), one question each (ADR 0002).
- A **Run** passes its **Run's harness** to every run it launches, and its reviewers and resolver run on it as tabs (ADR 0003).
- Only a batch's **Decision card** merges a PR in an sf-matt run, with `gh pr merge --match-head-commit`. No agent step merges.

## Flagged ambiguities

- "artifact" meant both a claude.ai artifact and any review output. The second is now a **Review page** or an Approvals card, and claude.ai artifacts are legacy (ADR 0001).
