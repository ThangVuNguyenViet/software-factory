---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 6: "okay agree")
---

# The grill runs on a browser page with grill-with-ui

The owner (4 Dec 2026): "instead of plain text grilling & the need me question, I want to use https://github.com/jasonku09/grill-with-ui. The worker need my grill can just spawn the browser of mine, taking my focus, and I'd answer questions there. also since it's html, there are places for prototype explanation, as well as graph/chart for system design, workflow/dataflow."

- The task's primary thread (ADR 0019) runs the grill with grill-with-ui in wait mode (Pi has no Monitor tool) and opens the page in the owner's default browser on the Mac with `open <url>`.
- A thread on brother-vm serves the page on the VM; the dispatcher opens an SSH tunnel from the Mac to its port, so threads still run on both machines.
- The Needs-you card shrinks to one line ("Grill ready: <task>" and the link), with no questions on it. This replaces ADR 0015's question cards.
- For UI tasks, Visualize draws the prototype inside the real app, and the owner's approval on that page counts as the prototype gate (ADR 0001).
- It is `batch-grill-me`'s browser mode, not a replacement: glossary entries and ADRs are written as answers settle, and the page's final design doc feeds `/to-spec`.

**Rejected:** question cards in Orca (ADR 0015); an Orca browser tab instead of the default browser; keeping primary threads on the Mac only; a separate prototype step after the grill.


## Note (owner, 6 Dec 2026): Needs you is a pointer to the page

The owner answers on pages in Chrome (grill, review, one-question pages, the waiting list); pages now open in the background, so Orca's Needs you is how he notices. The waiting list is the one source: each entry is mirrored to its task's Orca item as Needs you with one line and the page link, and leaves Needs you in the next sync once the page is answered (`dispatcher/needsyou.py`; GOD's router runs it as code in GOD's chat, the only place items can be written, woken by the "GOD needs-you sync" bot automation with a code precheck). The card never carries the question or its options; the page does. This replaces "never Needs-you cards".
