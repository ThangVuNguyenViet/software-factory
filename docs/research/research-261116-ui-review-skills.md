# UI review before the owner's review page: which skills exist

Asked 2026-11-16 (sf#217): the owner sees layout mistakes on review pages (two buttons stacked in a column under an answer box, hackathon PR 732) that no step of the ship procedure looks for. The ship procedure has a builder review, a deterministic UI audit on source files (`bin/ui-audit`: impeccable detect, design-os, axe) and the owner. Nothing looks at the captured screens before the owner does.

## What was searched

`npx skills find` for ui review, design review, visual qa, ux audit, screenshot review; the stacks the owner named; the skills installed on the Mac.

| Source | What it has | Fit |
| --- | --- | --- |
| pstack (cursor/plugins) | `principle-experience-first`, `make-bot-ui`; no reviewer | none |
| tstack (t3dotgg) | babysit-pr, council, file-pr, full-send, full-stop, leaving-pr-comments, modernize, sol-loop, takeover | none: no UI step |
| gstack (garrytan) `design-review` | screenshot critique, tied to gstack's own preamble, telemetry and binary | idea only |
| github/awesome-copilot `web-design-reviewer` (14.4K installs) | drives a running site with browser automation | wrong input: our captures already exist |
| julianoczkowski/designer-skills `design-review` (6K installs) | generic critique checklist | partial checklist |
| impeccable (installed) | `agents/impeccable_finish_reviewer.toml`: no browser, reviews given captures, evidence first, fixed disposition words; `reference/craft-floor.md` | closest model; no LICENSE in the install, so its text is not copied |
| visual-critique, ui-ux-pro-max, web-design-guidelines, design-os, ai-slop, taste-skill (installed) | critique vocabularies and rule lists | used as background for the checks |

## Decision

Write our own short brief (`review/ui-review-brief.md`) on the shape of impeccable's finish reviewer: it reads only the before/after pairs, the summary, the references and the owner's rules; checks evidence first; ends in `ship`, `fix` or `recapture`, derived from its findings. A script (`review/ui-review.mjs`) checks the file, so the page builder can refuse a page whose screens were never reviewed for its commit. No third-party skill is a dependency, which keeps the ship procedure provider-neutral.
