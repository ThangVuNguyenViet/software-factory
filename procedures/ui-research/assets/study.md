# Study each screenshot

The screen to build: {topic}

The captures, each with its screenshot path relative to {folder}:

{captured}

The crawl of each product's whole site, with one screenshot per layout (`layouts`, each with its url pattern, how many pages share it
and its screenshot relative to {folder}), and how many pages it read and could not read:

{crawled}

The hands-on walk of each product, every screen in flow order (`shots/<product>/NN-<what>`), is in {walkthrough_file}. A reference is one
of those screens: a screen of the product in use, past its sign-in (never a `gate` step), named by its product and its screenshot exactly
as walkthrough.json gives them. The write step refuses any other screenshot.

Open every walked screenshot (the read tool shows images) and study it against the screen to build. Open the captures and the layout
shots too: they show how each product sells and documents itself, which the write-up uses, but they are not references. When a screen
you need was not walked, go back and walk it (the use step), so it lands in walkthrough.json; a blank image, a cookie wall or a login is
never a reference.

For each reference you keep, write two single lines in plain words:
- `takeaway`: the one thing this screen does that ours should do too, specific enough to check (layout, order, copy pattern, control).
- `avoid`: the one thing it does that ours should not.

Keep at least {minimum}, from at least {minimum} products. Return JSON with `studied`: a list of {"name", "url", "screenshot", "takeaway", "avoid"} (screenshot as given).
