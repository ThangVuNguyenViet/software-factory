# software-factory: the go-to-market flow

The order of the existing skills for a campaign, an offer or a launch asset. Nothing here is a script, a gate or a check, and nothing refuses. Work runs in Orca workers. A retro runs only when the owner asks for it.

1. **Context**: `product-marketing` keeps the standing doc `.agents/product-marketing.md` (product, audience, positioning, voice); every later step reads it. First look for an existing live asset (a landing page, a deck, a post): if one exists, the work is a rewrite, so read it before drafting.
2. **Research**, "steal before invent": `competitor-profiling`, `deep-research` and `use-tinyfish` for facts, `peer-survey` for how others do it.
3. **Sharpen**: `/be-ambitious` (optional, the agent decides), then a short `/batch-grill-me` on audience and offer; `beachhead-segment` and `pricing` where relevant. Settle the market language and register (Vietnamese or English, and the voice) here, so the draft starts in the right one.
4. **Draft**: `copywriting`, then `humanizer` (or `polish-vn` for Vietnamese), `detect-ai` as an optional check; `pptx`, `remotion-best-practices` or `playwright-recording` when the asset is a deck or a video. Save drafts in `docs/marketing/` in the repo. Trace each claim to a source and list what was left out; never invent customers, numbers or claims.
5. **Owner decision**: Publish, Send back or Hold, an Orca decision gate for anything public, because it cannot be undone. It is a decision for the owner, not a script check. Docs-only marketing work goes in a draft PR (and a ticket) that changes docs only; nothing is published until the owner says Publish.
6. **Publish** through whichever connector exists (GitHub, Linear, Slack, Google, or a Composio or MCP tool added to a bot). No publishing skill exists yet; the first campaign will show what is missing.

In the report, note the tokens spent per step, so the next campaign can see where they went.

Every step is optional and runs only when it changes a decision (token-efficient). Try this on one real campaign before anything is added; do not add steps ahead of that.
