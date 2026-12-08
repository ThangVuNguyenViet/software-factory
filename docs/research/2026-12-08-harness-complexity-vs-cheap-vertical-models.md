# Harness Complexity vs. Cheap Vertical Models: What to Strip, What to Keep, and How It Applies to GOD & CareHub

Researched 2026-12-08. Every external claim is cited to first-party engineering posts, technical guides, or peer-reviewed/preprint papers fetched and read the same day; every system claim is cited to exact file paths and line ranges read in `software-factory`, `~/.orca/bots/god/`, and `carehub`. Inferences are explicitly marked.

---

## Executive Verdict

**Yes — harness helpers still stand for cheap models on vertical tasks, *if* you keep the right half of the harness.**

The industry shift away from heavy harnesses is real, but it is often misread as "delete all harnesses." Across primary reports from Anthropic, OpenAI, Vercel, Stripe, Manus, LangChain, and Google Research / MIT, teams are **deleting brittle cognitive scaffolding**—rigid step graphs, duplicate schema wrappers, giant if-else prompt rulebooks, and hand-coded pre-filtering that second-guessed frontier reasoning—because frontier models (`Claude Opus 4.5/4.6`, `GPT-5.2/5.6 Sol`) outgrew those workarounds.

At the same time, those same teams are **keeping or strengthening four non-cognitive harness pillars**:
1. **Deterministic pipelines & hard code boundaries** (state machines, sandboxes, permission/credential isolation, spend/rework caps).
2. **Clean Agent-Computer Interfaces (ACI)** (small, non-overlapping toolsets, code-execution/programmatic tool calling, actionable error messages, prompt-cache-stable prefixes).
3. **External verification & trace-driven feedback loops** (tests, linters, separate evaluators/judges, replay benchmarks).
4. **Progressive context disclosure** (maps/pointers and on-demand reads instead of front-loaded manuals).

For **cheap/small models** (`Haiku 4.5/5.5`, `Flash`, `GPT-5.6 Luna`, `1B–9B` SLMs), the case for targeted harness help is *stronger*, not weaker. Primary benchmarks (`τ-bench`, `RAG-MCP`, `The Constraint Tax`, `AloLab`, `RouteLLM`) show cheap models hit hard cliffs in multi-turn policy adherence, large tool catalogs, and strict JSON/tool serialization. **Crucially, however, cheap models are *more* damaged—not less—by the bad kind of harness** (prompt/rule bloat, 15+ tools in context, unpadded constrained decoding, and multi-agent chatter).

| System | Model Split Observed | What Should Stay / Strengthen | What Should Be Stripped or Avoided |
|---|---|---|---|
| **GOD + `software-factory`** | `claude-haiku-5-5` front-desk (`god/settings.json`), `claude-haiku-4-5` classifier (`dispatcher/classify.py`), `Opus 5.5` / `Gemini 4 Hydrogen` / `Sonnet 5.5` / `Fable 5.2` workers (`dispatcher.yaml`) | Deterministic `bin/dispatch` state machine, `gate.py` change-gate, code-first-then-Haiku classification (`has_ui_words`), `bench.py` replay suite, `route.py` live facts (`sessions --open`) | Giant prose rulebooks in `SOUL.md` (>9 KB today), asking Haiku to self-grade or infer unstated component maps, brittle routing heuristics in code (`e083`) |
| **CareHub Chatbot** *(note: no `catbot` found in repo; covers Chatbot + onboarding/eval)* | Live customer bot: `gpt-6-luna` (`low` reasoning, `pi-model.ts` / `endpoint-model.ts`); Offline eval bot: `claude-haiku-5-5`; Offline judge/loop: `claude-sonnet-5-5` (`pi-claude-model.ts`, `ADR-0015`) | Single-agent loop over handbook + tools, `codemode` (`run_code` QuickJS sandbox), `TurnVault` PII masking, `assertAllowed` connector fence, hard-blocked refunds (`read-switches.ts`), `skill-statechart.ts` guidance-not-cage, KV-cache prefix layout, `history-eval` | Pre-`ADR-0003` regex routers/templates/keyword trees (26–30% good rate), pre-loading order dumps (69–71% vs 79.3–82.2% `codemode`), live per-turn second-model reviewer, shipping changes to `gpt-6-luna` validated *only* on `Haiku 5.5` |

---

## 1. The Industry Shift: "The Bitter Lesson" Applied to Agent Harnesses

Rich Sutton's [*The Bitter Lesson*](http://www.incompleteideas.net/IncIdeas/BitterLesson.html) (2019) observed that encoding human domain heuristics into AI systems helps in the short term, then plateaus and inhibits general computation/learning methods once scale catches up. Agent builders have translated this directly to harness engineering:

