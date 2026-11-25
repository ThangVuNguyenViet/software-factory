# Show the owner

The references page is {page}. It is read-only: the verdicts are given on Pane Approvals cards, never on the page and never in a claude.ai artifact.

Look at it first: screenshot it with headless Chrome (`<chrome> --headless=new --window-size=1440,1800 --screenshot=<png> file://{page}`)
and read the image: every screenshot shows, every link works.

Put the research on the ticket: add this line to its body (`Research:` is what stage 1 of the SDLC checks, and it names the
visited-url list):

{research_line}

Open the page beside the run: `runpane panels open --file {page} --source agent --yes`; when the ticket has a Pane to-do, attach it:
`runpane todos attach <T-n> {page} --label "UI references"`.

Ask for the verdicts on cards, which is code and needs no model:
`python3 $SOFTWARE_FACTORY/procedures/ui-research/scripts/ask_verdicts.py --references {references_file} --out <verdicts folder> --page {page}`.
It posts one card per 4 references, each reference a question with Good, Bad and Neutral and a note box, and writes the answers as
`<verdicts folder>/verdicts/<id>.json`. It exits 1 when Approvals is unavailable and names the references not yet judged; ask the owner for
those in this conversation instead, and write each answer as `{{"verdict": "good|bad|neutral", "note": "..."}}` in that folder.

Put the verdicts on the ticket:
`$SOFTWARE_FACTORY/bin/sdlc reference-verdicts --references {references_file} --verdicts <verdicts folder> --page file://{page} --repo <owner/name> --ticket <n>`.
`bin/sdlc-check --gate start` refuses a UI ticket until every reference is judged. The command writes each verdict into {references_file}
and onto the ticket. From then on build only from the references marked good, avoid what the bad ones do, and ignore the neutral ones.
A folder of verdicts saved from an older claude.ai page is still read by the same command.

Link the page from the review page of the change that builds this screen, and carry the reference URLs into the PR description:
`bin/ship ui-references` fails a UI PR whose description does not cite them. Commit {references_file} with its shots/ (the walked screens and the captures), research.md, crawl.json,
walkthrough.json and the page;
when they are not already under the project's ui.research folder (an AO session writes them in its own folder), copy them to
<ui.research>/<topic>/ first (default docs/research/ui/<topic>/).

Return JSON with `shown`: true once the page is open in Pane and the verdicts are on the ticket.
