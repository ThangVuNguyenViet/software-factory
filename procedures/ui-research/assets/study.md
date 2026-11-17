# Study each screenshot

The screen to build: {topic}

The captures, each with its screenshot path relative to {folder}:

{captured}

Open every screenshot that has no `error` (the read tool shows images) and study it against the screen to build. A capture with an
`error`, a blank image, a cookie wall or a login page is no reference: drop it, or capture another page yourself with headless
Chrome, `<chrome> --headless=new --window-size=1440,900 --screenshot={folder}/shots/<name>.png <url>`, or any browser tool your
harness has.

For each reference you keep, write two single lines in plain words:
- `takeaway`: the one thing this screen does that ours should do too, specific enough to check (layout, order, copy pattern, control).
- `avoid`: the one thing it does that ours should not.

Look at the phone shot too when the capture has one (`phone`).

Keep at least {minimum}. Return JSON with `studied`: a list of {"name", "url", "screenshot", "phone", "fit", "takeaway", "avoid"}
(screenshot, phone and fit as given; leave phone out when the capture has none).
