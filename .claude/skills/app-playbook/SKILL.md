---
name: app-playbook
description: The owner's playbook for building an app end to end, from idea to paying users, distilled from the apps already shipped. Use when starting a new app or repo, when picking up a stage you have not done in this repo yet (first desktop build, first deploy, first AI feature, credits, launch), or when asking "what's the next step" or "what does done look like" for a product. Routes each stage to the skills that do the work.
---

# App playbook

How we take an app from an idea to paying users. Each stage says what "done" looks like and which skill does the work.
Stages are a map, not gates: skip what does not apply, do them in the order the work needs, and never stop to ask the owner
before building, except for the prototype of a new screen or flow. For everything else the real pull request is the proposal.

## Every ask, in seven steps

| Step | Skill | Move on when |
|---|---|---|
| 1. Ask | `owner-request` | It is an issue with "done when" lines the owner could check |
| 2. Shape | `peer-survey` | Peers named, choices made, cut to one slice a user can try. Small fixes skip this |
| 3. Prototype | `prototype` | New screens and flows only: the owner clicked through the real components on made-up data and said yes |
| 4. Build | `poteto-mode` | The slice runs in the real app and the quick checks pass. Money, sync and races: `create-formal-verification-skill` |
| 5. Review | `thermos` | A fresh agent's findings are fixed. Screens also `impeccable` and `design-os`, web pages taste-skill, on real pictures |
| 6. Use it | the repo's own verify skill | An agent that did not build it reaches the goal in the real app, with real AI, empty, slow and broken states included. Only this step says done |
| 7. Ship and learn | `correct` | Merged with the proof attached; a repeated mistake is now a failing check |

- **New app:** this playbook's stages 0 and 1, with `create-verification-skill` in the first week. Start features once an agent can open the app with
  one command and a real person is waiting to try it.
- **Existing app:** `how`, then `maintain-verification-skill`. Start once the app opens and its feature list is true.
- Finish one ask before opening the next. Scripts open the app and guard against old faults; they never decide that something works.

## Standing defaults

- **Trunk, small slices, merged the same day.** Every merge can reach users. A slice that is not finished ships complete on
  its own or behind a switch. Before launch, switches ship on.
- **Diff-only checks, run where the code is** (cloud thread or the owner's machine), not a hosted CI queue. Merge your own PR
  once the checks for what the diff reaches pass. The owner keeps irreversible steps: destructive migrations, money and
  billing, manual deploys and rollbacks, kill switches, credentials.
- **Steal before inventing.** A new screen, flow or architecture starts with `peer-survey`; an [ours] design is a debt that
  says what was searched for and not found.
- **Free first.** Free tiers wherever no personal data is sent; free distribution (unsigned installers, web download) until
  the app earns enough to pay for signing and stores.
- **Local first for sensitive data.** If customer data carries legal weight, keep it on the user's machine and send only
  what a provider must see, straight to that provider.
- **The model reasons over real data.** No canned replies or keyword rules in code; quality is measured offline by evals.
- **Proof is the real thing running.** A screenshot of the changed screen, a recorded user flow, a known answer reproduced;
  never "it compiles" (`principle-prove-it-works`).
- **Redo is a signal.** When work is redone, write down why in the project's lessons and read them before similar work.
- **Repos describe the product, not the process.** No software-factory skill or workflow names in a product repo's code or
  docs; the repo's own verification skill is fine.

## Stages

| # | Stage | Done when | Skills | Detail |
|---|---|---|---|---|
| 0 | Start the repo | Agent file, glossary, product brief, ADR folder, one-command checks, cloud vs local split written | `icm-architect` (context repo), `create-verification-skill` | [start.md](references/start.md) |
| 1 | Shape the idea | The market passed or is being tested with real people, one paragraph problem, the first slice that a user can try, peers surveyed for anything new | `market-gaps`, `peer-survey`, `customer-research` (in `launch-skills/`), `floorplan` (blueprint from a brief) | [start.md](references/start.md#shape-the-idea) |
| 2 | Build | Small PRs, behaviour tests, types that make bad states unrepresentable | `principle-*`, `typescript-best-practices`, `effect-ts`, `electron-best-practices`, `flutter-build-responsive-layout` | [build-and-verify.md](references/build-and-verify.md) |
| 3 | Verify | Diff-only checks green, the user flow driven end to end, screens seen at desktop and phone width | `create-verification-skill`, `flutter-add-integration-test`, `statechart` | [build-and-verify.md](references/build-and-verify.md#verify) |
| 4 | Review | Fresh reviewer read the diff and the check output; strict quality pass on non-trivial code; every changed screen looked at | `thermos`, `blast-radius`, `security-and-hardening`, `impeccable`, `design-os` | [build-and-verify.md](references/build-and-verify.md#review) |
| 5 | Ship | Merge reaches production by itself; migrations expand then contract; a release watch rolls back | `shipping-and-launch` | [ship-and-observe.md](references/ship-and-observe.md) |
| 6 | Observe | Errors, uptime and a nightly watch report to the owner without anyone polling | `observability-and-instrumentation` | [ship-and-observe.md](references/ship-and-observe.md#observe) |
| 7 | Desktop first | Installer on Windows and Mac, auto-update, a one-page install guide, paid signing deferred | `electron-best-practices`, `flutter-build-responsive-layout` | [desktop-first.md](references/desktop-first.md) |
| 8 | Data, legal, AI cost | Personal data mapped, minimised, kept local where the law bites; AI usage metered in money or credits | `security-and-hardening`, `create-formal-verification-skill` | [data-and-ai.md](references/data-and-ai.md) |
| 9 | Launch and grow | Positioning doc, landing, pricing, onboarding, organic content plan; every line of copy humanised | the marketing skills in `launch-skills/`, `copywriting`, `humanizer`, `design-taste-frontend` | [launch.md](references/launch.md) |
| 10 | Keep the pack fresh | Missing capability searched for, pinned verbatim, listed | `find-skills` | below |

## Finding and adding skills

1. Search: `find-skills` (`npx skills find <query>`; skills.sh may be blocked in cloud threads, then search GitHub for
   `SKILL.md` repos), plus official vendor repos (Flutter, Effect, Vercel) first.
2. Read the licence and the text. Reject a skill that adds an approval gate, a blocking hook, a daemon or a polling loop, or
   that duplicates one already in the pack.
3. Never `npx skills add` into a product repo. Pin it in software-factory's `skills.lock`, run `scripts/sync-skills.sh <name>`,
   and add a row to `AGENTS.md`.
4. Where an upstream skill disagrees with this playbook (asks the human to approve a spec, requires GitHub CI reviews), this
   playbook wins; the upstream copy stays verbatim.
