# Does agy (Antigravity CLI) record token usage / cost a script can read?

Date: 2026-12-06. agy is NOT installed on this machine (no `agy`, no ~/.gemini), so nothing was run; everything is from public docs.
Verified = the cited page says it. Inferred = my deduction.
No public npm/GitHub source for agy found (registry.npmjs.org/@google/antigravity-cli -> 404), so no source grep was possible.

## 1. `--output-format json` / `stream-json`: YES, token counts
Source: https://antigravity.google/docs/cli/headless/
- Verified: `json` prints one envelope on completion: `conversation_id, status, response, duration_seconds, num_turns, usage{input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens}` (+ `error`, `structured_output`, `json_schema`).
  Example: input 10415, output 657, thinking 616, cache_read 8113, total 11072.
- Verified: `stream-json` = NDJSON: one `init`, many `step_update`, one `result`. `step_update` (agent_response, checkpoint) carries a per-step `usage` block; `result.usage` carries the run total.
- Verified: no `usageMetadata`/`promptTokenCount`/`candidatesTokenCount`/`cachedContentTokenCount`/`thoughtsTokenCount` names. agy uses its own flat names (mapping is Inferred): cache_read_tokens ~ cachedContent, thinking_tokens ~ thoughts.
- Verified (example): in the first example total_tokens 11072 = 10415 + 657, so thinking (616) looks already inside output and input_tokens includes cache_read (8113). Inferred from one sample; check `thinking_tokens <= output_tokens` on a real run before pricing.
- Verified: no cost field and no model name in the json envelope or stream `result`. The `init` event lists cwd, tools, permission_mode only (no model). Inferred: you must pass the model yourself (`--model`) or read it from elsewhere.
- Gemini CLI comparison: https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/cli/headless.md says json = `{response, stats, error}` with `stats` "Token usage and API latency metrics" (the doc gives no field list). Verified shape of the stream-json result stats from source https://raw.githubusercontent.com/google-gemini/gemini-cli/main/packages/core/src/output/types.ts : `stats{total_tokens,input_tokens,output_tokens,cached,input,duration_ms,tool_calls,models{<model>:{total_tokens,input_tokens,output_tokens,cached,input}}}`.
  The `stats.models.<model>.tokens` block (prompt/candidates/cached/thoughts) was NOT confirmed in the docs I fetched; treat as Unknown. Key difference: Gemini CLI breaks tokens down per model; agy does not.

## 2. `--log-file` and telemetry: log file yes (contents unknown), telemetry unknown
Source: https://antigravity.google/docs/cli/reference/
- Verified: `--log-file` = "Override the CLI log file path". Nothing says it contains usage. Content: Unknown.
- Verified: `/config` has an "Enable Telemetry" toggle, saved with the account, with no settings.json key. No OTLP endpoint, outfile or metric names (like gemini_cli.token.usage) are documented. So agy has no documented, script-readable OTel export. (Inferred: telemetry is Google-bound, not for you.)
- Gemini CLI by contrast: https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/cli/telemetry.md documents `outfile` (`GEMINI_TELEMETRY_OUTFILE`), OTLP, and metric `gemini_cli.token.usage` (attrs `model`, `type` = input/output/thought/cache/tool). Verified.

