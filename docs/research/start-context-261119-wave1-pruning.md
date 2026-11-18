# Wave 1 pruning: start context before and after each cut

Date: 2026-11-19. Ticket: [software-factory#249](https://github.com/ThangVuNguyenViet/software-factory/issues/249). Source of the cuts: the session-overhead audit (`hackathon/plans/reports/audit-261118-2236-session-overhead.md`), every cut approved by the owner.

Measured with `bin/machine start-context --runs 3 --json docs/research/start-context-261119-wave1-pruning.jsonl` after each cut, applied one at a time (`claude -p`, haiku, a one-word reply; input + cache-write + cache-read tokens of the first prompt; median of 3). Raw rows: [start-context-261119-wave1-pruning.jsonl](start-context-261119-wave1-pruning.jsonl).

## Result

A headless hackathon session starts at **57,021** tokens, down from **69,027** (−12,006, −17%). An empty folder starts at 47,420, down from 59,759 (−12,339).

| After cut | hackathon | software-factory | empty folder | Saved by this cut (hackathon) |
|---|---:|---:|---:|---:|
| before | 69,027 | 63,731 | 59,759 | |
| 1. Drop the Session/Rules/Paths/Naming prompt block | 68,153 | 62,858 | 58,599 | 874 |
| 2. Remove the codemode read redirect | 68,163 | 62,866 | 58,602 | 0 (saves detours, not tokens) |
| 3. Prune unused skills, disable 4 synced plugins | 67,692 | 62,087 | 57,810 | 471 |
| 4. MCP: claude.ai connectors off, tinyfish and figma on demand | 63,827 | 58,185 | 53,911 | 3,865 |
| 5. Fold 10 global rule files into `CLAUDE.md` | 56,987 | 51,350 | 47,077 | 6,840 |
| 4 narrowed: deny only the Wispr Flow, Claude Docs and Figma connectors (kfc-studio kept) | **57,021** | **51,690** | **47,420** | −34 (kfc-studio back) |
| **Total** | **−12,006** | **−12,041** | **−12,339** | |

Run-to-run noise is about ±10 tokens at three runs.

The prompt block was 2,302 bytes (about 575 tokens). It did not come on every message: the hook skips a scope it injected recently, and transcripts since Nov 1 show it a median of twice per session (9,616 times in 1,032 sessions with more than three user lines). Each of those stayed in context for the rest of the session.

## What each cut changed

1. **Prompt block.** `dev-rules-reminder` is off through AgentKit's own switch (`ak config prefs set hooks.dev-rules-reminder false`, in `~/.agentkit/config.yaml`), which survives an AgentKit update, and its entry is gone from `UserPromptSubmit`. The block's lines that no file said already (markdown only in `plans/` or `docs/`, back up before a database change, pass the working directory to delegates, lead with the outcome) moved into `~/.claude/CLAUDE.md`. The duplicate hook entries went too: `secret-output-guardrail`, `simplify-gate` and `session-heartbeat` ran twice on every message, and `session-heartbeat` twice at start and stop.
2. **Codemode redirect.** `local-mods/plugins/codemode/hooks/register.ts` no longer refuses direct `Read`, `Grep`, `Glob` or read-only `Bash`, and its guidance says the tool is optional. Codemode stays available. Check: `claude plugin test` passes (6 tests, the deny test replaced by "direct reads run without a detour"), and a headless `claude -p` asked to `Read` a file directly read it with no refusal (`permission_denials: []`). Before, the same call was refused ("Read goes through mcp__codemode__run here"), 710 times since Nov 1.
3. **Skills.** 121 skills with no use since Nov 1 (counted from transcripts) and no reference in a repository, rule, hook or agent moved to `~/.claude/skills-disabled/` (list in `moved.json` there). 96 skills remain listed. Kept on purpose: the skills the rules route to (`ak-fix`, `ak-test`, `ak-docs`, `ak-git`, `ak-worktree`, `ak-journal` and the domain ones) and the local copies of Matt Pocock's skills. A wider grep of the moved names across hackathon and software-factory's `ship.json`, `bin/` and `review/` found none. Disabled synced plugins: `mattpocock-skills` (a duplicate of those local copies), `engineering` (seven MCP servers, all unauthenticated), `cowork-plugin-management` and `pdf-viewer` (on demand). The saving is small because the skill list was already cut to a fixed budget: most descriptions were truncated before, and now they fit.
4. **MCP.** `deniedMcpServers` in `~/.claude/settings.json` turns off the Wispr Flow, Claude Docs and Figma claude.ai connectors. tinyfish and the unauthenticated figma server moved from `~/.claude.json` to `~/.claude/mcp/on-demand.json`: start a session with `claude --mcp-config ~/.claude/mcp/on-demand.json` to get them (checked: tinyfish loads). Nothing in software-factory or hackathon calls tinyfish (ui-research names it only to say it prefers a browser the agent drives). parallel-search, ship and pane stay. The first version of this cut switched off every claude.ai connector (`disableClaudeAiConnectors`); a check from a hackathon worktree showed it also dropped kfc-studio there, so it was narrowed to the three connectors above. kfc-studio still loads everywhere; scoping it to Studio work is in [hackathon#917](https://github.com/ThangVuNguyenViet/hackathon/issues/917).
5. **Rules.** `~/.claude/rules/` (10 files, 23 KB, loaded into every session) moved to `~/.claude/rules-reference/`, which nothing loads. `~/.claude/CLAUDE.md` gained one "Always" section with each hard rule inline and a pointer to its file (table below). The paths in `reference-links-stop-hook.cjs` and `session-init.cjs` point to the new folder; the hook's tests pass. This also answers the audit's open question: the 39.6k floor (`project-only`) never included the user's `CLAUDE.md` or rules, and it did not move.

| Rule file | Now |
|---|---|
| `development-rules.md` | inline: real behaviour, no fakes to pass a check; local patterns, KISS/DRY, full scope, YAGNI only with `--yagni`; never hide failing checks; conventional commits; never commit secrets |
| `review-audit-self-decision.md` | inline: don't reverse verified decisions; never silently undo the user's; no plan IDs in code. Threat-model detail by pointer |
| `documentation-management.md` | inline: markdown in `plans/` or `docs/`; docs only on user-visible change. Plan layout by pointer |
| `process-management.md` | inline: track, reuse, stop what you started, only your own |
| `orchestration-protocol.md` | inline: what a delegate gets, model per task, no fable unless asked. Status protocol and kongming by pointer |
| `references-as-links.md` | inline, and the Stop hook enforces it |
| `concise-turns.md` | inline, shortened |
| `primary-workflow.md` | pointer only: the workflow skills carry it |
| `skill-workflow-routing.md`, `skill-domain-routing.md` | dropped from the inline text as no-ops ("choose skills from the live list" is the one line kept) |

Unchanged: `secret-output-guardrail`, `privacy-block`, `merge-guard`, the no-polling hook (`no-polling-hook.cjs`, tests pass) and every PreToolUse safety hook. The safety rules (no secrets, production read-only, the owner keeps deploys, live proofs and `.env`, no commits on main) are the first line of the "Always" section.

## Desktop app

This session's first turn in the desktop app was 100,656 tokens, before any cut. The desktop app adds about 28k of its own and loads synced plugins and claude.ai connectors through its own settings: this session's skill list still showed cargo, remotion, data, design and product-management, which the CLI already had off. The after number is the next desktop session's first turn; see "Not done here".

## Not done here

- Hackathon's rule table moves behind a pointer, and kfc-studio is scoped to Studio work: [hackathon#917](https://github.com/ThangVuNguyenViet/hackathon/issues/917), blocked by this ticket.
- The desktop app's own plugin and connector switches, and its after number: [software-factory#265](https://github.com/ThangVuNguyenViet/software-factory/issues/265).

## Backups and how to undo

Everything changed outside this repository was copied first to `~/.claude/backups/wave1-249-20261119/` (`settings.json`, `CLAUDE.md`, `.claude.json`, `rules/`, `codemode/`).

- Undo all: copy those files back, `mv ~/.claude/rules-reference ~/.claude/rules`, `ak config prefs unset hooks.dev-rules-reminder`, and `claude plugin enable <name>@synced` for the four plugins.
- One skill: `mv ~/.claude/skills-disabled/<name> ~/.claude/skills/`.

An AgentKit update may write its hook entries back into `settings.json` or reinstall `ak-*` skills. The prompt block stays off either way, because its switch is in `~/.agentkit/config.yaml`.
