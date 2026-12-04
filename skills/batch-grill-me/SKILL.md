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

## Browser mode: the design session (Orca; owner, 2026-12-04, ADR 0020, 0021, 0022)

Outside Orca, everything above is unchanged: rounds in chat, numbered questions, a recommendation on each. In Orca the task's primary thread runs this same interview as **one design session on a grill-with-ui page** (read `~/.agents/skills/grill-with-ui/SKILL.md`), and nothing about it is a card of questions.

1. **Research first, then open the page.** Before round 1 the primary thread runs or reuses research: a fresh file in `docs/research/`, else `research`, `peer-survey`, and `ui-research` for big UI. The page opens with a **research panel**: a short summary per source with its link and, for UI work, the reference screens (the `references.json` screenshots) placed beside the questions they inform. Each question cites the research it rests on (`data-research`, a "Rests on" link) and each reference screen names the question it informs (`data-informs`). A fixture of that page is `tests/fixtures/grill/page.html`.
   Then open the page. Start grill-with-ui in **wait mode** (Pi has no Monitor tool) with `--open`, so the page takes the owner's focus; it opens in Google Chrome (`open -a 'Google Chrome' <url>`, plain `open` when Chrome is missing; the dispatcher does the same for every page it focuses). Then, once the last round (Approve spec / Change / Hold) is on the page, run `bin/dispatch grill-ready <owner/repo#n> --url <url> --session <session folder>` (refused without that round; every task is grilled, a small one in one round, never ask to skip, ADR 0013): the dispatcher posts the whole Needs-you card, one line "Grill ready: <task>" with the link, and no questions. Every round, answer and thread reply lives on the page.
2. **Grill rounds** are the frontier rounds above, as page questions (one `--recommended` answer each, options with their why). Glossary entries and ADRs are written as answers settle, exactly as in chat.
3. **Visualize.** When the frontier is empty, use the page's Visualize: for a task with screens a prototype built as if it were real, **inside the real app** (its routes, components and data, never a standalone mock), from the repo's `DESIGN.md` and the design skills: `impeccable`, `design-os` and `design-os-designer`, and the rest of the pack where they fit (`ui-ux-pro-max`, `frontend-design`, `taste-skill`; `animate` or `cue-animations` for motion; `mix` or `shadcn-ui` in Flutter repos). It passes design-os's **ui gate** and a **three-width look** before the owner sees it, and carries no placeholder, demo or preview wording (`~/AGENTS.md` UI copy rules). Otherwise a system, workflow or dataflow diagram. The draw subagent runs on **Sonnet**. Its approval counts as the prototype gate. Measure the first real session with `loop pi-cost`.
4. **The design doc is the spec** (ADR 0022). The last step writes the design doc with three more sections: interfaces and seams (code blocks with the proposed signatures), the test plan, and out of scope. Judge the size of the work: small and medium builds in this same thread; large work lists its `/to-tickets` breakdown. Say the size and the reason.
5. **The last round** is one question showing the spec (and the ticket breakdown for large work): **Approve spec**, **Change** or **Hold**. On Approve, run `bin/dispatch approve <owner/repo#n> grill --answer "Approve spec"`, which records the grill, prototype and spec approvals at once; for large work file the tickets with `/to-tickets` (one primary thread each). Then build in this thread. Change goes back to a round; Hold stops.

An answer the owner types into this session instead of the page counts the same: record it as the page would.

A new thought from the user at any time is folded in. There is no separate `/to-spec` pass; the only pauses after the grill are the approval in the last round and, at the end, the review page.
