# Goal brief example: the paino#146 guide hand (6 Dec 2026)

A goal brief a design session gave a Fable worker, written with the `be-ambitious` skill: the goal beyond the goal, the raw material, outside judges with what counts as a pass, missing access named, no step-by-step guidance. Copied from the paino#146 session; the owner called the earlier hand, built without one, "so bad". Write a new one for each job: this is the shape, not a template.

---

Goal: Paino (a Flutter piano-learning app, macOS first) gets an on-screen guide hand that a piano teacher would accept as a real pianist's hand playing the music, and that a learner can copy.

Today's attempt falls short. The owner called it "so bad". It is a vector hand that he wants to be "realistic in shape and in the way the hand plays piano". He wants proper 2D or 2.5D bone animation, and nothing that does not matter to a learner (he rejected fingernails outright).

What already exists, in this worktree (`tools/prototypes/guide_hand`):
- A throwaway Flutter app (web and macOS) that plays Für Elise bars 1-8, then two bars of C major scale with both hands, over an 88-key-style keyboard strip.
- The hand and finger for every note, in `assets/passage.json`, from Paino's score model.
- A planner that moves each hand between positions.
- The same rigged hand built two ways: a Rive file generated from `rive/make_hand.py` and a Flutter CustomPainter.
- The design session's context: `docs/research/guide-hand-peers-2026-12-06.md`, `docs/research/hand-rive-vs-painter-2026-12-06.md` and issue Braise-Lab/paino#146.
- The owner's open questions, on the grill page this design session runs: Q7 (Rive or code), Q9 (which piano details the hand must show) and Q10 (viewpoint).

Fixed by the owner:
- 2D or 2.5D only; no 3D at runtime.
- Runs inside Paino's Flutter app. The app already ships `rive: ^0.14.11`; the Rive CLI 1.1.1 is installed and builds .riv files from text (`rive docs`).
- The two hands are told apart by colour: right emerald #10B981, left indigo #4648D4.
- The hand stays translucent enough that the lit key and its finger number stay readable.

Aim as high as the best character animator and the best piano teacher together would. Go to the raw material: how real pianists' hands actually move, recorded and measured, not how we imagine they move. Choose the build, the viewpoint and the art yourself and prove the choice. Where this Mac lacks access you need, name exactly what is missing and what it would unlock; never fake it. This Mac has no working image generator today: the Antigravity account is disabled and there is no OpenAI API key.

Outside judges:
1. Side by side with real footage or motion data of a pianist playing the same notes, the hand shape, arch, fingertip landing, thumb and hand shifts match.
2. macOS profile frame times stay well inside 16.7 ms with both hands.
3. The owner's verdict on the grill page.

Deliver:
- The prototype in `tools/prototypes/guide_hand`, runnable on web and macOS.
- A recording: a webm under ~/tmp/paino-146/fable/, small enough to inline in a page.
- The measured frame times.
- A short markdown report: what you built, what it rests on, the evidence against each judge, and your recommendation for Q7, Q9 and Q10. Write it to ~/tmp/paino-146/fable/report.md.

Commit your work on the current branch; do not push. End with orca orchestration worker_done naming the report.
