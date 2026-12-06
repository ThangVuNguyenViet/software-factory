# Prompting a front-desk assistant to pursue the goal, not say "I can't"

Researched 2026-12-07. Pages fetched and read the same day. Quotes are short and verbatim.
Question: how do vendors and practitioners prompt a tool-using assistant (restricted tool allow-list, small fast model such as Claude Haiku) so it finds facts with its tools, fans out across projects and routes what it cannot do to the component that can, instead of refusing at the first limit?

## Short answer

1. Say once, in plain words, that the default is to act and to use tools to find out; give the reason.
2. Describe the situation (who the owner is, what the other components are and what each can do), not a list of if/then rules.
3. Make the tools do the routing: a denied or failed tool call returns the next move and the name of whoever can do it.
4. Keep one or two worked examples of the exact failure you saw (the refusal turned into a routed action).
5. Test the first moves on a small fixed set of real past scenarios, and grade the tool-call sequence and the end state.

## 1. Anthropic

### Claude prompting best practices
Source: https://docs.claude.com/en/docs/build-with-claude/prompt-engineering/claude-4-best-practices (the page lists Haiku 4.5 and Haiku 5.5 among the covered models).

- Default to action is a documented system-prompt block:
  > "By default, implement changes rather than only suggesting them. If the user's intent is unclear, infer the most useful likely action and proceed, using tools to discover any missing details instead of guessing."
  The opposite block (`do_not_act_before_instructions`) is also given: "default to providing information, doing research, and providing recommendations rather than taking action". So the model's posture is a prompt choice. Check GOD's prompt has not got the second one by accident (any "only do what is asked", "do not take actions unless told" wording).
- Explicit instruction is needed for action:
  > "Claude's latest models are trained for precise instruction following and benefit from explicit direction to use specific tools. If you say 'can you suggest some changes,' Claude will sometimes provide suggestions rather than implementing them"
  Phrase GOD's job as "do X for the owner", not "help the owner with X".
- Give the reason behind an instruction:
  > "Providing context or motivation behind your instructions, such as explaining to Claude why such behavior is important, can give Claude more information about your goals"
  The guide's example: "NEVER use ellipses" is weaker than saying the text goes to a text-to-speech engine, because "Claude can generalize from the explanation."
- Do not shout. For current models, "soften any aggressive language. Where you might have said 'CRITICAL: You MUST use this tool when...,' you can use more normal prompting such as 'Use this tool when...'" (same page, tool-use section). Capitals cause over-triggering rather than more persistence.
- Examples: "Examples are one of the most reliable ways to steer Claude's output format, tone, and structure." Make them "Relevant", "Diverse" and wrapped in `<example>` tags (same page).
- Subagents/delegation: current models "recognize when tasks would benefit from delegating work to specialized subagents and do so proactively" (same page, subagent orchestration). Delegation exists as a behaviour; GOD must say which components exist.
- Safety counterweight: for hard-to-reverse or shared-system actions the guide suggests "take local, reversible actions ... but for actions that are hard to reverse, affect shared systems, or could be destructive, ask the user" (same page, balancing autonomy). This is the right place for GOD's real limits, written as a short list of the few actions that need the owner.

### Building effective agents
Source: https://www.anthropic.com/engineering/building-effective-agents

- Agents get "ground truth" from tool results each step: "it's crucial for the agents to gain 'ground truth' from the environment at each step (such as tool call results or code execution) to assess its progress", pausing for a human "when encountering blockers". A refusal before any tool call skips this.
- Routing is a named pattern: "Routing classifies an input and directs it to a specialized followup task." It exists so that tuning for one kind of input does not hurt others.
- Tools get as much care as prompts: "Carefully craft your agent-computer interface (ACI) through thorough tool documentation and testing." They "spent more time optimizing our tools than the overall prompt" on SWE-bench, and "poka-yoke" the tools (change arguments so mistakes are harder).

### Writing tools for agents
Source: https://www.anthropic.com/engineering/writing-tools-for-agents

- Error messages are a steering channel:
  > "you can prompt-engineer your error responses to clearly communicate specific and actionable improvements, rather than opaque error codes or tracebacks."
  and truncation/errors "can steer agents towards more token-efficient tool-use behaviors".
- Tool descriptions: "think of how you would describe your tool to a new hire on your team ... make it explicit" (relationships between resources included). "Even small refinements to tool descriptions can yield dramatic improvements."
- Principles list: choose which tools to build, namespace them, return meaningful context, token-efficient responses, prompt-engineered descriptions.

### Multi-agent research system (fan-out)
Source: https://www.anthropic.com/engineering/multi-agent-research-system

