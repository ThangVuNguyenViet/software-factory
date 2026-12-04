---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 4: "okay agree")
---

# One readable format for everything the owner reads

The owner: "make sure the questions, the content are properly formatted. I've been seeing a wall of unreadable text" (4 Dec 2026). Cards on item 159 showed single 150–250-word paragraphs, inline "(1) (2)" lists, ids and hashes inside sentences, a "Deep dive" line first, and raw `<!-- god-review-spec -->` titles.

The format applies to cards, relayed reports, grill rounds and GOD's chat:
- The first line says what happened or what is needed.
- At most 5 bullets follow, one fact each, with a blank line between blocks.
- A card comment stays under about 120 words. The full report is attached as a file.
- Ids, hashes, paths and the "Deep dive: worker …, session …" line go on a last `Refs:` line. This moves the `~/AGENTS.md` rule that put the Deep dive line first.
- Link and card titles use the PR or task title, never the spec text.
- Only line breaks and `- ` bullets, until we confirm that Orca renders Markdown in comments.

Workers write to this format. The dispatcher checks it with plain code: a paragraph over about 60 words, or an inline "(1) (2)" list, goes back to the worker.

**Rejected:** GOD rewriting reports (costs tokens and breaks the 3 Dec "relay unchanged" rule).
