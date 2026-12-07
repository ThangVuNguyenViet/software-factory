# Diff Stream

A top-bar tab in Orca that streams every agent's file changes across all dedicated workspaces as coloured
diffs, oldest first with the newest at the bottom like a chat log, with the images agents view as thumbnails (click for full size).
Filter by Code (default), Docs, Images or All, and by workspace. **Open diff** opens Orca's own diff of
that file in its workspace, where Orca's "Add note for the AI" sends notes to the agent.

## The file watcher (0.4)

A watcher on each machine captures every add, edit and delete by any agent or script, whatever made it: shell
commands (python, sed, cp, git), codemode, and files outside git. This is the "capture everything everywhere" source;
the tool hooks, Pi's edit log and Pi session files stay the richer source and win when they have the change.

- **How:** per watched folder it keeps a hidden git snapshot (`~/.diff-stream/state/<folder>.git`, never inside a
  watched folder). After a burst of file events (FSEvents on the Mac, inotify on brother-vm, 0.5 s quiet) it updates
  the snapshot's index from the changed paths; the tree difference to the last snapshot is the diff (`src/watch.ts`).
  Edits made before the plugin started are caught up from the snapshot, at their file time. The first look at a folder is its baseline and shows nothing. A full rescan every 10 minutes covers missed events.
- **Folders:** on the Mac `~/Workspace`, `~/orca/workspaces`, `~/.orca/bots`, `~/.pi/agent`, `~/.agents/skills`, `~/AGENTS.md`, `~/tmp`. On brother-vm only each repo's main checkout in `~/Workspace` (its `.git` is a folder), never a worktree (`worktrees/`, `.worktrees/`, any folder below with its own `.git`), `~/tmp` or `~/orca/workspaces` (ADR 0035 item 6: watching every worktree there held 1.3-1.8 GB); Pi's edit log still shows edits in its worktrees, and snapshots of folders it no longer watches are deleted at start. A repo cloned later is watched from the next reconnect. Always skipped: `node_modules`, `.git`, build output (`dist`, `build`, `.next`, `target`, ...), anything a repo's `.gitignore` ignores, logs, lockfiles, databases, binaries and images (images show when an agent views them), files over 256 KB, secrets, GOD's runtime state, Pi's sessions.
- **brother-vm:** the worker runs `ssh brother-vm node ~/.diff-stream/bin/watch-cli.ts` (it sends the five source files each time, so the VM needs only Node >= 22.18) and reads one JSON line per change; it reconnects with backoff. `DIFF_STREAM_REMOTES` (comma list, `""` for none) names the machines.
- **Attribution:** the agent session working in that folder at that moment (from `agent.status.changed`, kept 15 s after its turn ends), else the entry is **unattributed** (your own edits, background jobs). A watcher entry waits 4 s for the hook or Pi entry that explains it; if one arrives, the watcher's entry is dropped (or replaced when the hook is late).
- **Panel filters:** **Scratch** (changes under `~/tmp`) and **Unattributed** are off by default; the hidden-by-filter line names them.
- **Pi and codemode:** the Pi extension `hooks/pi/diff-stream-edits.ts` (symlink it into `~/.pi/agent/extensions/`) records the exact patch of every edit/write, including those made inside codemode (Pi runs nested calls through the same `tool_call`/`tool_result` handlers, with `parentToolCallId`), in `~/.pi/agent/diff-stream/edits.jsonl`, which the worker tails on each machine. Those entries show at once, attributed to their Pi session.

## Scope of the hook, Pi-session and git sources: dedicated workspaces only

Only a change inside a **dedicated workspace** shows: a git worktree Orca made for a repo (`workspace.list` kind
`worktree` whose `.git` is a file, a linked worktree, for example `~/orca/workspaces/<repo>/<name>`). Ignored by
every source, the Pi history read at start and the git fallback:

- the home folder context and every other folder context (so `~/tmp/...`, `~/.orca/bots/...`),
- a repo's own checkout (its `.git` is a folder), and remote workspaces,
- any file whose real path (symlinks followed) lies outside its workspace.

One explicit exception: **GOD's own folder, `~/.orca/bots/god`**, a plain folder that workers edit (constant
`EXTRA_ROOTS` at the top of `src/worker.ts`; its real path is checked like a workspace's, so a symlink out of it is
ignored). Inside it `state/`, `.router-state/`, `specs/`, `node_modules`, `*.log` and dated backups
(`*.pre-*-2026*`) are skipped. Every other folder stays ignored (`~/tmp`, the home folder, `~/.orca/bots/retro`).
Edits made by bash (sed, scripts) there are seen by the file watcher. Adding or changing a root reads the last 24
hours of Pi sessions again once, without repeating what is already shown.

At start, entries stored before this rule that do not qualify are dropped once.

## Reading the stream

Oldest first, newest at the bottom. The first load opens at the bottom, and a reader within a screen of the bottom
follows new entries. Scrolled up, the view stays put and a **N new** button at the bottom jumps down. Older
entries load as you scroll up to the top (or **Show older**). A filter that hides entries says so
(**N changes hidden by the filter**, with **Show all**).

## Where changes come from

| Agent | Source |
| --- | --- |
| Claude Code, Codex, Copilot and other hooked agents | Orca's `agent.tool.after` hook |
| Pi | the Pi session file (`~/.pi/agent/sessions/<workspace>/…jsonl`), tailed; a change shows once Pi writes its next step. At start the last 24 hours of Pi sessions are read from their beginning, each change at the time Pi wrote it (once per file) |
| The Pi extension's edit log | every Pi edit/write, also inside codemode, with its exact patch |
| Every agent, for what the sources above never see (sed, heredocs, scripts, `git apply`, codemode) | `git diff` of the workspace when a turn ends (`done` or `waiting`). A file whose new lines a hook or Pi entry already showed in that turn is not shown again |

## Safety and limits

- Secret files (`.env*` except `.example`/`.sample`, keys, certificates, `.ssh`, `.aws`, `auth.json`, names with
  "secret", Orca's own credential-path rule) are never read, stored or shown; secret-looking values in a diff
  (API keys, tokens, private keys, passwords) are replaced with `[redacted]` before anything is stored.
- The hook, Pi and git sources read files only inside local Orca workspaces; the watcher reads only its watched folders (above), never a secret file.
- Keeps the newest 400 changes for at most 7 days within 3 MB; a diff is cut at 400 lines or 32 KB;
  images up to 5 MB; 60 stored thumbnails. Storage pages fit Orca's 256 KiB per value.
- The same change from two sources within 10 minutes (either side of its time) shows once. A worker restart resumes Pi sessions
  where it stopped (stored offsets) and keeps git baselines, so nothing is lost or repeated.
- No network, no model calls.

## Develop

`orca plugin test .`, `orca plugin validate .`, `orca plugin check .`. The panel's DOM tests (order, scrolling, the
"N new" button, older entries, filters; real panel code on a stored sample in `test/fixtures`) need jsdom and run with
`node --test test/panel-dom.check.mjs` (jsdom from `~/tmp/diff-stream/tsc`, or `DIFF_STREAM_JSDOM`).
