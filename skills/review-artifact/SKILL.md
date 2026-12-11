---
name: review-artifact
description: "Create the visual review page for a pull request so the owner can decide Merge / Send back / Hold in seconds by looking, not reading. The page has two parts and nothing else (owner, 2026-12-04): Screens (the UI atlas: real screenshots as graph nodes, coloured by what the PR changed, only when the PR changes UI) and System (the workflow / dataflow / architecture graph, a click on a node shows that node's diff). It is built by one script (bin/ship review-page review) from system.md and ui-atlas.json, and lives in ~/review-staging/<repo>-pr-<n>/, never in the repo or on GitHub. The PR's implementor builds it as the last step of its job and names its path in worker_done. Use this skill whenever the user asks for a \"review artifact\", \"review page\", \"PR review page\", \"visual PR summary\", \"ship review\", a handoff page, or a structured summary to review a PR before merging, and whenever a PR needs its review page, even if the user only says \"open the PR\"."
---

# Review Artifact

The owner reviews by looking, and the page has exactly two parts (owner, 2026-12-04: "the review artifact should only have 2 parts: UI diff and the system / workflow / dataflow diff graph. That's all."):

1. **Screens**, only when the PR changes UI: the UI atlas, a graph whose nodes are real screenshots joined by the links between them. Green added, red removed (the base's picture), yellow changed (its structure or its pixels), plain unchanged, so the whole app flow is on the page and the change sits in it. A click on a screen opens its states or components as screenshot nodes, joined like a statechart; a click on a changed node shows its before picture beside its after picture. No slider. The caption "N UI hunks, see the screens" stays. UI code is never on the page: UI is reviewed in the UI itself.
2. **System**: the Archify graph(s) of the change (workflow, dataflow, architecture, sequence, lifecycle), a click on a node shows its diff on the right, the Other changes node, and one coverage caption (non-UI hunks, claimed, in Other changes, UI hunks).

Both parts show the change **in place, against how it works today** (owner, 5 Dec 2026: current screens, flows and graphs as context on every page): the atlas draws the whole app flow with the changed screens marked, not only the changed screens; each System graph draws enough of today's workflow or data flow as `:::context` nodes (callers, inputs, where the output goes) that a changed node is read where it sits.

A part with nothing to show is not drawn. A docs-only or tiny PR still shows System: when system.md draws no graph the builder draws one node, "N files changed", claiming every non-UI file.

The page carries one small title line (PR number, title, short head SHA) and an invisible `<meta name="pr-head">` the gate reads. It has **no** verdict banner, "Review: none", merge line or Copy button, checks or stats tables, steps, intro or summary prose, "what changed" text or reviewer prose. That information goes elsewhere: the verdict line, the head SHA and the review state go in `worker_done`; the dispatcher merges with `gh pr merge <n> --merge` on the owner's Merge, never pinned to a head.

## What never counts as visual

The owner refused all of these (28 Nov). Do not produce them, even as a fallback, even for a backend-only PR:

- ASCII or Unicode drawings of any kind: box-drawing characters, framed text figures, arrows typed in text.
- A Markdown-only page whose "visual" is a table, a bullet list or a code block.
- A hand-drawn SVG or a hand-written HTML page. The script is the only page builder.

## Who builds it, and when

On a dispatcher task the PR's Opus reviewer builds the page (ADR 0046, owner 2026-12-09), after its approve or its third request changes, for that head, and records it with `bin/dispatch worker-done <task> --role review --pr <n> --review-page <path>`. Outside the dispatcher, the worker that opened the PR builds it as the last step of its job and names its path in `worker_done`. It is built once per head and rebuilt only when the owner asks for a change. After a third request changes, the Must-Fix still open go on the page (a short list in system.md), so the owner sees what he merges.

## Evidence comes from the reviewer

Every PR gets one fresh Opus reviewer, at most 3 rounds (`sdlc/WORKFLOW.md`, step 7). When one ran, the page reuses its captures and graphs and does not redo them: the author of the page must not decide what the evidence is, and two captures of the same screen disagree.

- For UI changes the atlas comes from the repo's own deterministic command (baron: `pnpm ui:review <base>..<head> --out <folder>`), which reads the baselines at the base and the head from git. Do not hand-draw a screen flow.
- For a change to services, APIs, data models, queues, workflows or dataflow the reviewer also draws the before and after graphs; you reuse them in system.md.
- When a reviewer ran, never take screenshots to fill a gap. With none, the implementor captures before and after itself. Existing screenshots in the PR are claims, not evidence.
- The reviewer's verdict, its checks and its stale-evidence warnings go in `worker_done`, never on the page.

## What you write: system.md, and ui-atlas.json from the repo's command

Both go in `~/review-staging/<repo>-pr-<n>/`, with `base.txt` (the reviewed base SHA) and `request.json` (`{"commit": "<head sha>", "pr": "<n>"}`), or pass `--base`, `--head` and `--pr`.

**system.md**: one `#` heading per graph, one caption line, a ```` ```mermaid ```` flowchart (`:::changed` for what the PR changes, `:::context` for what it only touches), and right after it a ```` ```nodes ```` block saying which files and lines each node covers:

````markdown
# Where the recommendation module comes from

Before, the module lived here; after, recsys.json pins the release and the fetch script unpacks it.

```mermaid
flowchart LR
  pin["recsys.json pins v0.1.0"]:::changed --> fetch["scripts/recsys.mjs fetches the tag"]:::changed
  fetch --> folder["recommendation-module/ (ignored)"]:::context
```

```nodes
pin: recsys.json
fetch: scripts/recsys.mjs, orca.yaml:12-20
gone: tenants/kfc/**
```
````

One line per node: `<node id>: <path or glob>[:from-to], ...`. No range claims every hunk of the file; a range claims the hunks whose changed lines overlap it, in the head's lines (the base's for a deleted file). A node may claim what another claims. A node id must be one of the graph's nodes; a node that changes nothing needs no line. Write it from `git diff --stat <base>..<head>`, not from memory: whole files and globs first, ranges only where one file feeds two nodes.

