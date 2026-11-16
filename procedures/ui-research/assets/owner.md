# Show the owner

The references page is {page}.

Look at it first: screenshot it with headless Chrome (`<chrome> --headless=new --window-size=1440,1800 --screenshot=<png> file://{page}`)
and read the image: every screenshot shows, every link works. Then show it to the owner the way your harness shows a page (publish it,
or attach it), and link it from the review page of the change that builds this screen.

Put the research on the ticket: add this line to its body (`Research:` is what stage 1 of the SDLC checks, and it names the
visited-url list):

{research_line}

Carry the reference URLs into the PR description: `bin/ship ui-references` fails a UI PR whose description does not cite them. Commit
{references_file} with its shots/, research.md, crawl.json, walkthrough.json with the walked screenshots under shots/ and the page; when they are not already under the project's ui.research folder (an AO session
writes them in its own folder), copy them to <ui.research>/<topic>/ first (default docs/research/ui/<topic>/).

Return JSON with `shown`: true once the owner has the page.
