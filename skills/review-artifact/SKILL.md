---
name: review-artifact
description: Create the visual review page for a pull request so the owner can decide Merge / Send back / Hold in seconds by looking, not reading. Every artifact is a rendered, self-contained, theme-aware HTML page built from rendered mdxcn components (steps, compare tables, stats, checks, file diffs), Archify diagrams for every graph, and the independent reviewer's before/after screenshots with sliders, plus PNG captures of those visuals for the PR body. The page reuses the reviewer's verified verdict and evidence; it never captures its own. Use this skill whenever the user asks for a "review artifact", "review page", "PR review page", "visual PR summary", "ship review", a handoff page, or a structured summary to review a PR before merging, and whenever a PR needs its review page, even if the user only says "open the PR".
---

# Review Artifact

The owner reviews by looking. An artifact is visual or it is not done: every section that explains a change is a rendered picture, and words only label and caption the pictures.

## What never counts as visual

The owner refused all of these (28 Nov). Do not produce them, even as a fallback, even for a backend-only PR:

- ASCII or Unicode drawings of any kind, including mdxcn's fenced "framed" figures (`+---[ TITLE ]---+`), box-drawing characters, arrows typed in text.
- A diagram that only exists as source (Mermaid, YAML, JSON) in a code block.
- A Markdown-only artifact whose "visual" is a table, a bullet list or a code block.
- Arrows typed between labels (`a → b → c`) presented as a flow.
- A hand-drawn SVG, or an mdxcn `GraphFlow`, standing in for a diagram. Every graph is an Archify diagram (below).

If a figure is not drawn as shapes and lines in a browser, it is not a figure.

## Evidence comes from the independent reviewer

Every PR is reviewed first by a fresh independent reviewer at a frozen head. The page shows that review; it does not redo it. Why: the author of the page must not be the one who decides what the evidence is, and two captures of the same screen disagree.

- The reviewer owns: the verdict (Must-Fix first, or Approve), its model and effort, the reviewed base and head SHAs, the checks it ran, and the sha256 of every evidence file.
- For UI changes the reviewer captures and inspects before (base) and after (head) screenshots per scenario and named viewport, reviews the affected screen-flow graph (entry, navigation, states, exits), and reports golden coverage. Where the repo has a saved screen map (`docs/ui/journeys.json`) with a generator (baron: `pnpm ui:graph`), the screen-flow graph is that script's output (changed screens highlighted with their states, neighbours dimmed, run on the reviewed diff): use it as the graph and add by hand only what the diff adds (a new screen, a new transition), instead of drawing from scratch. Finalize it with Archify and judge it by the finalize receipt, file size and contents, never by looking at it.
- For UI changes the reviewer takes the repo's saved baselines (`docs/ui/baseline`, or the repo's equivalent) as its "before", and notes whether its own capture of the unchanged screens differs from the promoted images. The review is one fresh Opus session at medium effort, one round (`sdlc/WORKFLOW.md`, step 7).
- For a change to services, APIs, data models, queues, workflows or dataflow the reviewer also draws the before and after system, workflow or dataflow diagrams (`design.diagrams` in its manifest) and reports design Must-Fix items; you reuse those diagrams and that verdict and draw none of your own.
- You **reuse** those files. Never take screenshots, redraw the screen flow from your own capture, or re-run the reviewer's checks to fill a gap. Existing screenshots in the PR are claims, not evidence.
- Missing, stale (head moved) or unverified evidence means the review is incomplete: send it back to review and stop. There is no owner handoff without a verified approval for the PR's current head.

## The artifact

One self-contained `.html` file, committed at `docs/reviews/<YYYY-MM-DD>-pr-<n>-<slug>.html`, plus PNG captures of its figures at `docs/reviews/assets/pr-<n>-<figure>.png`.

- Self-contained: inline CSS, JS, data and images (`data:` URIs); fonts from Google Fonts at most. It opens from disk. Why: Orca's attachment preview serves pages with CSP `img-src 'self' data:`, so a local path or remote URL renders blank.
- Theme-aware: CSS variables (`--bg`, `--fg`, `--muted`, `--border`, `--accent`) with `prefers-color-scheme` light and dark values; in Orca read Orca's tokens first (`var(--background, …)`). Never light-only colours.
- Built for the PR's current HEAD; the header names that SHA and the reviewed base.
- Size, measured on Orca 1.4.279: under **512 KB** to show inline in an Orca chat (orca-chat-visuals); under **800 KiB** of request JSON for `orca artifacts share` (10 MiB is the cloud limit, via the browser upload page); under **50 MB** per file for an Item attachment (`orca bot item comment --file`, 64 MiB per message). A page with full-size UI screenshots is usually over 512 KB: attach it to the Item and show a captured PNG inline. If it is over 50 MB, use the gate's `--downscale` (recorded, hash-linked); never drop a scenario.