You do not count coverage and you do not list leftovers: every non-UI hunk no node claims goes into the automatic **Other changes** node. If Other changes holds something the owner should see in a graph, add a node or a line to a `nodes` block and build again.

**ui-atlas.json** (and the pictures it names), only when the PR changes UI; written by the repo's own command, never by hand (omit it otherwise, and the Screens part is not drawn). One generic shape, so any repo can write it (a Flutter app from its golden tests):

```json
{ "nodes": [
    { "id": "screen:/", "parent": null, "kind": "screen", "label": "home", "status": "changed", "before": "atlas/home.before.png", "after": "atlas/home.after.png" },
    { "id": "state:/#booking", "parent": "screen:/", "kind": "state", "label": "booking", "status": "added", "after": "atlas/home-booking.png" } ],
  "edges": [ { "from": "screen:/", "to": "screen:/pairing", "label": "Pairing guide", "status": "same", "kind": "link" } ] }
```

A node is a screen, component or state; `parent` is the screen or component it belongs to (null = on the app flow); `status` is added, removed, changed (structure or pixels) or same; `before` and `after` are the base's and the head's picture (paths relative to the folder; added has `after` only, removed `before` only). Edges join two top-level nodes (the app flow, `label` the link's text) or two nodes of one parent (that screen's deep dive: a declared `transition`, else the order the tests `visit` them). The builder lays the graph out, downscales the pictures (under 10 MB a page) and draws it offline; an old screens.json (`pairs`, `flow`, `atlas`) is still read but draws nothing.

**UI code stays off the page.** Files that the project's ship.json `ui` globs mark as UI (`ui/references.mjs` `uiGlob`, tests exempt) are left out of the panel, and the page only says "N UI hunks, see the screens".

There is no review.md: nothing the page used to say in prose is rendered any more.

## Build it

```sh
bin/ship review-page review --dir ~/review-staging/<repo>-pr-<n> --git <checkout of the repo> --pr <n>
```

(`node <software-factory>/review/review-page.mjs review ...` from another repository.) It reads the diff `base..head` from the checkout (read-only), draws each Mermaid graph with Archify (`libexec/archify_graph.py`, whose `finalize` validates layout, routes and both themes), and writes `index.html` in the folder. A click on a node, or on its chip under the graph, shows its hunks file by file with their line ranges; a second click clears the panel. It works from `file://` with no network, in light and dark.

When the PR changes a state machine or a multi-step flow, add its checked statechart to System: model it with the `statechart` skill on the PR's head (and on its base when the flow existed before), run archify `finalize` on each `chart.lifecycle.json`, and name in system.md the rules TLC checked, the model's bounds (such as at most 2 send backs) and the results of the skill's "Tie the model to the code" checks (handlers, path replays, the trace of real logs). A rule that breaks is a Must-Fix before the page is built, never something the owner finds on the page.

It prints the coverage line and warnings (a `nodes` line naming a node not in the graph, a claim that matches no hunk, a graph Archify could not draw, which keeps its Mermaid box). Nothing refuses; fix what the warnings name and build again.

Where GOD's gate exists (`~/.orca/bots/god/bin/review-gate.mjs`), it verifies the reviewer's manifest, not the page.

## Check it before handing it over (receipts, not pictures)

Owner rule, 2026-12-03: **never look at the picture of a graph or diagram on this page** ("they're token wasting"). Do not screenshot an Archify figure to judge it, crop it, or fix its layout by eye. The receipts are:

1. The build's coverage line and its warnings: every non-UI hunk is claimed by a node or in Other changes, so coverage is 100% by construction; report the three numbers and the UI count.
2. No graph fell back to its Mermaid box (no "could not draw" warning), or the warning is reported.
3. The page's size (each Archify graph is about 0.8 MB): under 50 MB for an Item attachment; over 512 KB it does not show inline in an Orca chat, so name the path.

Report the receipts, the size and the path, not how the page looks.

## Delivery: the Mac page server

Name the page's path (`~/review-staging/<repo>-pr-<n>/index.html`) in `worker_done` and record it with `bin/dispatch worker-done`. The one Mac page server (localhost:8765, launchd `com.software-factory.pages`) serves it with the Merge, Send back and Hold buttons and it opens in the owner's Chrome; Orca's own Needs-you item links it, with no options on the item (ADR 0046). The page you build carries no decision UI of its own; the server adds the buttons. Never publish it with `orca artifacts share` (a link outside this Mac) unless the owner explicitly allowed it for this PR.

**Nothing goes to GitHub.** Do not commit the page or its pictures, do not link or embed them in the PR body, and never upload them to a public host. Never put private URLs, tokens or customer data in the page.

In `worker_done`, report the PR head SHA, the review verdict line (or "Review: none"), the page's path and size, and the coverage line: this is where the information the page no longer carries lives.

## Opening the page

A page the owner should see opens in Google Chrome with focus: `open -a 'Google Chrome' <url>` (plain `open <url>` when Chrome is missing). The dispatcher does this itself once the page is recorded with `bin/dispatch worker-done`.
