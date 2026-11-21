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

## Relationships

- A **Run** shows the **Owner** its **Review pages** in Pane and asks for decisions on Approvals cards (ADR 0001).

## Flagged ambiguities

- "artifact" meant both a claude.ai artifact and any review output. The second is now a **Review page** or an Approvals card, and claude.ai artifacts are legacy (ADR 0001).
