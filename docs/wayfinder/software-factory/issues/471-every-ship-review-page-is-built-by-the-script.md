Status: wontfix
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# Every Ship Review Page Is Built By The Script

Moved to [issue #3](https://github.com/ThangVuNguyenViet/software-factory/issues/3).

## Why

Owner, 2026-11-05 ("agree"), from `/mnt/project-files/research/review-artifact-vs-markdown-2026-11-05.md`. `scripts/ship/review-page.mjs` builds the review page from markdown (`review.md`, `system.md`) and the screenshots with no model turn, and only its page carries the Ship button. Sessions still write review pages by hand ("Ship Review Ticket 32", "Paino Playhead Review"): 1,300 to 1,600 output tokens each against 300 for the same content in markdown, and no button, so the verdict costs a model turn too. The model should write only the markdown; the script writes the HTML.

## What changes

- `review-page.mjs` stamps the page it writes with the commit and a hash of its inputs (a `<meta name="ship-review">` tag).
- The ship-review procedure's publish step publishes only `DIR/review.html` from the script, and refuses (exits non-zero, says why) when the page is missing or its stamp names another commit.
- `ship` (or `verdict-server.py` for the button) refuses a verdict on a report folder whose `review.html` lacks the stamp for the commit being merged, so a hand-written page cannot pass the gate.
- The procedure's instructions say the model writes `review.md` and `system.md` only, never HTML.
- Pages for projects without screenshots (a docs-only change, a motion change like Playhead) still come from the script: it already renders with no `pairs/`.

## Acceptance

- [ ] `review-page.test.mjs` checks the stamp.
- [ ] A test shows the publish step and the verdict refuse a page without a matching stamp, and accept the script's page.
- [ ] One real ship run publishes a script-built page with a working Ship button (visual review).
