# Diff Stream

A top-bar tab in Orca that streams every agent's file changes across all dedicated workspaces as coloured
diffs, oldest first with the newest at the bottom like a chat log, with the images agents view as thumbnails (click for full size).
Filter by Code (default), Docs, Images or All, and by workspace. **Open diff** opens Orca's own diff of
that file in its workspace, where Orca's "Add note for the AI" sends notes to the agent.

## Scope: dedicated workspaces only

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
Known limit: the folder has no git, so only edits made through the agent's edit and write tools (hooks and Pi session
files) show there; changes made by bash (sed, scripts) are not seen. Adding or changing a root reads the last 24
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
| Every agent, for what the sources above never see (sed, heredocs, scripts, `git apply`, codemode) | `git diff` of the workspace when a turn ends (`done` or `waiting`). A file whose new lines a hook or Pi entry already showed in that turn is not shown again |

## Safety and limits

- Secret files (`.env*` except `.example`/`.sample`, keys, certificates, `.ssh`, `.aws`, `auth.json`, names with
  "secret", Orca's own credential-path rule) are never read, stored or shown; secret-looking values in a diff
  (API keys, tokens, private keys, passwords) are replaced with `[redacted]` before anything is stored.
- Files are read only inside local Orca workspaces; the only other files read are Pi's session files.
- Keeps the newest 400 changes for at most 7 days within 3 MB; a diff is cut at 400 lines or 32 KB;
  images up to 5 MB; 60 stored thumbnails. Storage pages fit Orca's 256 KiB per value.
- The same change from two sources within 10 minutes (either side of its time) shows once. A worker restart resumes Pi sessions
  where it stopped (stored offsets) and keeps git baselines, so nothing is lost or repeated.
- No network, no model calls.

## Develop

`orca plugin test .`, `orca plugin validate .`, `orca plugin check .`. The panel's DOM tests (order, scrolling, the
"N new" button, older entries, filters; real panel code on a stored sample in `test/fixtures`) need jsdom and run with
`node --test test/panel-dom.check.mjs` (jsdom from `~/tmp/diff-stream/tsc`, or `DIFF_STREAM_JSDOM`).
