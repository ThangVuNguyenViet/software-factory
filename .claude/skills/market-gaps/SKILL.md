---
name: market-gaps
description: Decide whether a market is worth building for before any code. Collects what real buyers complain about and already pay for, checks what rivals leave undone, applies pass marks set in advance, and ends in build, test further or drop. Use when asked for app ideas, niches, market needs, pain points or gaps, when asked whether a planned or finished app has real demand, or before starting a new product.
---

# Market gaps

One run answers: do people in this trade have this problem, do they already pay to be rid of it, and does anything free
already solve it? The answer per market is one of three words, with a link behind every count.

| Verdict | Means |
|---|---|
| DROP | A free or built-in product does the same job, or the pain or the spending was not shown. The script says which; "not shown" can change with better sources |
| TEST FURTHER | Public evidence holds. Real people have not shown interest yet, or the gap or the way in is unproven |
| BUILD | Everything passed, real people included |

Public reading alone never ends in BUILD. This informs the choice of a new product; it is not a gate. When the owner names an
app to build, build it and run this beside it.

## Run it

Commands run from this skill's folder.

1. **Write the market in one line**: who, which job, how they do it today. "Bookkeepers, month end, chasing clients for
   receipts" is a market. "AI for accountants" is not.
2. **Collect.** Write `market.json`, then `python3 scripts/market.py collect market.json out/`. Keys are the sources in the
   table below; each list item is one query, or `[query, country]` for the App Store. Read `out/sources.txt` first: an empty
   source is a finding about the source, not about the market.
   ```json
   {"freelance": ["bank reconciliation"], "appstore": ["Dext"], "shopify": ["stock-sync"],
    "search": ["site:reddit.com bookkeeper chasing clients receipts"], "suggest": ["bookkeeping software for"], "rank": ["dext.com"]}
   ```
3. **Read and tag.** Open every post before counting it: search extracts are cut and often from sellers. `web-fetcher` agents
   (Haiku) open them and quote what they say; you tag from the quotes, one row per piece of evidence in `evidence.csv`, in the
   columns below.
4. **Look for the free rival.** Search "free <job> tool", the platforms the trade already uses, and the big AI assistants. Have
   `web-fetcher` open the rival's own pricing page and quote what the free plan leaves out. Add a `searched` row even when nothing turns up;
   without one the gap cannot pass.
5. **Score**: `python3 scripts/market.py score evidence.csv`.
6. **Hand the rows, not your conclusion, to a fresh reader.** Ask which rows are sellers, repeats or off the job, and
   whether each free rival really does the same job. Fix and score again.
7. **Real people, for what is left.** See below.

For an open search, skip step 1: collect paid job posts for 30 or more trades, group repeated manual work, and take each group
through steps 2 to 6. Expect to drop more than half.

## Pass marks

Set before reading. Do not move them for a market you like; if one is wrong, change it here and score every market again.

| Mark | Passes when |
|---|---|
| Pain | 5 or more people described the problem in the last 18 months, in 3 or more places, from 2 or more kinds of source |
| Pay | 3 or more proofs of money spent, of 2 or more kinds: a paid job post, a salary, a paid tool with real customers |
| Gap | 5 or more complaints about 2 or more rivals on this job, and no blocker |
| Reach | 2 or more ways to reach buyers whose rules were read and allow it |
| Real people | 3 people paid; or 5 calls with a recent case, more than without one, plus 10% sign-ups from at least 100 visitors in the trade |

Three buyers who paid outrank all public reading, so they pass a market on their own once there is a way to reach more.

### Tagging

```csv
market,mark,kind,place,date,who,link,note
Bookkeepers,pain,post,r/Accounting,2026-06-06,person,https://...,Chases six clients every month for receipts
Bookkeepers,gap,review,Dext,2026-05-17,person,https://...,Splits one receipt into two
```

