# Handoff: Superagent hub (one Harness, one Superagent per project)

Rewritten 2026-11-04. Work in `/Users/vietthangvunguyen/Workspace/deepseek-stack/dsh-superagent-prototype` (branch `main`; many changes after the stock baseline `8c32a9d` are uncommitted).

## Current setup
- **One Harness only:** the personal Harness on 3080 (profile `web`). It loads the `dsh-superagent` bundle once per project, each in an isolated group: `paino`, `hackathon`, `nestle-vn`, `braise` (see `~/.dsh/profiles/web/cordis.patch.yml`; backup `web.bak-hub`). Ports 3082–3085 and the launchd supervisor are gone; `projects.json` is `[]`.
- **Per project config:** `stateDir` (old `~/.dsh/state/superagent*`), `project`, `workspace` (the project folder). Routes are `/orchestrator/<project>/api/…` (header `x-orchestrator-request: 1`).
- **Main Session:** id `orchestrator-project-<project>`, created in the project folder, titled "Superagent". It runs one first turn so DSH lists it.
- **Bot account:** `thangvu-creator`, its own gh config `~/.config/gh-agent`, used through `bin/gh-agent`. It is a collaborator on all four repos and an allowed sender. Replies stay as ThangVuNguyenViet.
- **Same-account guard:** projects in one process share `process.env`, so a project whose GitHub login differs from a running one reports `accountMismatch`. Lifted only if DSH's bash tool gains a per-session environment.
- **After a build, reload; never restart:** `python3 -I manage.py reload` replaces changed plugins inside the running process, so sessions keep running. Workers and the main Superagent are stopped and carry on by themselves. `manage.py restart` is only for a DSH upgrade or a change to the installed DSH files.
- **If the process dies:** launchd (`bin/superagent-supervise`) brings it back within a minute unless `manage.py stop` was used, and `dsh-continue` tells each session whose turn was cut off to carry on (ledger `~/.dsh/state/unfinished-turns.json`, two tries per session).

## UI added
- Sidebar: under each project a Superagent row, then Dashboard ("N need you"), then its workers (dot, title, tool calls). Needs `scripts/patch-dsh-sidebar.py` on the installed DSH (idempotent, keeps `.orig`; re-run after every DSH upgrade).
- Chat header: Dashboard and Workers buttons; right sidebar tab "Workers" (changes on top, Workers board below).
- Ticket page: the attention question, a short blocked summary and a reply box sit at the top.
- Worker activity is read back from stored Session logs, so it survives restarts.
- The orchestrator converses, reads with `gh`, and opens issues starting `/agent` to start work (`prompts/dispatch.md`).

- Main Superagent stays light, as stock: no web, subagents or file search. It talks with the owner (our one deliberate change from stock, which only routes) and delegates research to a haiku worker through an `/agent` issue.

## Ship routine
- `bin/ship`: gate, request-approval, record, merge as the owner's account, only the approved commit; two reworks at most.
- `procedures/ship.procedure.yaml` is the source: `node procedures/procedure.mjs check|graph|capsule`. `capsule` compiles the review step to `~/.dsh/workflows/ship-review.workflow.json` for `dsh_workflow`.
- Workers may call `workflow_list`, `run_workflow`, `workflow_manage` (`WORK_TOOLS` in `src/app/sessions.ts`); the work prompt tells them to run `ship-review`.
- Order per PR: affected tests, `ship diff`, one reviewer, artifacts, one full `ship gate`, `ship request-approval`.
- Stacks: plain branch-on-branch PRs with merge commits, so commit ids survive. `ship merge` refuses until the PR below merged, and refuses if it changed after this one was built on it. It retargets PRs above before deleting a branch. Native `gh stack` rebases on merge, which breaks approving one exact commit.
- Each project needs `ship.json` with a `gate` command; all four have one.
- `ship-review` is pre-approved in the profile (`preApprovedWorkflows`), because workers have no person to approve it; verified through the engine from a main-agent session. Untested: a worker running it, a real stacked PR on GitHub, and restart recovery of a run.
- Machine: one gate at a time, no new workers above load = cores or under memory pressure (one may start when none runs and memory is fine), 5 workers across projects, leftovers of ended tickets killed. `~/.dsh/state/memory.log` samples the top memory users each minute.

## Build and verify
`pnpm typecheck`, `pnpm exec vitest run` (clean env: `env -u GIT_CONFIG_GLOBAL …`, PATH without `worker-bin`), `pnpm build`, restart 3080. Screenshots: `verification/mock/*.mjs` (playwright).

## Constraints
- Sonnet 5.5 medium for workers and intake; Claude via `dsh-claude-bridge` only. No Pi, Orca or Zed.
- Keep responses short; give a recommendation.
- Parked: Chinese-text removal (branch `no-chinese-wip`), rate-limit failover live test, Feishu source code removal (plugin row already removed).
