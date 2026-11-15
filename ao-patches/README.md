# AO patch kit

Our own changes to Agent Orchestrator (`OrchestratorInc/agent-orchestrator`), kept on top of each upstream release and re-applied to every new one. We do not send them upstream. `bin/harness ao-patch` does the work; a failing step is handed to one AO worker.

```
ao-patches/
  patches/NNNN-<slug>.patch   git format-patch files, applied in this order
  upstream.lock               the upstream tag and commit the patches last applied to cleanly
```

## A patch

A patch is one commit made on top of an upstream tag and exported with `bin/harness ao-patch export --tag <tag>`, or with `git format-patch` directly. Its commit message carries two trailers, which `status` prints and the resolver reads:

```
Default new chats to Pi

Why: we run every chat on Pi; upstream defaults to Claude Code.
Drop-when: upstream PR #1234 (a configurable default harness) has merged and shipped.
```

A patch can touch the Go backend (`backend/`) or the frontend (`frontend/`). `build` runs `go test` on the Go packages the patches touch, and, for frontend files, `npm ci` at the repo root (when it has a lockfile), in `frontend/` and in each local package it depends on with `file:` (today `packages/product-ui`, whose source the frontend's tsconfig typechecks and whose `react` resolves from its own `node_modules`), then `npm run typecheck` and `vitest related` on those files. `install` replaces only the daemon: a frontend change lives in `app.asar`, which Electron checks against `ElectronAsarIntegrity` in the signed Info.plist, so shipping it would mean re-signing the whole app. Until that is needed, a frontend patch is built and tested but reaches the app only through a backend change.

## Commands

| Command | What it does |
| --- | --- |
| `bin/harness ao-patch status [--tag T]` | Installed app and its daemon's signer, latest release, lock; for each patch against T (default: latest): already upstream (droppable), applies cleanly, or conflicts. Reads only; the cache gets a shallow fetch of T. |
| `bin/harness ao-patch rebase [--tag T]` | Shallow-fetches T into `~/.cache/ao-patch/src`, checks out branch `patched/<T>` in `~/.cache/ao-patch/trees/<T>`, skips the patches T already contains (`git apply --reverse --check`), runs `git am -3` on the rest, and writes `upstream.lock`. |
| `bin/harness ao-patch export --tag T` | Rewrites `patches/` from `patched/<T>` with `git format-patch`; a patch dropped from the branch loses its file. |
| `bin/harness ao-patch build [--tag T]` | `CGO_ENABLED=0 go build -o ~/.cache/ao-patch/builds/<T>/ao ./cmd/ao` in `backend/` with upstream's version stamps, then the focused tests above. T defaults to the installed app's tag. Needs Go at the version in `backend/go.mod` (1.27.1 today): `brew install go`. |
| `bin/harness ao-patch install [--force]` | Swaps the green build for the installed app's tag into the app (see below). Refuses while any session is working, unless `--force`. |
| `bin/harness ao-patch rollback` | Puts the backed-up upstream daemon back and restarts it. |
| `bin/harness ao-patch watch [--auto-install]` | One unattended pass; launchd runs it every 6 hours, and at once when `check` sees the app change. |
| `bin/harness ao-patch check` | Local only, no network: compares the app's version, the daemon's sha256 and its `ao version` with the last pass; on a change, starts the watch agent with `launchctl kickstart`. launchd runs it when the daemon file or Info.plist changes and every 10 minutes. |

## Failures go to one worker

When `git am -3`, `go build`, `go test`, the typecheck or vitest fails, `bin/harness ao-patch` writes the full output under `~/.cache/ao-patch/logs/<T>/` and runs

```
ao spawn --project software-factory --name "ao-patch: resolve <T>" --prompt <brief>
```

The brief names the failing step, the patch's Why and Drop-when, the output file and the checkout, and the rules: keep the patch's intent; drop a patch upstream already covers and delete its file; regenerate with `export`; rerun `rebase` and `build` until green; attach the output; open one PR in software-factory with the refreshed patches; never touch the installed app.

There is one resolver per tag. Before spawning, `ao-patch` looks for a session of that name in `ao session ls --include-terminated` and in `~/.cache/ao-patch/state.json`, so reruns and the 6-hourly `watch` never spawn a second one. A rerun while the resolver's `git am` is open leaves its checkout alone. When the resolver ended without a fix, `ao-patch` says so once; `rebase --respawn` starts a new one.

## The flow

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Checking: watch (launchd, every 6 h)
    Checking --> Idle: no patches, or build current and installed
    Checking --> Rebasing: newer release than the lock, or the app replaced our daemon
    Rebasing --> Resolving: git am -3 conflicts
    Rebasing --> Building: every patch applied or already upstream
    Building --> Resolving: go build / go test / typecheck / vitest fails
    Building --> Ready: all green
    Resolving --> Resolving: rerun or watch (same tag, no second worker)
    Resolving --> Rebasing: worker merges the PR with refreshed patches
    Ready --> Idle: notify "patched build ready" (once per build)
    Ready --> Installing: bin/harness ao-patch install, or watch --auto-install
    Installing --> Ready: sessions working (no --force)
    Installing --> Ready: rehearsal in a clone fails (app untouched)
    Installing --> Installed: daemon restarts with our commit in ao version
    Installing --> RolledBack: probe or restart fails
    RolledBack --> Idle: upstream daemon restored, finding recorded
    Installed --> Checking: app auto-updates (daemon hash changes)
    Installed --> RolledBack: bin/harness ao-patch rollback
```

## Installing into the signed app

`install` works on `/Applications/Agent Orchestrator.app/Contents/Resources/daemon/ao`, the daemon the Electron main process starts and supervises:

1. Refuse unless the green build matches the installed app's tag and the current patches; refuse while sessions are working unless `--force`.
2. Back up the upstream daemon to `~/.cache/ao-patch/backup/<version>/ao`, once per upstream binary.
3. Copy the build to `ao.signed` and sign only it ad hoc: `codesign --force -s - --options runtime --entitlements <upstream daemon's entitlements>`.
4. Rehearse in an APFS clone of the app (`cp -c`, no extra disk): run the clone's own daemon, rename ours in, run it. If macOS kills it, stop with the app untouched.
5. Rename the build over the bundled daemon (the running daemon keeps its old file) and run `ao version` on it. If macOS kills it, put the backup back before restarting anything.
6. `ao stop`, then wait for the daemon. The app restarts only a daemon that exits ungracefully, and `ao stop` is graceful, so when none comes back `install` quits and reopens the app. Then check `ao status` (ready, running from the bundle) and `ao version` (our patched commit).
7. If it does not come up: restore the backup, restart, record the finding in `state.json`.

### What macOS does with an ad-hoc daemon in the notarized bundle (2026-11-11, macOS 26.1, AO 0.14.11-nightly.202611102030)

Tried on copies of the app, never on `/Applications`:

- The daemon alone, signed ad hoc, runs anywhere outside the bundle.
- The bundle's seal breaks (`codesign --verify --deep`: "a sealed resource is missing or invalid"; `spctl` rejects it). Gatekeeper checks the seal only on first launch of a quarantined download, which the installed app has passed.
- Inside a copy of the bundle whose signed daemon has **already run from that path**, the ad-hoc daemon runs, and so does Electron's main binary.
- Inside a copy whose daemon has **never run**, AppleSystemPolicy kills the ad-hoc daemon (`AMFI: ... adhoc signed`, then `ASP: Security policy would not allow process`, SIGKILL). From then on macOS refuses that whole copy, its untouched signed daemon and its Electron binary included, even after the original daemon is put back and the copy renamed.
- Re-signing the outer bundle ad hoc also lets the daemon run, but breaks the Developer ID identity the app's updater and keychain items depend on, so the kit does not do that.

So `install` refuses unless the app's own daemon is running from the bundle, rehearses in a clone first, and probes the swapped binary before restarting. An auto-update brings back a freshly signed daemon; `watch` notices the hash change and prepares the next build.

## Unattended runs

Two LaunchAgents, both notify-only (neither passes `--auto-install`):

| Agent | Runs | When |
| --- | --- | --- |
| `launchd/dev.dartdesk.ao-patch-check.plist` | `bin/harness ao-patch check` | on a change to `Contents/Resources/daemon/ao` or `Contents/Info.plist` (WatchPaths), every 10 minutes, at load |
| `launchd/dev.dartdesk.ao-patch-watch.plist` | `bin/harness ao-patch watch` | every 6 hours, at load, and when `check` kickstarts it |

`check` reads only local files: no GitHub call, no git fetch. An auto-update replaces both watched files, so launchd fires `check` within seconds, and the 10-minute poll catches a change WatchPaths missed. `check` skips the run when another ao-patch pass holds the cache lock; the next poll sees the change again. Both PATHs start with the app's `Contents/Resources/daemon`, where `ao` lives. Install them from the main checkout:

```
cp launchd/dev.dartdesk.ao-patch-watch.plist launchd/dev.dartdesk.ao-patch-check.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.dartdesk.ao-patch-watch.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.dartdesk.ao-patch-check.plist
```

Remove them with `launchctl bootout gui/$(id -u)/dev.dartdesk.ao-patch-check` (and `-watch`), then delete the files. Logs: `~/Library/Logs/ao-patch-check.log`, `~/Library/Logs/ao-patch-watch.log`.

One `watch` pass:

1. Without patches, stop.
2. If the bundled daemon is no longer the one `install` put there (the app auto-updated), forget it.
3. For the installed app's tag, and for the latest release when it is newer than the lock: skip a tag a live resolver owns or whose build is current; otherwise `rebase` (without moving the lock) and `build`.
4. When the build for the installed tag is green and not installed: with `--auto-install` (or `AO_PATCH_AUTO_INSTALL=1`), run `install`; otherwise notify once per build: `ao report --checkpoint` inside an AO session, a macOS notification otherwise.

The lock moves only when a rebase is committed, by a person or the resolver's PR, so it always names the release `main`'s patches were last proven against.

## Cache

`~/.cache/ao-patch/`: `src` (shallow upstream clone), `trees/<tag>` (one checkout per tag), `logs/<tag>`, `builds/<tag>`, `backup/<version>/ao`, `state.json` (resolvers spawned, notifications sent, what is installed, install findings). Delete the folder to start over; the lock and the patches are the only state that matters.
