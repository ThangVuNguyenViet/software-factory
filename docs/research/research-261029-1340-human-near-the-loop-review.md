# Human near the loop: how our ship review compares with current practice

Date: 2026-10-29 (Asia/Saigon). Scope: the owner's question on acceptance and review. Nothing outside this file was changed. "[Ours]" marks our own adaptation, not a published method.

## Short answer

Claude's default loop is healthy but it is built around pull requests: a multi-agent AI reviewer on every PR, automated checks that block, and human approval scaled by risk. The Anthropic Claude Code team says the aim is "at most one human in the loop" per PR, with humans kept for risky code, architecture that sets a pattern, and reading the evidence. The loop does not review UI at all: the managed Code Review service "works from reading the diff and the surrounding code, without building or running your code." Our loop (gate, AI reviewers, owner approves screens and graphs) is already the same shape. The term "on the loop" comes from Martin Fowler's site and means changing the harness instead of editing the artefact; no vendor uses "near the loop".

Orca is related as the place where the owner looks, not as an approval system. It has no approve or request-changes state for a screen or a graph.

What to change, in order of value:

1. **Cap review rounds and re-review only the new diff.** Anthropic saw one PR go through 50+ review rounds overnight, found that about 59% of what the reviewer kept flagging was code present since its first pass, and now caps at three rounds before asking the author to rethink the approach. Our `scripts/ship/README.md` step 5 says "repeat from step 1" with no limit and re-runs every reviewer on the whole diff. (Source 1)
2. **Verify reviewer findings, and graph content, before they reach the owner.** Anthropic's reviewer posts a finding only after a separate group of agents agrees it is real. Our `review.md` writer only checks findings against AGENTS.md. Our `system.md` graphs are written by a child agent from `diff.patch` and nothing confirms each node and edge; CodeBoarding instead derives its diff from analysis and per-file content hashes. Add a verify stage that reopens every quoted `file:line` and every graph node's file. [Ours] (Sources 1, 14)
3. **Bind the owner's approval to one commit, and make the merge check it.** Anthropic: "An approval covers one specific commit," and "An agent's approval never counts as a person's." Our `approval.md` names the release sha in its title, but the merge rule is only "Merge only after the owner says so." Write `approval.json` (sha, one status per screen and graph) when the owner approves; the merge and the pre-push hook refuse when the sha is not `HEAD`. [Ours] (Source 1)
4. **Decide who sees what from the diff, not from "more than Markdown".** Anthropic: "The change sets the tier, not the author" and low-risk changes need no human once automated review is green; the Codex team merges non-critical code with no further human review. Today AGENTS.md sends every non-docs merge to the owner. This contradicts a written owner rule, so it is the owner's decision (see "Owner decision" below). (Sources 1, 9)
5. **Make the approval an item-by-item decision and show added versus removed.** Chromatic and Percy both record approve or request-changes per snapshot and only then pass the check; diff-aware architecture tools colour added, modified and removed components. Our `approval.md` is free text, and `system.md` marks only `changed` and `context`. Add an `added`/`removed` class and a one-word decision per item. [Ours] (Sources 12, 13, 15)
6. **Turn every owner rejection into a harness change.** Fowler: the "on the loop" way is "to change the harness that produced the artefact". Anthropic: when the reviewer keeps flagging the same thing, "we fix it at the source", and every incident becomes an eval case. Record each owner "request changes" as a rule in AGENTS.md or a reviewer check, and track owner approvals per release, minutes waiting on the owner, and reverts as the guardrail. (Sources 1, 7)

