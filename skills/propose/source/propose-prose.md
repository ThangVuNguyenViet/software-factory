# Nothing is queued: propose the next feature

Do these in order and stop at the first that is not needed:

1. Check saved research first (memory, /mnt/project-files/research, docs/wayfinder/*/assets) for the idea you would propose, and reuse it.
2. Place it with Wayfinder: find the owning effort's map and its Fog, and pick the most valuable open question or missing capability. Propose only what the product, the owner's open decisions or a failing metric points at; never invent scope.
3. Run the `/batch-grill-me` skill (Matt Pocock's) for the open questions; invoke the skill itself, do not improvise the interview. This is the owner's only interruption in this branch. Do not cap the questions or the output by length; keep it concise but lose nothing. Wait for the answers before step 4.
4. Research only what is missing (how other products do it; the latest approach) and save the result under the effort's `assets/` as one `.md`; if the owner must accept it, build its page from that file with `accept-button.mjs --md`, never a second hand-written page.
5. Show the owner an idea explainer before any ticket exists (software-factory#11). Run the `domain-explainer` skill in its feature mode and publish one page as an AO artifact (`ao artifact add` + `ao report --artifact`): the actors and use-case diagram (gray unchanged, red changed by the idea, green new), today's workflow beside the workflow with the idea in the same swimlanes with one worked example, and a UI preview per actor, drawn as clickable screens inside the page (plain HTML, no app), showing where each actor first meets the change. Rely on the Artifact page alone: do not use the `prototype` skill, run the app or start a dev server, because they cost tokens the owner does not want spent here. Save the page source under `/mnt/project-files/explainers/<idea>/`; it is the explainer's only output, so write no `.md` copy of it (`node scripts/ship/outputs.mjs explainer`). Wait for `ship` or `changes: <notes>`; at most 2 rework rounds, then stop and ask.
   - Every preview screen says on it what is not built yet (hand-written or stand-in parts), because a preview looks finished.
   - Every ❓ assumption on the page becomes a question for the client or an open point on the ticket.
   - Do this only for something new that people will use. Skip it for a bug fix, a data change or a chore, and say so in the proposal.
   - Reference page: section 3 of the SC-4 explainer (https://claude.ai/artifact/DfCAhM98JBcN9idEHcgNQk), with clickable screens for each actor.
6. File the tickets yourself, without asking (`assets/routine.md`), as GitHub issues labelled `ready-for-agent` and `wayfinder:<type>`, sub-issues of the effort's map, with their blockers set as GitHub dependencies (`docs/agents/issue-tracker.md`). Filing needs no commit. Link the approved explainer from the map or the first ticket.

Return `proposed`: the ticket numbers you wrote, or `none` when the product has nothing worth proposing.