> *"Every component in a harness encodes an assumption about what the model can't do on its own, and those assumptions are worth stress testing, both because they may be incorrect, and because they can quickly go stale as models improve."*
> — Anthropic, [*Harness design for long-running apps*](https://anthropic.com/engineering/harness-design-long-running-apps) (2026-03-24)

### 1.1 What Actually Got Deleted (and Why)

1. **Redundant specialized tools replaced by filesystem/bash or programmatic calling (Vercel `d0`, Dec 2025):**
   - In [*We removed 80% of our agent's tools*](https://vercel.com/blog/we-removed-80-percent-of-our-agents-tools), Vercel rebuilt its internal text-to-SQL agent `d0` (running **Claude Opus 4.5**). They deleted ~15 specialized tools (`GetEntityJoins`, `SearchCatalog`, `JoinPathFinder`, `SyntaxValidator`, etc.) and heavy context pre-filtering, leaving **2 tools**: `ExecuteCommand` (bash in a sandbox) and `ExecuteSQL`.
   - Across 5 representative benchmark queries: average execution time dropped **274.8s → 77.4s (3.5× faster)**, success rose **80% (4/5) → 100% (5/5)**, token usage fell **~102k → ~61k (−37%)**, and steps fell **~12 → ~7 (−42%)**.
   - **Vercel's own two caveats:** (a) this ran on **Opus 4.5**, and (b) *"This only worked because our semantic layer was already good documentation... If your data layer is a mess of legacy naming conventions and undocumented joins, giving Claude raw file access won't save you. You'll just get faster bad queries."*

2. **Model-workaround scaffolding retired across single model generations (Anthropic, Nov 2025 – Apr 2026):**
   - In [*Effective harnesses for long-running agents*](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents) (2025-11-26), **Sonnet 4.5** exhibited "context anxiety" (wrapping up prematurely near context limits), requiring full context resets between sessions. When Anthropic moved to **Opus 4.5**, that behavior disappeared and context resets became *"dead weight"* ([*Scaling Managed Agents*](https://anthropic.com/engineering/managed-agents), 2026-04-08).
   - When moving from **Opus 4.5** to **Opus 4.6** in [*Harness design for long-running apps*](https://anthropic.com/engineering/harness-design-long-running-apps), Anthropic deleted the sprint decomposition scaffold entirely, and the generator worked coherently for >2 hours in one pass.

3. **Giant system manuals replaced by progressive disclosure (OpenAI, Feb 2026):**
   - In [*Harness engineering: leveraging Codex in an agent-first world*](https://openai.com/index/harness-engineering/) (2026-02-11, ~1M LoC with 0 manually written lines), OpenAI found that a monolithic `AGENTS.md` failed in four ways: context crowding, *"too much guidance becomes non-guidance"*, instant rot, and unverifiability. They replaced it with a **~100-line `AGENTS.md` table of contents** pointing into a structured, linter-checked `docs/` tree.

4. **Over-engineered autonomous loops beaten by simple fixed decompositions when models lack judgment (UIUC `Agentless`, 2024):**
   - [*Agentless: Demystifying LLM-based Software Engineering Agents*](https://arxiv.org/html/2407.01489v1) (2024) showed that on `GPT-4o` (SWE-bench Lite), a simple 2-phase localize→repair pipeline with regression test filtering + majority voting solved **27.33% (82/300) at $0.34/issue**, beating autonomous multi-turn `SWE-agent` (17.00% on `GPT-4o`) and `AutoCodeRover` (19.00% at $0.45 on `GPT-4`). *Takeaway:* complex multi-turn agent loops only beat structured workflows once models cross a reliability threshold.

### 1.2 What Frontier Teams Kept (and Doubled Down On)

Even on `Opus 4.6`, `GPT-5.2-Codex`, and `GPT-5.6 Sol`, teams did **not** ship "bare model + prompt":

- **Deterministic state machines around boxed LLM nodes (Stripe `Minions`, Feb 2026):** At 1,300+ merged PRs/week, Stripe uses **Blueprints**—a deterministic code state machine (linting, git push, CI loop limits) interleaving free-flowing LLM nodes, plus curated small subsets from ~500 internal MCP tools in Toolshed and isolated cloud devboxes ([*Minions Part 2*](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2)).
- **Independent verification & trace-driven middleware (LangChain & Anthropic, Feb–Mar 2026):**
  - LangChain improved `deepagents-cli` on Terminal Bench 2.0 (89 tasks) with `gpt-5.2-codex` fixed from **52.8% → 66.5% (+13.7 pts, Top 30 → Top 5)** using only harness changes: `LocalContextMiddleware` (environment onboarding), `PreCompletionChecklistMiddleware` (forcing test verification before exit), `LoopDetectionMiddleware` (doom-loop nudge—explicitly noted as a temporary heuristic for current model limits), and a `xhigh–high–xhigh` reasoning sandwich ([*Improving Deep Agents with harness engineering*](https://langchain.com/blog/improving-deep-agents-with-harness-engineering), 2026-02-17).
  - Anthropic found agents reliably skew positive when grading their own work; separating a skeptical **Evaluator** (Playwright QA) from the Generator was load-bearing at the edge of Opus 4.6's capability, while becoming unnecessary overhead only *inside* the boundary of tasks Opus 4.6 already solved reliably solo ([*Harness design for long-running apps*](https://anthropic.com/engineering/harness-design-long-running-apps)).
- **Hard containment boundaries (Anthropic, May 2026):** In [*How we contain Claude across products*](https://anthropic.com/engineering/how-we-contain-claude) (2026-05-25), Anthropic emphasizes that probabilistic model defenses never reach 100% (e.g., even with prompt-injection defenses, a user-pasted phish exfiltrated `~/.aws/credentials` in **24 of 25** retries). OS sandboxes (Seatbelt/bubblewrap cut permission prompts by 84%), hypervisor VMs, egress proxies, and credential vaults outside the sandbox remain mandatory.
- **Programmatic Tool Calling & Prompt Caching (Anthropic Nov 2025; OpenAI Aug 2026):**
  - Moving loops/filtering/aggregation out of LLM turns into sandboxed code cut average tokens **37%** (`43,588 → 27,297`) and lifted GIA accuracy (`46.5% → 51.2%`) for Anthropic ([*Introducing advanced tool use*](https://anthropic.com/engineering/advanced-tool-use)), and cut input tokens **21%** at equal rubric quality for OpenAI `GPT-5.6` ([*Builder's guide to GPT-5.6*](https://openai.com/blog/builders-guide-to-gpt-5-6)).
  - Stable prefixes + append-only contexts drive KV-cache hit rates, yielding up to **10×** cheaper cached input tokens on Claude Sonnet (`$0.30` vs `$3.00`/MTok) per Manus ([*Context Engineering for AI Agents*](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)) and **28% uncached input reduction** with 30-min cache TTLs in GPT-5.6.
- **Multi-agent caution (Google Research / MIT, Jan 2026; Anthropic, Jun 2025):** Across 180 configurations, Google & MIT ([*Towards a science of scaling agent systems*](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/)) found multi-agent coordination boosted parallelizable financial reasoning **+80.9%**, but **degraded sequential planning (`PlanCraft`) by −39% to −70%**, suffered a tool-coordination bottleneck above ~16 tools, and amplified errors **17.2×** when agents ran independently vs **4.4×** with a centralized orchestrator. Anthropic similarly measured multi-agent token usage at **~15× chat** vs **4×** for single-agent ([*Multi-agent research system*](https://anthropic.com/engineering/multi-agent-research-system)).

---

## 2. Cheap & Smaller Models on Dedicated Vertical Tasks

Can a cheap model (`Haiku`, `Flash`, `GPT-5.6 Luna`, or a `3B–9B` SLM) match frontier performance on a narrow vertical workflow?

### 2.1 Where Cheap Models Catch Up vs. Where They Still Fail

1. **Extraction & bounded search can be cheap; multi-turn policy + tool reasoning still has a steep scale gap:**
   - OpenAI's [*Builder's guide to GPT-5.6*](https://openai.com/blog/builders-guide-to-gpt-5-6) reports `GPT-5.6 Luna` retaining **98% of GPT-5.5 extraction accuracy at 1/18th cost** and matching `BrowseComp` (`84.04%` at `$1.33` vs GPT-5.5's `84.36%` at `$33.27`), and notes `GPT-5.6 Sol` at `low` reasoning outperformed `GPT-5.5` at `high`.
   - Conversely, on interactive customer-support policy + database tool use in Sierra's [**τ-bench**](https://arxiv.org/html/2406.12045v1) (Yao et al., 2024), cheap/smaller models lagged sharply behind frontier models:
     - **`τ-retail` / `τ-airline` `pass^1`:** `claude-3-haiku` **19.0% / 14.4% (16.7% avg)**; `gpt-3.5-turbo` **20.0% / 10.8% (15.4% avg)**; `gemini-1.5-flash` **17.4% / 26.0% (21.7% avg)**; vs `gpt-4o` **61.2% / 35.2% (48.2% avg)**. Even `gpt-4o` dropped to **<25% `pass^8`** in retail.
     - **Why weak models failed:** (a) **~55%** wrong DB arguments/info—`gpt-3.5-turbo` made **2.08** (function calling) to **6.34** (text-Act) calls with hallucinated/non-existent IDs per task vs **0.46** for `gpt-4o`; (b) **25%** policy violations—stripping the airline policy prompt hurt `gpt-4o` by **−22.4 pp** (`33.2 → 10.8`) but barely moved `gpt-3.5-turbo` (**−1.2 pp**, `10.8 → 9.6`), proving the small model could not absorb complex conditional rules from a system prompt alone; (c) **19%** dropping parts of compound multi-step requests.

2. **Tool bloat hits small models dramatically harder:**
   - In [*RAG-MCP*](https://arxiv.org/html/2505.03275v1) (2025), dumping all MCP tool schemas yielded **13.62%** selection accuracy (`2,134` prompt tokens); retrieving only the top-1 relevant schema cut prompt tokens by ~50% (`1,084`) and more than tripled accuracy to **43.13%**.
   - In [*Tool-Catalog Scaling and Tool RAG in Local sLLM Agents*](https://ieeexplore.ieee.org/document/11797448) (IEEE), expanding the tool catalog dropped selection accuracy from **97% → 66.3% on a 2B model**, vs **98% → 92.0% on a 27B model**.
   - Anthropic's [*Tool Search Tool*](https://anthropic.com/engineering/advanced-tool-use) (`defer_loading: true`) notes that 58 MCP tools consume ~55K tokens upfront, and deferring discovery lifted even Opus 4 (`49% → 74%`) and Opus 4.5 (`79.5% → 88.1%`).

3. **Structured output / JSON constraints expose a "Constraint Tax" on small models:**
   - **Without formatting help, small models fail at syntax:** In [*When Correct Isn't Usable (AloLab)*](https://arxiv.org/html/2605.02363v1) (2026), `Llama 3.1-8B`, `Gemma 2-9B`, and `Qwen 2.5-7B` reached **77–85% math task accuracy** on GSM8K under naive prompting, yet **0% output accuracy** (unparseable JSON). Even a basic `REFERENCE` prompt yielded **0%** for `Gemma 2-9B` and `GPT-4o` due to markdown fence wrapping.
   - **Hard schema/grammar decoding without reasoning room destroys semantic accuracy:**
     - In [*The Constraint Tax*](https://arxiv.org/html/2605.26128v1) (2026, 15,000 sub-3B generations), hard answer-only JSON schema decoding raised schema validity (`61.5% → 100%`) **but cut answer accuracy nearly in half (`19.7% → 11.0%`)** and jumped wrong-valid-schema outputs from **49.5% → 88.9%**. On a calendar tool-call task (`Qwen2.5-1.5B`), prompt-only JSON achieved **91.5% executable accuracy**, whereas hard tool-call schema decoding collapsed to **48.0% (−43.5 pp)**—both at 100% schema validity (e.g., outputting `duration_minutes: 180` for a requested 30-minute meeting!).
     - BoundaryML ([*Structured Outputs Create False Confidence*](https://boundaryml.com/blog/structured-outputs-create-false-confidence), Dec 2025) demonstrated the same semantic collapse on `gpt-5.2` receipt parsing (`quantity: 1.0` under strict `response_format` vs `0.46` with *"Explain your reasoning, then answer in JSON"*).
     - [*Constrained Decoding Eliminates Structural Failures in Small LLMs but Reveals a Scale-Dependent Semantic Gap*](https://arxiv.org/html/2609.23742v1) (2026) confirmed that XGrammar rescues type-coercion errors (`"4.98"` → `4.98`) at 1.6–3.7% throughput cost, **but cannot fix instruction-semantic errors** (e.g., omitting a required second tool call), even producing "hollow rescues" (`"1. 2. 3. 4. 5."` to satisfy required string fields).
   - **What works instead:**
     - ***"Reason free, constrain late"*** (*The Constraint Tax*): let the model reason freely first (or in a scratchpad), then extract/package into the strict schema.
     - **Strong-model offline prompt optimization (*AloLab*):** Using `Claude Sonnet 4.5` offline to inspect execution traces and optimize system prompts for `7–9B` models raised GSM8K output accuracy to **84–87%** at `0.71–1.06×` naive latency (vs `3.6–8.2×` slower constrained decoding). Crucially, **swapping the Sonnet 4.5 meta-agent for `Claude 3 Haiku` dropped mean output accuracy from `84.15%` (std 0.6 pp) to `61.0%` (std 21.8 pp)**—showing a cheap model is a poor prompt/harness optimizer for itself.

4. **Model routing beats "all-frontier" and "all-cheap" alike:**
   - In [*RouteLLM*](https://lmsys.org/blog/2024-07-01-routellm) (LMSYS / UC Berkeley, 2024), preference-trained routers between a strong (`GPT-4`) and weak (`Mixtral 8x7B` or `Llama 3 8B`) model cut costs **>85% on MT-Bench**, **45% on MMLU**, and **35% on GSM8K** while retaining **95% of GPT-4 performance** (needing GPT-4 on only 14–26% of MT-Bench queries).

### 2.2 Which Harness Helpers HELP vs. HURT Cheap Models

| Harness Helper | Effect on Cheap Vertical Models | Why & Primary Evidence |
|---|---|---|
| **Deterministic state machines & hard code fences** (auth, limits, ownership pinning, gate checks) | **Strongly Helps** | Zero tokens spent on compliance; impossible for a small model to hallucinate past (`Stripe Blueprints`, `τ-bench` policy failures, `How we contain Claude`). |
| **Small, curated, non-overlapping tools + poka-yoked schemas/errors** | **Strongly Helps** | Prevents distraction and invalid IDs (`RAG-MCP`: 13.6%→43.1%; IEEE 2B drop 97%→66.3%; Anthropic *Writing Tools*: actionable error strings + absolute paths). |
| **State-aware tool masking (without mutating prefix)** | **Helps** | Constrains action space by workflow state without breaking KV-cache or confusing the model with disappearing tool history (Manus *"Mask, Don't Remove"*). |
| **Reason-free, constrain-late + Code/JS tool orchestration** | **Helps (verify per model)** | Preserves scratchpad capacity (*Constraint Tax*: 91.5% vs 48.0%) and keeps raw intermediate rows out of small-model attention (*PTC* −37% tokens). |
| **Offline strong-model eval, trace analysis & prompt/example curation** | **Strongly Helps** | Cheap models fail silently or praise themselves; a stronger offline judge/optimizer catches format/policy gaps (*AloLab*: 84–87% vs 61% with Haiku meta-agent). |
| **Confidence/risk-based routing & escalation** | **Strongly Helps** | Serves 75–85% routine turns cheaply while escalating hard/high-stakes turns (`RouteLLM`, Anthropic *Routing* pattern). |
| **Giant system prompts / 50+ prose rules** | **Hurts** | Depletes attention budget; small models ignore conditional rules (`τ-airline`: −1.2 pp when policy removed from `gpt-3.5`; OpenAI `AGENTS.md`). |
| **Naive strict JSON / forced tool-call with zero reasoning budget** | **Hurts** | Triggers *Constraint Tax* (−8.7 to −43.5 pp semantic accuracy) and valid-schema hallucinations (*BoundaryML*). |
| **Multi-agent handoffs / peer loops on sequential turns** | **Hurts** | Amplifies errors (`17.2×` uncoordinated) and burns latency/tokens (`−39%` to `−70%` on sequential tasks, Google/MIT). |

---

## 3. Application to Our Two Systems

### 3.1 GOD Bot & `software-factory`

**What the codebase actually runs today:**
- **Front desk (`~/.orca/bots/god/bot.json`, `god/settings.json:1-18`):** GOD's chat router runs on **`claude-haiku-5-5`** (`defaultThinkingLevel: medium`) with 7 focused tools (`orca`, `gh`, `dispatch`, `shell`, `relay_report`, `wiki`, `router_log`, explicitly disabling `-builtin:codemode` and `-builtin:tool-search`).
- **Deterministic dispatcher (`bin/dispatch`, `dispatcher/*.py`):** Plain Python (no model calls) owns the step graph (`dispatcher/steps.py`), GitHub-issue single source of truth (`dispatcher/ledger.py`), mandatory three owner-gate locks (`require_merge_allowed` in `ledger.py:556-561`; `step` hand-edits past an unapproved gate are rolled back), fingerprint change-gate (`dispatcher/gate.py`, skipping quiet ticks with zero LLM wakeups), one-at-a-time merge turn queue (`dispatcher/merge.py:115-137`), spend/rework caps (`max_spend_usd: 60`, `max_rework: 3` in `dispatcher.yaml:52-53`), and Chrome ask/review page server (`askpage.py`).
- **Cheap-model seam (`dispatcher/classify.py:1-69`):** `claude-haiku-4-5` (`--no-tools --thinking off`, single JSON reply) is invoked *only* when code cannot decide (`ui-guess`, gated first by regex `has_ui_words` at lines 45–51; and `fold-guess`), cached in task artifacts, and overridden by real PR file diffs (`dispatcher/ui.py`).
- **Role-tiered workers (`dispatcher.yaml:24-34`):** Design (`grill`), implementation (`build`), and critic run on **`Opus 5.5` (medium)**; research runs on **`Gemini 4 Hydrogen` (high)**; `retro` and `judge` run on **`Sonnet 5.5` (medium)**; code-heavy animation runs on **`Fable 5.2`**.
- **Replay & judgment rule (`dispatcher/bench.py`, `wiki/general.md` `e083`):** Following the owner's 2026-12-06 decision (`e083`), code enforces only hard invariants while routing/fold/research-depth judgments go to the model with live facts (`route.py` `open_sessions` / `dispatch sessions --open`), logged to `routes.jsonl` and regression-tested offline via `dispatch bench compare` (`benchmarks/replay.jsonl`).

**Verdict for GOD:**
Your `bin/dispatch` + `dispatcher.yaml` architecture already matches **Stripe Blueprints** and **OpenAI Symphony** (`docs/research/god-orchestrator-sota-261204.md`): deterministic Python holds the pipeline and gates, `Opus`/`Hydrogen` handle high-judgment creation/research, and `Sonnet` handles evaluation/retros.

**Three specific risks & harness adjustments for GOD (because GOD's front desk is `Haiku 5.5`):**
1. **Keep `god/SOUL.md` (currently 9,061 bytes) lean and map-like, not a growing rulebook:** OpenAI's `AGENTS.md` lesson and `τ-airline` show small models degrade fastest when rules accumulate in prose. Put *situation map + component capabilities + 2–3 canonical `<example>` blocks* of refusal-turned-action in `SOUL.md`, and keep adding rules *only* when a `dispatch bench` replay proves a recurring failure (`docs/research/god-act-on-goal-261207.md`).
2. **Put routing & recovery guidance inside tool denials, not prompt paragraphs:** Consistent with Anthropic's *Writing Tools for Agents* and `god-act-on-goal-261207.md` §4, when `dispatch` or `relay_report` rejects an invalid call from Haiku, return the exact next command and missing field in the error JSON.
3. **Measure `Haiku 5.5` vs `Sonnet 5.5` on `benchmarks/replay.jsonl` for routing:** `AloLab` showed `Haiku` has much higher variance than `Sonnet` on meta-decisions; because `dispatch bench compare` already supports pinned replay comparisons (`dispatcher/bench.py:13-84`), test whether keeping Haiku 5.5 at the front desk loses routing accuracy on multi-session / ambiguous owner requests compared with Sonnet 5.5 (or selective escalation when `sessions --open` returns ≥3 candidates).

---

### 3.2 CareHub Chatbot (and Onboarding / Eval Harness)

*(Repo note: `rg -i catbot` across `carehub` and `software-factory` returned 0 matches. The analysis below covers CareHub's customer-support **Chatbot** in `services/carehub-inbox/`—including onboarding test-chat in `src/onboarding/service.ts`—and notes where `platformBot` connectors interact with marketplace auto-reply bots in `src/connectors/contract.ts:85-98`.)*

**What the codebase actually runs today (`services/carehub-inbox/`):**
- **Live customer bot:** Single LangChain agent loop per turn (`support-agent.ts:296-390`) running **`gpt-6-luna`** at **`reasoningEffort: 'low'`** over OpenAI Responses API with `promptCacheKey` (`pi-model.ts:14, 76, 132`; `endpoint-model.ts:18-20`), **no live second-model reviewer** (`ADR-0003` point 5).
- **Eval / offline tiers (`pi-claude-model.ts:19-28`, `ADR-0015`):** Offline evaluation tests the agent on **`claude-haiku-5-5`** (`$0.10/$0.50` per MTok), while **`claude-sonnet-5-5`** runs as the simulated customer/staff, LLM judge, failure clusterer, and handbook drafter. `pi-claude-model.ts:21-26` explicitly warns that evals on `Haiku 5.5` are not proof for live `gpt-6-luna`.
- **Empirical CareHub evidence already validating thin-cognitive + strong-boundary harnesses:**
  1. **Deleting rigid rules unlocked quality (`ADR-0003`):** CareHub's early classifier + regex router + enum dialogue acts + fixed Vietnamese templates + keyword decision tree plateaued at **26–30% good rate**. Replacing them with a single domain-neutral base prompt + owner-reviewed Markdown handbook + live tools lifted `gpt-6-luna` (low effort) to **75.5%–82.2%** on 124 replayed turns × 3 repeats (`plans/reports/eval-261012-0500-codemode-experiment.md`).
  2. **On-demand `codemode` (`run_code` in QuickJS WASM, `src/agent-codemode.ts`) beat pre-loaded context AND direct tools (`eval-261012-0500-codemode-experiment.md`):**
     - Pre-loading customer orders into the prompt **hurt** `gpt-6-luna` (**69.1%–71.0% good**, **37–40 unneeded handoffs**), because the cheap model over-acted on unrequested order details.
     - Direct tool calling scored **72.8% good** (**35 unneeded handoffs**).
     - `codemode` (`run_code`) scored **79.3% good** (**9 unneeded handoffs**), and after tightening staff-escalation to one clear rule (`judge v8.4`), reached **82.2% good** and **5 unneeded handoffs** at ~77% cached input tokens (`support-agent.ts:348-371` stable prefix layout). Note: `agent-codemode.ts:9` still carries a stale comment *"not used by the live bot"*, even though `support-agent.ts:342` defaults `toolMode` to `'codemode'` and `main.ts:528` uses that default.
  3. **Hard non-cognitive boundaries & TLA+ guidance:** `TurnVault` masks/restores PII around every model turn (`src/turn-redaction.ts`), `assertAllowed` + `ReadSwitches` + `customer-order`/`buyerArg` pinning enforce tenant/buyer data boundaries (`connectors/contract.ts:65-83`, `read-switches.ts`), refunds are hard-blocked (`read-switches.ts:48`), write actions default to limit `0` (`ADR-0006`), and `skill-statechart.ts:30-47` uses TLC to verify skill steps as guidance rather than a brittle cage (`AsksOther` interruption allowed at any step).

**Where harness helpers STILL matter—and what CareHub should keep, fix, or avoid for cheap models (`gpt-6-luna` / `Haiku 5.5`):**

1. **Keep the non-cognitive harness intact:** `TurnVault`, `assertAllowed` buyer-order pinning, per-Store numeric write limits (`ADR-0006`), prompt-cache-ordered messages (`support-agent.ts:352-371` + `cacheRepeatedPrefix`), and `offlineStaff` / replay-gated rollouts (`ADR-0010`) are zero-intelligence-penalty safety & cost multipliers. Never let cheap-model prompting replace these code fences (`τ-bench` & Anthropic containment evidence).
2. **Test `codemode` vs direct tools specifically on `Haiku 5.5` (and watch the `gpt-6-luna` eval gap):** `codemode` helped `gpt-6-luna` (`low` effort), which is trained for code/tool synthesis. As *TSCG* and *AloLab* show, smaller/cheaper models differ sharply in code-writing vs structured-JSON reliability. Verify `toolMode: 'codemode'` vs `'tools'` on `Haiku 5.5` in `history-eval`, and run a final release gate on **`gpt-6-luna` itself** before switching changes live (closing the caveat flagged in `pi-claude-model.ts:21-26`).
3. **Apply *"Reason free, constrain late"* as write actions turn on (`ADR-0006`):** Right now, CareHub's conversational replies are free-form text (with `Plain text` guidance) and tool calls are inside `run_code` JS—both naturally avoid the *Constraint Tax*! As CareHub enables `write` actions (order notes, return responses, client actions), keep the model's brief reasoning before action parameters (or inside `run_code` comments/logic), and **validate amounts/eligibility deterministically in the tool gateway** (`assertAllowed` + limit check returning actionable refusal JSON, as `ask_staff` already does at `support-agent.ts:311-315`), rather than forcing strict bare-JSON schemas without reasoning space.
4. **Guard against handbook/instruction bloat:** `ADR-0003` audited 58 prompt rules down to a minimal domain-agnostic `basePrompt`. As tenants add handbooks, instructions, skills, and `buyerMemory` (`support-agent.ts:369-370`), cheap `low`-effort models suffer first from context rot and rule conflicts (`τ-airline` `-1.2 pp` failure on `gpt-3.5`). Keep handbooks concise (Zendesk/Intercom self-contained sections, `llms.txt` discipline) and surface conflicting rules via onboarding/opportunities checks before go-live (`docs/research/2026-12-07-adaptive-bot-onboarding-and-pre-launch-tests.md`).
5. **Consider selective strong-model escalation over a flat single tier or an every-turn reviewer:** `ADR-0003` rightly rejected a live second-model reviewer on *every* message (2× latency/cost + false blocks). However, `RouteLLM` shows routing just the hardest ~15–25% of turns (or risky write/refund-adjacent turns, or turns after a failed `run_code`/clarify attempt) to a stronger tier captures near-frontier reliability without paying frontier cost on routine FAQ/order-status turns.

---

## 4. Concrete Checklist: What to Build, Keep, and Delete

1. **Keep in deterministic code (both systems):** State machines & owner gates (`bin/dispatch`), spend/rework caps, PII vault (`TurnVault`), connector allowlists (`assertAllowed`), ownership pinning, write-action dollar/day limits, and replay/bench harnesses (`dispatch bench`, `history-eval`).
2. **Keep as clean ACI & context hygiene:** Small non-overlapping tools (`codemode` / `defer_loading`), actionable tool-denial payloads that name the recovery move, stable append-only KV-cache prefixes, and externalized/on-demand context rather than upfront order/doc dumps.
3. **Strip or avoid:** Multi-turn peer agent chatter on sequential tasks, prose rule accumulation (`SOUL.md` or tenant instruction bloat), forced strict-JSON outputs without reasoning tokens on cheap models, and asking cheap models (`Haiku`) to self-grade or act as meta-prompt optimizers.
4. **Upgrade offline eval alignment:** Keep `Sonnet 5.5` / `Opus 5.5` as the offline judge/optimizer (*AloLab* proved Haiku fails as meta-optimizer), run `dispatch bench compare` on GOD prompt/SOUL changes, and add a final pre-live `gpt-6-luna` pass on CareHub rather than relying solely on `Haiku 5.5` eval runs.

---

## Primary Sources Cited

### External Primary Engineering & Research Sources
1. Rich Sutton, *The Bitter Lesson* (2019-03-13): http://www.incompleteideas.net/IncIdeas/BitterLesson.html
2. Anthropic, *Building effective agents* (2024-12-19): https://anthropic.com/engineering/building-effective-agents
3. Anthropic, *How we built our multi-agent research system* (2025-06-13): https://anthropic.com/engineering/multi-agent-research-system
4. Anthropic, *Writing effective tools for agents — with agents* (2025-09-11): https://anthropic.com/engineering/writing-tools-for-agents
5. Anthropic, *Effective context engineering for AI agents* (2025-09-29): https://anthropic.com/engineering/effective-context-engineering-for-ai-agents
6. Anthropic, *Introducing advanced tool use on the Claude Developer Platform* (2025-11-24): https://anthropic.com/engineering/advanced-tool-use
7. Anthropic, *Effective harnesses for long-running agents* (2025-11-26): https://anthropic.com/engineering/effective-harnesses-for-long-running-agents
8. Anthropic, *Harness design for long-running application development* (2026-03-24): https://anthropic.com/engineering/harness-design-long-running-apps
9. Anthropic, *Scaling Managed Agents: Decoupling the brain from the hands* (2026-04-08): https://anthropic.com/engineering/managed-agents
10. Anthropic, *How we contain Claude across products* (2026-05-25): https://anthropic.com/engineering/how-we-contain-claude
11. Vercel, *We removed 80% of our agent's tools* (`d0`, 2025-12-22): https://vercel.com/blog/we-removed-80-percent-of-our-agents-tools
12. OpenAI, *Harness engineering: leveraging Codex in an agent-first world* (2026-02-11): https://openai.com/index/harness-engineering/
13. OpenAI, *The builder's guide to GPT-5.6* (2026-08-13): https://openai.com/blog/builders-guide-to-gpt-5-6
14. Stripe, *Minions: Stripe's one-shot, end-to-end coding agents—Part 2* (2026-02-19): https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2
15. Manus (Yichao 'Peak' Ji), *Context Engineering for AI Agents: Lessons from Building Manus* (2025-07-18): https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus
16. LangChain (Vivek Trivedy), *Improving Deep Agents with harness engineering* (2026-02-17): https://langchain.com/blog/improving-deep-agents-with-harness-engineering
17. Google Research / DeepMind & MIT (Yubin Kim, Xin Liu et al.), *Towards a science of scaling agent systems: When and why agent systems work* (2026-01-28): https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/
18. Sierra Research (Shunyu Yao et al.), *τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains* (2024): https://arxiv.org/html/2406.12045v1
19. Xia et al., *Agentless: Demystifying LLM-based Software Engineering Agents* (2024): https://arxiv.org/html/2407.01489v1
20. Ong et al. (LMSYS / UC Berkeley), *RouteLLM: Learning to Route LLMs with Preference Data* (2024-07-01): https://lmsys.org/blog/2024-07-01-routellm
21. Gan & Sun et al., *RAG-MCP: Mitigating Prompt Bloat in LLM Tool Selection via Retrieval-Augmented Generation* (2025): https://arxiv.org/html/2505.03275v1
22. *Tool-Catalog Scaling and Tool RAG in Local sLLM Agents* (IEEE): https://ieeexplore.ieee.org/document/11797448
23. *The Constraint Tax: Measuring Validity-Correctness Tradeoffs in Structured Outputs for Small Language Models* (2026): https://arxiv.org/html/2605.26128v1
24. *When Correct Isn't Usable: Improving Structured Output Reliability in Small Language Models (`AloLab`)* (2026): https://arxiv.org/html/2605.02363v1
25. *Constrained Decoding Eliminates Structural Failures in Small LLMs but Reveals a Scale-Dependent Semantic Gap* (2026): https://arxiv.org/html/2609.23742v1
26. BoundaryML, *Structured Outputs Create False Confidence* (2025-12-14): https://boundaryml.com/blog/structured-outputs-create-false-confidence

### Local Repository Primary Sources
- **`software-factory` & GOD:**
  - `god/settings.json` (`defaultModel: "claude-haiku-5-5"`, tool list, disabled builtins) & `god/SOUL.md` (identical to `/Users/vietthangvunguyen/.orca/bots/god/SOUL.md`)
  - `dispatcher.yaml` (worker/role models: `Opus 5.5`, `Sonnet 5.5`, `Gemini 4 Hydrogen`, `Fable 5.2`; `max_rework: 3`, `max_spend_usd: 60`)
  - `bin/dispatch`, `dispatcher/steps.py`, `dispatcher/ledger.py`, `dispatcher/gate.py`, `dispatcher/merge.py`, `dispatcher/route.py`, `dispatcher/classify.py`, `dispatcher/bench.py`
  - `docs/research/god-orchestrator-sota-261204.md`, `docs/research/god-act-on-goal-261207.md`, `/Users/vietthangvunguyen/.orca/bots/god/wiki/general.md` (`e080`, `e081`, `e083`)
- **`carehub` (`~/Workspace/carehub/`):**
  - `services/carehub-inbox/src/support-agent.ts`, `src/agent-codemode.ts`, `src/pi-model.ts`, `src/endpoint-model.ts`, `src/pi-claude-model.ts`, `src/turn-redaction.ts`, `src/skill-statechart.ts`, `src/onboarding/service.ts`, `src/connectors/contract.ts`, `src/connectors/read-switches.ts`
  - `docs/adr/0003-support-agents-reason-over-data-not-rules.md`, `docs/adr/0006-the-bot-acts-within-limits-the-shop-sets.md`, `docs/adr/0015-model-work-runs-in-three-tiers.md`
  - `plans/reports/eval-261012-0500-codemode-experiment.md`, `docs/research/2026-12-02-hermes-bot-and-carehub-ecom-support-moat.md`, `docs/research/2026-12-07-adaptive-bot-onboarding-and-pre-launch-tests.md`, `docs/research/2026-11-03-hybrid-deterministic-ai-chatbot-brief.md`
