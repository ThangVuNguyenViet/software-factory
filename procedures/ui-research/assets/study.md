# Study each screenshot

The screen to build: {topic}

The captures, each with its screenshot path relative to {folder}:

{captured}

The crawl of each product's whole site, with one screenshot per layout (`layouts`, each with its url pattern, how many pages share it
and its screenshot relative to {folder}), and how many pages it read and could not read:

{crawled}

The trial of each product, every job done in every product with each screen in flow order (`shots/<product>/NN-<what>`), is in
{walkthrough_file}; its `matrix` compares them: per job and product, the steps to the end screen, what blocked it and the friction met.
A reference is the best screen for one job: for each job, find the product that does it best (fewest steps, least friction, clearest
screens, what the others lack) and pick its screen that shows why, past its sign-in (never a `gate` step), named by its product, its job
and its screenshot exactly as walkthrough.json gives them. Every job some product did gets at least one reference; the write step refuses
a reference from any other screenshot.

Open every walked screenshot (the read tool shows images) and study it against the screen to build. Open the captures and the layout
shots too: they show how each product sells and documents itself, which the write-up uses, but they are not references. When a screen
you need was not walked, go back and walk it (the use step), so it lands in walkthrough.json; a blank image, a cookie wall or a login is
never a reference.

For each reference you keep, write two single lines in plain words:
- `takeaway`: the one thing this screen does that ours should do too, specific enough to check (layout, order, copy pattern, control).
- `avoid`: the one thing it does that ours should not.

Look at the phone shot too when the product's capture has one (`phone`): a reference carries its product's capture `phone` and `fit`.

Keep at least {minimum}. Return JSON with `studied`: a list of {{"name", "job", "url", "screenshot", "phone", "fit", "takeaway", "avoid"}}
(job and screenshot as walkthrough.json gives them, phone and fit as the capture gives them; leave phone out when it has none).