- Teach the orchestrator to delegate: "Each subagent needs an objective, an output format, guidance on the tools and sources to use, and clear task boundaries. Without detailed task descriptions, agents duplicate work, leave gaps, or fail to find necessary information." Short briefs like 'research the semiconductor shortage' made subagents duplicate each other.
- Effort rules in the prompt: "Simple fact-finding requires just 1 agent with 3-10 tool calls, direct comparisons might need 2-4 subagents with 10-15 calls each". This is how they stopped over- and under-investing. For GOD: how many projects to look across for which kind of question.
- A tool-testing agent rewrote flawed tool descriptions and gave "a 40% decrease in task completion time".

## 2. OpenAI

### GPT-4.1 guide
Source: https://cookbook.openai.com/examples/gpt4-1_prompting_guide
Three reminders recommended for agent prompts:
- Persistence: "please keep going until the user's query is completely resolved, before ending your turn and yielding back to the user. Only terminate your turn when you are sure that the problem is solved."
- Tool-calling: "If you are not sure about ... use your tools to read files and gather the relevant information: do NOT guess or make up an answer."
- Planning (optional): plan and reflect in text between tool calls.
- The model follows "more closely and more literally"; "a single sentence firmly and unequivocally clarifying your desired behavior is almost always sufficient".

### GPT-5 guide
Source: https://cookbook.openai.com/examples/gpt-5/gpt-5_prompting_guide (section "Controlling agentic eagerness")
- The persistence block: "Never stop or hand back to the user when you encounter uncertainty — research or deduce the most reasonable approach and continue." and "decide what the most reasonable assumption is, proceed with it, and document it for the user's reference after you finish acting".
- The guide pairs it with stop conditions: "clearly state the stop conditions of the agentic tasks, outline safe versus unsafe actions, and define when, if ever, it's acceptable for the model to hand back to the user", with a lower uncertainty threshold for risky tools (checkout, delete) than for a search tool.
- Also the reverse: to reduce eagerness, set clear criteria for how far to explore.
- Tool preambles (a plan up front, progress updates) are steerable; useful for a chat front desk so fan-out is visible to the owner.

### Handoffs as tools
Source: https://openai.github.io/openai-agents-python/handoffs/
- "Handoffs are represented as tools to the LLM": a handoff to "Refund Agent" is a tool `transfer_to_refund_agent`; each handoff carries a description that hints "when the model should pick that handoff". The SDK ships a recommended prompt prefix about handoffs. Pattern: routing is a tool the model can call, not a prose rule.

## 3. Goals and context vs hard rules; small models; examples

- Anthropic's "right altitude" (https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents): two failures, "hardcoding complex, brittle logic in their prompts" and "vague, high-level guidance that fails to give the LLM concrete signals ... or falsely assumes shared context". Optimum: "specific enough to guide behavior effectively, yet flexible enough to provide the model with strong heuristics".
- Same page: "striving for the minimal set of information that fully outlines your expected behavior (minimal does not necessarily mean short)". Start minimal, then "add clear instructions and examples to improve performance based on failure modes found during initial testing". So rules are added after an observed failure, not up front. That matches the owner's "judgement over rules" stance.
- On examples: "we recommend working to curate a set of diverse, canonical examples ... rather than ... a laundry list of edge cases" and "examples are the 'pictures' worth a thousand words" (same page).
- Does a small model need worked examples? No source I found compares Haiku-size models with and without examples on this task. What the vendor material supports: the Claude guide lists Haiku among models that follow the general guidance, and says examples are among the "most reliable" steering tools; GPT-4.1 is literal and one firm sentence suffices. My inference (not a sourced finding): for a small model, put the situation map (components and what each can do) in the prompt as facts, add 2-3 diverse examples of refusal-turned-action, and judge by replay (section 5) rather than assuming.
- Caution on facts: models "falsely assume shared context" (above), so a small model will not know that another component can do the thing unless the prompt or the tool result says so.

## 4. Tool errors that name the next move

