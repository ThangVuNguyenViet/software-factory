# Review artifacts and owner decisions live in Pane, never claude.ai artifacts

Status: accepted (owner, D-3, 2026-11-21)

Every review page, review artifact and owner decision in the software-factory workflows is shown in Pane. A page opens in a panel beside the run (`runpane panels open`) and is attached to the run's to-do (`runpane todos attach`). A decision is an Approvals card (a profile `ask` step or `runpane notify`). Nothing creates a claude.ai artifact or reads verdicts from one.

The UI reference verdicts lived in a claude.ai artifact database, and the publishers handed back "call the Artifact tool". Both made the owner's review depend on one vendor's chat UI, which runs on Pi or Codex can't reach. Pane already holds the runs, the Approvals and the panels, so the review belongs there too.

Existing claude.ai artifacts stay viewable. Nothing deletes or rewrites them, and `reference-verdicts` still reads verdict folders saved from them, so nothing already judged has to be judged again.