## Drawing the page: mdxcn components, rendered

Built from the real mdxcn React components (dashed frames, `[ TITLE ]`, accent colour, motion), compiled into one HTML file. Never paste mdxcn's fenced ASCII; render the components. Why: the owner reads shapes, and the fenced text is what they rejected.

The starter is `assets/mdxcn-page/` (Vite + React + Tailwind v4 + `vite-plugin-singlefile`, with the components from mdxcn.dev's registry and their `graph-frame` utilities in `styles.css`):

1. Copy `assets/mdxcn-page/` to a scratch folder and run `npm install`.
2. Write `diffdata.json` (`{ "stat": <git diff --stat>, "diff": <key hunks> }`) from the reviewed base and head.
3. Rewrite `main.tsx` for this PR (structure below). Keep its `Section`, `Copy`, lane toggle and `DiffLines` helpers. Where reviewer evidence goes, write the gate placeholders as literal strings: `{{review:block}}`, `{{evidence:<scenario>.before}}`, `{{evidence:<scenario>.after}}`, `{{evidence:flow}}` (images) or `{{evidence-text:flow}}` (a text flow file).
4. `npx vite build` → `dist/index.html` is the draft. It must contain no `data:` image of its own.

A component missing from the starter: `curl -sL https://mdxcn.dev/r/<slug>.json`, write each `files[].content` to its `files[].path`, and add any `css` entries to `styles.css`. Catalogue and props: https://mdxcn.dev/llms.txt.

| The change is about | Figure |
|---|---|
| Any graph: a path changing, branches, a statechart, an architecture, a screen flow | **Archify** diagram (read `~/.agents/skills/archify/SKILL.md`, run its `finalize`, embed the finalized output). For BEFORE/AFTER, one finalized diagram per lane with a lane toggle |
| How something proceeds or closes | `Steps` (`state` done / now / next) |
| Outcomes, before vs after | `GraphCompare` |
| Test, file and timing numbers | `GraphStat` |
| Checks the reviewer ran | `GraphCheck` with the exact counts as notes |
| Files and lines changed | `GraphDiff` with a footer total |
| A screen | The reviewer's before/after screenshots with a draggable slider, per scenario and viewport |

Why Archify for every graph: its `finalize` validates layout, routes and both themes, which a hand-drawn SVG or a `GraphFlow` row does not. For a UI change, the screen-flow diagram follows the reviewer's flow graph (same entry, states and exits) and the reviewer's flow file is shown beside it.

## Build through the gate

Where GOD's gate exists (`~/.orca/bots/god/bin/review-gate.mjs`), the artifact is assembled, never hand-edited:

```sh
node bin/review-gate.mjs assemble --approval state/approvals/<key>.json --draft dist/index.html --out docs/reviews/<…>.html
```

It refuses a stale approval (live head or base moved), changed evidence bytes, a missing scenario or flow, and any image that is not reviewer evidence. For HTML it embeds each verified file as a `data:` URI and writes `<out>.review.json` with the hashes. After `assemble`, do not touch the file: `check` (run by `bin/item-needs-you.mjs` before it posts the ask) re-derives every embedded image against the approval and refuses an edited or hand-made copy. Without the gate (another bot or repo), embed the same reviewer files yourself, and print their sha256 next to each figure.

## Page structure

1. **Header**: PR `#<n>` (`<owner>/<repo>`), branch, reviewed base and HEAD short SHAs, and the merge command as one plain line (`gh pr merge <n> -R <owner/repo> --squash --delete-branch`), not a card.
2. **Independent review**: `{{review:block}}` (verdict, reviewer model and effort, reviewer id, base/head, evidence hashes).
3. **The change, drawn**: the main figure first, with a one-line caption. Before/after side by side, or a toggle.
4. **Supporting figures**: the screen flow, the screenshots, the architecture, as picked above.
5. **Checks**: pass/fail badges per command with exact counts, from the reviewer's checks. Name failures that also happen on main, with the main SHA.
6. **Built on top of and reuse**: the files extended, drawn as a bar of kept vs added vs removed lines per file.
7. **Coverage**: `GraphStat` or a small table from `assets/coverage.mjs` (below): "X of Y hunks accounted for", the mechanical files with why, and a list "not covered: file, lines". An empty list is the proof; a non-empty list is shown, never hidden and never blocks.
8. **Diff**: collapsed (`<details>`), the `git diff --stat` and the key hunks, coloured.

Prose: one caption per figure. Under 150 words on the page outside the diff, at most two figures per section with a caption between them.

Optional sections, when they earn their place (the Lens extras): a per-behaviour table (**has a test** / **untested**, one row per behaviour the change adds or alters, naming the test), and a short ship order with its checks (what to merge or deploy first, and the command or check that confirms each step).

## Coverage: leave no blind spot

Advice, not a rule; the script never refuses and calls no model. Build the accounting from the diff, never from memory: run `git diff -U0 <base>...<head>`, then write `coverage.json` with one entry per file or hunk, each covered by a named figure, a one-line plain-words note, or marked mechanical (rename, generated file, lockfile, binary):

```sh
node assets/coverage.mjs --base <base> --head <head> [--repo <dir>] [--accounting coverage.json] [--out coverage.result.json]
```

It lists every changed file and hunk, matches them against `coverage.json` (the format is in the script header), and writes `coverage.result.json` with the covered, mechanical and not-covered lists and the counts. Binary files, lockfiles and pure renames are listed as mechanical on their own. It proves each hunk is accounted for, not that the explanation is right; the independent reviewer still judges that. Put the counts and the not-covered list in the Coverage section.

## Check it before handing it over (receipts, not pictures)

Owner rule, 2026-12-03: **never look at the picture of this page or of any figure on it.** Do not screenshot it to judge it, open it to see it, crop it and view the crops, or fix its layout by eye. Visual judgement and screenshots are for the owner's app UI, in a session with the UI skills loaded, and the reviewer's product screenshots are for APP UI changes only. This page is checked by what the tools say and by what is in the file:

1. Each Archify figure's `finalize` receipt says it passed (layout, routes, both themes). A failed receipt is fixed in the diagram's JSON, then finalized again.
2. The assembler's own check output has no errors, and the assembled file is under the size limits above (512 KB for an Orca chat, 800 KiB for `orca artifacts share`).
3. No missing data: grep the HTML for each `src`/`data:` image (none empty, none a path that does not resolve), every figure the Evidence section names is present, and the Coverage result (`coverage.result.json`) shows no not-covered hunk, or the Coverage section lists it.
4. The PNG crops for the PR body (`docs/reviews/assets/pr-<n>-<figure>.png`) are made by script (headless Chrome capture, then `sips -c <height> <width> --cropOffset <y> <x>`) and not inspected. Check only that each file exists and is not empty (a few hundred bytes means the capture ran too early: rerun it with `--virtual-time-budget=5000`).

Report the receipts, sizes and file paths, not how the page looks.

## Delivery: two outputs

**Owner-facing (Orca).** The decision happens here. Attach the assembled HTML to the Item and let Orca's ask carry the decision: `bin/item-needs-you.mjs --file <page> --approval <approval>` posts the ask (`item set --status needs-you` with `--ask` and the options Merge / Send back / Hold, or whatever the caller uses). The page carries no decision UI and the ask carries the options. Show the page or its main PNG inline (orca-chat-visuals) so the owner sees it without opening anything. Never publish it with `orca artifacts share` (a link outside this Mac) unless the owner explicitly allowed it for this PR.

**GitHub copy.** GitHub cannot run the page, so its images carry the review there.
- Commit the HTML and PNGs on the PR branch (`node scripts/commit-paths.mjs` where the repo has it).
- PR body: header line with a link to the HTML, the merge command, the review verdict line, and each figure as an image.
- Link images as `https://github.com/<owner>/<repo>/blob/<commit-sha>/docs/reviews/assets/pr-<n>-<figure>.png?raw=true`; this works for private repos, where `raw.githubusercontent.com` returns 404, and keeps the repo's access rules.
- Never upload screenshots or pages to a public host (gist, imgur, public bucket, public Pages, a shared Orca Artifact link) without the owner's explicit permission for that PR. If the only route is public, leave images out of the GitHub copy and point to the Orca Item instead.
- Never put private URLs, tokens or customer data in either output.

Report the PR head SHA, the approval path, the HTML path and size, the finalize and coverage receipts, and the image paths.
