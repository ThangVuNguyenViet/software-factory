# Study each screenshot

The screen to build: {topic}

The captures, each with its screenshot path relative to {folder}:

{captured}

The crawl of each product's whole site, with one screenshot per layout (`layouts`, each with its url pattern, how many pages share it
and its screenshot relative to {folder}), and how many pages it read and could not read:

{crawled}

Open every screenshot that has no `error` (the read tool shows images), the captures and the layout shots both, and study them against
the screen to build. Layouts that look the same are one layout; a layout the crawl grouped with others but that looks different deserves
its own screenshot, taken with the command below. A capture with an
`error`, a blank image, a cookie wall or a login page is no reference: drop it, or capture another page yourself with headless
Chrome, `<chrome> --headless=new --window-size=1440,900 --screenshot={folder}/shots/<name>.png <url>`, or any browser tool your
harness has.

For each reference you keep, write two single lines in plain words:
- `takeaway`: the one thing this screen does that ours should do too, specific enough to check (layout, order, copy pattern, control).
- `avoid`: the one thing it does that ours should not.

Keep at least {minimum}. Return JSON with `studied`: a list of {"name", "url", "screenshot", "takeaway", "avoid"} (screenshot as given).
