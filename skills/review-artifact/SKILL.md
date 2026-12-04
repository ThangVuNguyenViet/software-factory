---
name: review-artifact
description: "Create the visual review page for a pull request so the owner can decide Merge / Send back / Hold in seconds by looking, not reading. The page is built by one script (bin/ship review-page review) from two short files the model writes, review.md and system.md: Archify graphs on the left, and a click on a node shows that node's diff on the right; every non-UI hunk of the PR is reachable from a node, and UI changes are shown only through the reviewer's before/after screens. It lives in ~/review-staging/<repo>-pr-<n>/, never in the repo or on GitHub. The PR's implementor builds it as the last step of its job and names its path in worker_done. The page reuses the reviewer's verified verdict and evidence when a reviewer ran, and says \"Review: none\" when none did. Use this skill whenever the user asks for a \"review artifact\", \"review page\", \"PR review page\", \"visual PR summary\", \"ship review\", a handoff page, or a structured summary to review a PR before merging, and whenever a PR needs its review page, even if the user only says \"open the PR\"."
---

# Review Artifact

The owner reviews by looking. Every section that explains a change is a graph or a screen, and words only label and caption them. You write two small Markdown files; the script draws the page, reads the diff and counts the coverage, with no model turn (owner, 2026-12-04, item 196).

## What never counts as visual

The owner refused all of these (28 Nov). Do not produce them, even as a fallback, even for a backend-only PR:

- ASCII or Unicode drawings of any kind: box-drawing characters, framed text figures, arrows typed in text.
- A Markdown-only page whose "visual" is a table, a bullet list or a code block.
- A hand-drawn SVG or a hand-written HTML page. The script is the only page builder.

## Who builds it, and when

The PR's implementor builds the page as the last step of its job, for the PR's head, after any Must-Fix round, and names the page's path in its `worker_done` (owner, 2026-12-04, item 192). No one else picks it up later. It is built once per head and rebuilt only when the owner asks for a change.

## Evidence comes from the independent reviewer, when one ran

A PR may get one fresh independent reviewer at a frozen head; the implementor decides by its own judgement of size and risk with `bin/critic-decide`, and a PR it judges small gets none (`sdlc/WORKFLOW.md`, step 7). When one ran, the page shows that review and does not redo it. Why: the author of the page must not be the one who decides what the evidence is, and two captures of the same screen disagree.

- The reviewer owns: the verdict (Must-Fix first, or Approve), its model and effort, the reviewed base and head SHAs, the checks it ran, and the sha256 of every evidence file.
- For UI changes the reviewer captures before (base) and after (head) screenshots per scenario and named viewport, and reviews the affected screen flow. Where the repo has a saved screen map (`docs/ui/journeys.json`) with a generator (baron: `pnpm ui:graph`), the screen-flow graph is that script's output.
- For a change to services, APIs, data models, queues, workflows or dataflow the reviewer also draws the before and after graphs and reports design Must-Fix items; you reuse those graphs and that verdict.
- You **reuse** those files. When a reviewer ran, never take screenshots or re-run the reviewer's checks to fill a gap. Existing screenshots in the PR are claims, not evidence.
- Stale evidence (the fixes moved the head), missing or unverified evidence is a warning line in review.md next to the reviewed head and the current head. It never starts a second review, and the page is still built.

**No reviewer ran.** Build the page anyway. review.md says "Review: none" and shows the implementor's own report and test output, labelled as the author's. For a screen change, the implementor captures before (base) and after (head) screenshots itself and labels each one "author capture, not independently reviewed".

## What you write: review.md and system.md

Both go in `~/review-staging/<repo>-pr-<n>/`, with `base.txt` (the reviewed base SHA) and `request.json` (`{"commit": "<head sha>", "pr": "<n>"}`), or pass `--base` and `--head`.

**review.md**, under 150 words: the verdict line (the reviewer's, or "Review: none"), Blocking, Owner decisions, Rejected, the checks with exact counts (name a failure that also fails on main, with the main SHA), and the reviewer's before/after screenshots as `![before](shots/x.before.png)` pictures (the script embeds them).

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

You do not count coverage and you do not list leftovers: every non-UI hunk no node claims goes into the page's automatic **Other changes** node. If Other changes holds something the owner should see in a graph, add a node or a line to a `nodes` block and build again.

**UI code stays off the page.** The owner reviews UI through the UI itself (before/after screens and the flow), never through UI code: files that the project's ship.json `ui` globs mark as UI (`ui/references.mjs` `uiGlob`, the same definition `bin/ship ui-references` and `ui-audit` use; tests are exempt) are left out of the panel, and the page only says "N UI hunks, see the screens". The before/after pictures go in review.md.

## Build it

```sh
bin/ship review-page review --dir ~/review-staging/<repo>-pr-<n> --git <checkout of the repo> --pr <n> --repo <owner/repo>
```

(`node <software-factory>/review/review-page.mjs review ...` from another repository.) It reads the diff `base..head` from the checkout (read-only), draws each Mermaid graph with Archify (`libexec/archify_graph.py`, whose `finalize` validates layout, routes and both themes), and writes `index.html` in the folder. The page: review.md, the coverage numbers (hunks, claimed by a node, in Other changes, UI hunks), then the graphs on the left and the diff panel on the right (stacked on a narrow screen). A click on a node, or on its chip under the graph, shows its hunks file by file with their line ranges; a second click clears the panel. It works from `file://` with no network, in light and dark.

It prints the coverage line and warnings (a `nodes` line naming a node not in the graph, a claim that matches no hunk, a graph Archify could not draw, which keeps its Mermaid box). Nothing refuses; fix what the warnings name and build again.

Where GOD's gate exists (`~/.orca/bots/god/bin/review-gate.mjs`), write the evidence placeholders in review.md (`{{review:block}}`, `![before]({{evidence:<scenario>.before}})`) and run `assemble --draft <the page>` on the script's page; without the gate, print each embedded file's sha256 next to its picture in review.md.

## Check it before handing it over (receipts, not pictures)

Owner rule, 2026-12-03: **never look at the picture of a graph or diagram on this page** ("they're token wasting"). Do not screenshot an Archify figure to judge it, crop it, or fix its layout by eye. The receipts are:

1. The build's coverage line and its warnings: every non-UI hunk is claimed by a node or in Other changes, so coverage is 100% by construction; report the three numbers and the UI count.
2. No graph fell back to its Mermaid box (no "could not draw" warning), or the warning is reported.
3. The page's size (each Archify graph is about 0.8 MB): under 50 MB for an Item attachment; over 512 KB it does not show inline in an Orca chat, so name the path.

Report the receipts, the size and the path, not how the page looks.

## Delivery: Orca only

The decision happens in Orca. Name the page's path (`~/review-staging/<repo>-pr-<n>/index.html`) in `worker_done`; the coordinator opens it for the owner as a rendered tab (`orca tab create --url file://<path> --split right --focus`). The page carries no decision UI; the owner gate carries the options Merge / Send back / Hold. Never publish it with `orca artifacts share` (a link outside this Mac) unless the owner explicitly allowed it for this PR.

**Nothing goes to GitHub.** Do not commit the page or its pictures, do not link or embed them in the PR body, and never upload them to a public host. The PR body carries the merge command and the review verdict line as text. Never put private URLs, tokens or customer data in the page.

In `worker_done`, report the PR head SHA, the approval path (or "Review: none"), the page's path and size, and the coverage line.
