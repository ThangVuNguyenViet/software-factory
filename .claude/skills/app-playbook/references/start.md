# Start the repo

## Files every product repo has

| File | Holds | Keep it |
|---|---|---|
| `AGENTS.md` (`CLAUDE.md` is `@AGENTS.md`) | Layout table, the checks to run for what changed, the bar before a merge, invariants, what only the owner does | Under ~120 lines; facts about the repo only. Start from software-factory's `templates/AGENTS.repo.md` |
| `CONTEXT.md` | The domain glossary: one meaning per word, the words users say | Updated in the PR that introduces a term |
| `PRODUCT.md` | Users, the job they hire the app for, brand and tone | Read before any product work |
| `DESIGN.md` (UI apps) | Tokens, type scale, breakpoints, the screens and who owns which concept | Named tokens, not raw values |
| `docs/agreed.md` | What the owner agreed about how the product looks and works: dated, newest first, the owner's words, a link to the message, the pictures beside it. The newest line wins over every other file | A line on the day it is said. Never pruned |
| `docs/adr/NNNN-<decision-as-a-sentence>.md` | One decision each, titled as the decision ("every merge goes to production by itself") | Binding for the area it touches |
| `docs/agents/*.md` | Depth behind AGENTS.md: tests, migrations, switches, owner rules with the incident behind each | Linked from AGENTS.md, never duplicated |
| `README.md` | What it is, plus three Mermaid graphs: screens, architecture, data flow | Graphs refreshed in the PR that changes them |
| `justfile` or `scripts/` | `verify-changed`, `verify`, `dev` (see software-factory's `templates/justfile`) | One command per question |

## Decide on day one

- **Stack** from software-factory's `standards/` (TypeScript + Effect; Flutter + Serverpod). Write only this repo's exceptions.
- **Where checks run.** List what a cloud thread can run and what needs the owner's machine (signing, native builds, real
  devices, anything that reads production secrets). Put it in AGENTS.md so no thread has to rediscover it.
- **Tickets** are GitHub Issues on the product repo; a commit names its ticket (`Ticket: <n>` trailer). Five triage labels:
  needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix.
- **One lockfile per package**, one package manager, the runtime version pinned.
- **Hands for the app** (`create-verification-skill`): one command opens the real app on a throwaway database and leaves it open for an agent to use.
  Build it in the first week. Leave out scripts that walk the app and print a verdict ([why](bitter-lessons.md#where-a-script-belongs)).
- **Real AI from day one** when the app is used, on the owner's subscription. Recorded calls are for unit tests only.
- **Secrets** in SOPS + age from the start, never in `.env` files that agents read ([ship](ship-and-observe.md#ship)).

## Shape the idea

- Pick the most likely reading of a vague ask, say which one, and go. A difference from a picture the owner sent is never an extra: match it or say so.
- For a new product, run `market-gaps` first. Demand comes from people outside this chat, never from our own reasoning.
- Write the problem in one paragraph in the ticket: who, what they do today, what changes for them.
- Cut the first slice to something a user can try in a day of work. Big work gets a map issue with numbered slices, each
  shippable alone.
- For a new screen, flow or architecture run `peer-survey` (3 to 5 peers or current practice) and record what was taken,
  adapted or rejected. Routine fixes skip this.
- Before claiming what a platform or API can or cannot do, search the repo's own research and integration code first.
- A new screen or flow is a `prototype` the owner says yes to before it is wired. `floorplan` can draw a blueprint from a brief when one is wanted.