## 3. brain/<conversation>/ contents: only partly documented
Source: https://antigravity.google/docs/cli/statusline/
- Verified: the statusline JSON gives `transcript_path` = `~/.gemini/antigravity/brain/<conversation_id>/.system_generated/logs/transcript.jsonl` ("file may not exist yet"). Note path in docs is `~/.gemini/antigravity/brain`, the task text said `antigravity-cli/brain`; check both on the Mac.
- Unknown: whether transcript.jsonl rows hold usage. No page describes its schema. Other brain files (artifacts, etc.) not documented. Must `ls -a` and `head` one on the owner's Mac. Inferred: stream-json's per-step `usage` hints the backend step records have usage, so transcript.jsonl may too, but not shown.
- Verified: sessions are tied to the project, listed via `~/.gemini/config/projects/<project_id>.json` (https://antigravity.google/docs/cli/conversations/).

## 4. /stats, /usage, exit summary
- `/usage` (alias `/quota`): Verified, shows QUOTA remaining per model group (weekly + 5-hour limits), not token counts. https://antigravity.google/docs/cli/commands/usage/
- `/context`: Verified, shows token breakdown of the current context window by category. https://antigravity.google/docs/cli/commands/context/ (interactive only)
- `/credits`: Verified, AI-credit panel. https://antigravity.google/docs/cli/credits/
- No `/stats`, no documented exit summary (searched reference page: not found). Unknown for exit summary; /stats not documented. (Gemini CLI has `/stats`: https://raw.githubusercontent.com/google-gemini/gemini-cli/main/docs/reference/commands.md)
- BEST extra: a custom **status line script** (`~/.gemini/antigravity-cli/statusline.sh`) receives JSON on stdin every update with `context_window.total_input_tokens`, `total_output_tokens`, `current_usage{input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens}`, `model.id`, `conversation_id`, and `cost{total_usd, subagent_usd, estimated}` ("estimates based on list prices, not billed amounts"). Verified. https://antigravity.google/docs/cli/statusline/ . This is the only documented cost figure and it includes subagents. Inferred: it only fires in the interactive TUI, so a headless `-p` run may never produce it.

## 5. Pricing and what the owner pays
Public API list price, USD per 1M tokens, Standard paid tier (input / output incl. thinking / cached input). Source: https://ai.google.dev/gemini-api/docs/pricing (fetched raw)
| Model | Input | Output | Cached |
|---|---|---|---|
| Gemini 4 Carbon | 4.00 | 20.00 | 0.20 |
| Gemini 4 Argon | 4.00 | 20.00 | 0.20 |
| Gemini 4 Neon | 3.00 | 15.00 | 0.15 |
| Gemini 4 Hydrogen | 1.50 | 7.50 | 0.075 |
- Verified: Batch/Flex tabs are half of Standard; Priority is 1.8x (Carbon 7.20/36.00/0.36).
- Verified: Gemini 3.x (e.g. Gemini 3.1 Pro) is tiered: $2.00 in / $12.00 out for prompts <= 200k, $4.00 / $18.00 above (same page, 3.x section). Other 3.x Flash prices not read.
- Inferred: the first (Standard) block per model is the one at those numbers; table layout was parsed from text, not seen visually. Argon row read from the same layout.
- Claude Opus 5.5 / Sonnet 5.5 are also selectable in agy (https://antigravity.google/docs/models/); their prices are not on Google's page. Unknown here; use Anthropic's pricing page.
Owner's real bill: https://antigravity.google/docs/plans/ (Plans page)
- Verified: plans give quotas (5-hour refresh, weekly cap), not per-token billing. Free: lower quota, fewer models (incl. Gemini 4 Hydrogen). Google AI Pro paid: Neon/Carbon/Hydrogen within shared Gemini quota + third-party models. Ultra: highest quota.
- Verified: overage only through purchased "AI credits", "consumed at standard Gemini Enterprise consumption pricing"; the `useG1Credits` setting controls whether they auto-spend (https://antigravity.google/docs/cli/credits/).
- Inferred: with a subscription and no credits turned on, the marginal bill per run is $0; tokens x API list price is an equivalent-value estimate only, not an invoice. Exact credit price per token: Unknown.

## Answer
1. json / stream-json token counts: YES (usage block: input, output, thinking, cache_read, total; per-step in stream-json). No model name, no cost, no usageMetadata names.
2. --log-file / telemetry: UNKNOWN (log-file exists, content undocumented; no documented OTel/metrics export like Gemini CLI).
3. brain/<conv>/ usage: UNKNOWN (transcript.jsonl at .system_generated/logs/ exists; schema undocumented; inspect a real file).
4. /stats or exit summary: NO documented (`/usage` = quota only, `/context` = window breakdown; statusline script gets tokens + estimated cost_usd).
Best source of numbers: `agy -p ... --output-format json` `usage` x the API list prices above (pass the model yourself); treat as value estimate, since the owner is on quota, not per-token billing.