- Anthropic: errors should "clearly communicate specific and actionable improvements" (https://www.anthropic.com/engineering/writing-tools-for-agents). The page shows an unhelpful and a helpful error example side by side.
- tau-bench gives the agent "domain-specific API tools and policy guidelines" (https://arxiv.org/abs/2406.12045); the policy is where a bot learns the boundary, the tool result is where it learns the move.
- OpenAI handoffs: the route is itself a named tool with a description (above).
- Practical shape (my synthesis): a denial returns `{denied: true, why: "this bot may not edit files", next: "hand to <component> with <tool>, pass <fields>", ask_owner_if: "<only these cases>"}`. The text should read like an instruction to the model, in the same words the prompt uses.
- Fewer, clearer tools: "choosing the right tools to implement (and not to implement)" and namespacing (same Anthropic page). A restricted allow-list is fine if each missing capability maps to a visible route tool.

## 5. Testing first moves on fixed scenarios

- Anthropic's eval guide (https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents): a transcript/trajectory is "the complete record of a trial, including outputs, tool calls, reasoning, intermediate results"; the outcome is the end state. Advice: "20-50 simple tasks drawn from real failures is a great start"; "Start with what you already test manually"; each trial starts from a clean environment; "read the transcripts" to see whether the agent or the grader was wrong.
- Grade the result more than the path: "it's often better to grade what the agent produced, not the path it took", with partial credit (identified the problem, verified, failed the last step). For GOD's first-move check, a path check is still valid for a narrow question: did the first turn call a tool or a route, or refuse?
- LLM-as-judge: calibrate against humans; give it a way out ("Unknown"); one isolated judge per rubric dimension, not one judge for everything (same page).
- Reliability: tau-bench (https://arxiv.org/abs/2406.12045) compares the final database state with the annotated goal state, and introduces pass^k: gpt-4o "succeed on <50% of the tasks ... pass^8 <25% in retail". Run each scenario several times; a prompt that works once is not done. Anthropic: at 75% per trial, three trials all pass about 42%.
- Hamel Husain's evals post (https://hamel.dev/blog/posts/evals/) gives the levels: unit-style scoped tests first, then looking at logged traces with human and model review, then A/B tests. Replay of past transcripts fits level 2.
- Let the model help fix prompts: "Claude 4 models can be excellent prompt engineers" when given a prompt and a failure (multi-agent post above).

## For GOD

1. **Open with a posture block, in plain words, with the reason.** Adapt Anthropic's `default_to_action`: "You are the owner's front desk. Do the thing the owner asked for. When something is missing, find it with your tools rather than asking or guessing. The owner talks to you because they do not want to know which project or component does the work." Add a GPT-style persistence line: do not end a turn on a limit until you have tried to find the fact or route the work. No capitals, no MUST.
2. **Describe the world instead of listing refusals.** One short block: the components (dispatcher, design session, builder, critic, wiki, etc.), what each can do, and how to reach each (the tool name). A small model cannot route to something it does not know exists. Keep it as facts; add a rule only after a replayed failure.
3. **Turn "can't" into a route with a stated order.** Prompt line: "If you cannot do it, say which component can, and call the route tool to hand it over with the facts you gathered. Tell the owner what you did. Only say you cannot when no component can." The `transfer_to_<component>` pattern from the OpenAI handoffs doc is the model; give each route tool a description saying when to pick it.
4. **Make denials teach.** Every denied or failing tool returns: what was refused, why, who can do it, and the exact route call. Write the text as an instruction to the model. This is cheaper and more reliable on Haiku than extra prose in the system prompt.
5. **Say how wide to go.** Copy the research system's effort rule: a one-project question means one lookup, 3-10 calls; a question about "everything" or "all projects" means a call per project, in parallel, then one combined answer. Each fan-out brief carries an objective, an output shape, which tool, and a boundary (Anthropic multi-agent post). Mention parallel calls explicitly.
6. **Short list of real stops.** Following the GPT-5 and Claude guidance, name the few actions that do need the owner (irreversible, spends money, touches another person's data, merge/gate decisions) so persistence does not turn into overreach. Everything else: proceed, state the assumption after acting.
7. **Add 2-3 worked examples, each from a real refusal.** Use `<example>` tags: owner asks something the bot cannot do itself -> it looks the fact up -> routes -> reports. Pick diverse cases (a lookup across projects, a build request, a thing only the owner can decide). Replace the example when the failure it covers is fixed. Unsourced for small models, so check with step 8.
8. **Replay before shipping any prompt change.** Build 20-50 scenarios from past "I can't" transcripts (start from the real ones in the logs). Grade: (a) cheap code check on the first move (tool or route call vs refusal), (b) end state (was the work routed to the right component with the facts), (c) an isolated LLM judge per rubric line with an "Unknown" option, calibrated against the owner's own reading of 10 transcripts. Run each 3-5 times and report pass^k. Run on Haiku, not on a bigger model. Read the failing transcripts by hand.
9. **Fix tools before prompt prose.** When a replay fails, first ask whether a tool description or error text could say it ("poka-yoke"), then add one sentence of reason, then, last, an example. Let the model propose the rewrite from the failing transcript.

## Gaps
- No source found that compares small and large models with and without examples for refusal behaviour. Section 3 and recommendation 7 mark this as inference.
- No named public benchmark found for "refuse vs route" specifically; tau-bench and Anthropic's eval guide are the closest methods.
- Vendor pages change; the Claude best-practices page was read 2026-12-07 and names models up to Fable 5.2 / Haiku 5.5.
