---
name: batch-grill-me
description: A relentless interview that asks every frontier question at once, round by round.
disable-model-invocation: true
---

Interview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled — the questions you can ask *now* without guessing at answers you haven't heard yet. Ask the whole frontier in one round: number each question and give your recommended answer. Then wait for the user's answers before the next round.

Each round the user answers reshapes the tree — settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a *later* round, not this one.

**Before the first round, run a peer survey** (owner, 1 Dec): call the Skill tool for "peer-survey" and use its cited patterns as the basis for your recommended answers, for UI and backend alike. Skip it only for tiny, clear changes.

**Grill the look and feel cheaply when the work has UI.** Add one optional design question per screen that matters, never a full design round: offer 2 variants of the single key screen, rendered inside the real app so its CSS and tokens carry the look (prototype sub-shape A, see the "prototype" skill), with static data and one screenshot per variant in the round. Before drawing, read the project's `DESIGN.md` (generate it once with the "design-md" skill when missing) and the "impeccable" shape and craft guidance. Use a Sonnet agent, not Opus, and record the chosen variant like any other settled decision.

Finding *facts* is your job, never the user's. When a frontier question needs a fact from the environment (filesystem, tools, etc.), dispatch a sub-agent to find it — don't ask the user for anything you could look up yourself. Don't block on it: a running exploration is an unsettled prerequisite, so only the questions downstream of it wait for the sub-agent to report — ask the rest of the frontier now. The *decisions* are the user's — put each to them and wait.

**Write each decision down as it is settled, as `grill-with-docs` does** (owner, 2026-11-29): call the Skill tool for "domain-modeling". When the user answers a round, before asking the next one, write every settled answer: a term the answer defines or sharpens goes into `GLOSSARY.md`; a hard-to-reverse choice with a real alternative goes into `docs/adr/NNNN-<slug>.md` as an ADR (the question, the answer, why, what was rejected, who decided and when); a ticket-sized change of scope stays in the spec. Quote the user's own words and date with each. If the repository has a brief ledger (`requirements/<case>.json`), also record the brief-fit table (`libexec/brief-ledger fit`) and have the owner see it before any design. A round is not finished until its answers are on disk.

The session is done when the frontier is empty: every branch of the design tree visited, nothing left silently assumed. Do not act on it until the user confirms you have reached a shared understanding.

Once the user confirms the shared understanding, carry on in this same session without waiting for the user to type the next command, and hand off without asking: read [`../to-spec/SKILL.md`](../to-spec/SKILL.md) and follow it to turn the understanding into a spec, or, when the work fits one session with no real task graph, read [`../implement/SKILL.md`](../implement/SKILL.md) and follow it to build it directly. The only pauses after that are the owner's review of the spec (and, for screen work, the prototype) and, at the end, the review page; a new thought from the user at any time is folded in.
