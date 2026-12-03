# software-factory: the go-to-market flow

The order of the existing skills for a campaign, an offer or a launch asset. Nothing here is a script, a gate or a check, and nothing refuses. Work runs in Orca workers.

1. **Context**: `product-marketing` keeps the standing doc `.agents/product-marketing.md` (product, audience, positioning, voice); every later step reads it.
2. **Research**, "steal before invent": `competitor-profiling`, `deep-research` and `use-tinyfish` for facts, `peer-survey` for how others do it.
3. **Sharpen**: `/be-ambitious` (optional, the agent decides), then a short `/batch-grill-me` on audience and offer; `beachhead-segment` and `pricing` where relevant.
4. **Draft**: `copywriting`, then `humanizer` (or `polish-vn` for Vietnamese), `detect-ai` as an optional check; `pptx`, `remotion-best-practices` or `playwright-recording` when the asset is a deck or a video.
5. **Owner decision**: Publish, Send back or Hold, an Orca decision gate for anything public, because it cannot be undone. It is a decision for the owner, not a script check.
6. **Publish** through whichever connector exists (GitHub, Linear, Slack, Google, or a Composio or MCP tool added to a bot). No publishing skill exists yet; the first campaign will show what is missing.
7. **`/retro`** with the real numbers, turning each lesson into a ticket or `won't do: <why>`.

Every step is optional and runs only when it changes a decision (token-efficient). Try this on one real campaign before anything is added; do not add steps ahead of that.
