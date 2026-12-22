# Launch and grow

The marketing skills are not loaded by themselves: read `launch-skills/<name>/SKILL.md` at the root of software-factory.

Run `product-marketing` first; every other marketing skill reads its doc (`.agents/product-marketing.md` in the product repo).

| Need | Skill |
|---|---|
| Who it is for, in their words | `customer-research` |
| Plan across channels with a fixed team and budget | `marketing-plan` |
| What to charge, tiers, trials | `pricing`, then `paywalls` for the upgrade moments |
| First session and the aha moment | `onboarding` |
| Launch moment, waitlist, release notes | `launch` |
| Organic posts, short video, creators | `social`, `video`, `influencer-marketing`, `content-strategy` |
| App store listing | `aso` |
| Word of mouth | `referrals`, `community-marketing` |
| Sales collateral for a champion | `sales-enablement` |
| Landing page and marketing surfaces | `design-taste-frontend` (new), `impeccable` (existing UI) |

Defaults:

- Phase one is organic and user-generated content only; no paid ads until a channel is proven.
- Every piece of user-facing copy goes through `copywriting` and `humanizer` with the owner's voice file before it ships.
- Capture the sign-up source from day one (UTM, referrer, a shuffled "how did you hear" question).
- A free "try it on your own data" page beats a generic demo when the AI is the product.
- Write answer pages and structured data (JSON-LD, `llms.txt`) so answer engines can cite the product; check monthly.
- Build small posting or scheduling tools on official APIs rather than buying tools that automate signed-in sessions.