Orca, in one line: use it for notification and placement only. `orca worktree set --worktree current --workspace-status in-review --unread` marks the card as waiting for a person, and `orca file open` already puts `approval.md` in the side pane. Do not use `orca artifacts share` (public link, off by default) or `orchestration gate-create` (a coordinator's task-DAG decision, resolved from a CLI handle). [Ours] (Source 17)

### Owner decision (bullet 4)

The question: should every merge that changes more than Markdown still wait for you, or only merges that change a screen or the system graphs?

- **Today (keep):** a merge such as "ship-check.mjs prints its step names differently" produces an `approval.md` that says no screen changed and shows a graph with nothing marked. You open it and say yes.
- **Tiered:** the same merge goes to `main` after the gate and the AI review are green, and you get one line in the log. You are only asked when the diff touches a screen listed in a ticket, or changes a route, stored data or setting, role, or background job. The release 0391f2b3bc66 you approved (tickets 340, 341, 342: Deploy page, Inbox queue, note box, request-flow and background-job graphs) would still have come to you in full.

Recommendation: tiered, with the tier computed from the diff by a script (screen list, `studio-roles.ts`, manifest and state-folder changes, job definitions), never from who authored it. Keep it strict at first and loosen with evidence, as Anthropic advises.

## 1. Claude's current default review loop (2026)

| Feature | What it does | Limits | Source |
| --- | --- | --- | --- |
| Code Review (managed) | "Several agents read each change alongside the surrounding code"; a verification step filters false positives; findings arrive as inline comments plus a check run. Research preview 9 Mar 2026; generally available on Team and Enterprise by Oct 2026. | GitHub only. "A review never approves or blocks the pull request." The check run "doesn't conclude as a failure." It "works from reading the diff and the surrounding code, without building or running your code." Not available with Zero Data Retention or HIPAA configuration. Levels Quick, Standard, Deep. Reads `REVIEW.md` from the base branch only. | 2, 3 |
| `/code-review` (alias `/review`) | Reviews "your branch's commits ahead of its upstream branch plus your uncommitted changes" in a background subagent; `--fix` applies findings; `--comment` posts to a GitHub PR or GitLab MR; levels low to max. | Follows `CLAUDE.md`; "It doesn't read `REVIEW.md`." | 4 |
| `/code-review ultra` (ultrareview) | Fleet of agents in a cloud sandbox; "every reported finding is independently reproduced". Research preview, 3 free runs on Pro and Max. | Needs a claude.ai sign-in. | 5 |
| `/security-review` | Reviews the branch diff for injection, auth and data exposure; its prompt is open source; also a GitHub Action. | Single pass. | 6 |
| Desktop app preview and diff view (20 Feb 2026) | Claude starts the dev server, "takes screenshots, inspects the DOM, clicks elements, fills forms"; auto-verify is on by default; line comments in the diff view are batched back to Claude. | The docs do not say the screenshots are saved or shown to the user. | 8, 16 |
| Hooks and subagent reviewers | Hooks include `Stop`, `PreToolUse`, and prompt-type hooks; the best-practices guide recommends a Writer/Reviewer pair and an "adversarial review step" by a fresh-context subagent. | | 6 |

How Anthropic reports it is going (self-reported, 15 Oct 2026, Source 1): merged PRs to Claude Code more than doubled from June to September while the share reverted fell by more than 40%; substantive review comments on internal PRs rose from 16% to 54%. The same post lists the problems: reviews that did not converge (bullet 1) and no "circuit breakers that tighten approval when those numbers move; engineers here want them before more code moves to zero-human merges."

Anthropic's layers in that post: verify before the PR (tests, a build or "a screenshot to compare against the design"), AI review on every PR, security review that can block, blocking automated checks, human approval scaled by risk (low: none required once automated review is green; medium: one person; high: two), merge queue and flags, rollback. "Whoever prompted the change is on the hook for it."

What this means for us: our three stages (gate, AI review, owner approval) map onto these layers. The managed Code Review service cannot judge screens because it never runs the code, so our separate screenshot lane is correct. It also needs a GitHub PR, and we ship without PRs, so the local `/code-review` skill (which our `reviewer` children already use) is the applicable form.

## 2. "On the loop" versus "in the loop"; who does what

- **Who uses the term.** Fowler's site (Böckeler, 4 Mar 2026, Source 7): "Rather than personally inspecting what the agents produce, we can make them better at producing it." "In the loop" means "humans as a gatekeeper within the innermost loop where code is generated"; on the loop means working on the harness. The follow-up (2 Apr 2026, Source 7b) says a good harness should "direct [human input] to where our input is most important". I found no vendor using "near the loop".
- **Anthropic (Source 1, 15 Oct 2026).** Humans stay for: "Deciding whether to build it", "Reviewing risky code such as billing, the auto-updater and CI workflows", "Reviewing architecture that sets a pattern others will copy", "Reading the evidence. Test output, the command that ran and what it returned, a screenshot, the reviewer's findings", and "Owning the outcome". Source 1b (3 Jun 2026): "Product managers and designers also need to be involved with product sense and taste." Source 1c (undated): "We tier our codebase by risk"; "Every approval is logged with the signals and reasoning behind it, and a risk-weighted sample is reviewed by humans"; new AI reviewers run in "shadow mode" until trust is earned. A separate Anthropic research post (undated) says its source-control team now "examine the intent of the change as opposed to reading every line of code".
- **OpenAI Codex (Sources 9, 10).** The Codex team's AI review always runs; non-critical code merges with no further human review, key code gets mandatory human review (17 Feb 2026). OpenAI's own account (11 Feb 2026): "Humans always remain in the loop, but work at a different layer of abstraction... We prioritize work, translate user feedback into acceptance criteria, and validate outcomes." "Humans may review pull requests, but aren't required to." They met the QA bottleneck by making the app drivable by the agent through Chrome DevTools, with videos of the failure and of the fix, and warn this "should not be assumed to generalize without similar investment".
- **GitHub Copilot (Source 11).** Copilot's review is a "Comment" review by default and does not count toward required approvals. From 1 Sep 2026 admins can let it approve (public preview); the approval is dismissed on a new commit. For Copilot coding-agent PRs, "your approval of a Copilot pull request won't count": a second person must approve. This is the opposite choice to Anthropic, where the prompter counts as a reviewer.
- **Cursor (Source 18).** Bugbot is "a team gate at the PR level" (Cursor forum); Autofix pushes fixes (over 35% merged); resolution rate rose from 52% to nearly 80% via learned rules (Feb and Apr 2026).
- **Linear (Source 19, undated).** A coding agent reviews every PR, "and then a human engineer makes the final approval"; coding-session PRs show verification screenshots or recordings beside the diff in a Reviews tab.
- **Cloudflare (Source 20, 20 Apr 2026).** Up to seven specialised reviewers plus a coordinator; approval follows a rubric; a human can force approval with `break glass` (288 times, 0.6% of merge requests); "This isn't a replacement for human code review, at least not yet." It lists architectural awareness and cross-system impact as what AI reviewers struggle with.
- **Shopify and Amplitude.** The Vercel Ship 2026 recap says they "auto-review and merge 60-70% of low-risk PRs with no developer time, while a two-line change to authentication still goes to a human" (second-hand, not checked at source, Source 21).

Pattern across all of them: AI review on everything, humans where risk, architecture, or taste sits, and an approval that an agent cannot give. None of these published practices is "owner reviews only UI and system design"; Anthropic's list is the closest, and our owner's split is narrower than theirs because risky-code review is delegated to the gate and AI reviewers. That is our deliberate choice, not a published norm. [Ours]

## 3. Tools for reviewing only UI and system-design changes

**Visual review**
- Chromatic UI Review "streamlines the process of getting approval and feedback on visual changes from designers, product managers, and other key stakeholders." It generates a changeset between feature and base branch, assigns reviewers, and is "Passed" only when the changeset is approved and checklist items are complete. It works with Storybook and, through its Playwright package, with Playwright end-to-end tests (Source 12).
- Percy: approve a build, a group of matching changes, or individual snapshots; "request changes" is a separate action; the check passes only when all snapshots are approved (Source 13). Percy also accepts existing Playwright `toHaveScreenshot` tests.
- Playwright's own `toHaveScreenshot()` compares against committed baselines; `--update-snapshots` regenerates them, and the guidance is to treat the diff as a deliberate approval step (Source 14b).
- Vercel preview Comments: anyone on the team (and invited externals on Pro and Enterprise) can pin a comment to any part of a preview deployment; on by default for every preview (Source 22). It needs a deployed preview per branch, which our no-laptop-route rule would have to satisfy from staging.

**Architecture and system-design diffs**
- Structurizr: models as code, "Versions are therefore easy to diff", ADRs attached with `!adrs` (Source 23).
- Diff-aware Mermaid or C4 tools: CodeBoarding posts "an inline Mermaid architecture diff" on each PR and records a content hash per file a component owns (Source 14); `mermaid-pr` colours added, modified and removed components and skips PRs that only touch docs, tests or lockfiles (Source 15); PR Lens does similar with its own renderer (Source 15b). GitHub renders Mermaid in PRs, but GitHub Mobile shows it as raw source (Source 24), a reason our PNG rendering is the safer choice for review on a phone.

**Presenting to a non-code reviewer.** Chromatic and Percy show only what changed, grouped, with one decision per item. Linear shows screenshots and recordings beside the diff. Our `approval.md` already matches this (changed screens only, before/after pair, graphs rendered as PNG). The gap is the recorded per-item decision and the added/removed distinction (bullet 5). I did not find a published tool that records an owner's approval of both screens and architecture graphs together, so the combined `approval.json` is [Ours].

## 4. Orca

Checked on Orca CLI 1.4.239 (`orca --help`, `orca artifacts --help`, `orca worktree set --help`, `orca orchestration gate-create --help`, `orca skills get orca-cli`) and the onorca.dev docs.

| Facility | What it is | Fit for owner-approves-screens-and-graphs |
| --- | --- | --- |
| Annotate AI Diff (Source 17) | Line comments on code hunks, batched with "Send to agent"; comments pin to lines and follow edits. | Built for code review, which the owner no longer does. Not for images or graphs. |
| Diff viewer (Source 17b) | Image diffs in "side-by-side, swipe, and onion-skin modes for binary images"; HTML preview. | Applies to image files that git tracks against a base ref. Our before/after PNGs are generated into `plans/reports/` and are not tracked against main, so this does not apply as is. Committing golden screenshots (Playwright's pattern) would make it apply. [Ours] Not tried. |
| `orca file open ... --worktree current` | Opens a file in the side pane without moving focus. | Already our hand-off. |
| `orca worktree set --comment/--workspace-status/--unread` | Status line on the card; board status ids `todo`, `in-progress`, `in-review`, `completed`; `--unread` "puts the workspace's unread dot in the sidebar to ask for a person's attention". | The nearest thing to "waiting for the owner". Set `in-review` and `--unread` when `approval.md` is ready; clear it after approval. [Ours] |
| Notifications and inbox (Source 17c) | A ping when an agent goes from working to idle; a header bell with unread items across worktrees. | Tells the owner the agent stopped; not that an approval is requested. |
| `orca artifacts share` | Publishes a Markdown or HTML file behind a public share URL; off by default, only a human can turn it on in Settings. | Reaches a phone, but "Anyone can view the share URL" and the report holds tenant screens. Do not use. |
| `orca orchestration gate-create / gate-resolve` | "Create a decision gate blocking a task" with a question and options; resolved with `--resolution`. | The skill says "Use a gate only for a coordinator-owned Task-DAG decision." The owner cannot click it; a coordinator resolves it from a handle. Wrong tool unless the ship routine becomes a coordinated task DAG. |
| `orca reference` and hosted reviews | Links a worktree to a GitHub PR or Linear issue and shows review state. | We ship without PRs. Not applicable. |

Conclusion on Orca: it is the owner's viewing and notification surface, it keeps the worktree and browser the screenshots come from, and it has no approval record. The record must stay in our files (bullet 3).

## What I searched for and did not find

- No published practice in which a non-engineer owner approves only UI and system-design changes while all code review is delegated, from Anthropic, OpenAI, GitHub, Cursor, Vercel, Linear or Shopify. The closest are Anthropic's risk tiers and "human review where it matters", and Chromatic's designer and PM reviewers.
- No Anthropic description of how its humans review UI changes beyond "UI changes also get checked against our design guidelines" and "a screenshot to compare against the design".
- No source that uses the phrase "human near the loop". "On the loop" is Fowler's; Anthropic and OpenAI say "in the loop".
- Dates not found on the page: Anthropic "How Anthropic secures its AI-native software development lifecycle", Anthropic "Redesigning source control", Linear's agent post, the Vercel recap, the Orca docs. I cite them without a date.
- Not verified: Orca's image-diff modes and phone or web viewer (docs only, not run); whether the owner's Claude plan includes Code Review (Team or Enterprise); Shopify and Amplitude's 60-70% figure at its source; the Claude Code hooks page beyond the search excerpt.
- Not done: no tool was installed or run, and no Orca state was changed. I did not read the bodies of `scripts/ship/gate-result.mjs` or `pair-screens.mjs`.

## Unresolved questions

1. Owner decision in bullet 4: tiered or unchanged. Tiered reverses part of AGENTS.md "Ship (owner, 2026-10-23)".
2. Is a recorded `approval.json` wanted, or is the owner's word in the session enough? It adds one file and one check to the pre-push hook.

## Sources

1. How the Claude Code team does code review, Anthropic, 15 Oct 2026 (posted at claude.dev) — https://claude.dev/blog/solving-code-review-at-anthropic
1b. Running an AI-native engineering org, Anthropic, 3 Jun 2026 — https://claude.com/blog/running-an-ai-native-engineering-org
1c. How Anthropic secures its AI-native software development lifecycle (undated) — https://claude.com/blog/how-anthropic-secures-its-ai-native-software-development-lifecycle
2. Code Review, Claude Code docs — https://code.claude.com/docs/en/code-review
3. Code Review for Claude Code, Anthropic, 9 Mar 2026 — https://claude.com/blog/code-review
4. /code-review (local), Claude Code docs — https://code.claude.com/docs/en/code-review-local
5. Ultrareview, Claude Code docs — https://code.claude.com/docs/en/ultrareview
6. Commands (`/review`, `/security-review`) — https://code.claude.com/docs/en/commands ; Hooks reference — https://code.claude.com/docs/en/hooks ; Best practices — https://www.anthropic.com/engineering/claude-code-best-practices
7. Humans and Agents in Software Engineering Loops, martinfowler.com, 4 Mar 2026 — https://martinfowler.com/articles/exploring-gen-ai/humans-and-agents.html ; 7b. Harness engineering for coding agent users, 2 Apr 2026 — https://martinfowler.com/articles/harness-engineering.html
8. Preview, review, and merge with Claude Code, Anthropic, 20 Feb 2026 — https://claude.com/blog/preview-review-and-merge-with-claude-code
9. How Codex is built, Pragmatic Engineer, 17 Feb 2026 — https://newsletter.pragmaticengineer.com/p/how-codex-is-built
10. Harness engineering: leveraging Codex in an agent-first world, OpenAI, 11 Feb 2026 — https://openai.com/index/harness-engineering
11. Using GitHub Copilot code review — https://docs.github.com/en/copilot/how-tos/use-copilot-agents/use-code-review ; Copilot code review can now approve pull requests, GitHub changelog, 1 Sep 2026 — https://github.blog/changelog/2026-09-01-copilot-code-review-can-now-approve-pull-requests ; Reviewing Copilot's changes — https://docs.github.com/copilot/how-tos/use-copilot-agents/coding-agent/review-copilot-prs
12. Chromatic UI Review — https://www.chromatic.com/docs/review ; Chromatic for Playwright — https://www.chromatic.com/docs/playwright
13. Percy approval workflow — https://www.browserstack.com/docs/percy/visual-testing-workflows/view-percy-build-results/approval
14. CodeBoarding Action — https://github.com/marketplace/actions/codeboarding-action ; 14b. Playwright visual comparisons — https://playwright.dev/docs/test-snapshots
15. mermaid-pr — https://github.com/ian-klopper/mermaid-pr ; 15b. PR Lens — https://github.com/coldteadotai/pr-lens
16. Claude Code desktop docs — https://code.claude.com/docs/en/desktop
17. Orca docs: Annotate AI Diff — https://www.onorca.dev/docs/review/annotate-ai-diff ; 17b. Diff viewer — https://www.onorca.dev/docs/review/diff-viewer ; 17c. Notifications — https://www.onorca.dev/docs/notifications ; local: `orca skills get orca-cli`, `orca skills get orchestration --reference references/messaging-and-gates.md`, Orca CLI 1.4.239
18. Closing the code review loop with Bugbot Autofix, Cursor, 26 Feb 2026 — https://cursor.com/blog/bugbot-autofix ; Bugbot now self-improves with learned rules, 8 Apr 2026 — https://cursor.com/blog/bugbot-learning ; Bugbot vs Agent Review, Cursor forum — https://forum.cursor.com/t/difference-between-bugbot-and-agent-review/163425
19. How we use Linear Agent at Linear — https://linear.app/now/how-we-use-linear-agent-at-linear ; Coding sessions — https://linear.app/docs/coding-sessions
20. Orchestrating AI Code Review at scale, Cloudflare, 20 Apr 2026 — https://blog.cloudflare.com/ai-code-review
21. Vercel Ship 2026 recap — https://vercel.com/blog/vercel-ship-2026-recap
22. Vercel Comments — https://vercel.com/docs/comments
23. Structurizr, Why "as code"? — https://docs.structurizr.com/as-code
24. GitHub Mobile Mermaid rendering discussion #210609, 18 Oct 2026 — https://github.com/orgs/community/discussions/210609

Local files read: `AGENTS.md` (Ship and owner rules), `scripts/ship/README.md`, `scripts/ship/review.workflow.js`, `scripts/ship-check.mjs` (header), `plans/reports/ship-261029-1210/approval.md`.
