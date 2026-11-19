# Research: {issue[title]}

The owner filed {issue[url]} as {kind}. Research it before anything is decided or built: what competitors and similar products do, and
the state of the art, from real products tried for real, with their screens captured.

Follow the ui-research procedure of the run's pinned software-factory, {software_factory}:

    {software_factory}/bin/skill-run {software_factory}/procedures/ui-research --workdir . --input start.json

with a start.json of `topic`, `screen` and `minimum` for this {kind}. Its research folder is `$UI_RESEARCH_HOME`: crawl.json (every
visited url, every url not read and why), walkthrough.json, research.md citing the pages read and flows walked, references.json with a
screenshot for each reference, and the references page it publishes. The owner does every sign-in; never connect a real shop or
channel, pay or publish anything.

The owner's note on the last research, which this research must answer (empty on the first pass): {note}

## The issue

{issue[body]}

Answer with `folder` (the topic folder holding research.md), `summary` (three sentences at most: what to take, what to avoid) and
`page` (the references page's link, or "").