| Column | Holds |
|---|---|
| `mark` | `pain`, `pay`, `gap`, `blocker`, `searched`, `reach`, `visitor`, `signup`, `call` (they described a recent case), `call-no` (they had none), `paid` |
| `kind` | Where it comes from: `post`, `review`, `job`, `price`, `call`, `channel` |
| `place` | The forum or site. For `gap` and `blocker`, the rival. For `call` and `paid`, a label for the person, never their name |
| `date` | `YYYY-MM-DD` of the post, or the day a price page was read. Pain, pay and gap older than 18 months are ignored |
| `who` | `person` has the problem. Makers, agencies and "I built" posts are `seller` and never count |
| `note` | What it says, in your words. For `visitor` and `signup` it starts with the count |

- A paid job post counts as `pay`. Add a `pain` row too when the buyer describes the problem, not only the task.
- A rival's review counts as `gap` only when it is about this job. Login, billing and phone app complaints do not count.
- A `blocker` does the whole job the buyer would pay for, and is free without a tight limit or built into a product they
  already use. A free trial, or a free tool that does one step, is not one.
- One post is one person, however many rows quote it. Two posts with the same story are one person.

## Real people

In this order, stopping when the mark is met:

1. **Ask about the last time.** Five calls with people in the trade. What happened last time, how long it took, what they
   paid, who else decides. Never pitch and never ask "would you use it".
2. **Do the job by hand once for a fixed fee.** One buyer who pays beats 50 sign-ups. A second buyer who pays for the same
   result is the product.
3. **One page, one button, 100 visitors from the trade**, each link naming where they came from. Friends and startup forums do
   not count.

Writing to people, publishing a page, storing addresses and taking money are the owner's yes. Prepare all of it first, then
ask once.

## Where to look

Tried 22 Dec 2026. Free and without an account unless it says otherwise.

| Source | Good for | Limits |
|---|---|---|
| Freelancer API (`freelance`) | What people pay for by hand, with budgets | Matches loosely, so read the titles; many posts are sellers |
| App Store review feed (`appstore`) | Complaints about apps used by the public | About 20 calls a minute. Trade tools: mostly login and crash complaints |
| Shopify reviews (`shopify`) | Complaints by paying shops, about the job itself | Shopify apps only |
| TinyFish search (`search`) | Finding Reddit, X, forum and Facebook posts | Needs a key. Extracts only; opening pages has a daily limit |
| Google and YouTube suggestions (`suggest`) | The trade's own words | No volume |
| Tranco rank (`rank`) | Whether a rival has traffic at all | A rank, not visits |
| Hacker News (`hackernews`) | Software trades | Little else |
| Public Facebook group posts, by direct link | Trades that talk in groups there | Needs a browser; group rules and lists need a sign-in |
| G2, Trustpilot, Upwork, Indeed, in the owner's own browser | Reviews, jobs and salaries | They refuse scripts. Stop at any human check |

Sites that sell "traffic checks" for free often invent the number. Test one with a made-up domain before quoting it.

Then what: `customer-research` for reading interviews and reviews in depth, `peer-survey` for how rivals build it, `pricing`
and `offers` for the paid test, `app-playbook` once a market passes. `customer-research`, `pricing` and `offers` are in software-factory's `launch-skills/`.

## Taken from

- [Rob Fitzpatrick, The Mom Test](https://www.momtestbook.com): ask about the past, and count what people give up.
- [Strategyzer](https://strategyzer.com/library/how-strong-is-your-innovation-evidence): what people do outranks what they say,
  so calls and payments sit above posts.
- [Alberto Savoia](https://www.albertosavoia.com): fresh evidence of our own, with the mark fixed before the result.
- [affstudio on Upwork](https://affstudio.org/2026/11/16/find-micro-saas-ideas-on-upwork): paid job posts as the signal, one
  manual run sold before software.
- [Y Combinator, Jared Friedman](https://www.ycombinator.com/library/8g-how-to-get-startup-ideas): how acute the problem is.
  Left: "are you the right team", which a public search cannot answer.
