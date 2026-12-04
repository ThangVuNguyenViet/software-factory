# Orca facts for the dispatcher (4 Dec 2026)

Ticket: software-factory#512 (ticket 2 of spec #509). Orca 1.4.287 on the Mac. Read-only on GOD's home. A test item could not be made: `orca bot item add` from a worker answers "Only a bot writes items, from one of its own chats" (itself a fact, see Q2).

## Summary

| Question | Answer |
| --- | --- |
| a. Can the router extension handle a mail with no model turn? | Yes. The Pi `input` event can return `{action:"handled"}`. The router does not use it yet. |
| b. Does Orca render Markdown in item comments and asks? | Yes for comments and descriptions (the item view uses its Markdown renderer). Orca also lints asks for readability and prints a tip. It never refuses. |
| c. Do `gate-create` gates show like Needs-you cards? Can a worker create them? | No to both. No screen shows a gate, and a worker cannot create one. |

## a. Router handles a mail with no model turn: yes

Evidence:

- A mail reaches GOD's Pi session as an ordinary user message. From GOD's session file (`~/.pi/agent/sessions/--Users-vietthangvunguyen-.orca-bots-god--/2026-12-03T19-20-06-152Z_….jsonl`): `──── From: STRUCTWORKER_… (…) (worker_done) ────` then `Subject: …` and the body.
- Pi's docs (`docs/extensions.md`, "Input Events", lines 1110–1160): the `input` event fires "when user input is received", before skills and before the agent loop. A handler returning `{ action: "handled" }` means "skip agent entirely (first handler to return this wins)". The docs example: "Handle: respond without LLM".
- `god-router.ts` today uses `before_agent_start` (`drainOnMail`, item 187). That hook runs after the turn is already starting, so the model still answers each worker_done. It runs `queue.mjs retry` and `reports --flush` with no model call, but the turn is not saved.
- Mail text is matched by `isWorkerDoneMail` (`router/core.mjs` line 39): `/worker_done/i` on the whole text. This also matches a mail that only mentions the word. The header line `──── From: … (<type>) ────` gives an exact type.
- Mail types seen in the Orca bundle: `worker_done`, `escalation`, `decision_gate`, `heartbeat`, `question`, status (`main-lazy-misc` chunk, `coordinatorMutation` for escalation and decision_gate).

Limits:

