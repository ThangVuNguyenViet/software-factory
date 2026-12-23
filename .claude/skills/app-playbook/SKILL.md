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
| 1. Ask | `owner-request` | It is an issue with "done when" lines the owner could check, and what the user still does by hand is on it, with why |
| 2. Shape | `peer-survey` | A strong peer's way is copied, or it says why not. Cut to one slice a user can try. Small fixes skip this |
| 3. Prototype | `prototype` | New screens and flows only: the owner clicked through it and said yes. The yes, its date and the picture go on the repo's agreed list |
| 4. Build | `poteto-mode` | The slice runs in the real app and the quick checks pass. Money, sync and races: `create-formal-verification-skill` |
| 5. Review | `thermos` | A fresh agent with the agreed list and real pictures found nothing visible that is not on the list, and no unasked way into an action that cannot be undone. Screens also `impeccable` and `design-os`, web pages taste-skill; on an agreed screen their ideas go in the reply, not in the diff |
| 6. Use it | the repo's own verify skill | An agent that did not build it reached the goal by hand in the real app with real AI, and [reports what it saw](references/build-and-verify.md#use-it). Only this step says done |
| 7. Ship and learn | `correct` | It is on for users, the old screen is gone, the proof is attached. For data, payments and releases the old way goes in a second change, after one real run. A mistake made twice is now a failing check |

- **New app, in this order:**
  1. `market-gaps`. When the owner has already named the app, run it beside the build.
  2. The repo files, and one command that opens the app (stage 0, `create-verification-skill`).
  3. One path from start to goal, through the seven steps, with real AI and the owner's own test accounts.
  4. One real person finishes that path without help. Only then a second feature, a second platform or a release pipeline.
- **Existing app:** `how`, then `maintain-verification-skill`. Write the agreed list from the owner's own words first. Then finish the main path before anything new.
- One owner for everything visible. On one product, three threads at most, such as one that builds, one that uses the app and one that fixes what that finds. When the owner asks for more, the extra ones try the app or research; they do not touch screens.
- Why each step is there, and what to do when one is broken: [bitter-lessons.md](references/bitter-lessons.md). Read it before the first commit in a repo.

## Standing defaults

- **Trunk, small slices, merged the same day.** Every merge can reach users. A slice that is not finished ships complete on
  its own or behind a switch. An agreed screen is turned on by the change that finishes it.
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
- **Repos describe the product, not the process.** No software-factory skill or workflow names in a product repo's code or
  docs; the repo's own verification skill is fine.

## Stages

Building, using and reviewing are the seven steps above; how, in [build-and-verify.md](references/build-and-verify.md).

| # | Stage | Done when | Skills | Detail |
|---|---|---|---|---|
| 0 | Start the repo | Agent file, glossary, product brief, ADR folder, one-command checks, cloud vs local split written | `icm-architect` (context repo), `create-verification-skill` | [start.md](references/start.md) |
| 1 | Shape the idea | The market passed or is being tested with real people, one paragraph problem, the first slice that a user can try, peers surveyed for anything new | `market-gaps`, `peer-survey`, `customer-research` (in `launch-skills/`), `floorplan` (blueprint from a brief) | [start.md](references/start.md#shape-the-idea) |
| 2 | Ship | Merge reaches production by itself; migrations expand then contract; a release watch rolls back | `shipping-and-launch` | [ship-and-observe.md](references/ship-and-observe.md) |
| 3 | Observe | Errors, uptime and a nightly watch report to the owner without anyone polling | `observability-and-instrumentation` | [ship-and-observe.md](references/ship-and-observe.md#observe) |
| 4 | Desktop first | Installer on Windows and Mac, auto-update, a one-page install guide, paid signing deferred | `electron-best-practices`, `flutter-build-responsive-layout` | [desktop-first.md](references/desktop-first.md) |
| 5 | Data, legal, AI cost | Personal data mapped, minimised, kept local where the law bites; AI usage metered in money or credits | `security-and-hardening`, `create-formal-verification-skill` | [data-and-ai.md](references/data-and-ai.md) |
| 6 | Launch and grow | Positioning doc, landing, pricing, onboarding, organic content plan; every line of copy humanised | the marketing skills in `launch-skills/`, `copywriting`, `humanizer`, `design-taste-frontend` | [launch.md](references/launch.md) |
| 7 | Keep the pack fresh | Missing capability searched for, pinned verbatim, listed | `find-skills` | below |

## Finding and adding skills

1. Search: `find-skills` (`npx skills find <query>`; skills.sh may be blocked in cloud threads, then search GitHub for
   `SKILL.md` repos), plus official vendor repos (Flutter, Effect, Vercel) first.
2. Read the licence and the text. Reject a skill that adds an approval gate, a blocking hook, a daemon or a polling loop, or
   that duplicates one already in the pack.
3. Never `npx skills add` into a product repo. Pin it in software-factory's `skills.lock`, run `scripts/sync-skills.sh <name>`,
   and add a row to `AGENTS.md`.
4. Where an upstream skill disagrees with this playbook (asks the human to approve a spec, requires GitHub CI reviews), this
   playbook wins; the upstream copy stays verbatim.
