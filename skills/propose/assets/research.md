# Research only what is missing

The idea: {idea}

What is on record:

{prior}

The owner's answers in this round:

{answers}

Read the hits that matter in full. Research only what neither the record nor the answers settle: how other products do it, the latest approach, the limits of the tools it needs. Prefer primary sources (vendor docs, papers, the source code), cite each claim with its link, and say plainly what you could not confirm.

If something is missing, save the result as one `.md` under `docs/wayfinder/{effort}/assets/` in the project checkout (a short name, such as `night-watch-runbooks.md`); if the owner must accept it, build its page from that file with `accept-button.mjs --md`, never a second hand-written page. Filing and saving research need no commit here; the ticket's PR carries the file.

Return JSON with `research_file`: the path of the file you wrote, or an empty string when nothing was missing.
