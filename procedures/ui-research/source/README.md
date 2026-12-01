# ui-research

The research step for big new UI, run before any screen file is written. `SKILL.md` is the procedure; `scripts/` holds its script steps
and `assets/` the task templates of its agent steps.

- `scripts/crawl.py` reads every same-site page of each product into crawl.json and screenshots one page per layout.
- `scripts/write_walkthrough.py` refuses a product nobody used, a job without its end screen or states, or a step without its screenshot, and lists the accounts to ask the owner for.
- `scripts/write_research.py` writes research.md and refuses a claim that cites a page the crawl never read.
- `scripts/write_references.py` takes a reference only from a screen walked past the sign-in and checks references.json.
- `scripts/page.py` draws the read-only references page; the owner's marks go into references.json from the chat.

Output lands in `docs/research/ui/<topic>/` in the project (`UI_RESEARCH_HOME` overrides it).
`tests/test_ui_research.py` and `tests/test_ui_research_crawl.py` run the script steps.
