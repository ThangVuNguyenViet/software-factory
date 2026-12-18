---
name: verify-carehub-desktop
description: "Verify the CareHub desktop app (Electron, local engine) chapter by chapter: launch the real app on a new profile, drive its screens, fail on a wrong screen, a call that leaves the computer, an uncaught main-process error or a console error, and write a pass/fail row per chapter into the chapter table. Use for any change to apps/carehub_desktop, the desktop e2e video, or when asked whether the desktop app works."
---

# Verify the CareHub desktop app

The surface is the real desktop app (`apps/carehub_desktop` in Braise-Lab/carehub): Electron 45 with the shop's own Postgres and engine on the computer. A page opened in a web browser does not count as the desktop app. The 15 chapters are listed in `/mnt/project-files/desktop/feature-chapters.md`; `features/README.md` here says how each maps to the app.

## Launch
One command per chapter, from this skill's `scripts/`:

```sh
node run-chapters.mjs --carehub <carehub checkout> --out /tmp/desktop-chapters --chapters 3
```

- Without `--chapters` it runs all 15 and rewrites the result table between the `chapter-results` markers of `--table <feature-chapters.md>`.
- Each chapter calls `apps/carehub_desktop/scripts/desktop-tour.mjs --only <stages>`: the app starts from the checkout on a new empty folder (a first run), the engine starts its database, and the window is driven over the DevTools protocol.
- Build first: `pnpm run build` in `apps/carehub_desktop`. On a Mac nothing else is needed. In the Linux cloud, run as a normal user under a virtual display: `--as tester` (the script wraps `xvfb-run`; root fails with "initdb cannot be run as root").
- Chapter 3's model stages (build and Try) need recorded answers: `--recordings <folder>` (the Mac thread's `recordings/desktop-tour-responses.json` folder). Without them the row says PARTIAL.

## Doctor
Read-only check before a run: `ls apps/carehub_desktop/dist/main.js` exists and is newer than `src/`, `node -v` is 24, and on Linux `xvfb-run` and the user named in `--as` exist. Nothing else may be driving the same profile: the app is started on its own new temp folder, so two runs do not clash.

## Drive
The tour's stages are the handles: `first-run, get-started, setup, inbox, shops, chatbot, handbook, chat-history, team, billing, build, try`, and two windows the app opens at start with `--open=` (`ai-window`, `chrome-import`). The Billing stage fails on "Billing is not set up". A stage passes when its page text matches what the product must show. Add a stage to `desktop-tour.mjs` (STAGES or MODEL_STAGES) and to `CHAPTERS` in `run-chapters.mjs` for any chapter row that says NOT COVERED.

## Evidence
Per chapter, under `--out/chapter-NN/`: a 1440 px screenshot per stage, `tour.json`, `egress.jsonl` (the run fails if the engine called any host but this computer), `app-output.log` (the main process's output; the run fails on an uncaught error) and `window-errors.json` (the run fails on any console error or uncaught exception). Proof standards: the real user path, never a test-only endpoint; mocks only at the model boundary (recorded answers). A chapter with no stage is written as NOT COVERED, never as a pass.

## Cleanup
The tour starts the app on a new temp folder and removes it; it stops only the app it started. Evidence stays in `--out`.

## Helpers
`scripts/run-chapters.mjs` (shown above) is the only helper. Smoke subset for a desktop merge: chapters 1, 3 and 13 (`SMOKE` in the script).
