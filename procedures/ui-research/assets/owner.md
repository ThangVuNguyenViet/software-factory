# Show the owner

The references page is {page}.

Check it with `ao render --check {page}` and look at the image it returns: every screenshot shows, every link works. Then show it
with `ao render {page}`, and add it to the review page of the change that builds this screen. The worker gate now lets this session
write the screen's files. Carry the reference URLs into the PR description: `bin/ui-references` fails a UI PR whose description does not
cite them, and copy {references_file} with its shots/ into the project's ui.research folder (default docs/research/ui/<topic>/).

Return JSON with `shown`: true once the owner has the page.
