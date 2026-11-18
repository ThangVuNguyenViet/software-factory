# Show the owner

The references page is {page}.

Look at it first: screenshot it with headless Chrome (`<chrome> --headless=new --window-size=1440,1800 --screenshot=<png> file://{page}`)
and read the image: every screenshot shows, every link works.

Put the research on the ticket: add this line to its body (`Research:` is what stage 1 of the SDLC checks, and it names the
visited-url list):

{research_line}

Publish it as a hosted page the owner can judge each reference on, through your harness's page adapter (source/README.md names
each): the page step's `files` are its screenshots and its `capabilities` the shared database the page needs. The owner marks each reference good, bad or neutral with a note;
the page keeps the verdicts in its shared database (collection `verdicts`), never in browser storage, and only the owner writes them.

Put the page on the ticket now, every reference still pending: save the page's `verdicts` collection (to a folder of
<id>.json files, or one JSON file; empty before the owner has looked) and run
`$SOFTWARE_FACTORY/bin/sdlc reference-verdicts --references {references_file} --verdicts <out_dir> --page <page link> --repo <owner/name> --ticket <n>`.
Do not wait for the verdicts: the owner gives them before `start <n>`, and `bin/sdlc-check --gate start` refuses a UI ticket until
every reference is judged. Once they are in, run the same command again; it writes each verdict into {references_file} and onto the
ticket. From then on build only from the references marked good, avoid what the bad ones do, and ignore the neutral ones.

Link the page from the review page of the change that builds this screen, and carry the reference URLs into the PR description:
`bin/ship ui-references` fails a UI PR whose description does not cite them. Commit {references_file} with its shots/ (the walked screens and the captures), research.md, crawl.json,
walkthrough.json and the page;
when they are not already under the project's ui.research folder (an AO session writes them in its own folder), copy them to
<ui.research>/<topic>/ first (default docs/research/ui/<topic>/).

Return JSON with `shown`: true once the page is published and linked on the ticket.