- `handled` is documented but I did not run it live (it needs a restart of GOD's chat, and the owner's rule is read-only on GOD's home). A first test in the build ticket: add the `input` handler, send GOD a worker_done from a throwaway worker, check the session file for no assistant turn.
- Pi must see the mail as `source: "rpc"` or interactive typing. If Orca injects it with `pi.sendUserMessage` style delivery, `event.source` is `"extension"`; the handler must not filter on source.
- A handled mail leaves no model note. The extension must write what it did to a file (the outbox, ADR-style), so GOD can answer "what happened" from disk.

What changes in spec #509:

- The router can forward worker mail to `bin/dispatch event` with no model turn. Keep this as the plan (spec "Interfaces & Seams", `god-router.ts` line). Name the hook: `pi.on("input")`, not `before_agent_start`.
- Parse the header line `(<type>)` instead of matching the word "worker_done".
- Only mail that needs the owner or GOD's judgement is returned as `continue`. Everything else is `handled`.
- Add a spec test: a fake mail through the extension handler gives `handled` and one `bin/dispatch event` call.

## b. Markdown in comments and asks: yes, with a readability lint

Evidence:

- `orca bot item add --help`: `--description <markdown>`. `orca bot item set --help`: `--description <markdown>`; `--comment <text>` and `--comment-file` take any text, with `--file` attaching images (shown as images) and other files (HTML, logs, PDF).
- The item view (`renderer/assets/BotItemView-*.js`) imports the app's Markdown component (`CommentMarkdown-*.js`, used by the editor preview and chat) for item content. Comments are events of kind `commented`; the one-line activity summary is plain text, the body is not. I did not see the page rendered (no item could be made from a worker); the code path and the Markdown-aware tip logic below are the evidence.
- Orca's own lint reads Markdown: `main/chunks/main-lazy-bots-*.js`, function `Qx`, strips code spans and links before checking (`qx` = `Gx(Wx(…))`). After a write it prints `Posted. Tip: …` and posts anyway. Codes and limits:
  - `no_question`: the ask must contain a question mark.
  - `long_question`: an ask over 140 characters; a plain comment whose first paragraph or bullet block passes 300 characters.
  - `long_context`: ask context over 300 characters or over 5 non-empty lines.
  - `prose_choices`: choices written in the text ("Option A", "(1)", "reply with …", "(recommended)") instead of `--option` values.
  - `jargon`: a hash of 12+ hex characters, a `ctx_…`/`task_…`/`msg_…`/`run_…` id, a UUID, an `orca_session_id:` string, or two long opaque tokens.
  - Paths (`/…`, `~/…`) and URLs are exempt.
- An ask is built with `orca bot item set <n> --status needs-you --comment "<context>" --ask "<one line ending in ?>" --option "<label> | <detail>" --recommended <n>`. Only a bot writes it, from one of its own chats.

What changes in spec #509:

- `fmt.py` (ADR 0016) should copy Orca's own limits as the floor: question ≤140 characters, ask context ≤300 characters and ≤5 lines, no ids or hashes in the text, choices only as `--option`. Our `max_card_words: 120` and `max_bullets: 5` fit under them. Add the 140-character question and the no-hash rule.
- Cards may use Markdown (bullets, bold, code spans, links). Long detail goes in a file attached with `--file` (HTML shows as a file).
- The card outbox must carry options as separate fields (label, detail, recommended index), not as text.
- `fmt.check` can also run Orca's tip as a final check: if the write prints `Tip:`, rewrite and set Needs you again.

## c. Decision gates: no card, workers cannot create them

Evidence:

- `orca orchestration gate-create --help`: `--task <task_id> --question <text> [--options <json_array>] [--from <handle>]`; "Create a decision gate blocking a task". Also `gate-resolve --id --resolution` and `gate-list --task --status --run`.
- Orca's RPC table (`main/chunks/main-lazy-misc-*.js`): `orchestration.gateCreate` has `access: {kind: "localOnly", caller: "from"}`; `gateResolve` is a write by `from`. Handlers only call `getOrchestrationDb().createGate / resolveGate / listGates`. They post no item, ask or notification.
- No Needs-you code is tied to gates: the renderer's gate matches are the RPC name list only (`renderer/assets/remote-runtime-memory-limits-*.js`). The Needs-you list (`BotItemView`, status `needs_you`, kind `comment` with `waiting`) is built from bot item events, not from the orchestration database. `gate-list` is a CLI read; it is how the coordinator sees gates.
- A worker cannot create one. Run from this worker (dispatch `ctx_362e2cde756f`):

```
$ orca orchestration gate-create --task task_9cb868ad2aa5 --question "test gate from worker, ignore" --options '["a","b"]' --from orca_session_id:c9f9dfc1-…
error: run_required: You work Dispatch ctx_362e2cde756f in Run run_9846c507a3d5 and are not bound to a Run. … No effects were applied.
$ orca orchestration gate-list --task task_9cb868ad2aa5
error: run_required: … (same)
```

  Nothing was created, so nothing needs cancelling.
- What a worker can do is send a mail of type `decision_gate` to its coordinator, with no `--on` (skill reference "Messaging and gates": `escalation`, `decision_gate`, `worker_done` and `heartbeat` belong to a Dispatch). The coordinator answers with `reply`.
- The gate resolves only through the coordinator (`gate-resolve`), so a gate is a coordinator-to-coordinator tool. The owner has no button for it.

What changes in spec #509:

- Do not use Orca gates as owner cards. The owner-facing card is a bot item ask (GOD's chat posts it, ADR 0006 front desk). That matches the spec: the dispatcher writes a card file, the router posts it, and the owner's answer is recorded as the label `approved:<gate>` plus an answer comment.
- The merge gate check in software-factory's AGENTS.md ("the person's Merge is an Orca decision gate") describes something no screen shows. The dispatcher's `approved:merge` label replaces it. Update that rule row when the dispatcher lands.
- A worker never raises a gate. It reports `worker_done` with the review page path; the dispatcher raises the card.
- Optional: the dispatcher may also create an Orca gate as a record for the task, but only from a coordinator session; skip it, the GitHub label is the record.

## Refs

Pi docs: `/opt/homebrew/lib/node_modules/@earendil-works/pi-coding-agent/docs/extensions.md`. Orca bundle extracted to `~/tmp/orca-facts-512/asar/out` (from `/Applications/Orca.app/Contents/Resources/app.asar`): `cli/orchestration/gates/gate-handlers.js`, `cli/specs/bot-items.js`, `main/chunks/main-lazy-bots-BaS7t1Cu.js`, `main/chunks/main-lazy-misc-CqVBQwYL.js`. GOD: `~/.orca/bots/god/.pi/extensions/god-router.ts`, `.pi/router/core.mjs`.
