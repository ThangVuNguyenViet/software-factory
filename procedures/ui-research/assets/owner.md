# Show the owner

The references page is {page}. It is read-only: the verdicts are given by the owner at owner gate 2, never on the page and never in a claude.ai artifact.

Look at it first: screenshot it with headless Chrome (`<chrome> --headless=new --window-size=1440,1800 --screenshot=<png> file://{page}`)
and read the image: every screenshot shows, every link works.

Put the research on the ticket: add this line to its body (`Research:` is what stage 1 of the SDLC checks, and it names the
visited-url list):

{research_line}

Open the page beside the run in Orca's browser: `orca tab create --url file://{page} --split right --focus`.

Ask for the verdicts as an Orca decision gate on your task (owner gate 2 belongs to research-and-product-design):
`orca orchestration gate-create --task <id> --question "UI references {page}: mark each Good, Bad or Neutral" --options '["Approve","Send back"]'`.
Write each answer the owner gives as `{{"verdict": "good|bad|neutral", "note": "..."}}` in `<verdicts folder>/verdicts/<id>.json`, keyed by the reference id.

Put the verdicts on the ticket:
`$SOFTWARE_FACTORY/bin/sdlc reference-verdicts --references {references_file} --verdicts <verdicts folder> --page file://{page} --repo <owner/name> --ticket <n>`.
The command writes each verdict into {references_file}
and onto the ticket. From then on build only from the references marked good, avoid what the bad ones do, and ignore the neutral ones.
A folder of verdicts saved from an older claude.ai page is still read by the same command.

Link the page from the review page of the change that builds this screen, and carry the reference URLs into the PR description:
`bin/ship ui-references` fails a UI PR whose description does not cite them. Commit {references_file} with its shots/ (the walked screens and the captures), research.md, crawl.json,
walkthrough.json and the page;
when they are not already under the project's ui.research folder, copy them to
<ui.research>/<topic>/ first (default docs/research/ui/<topic>/).

Return JSON with `shown`: true once the page is open and the verdicts are on the ticket.
