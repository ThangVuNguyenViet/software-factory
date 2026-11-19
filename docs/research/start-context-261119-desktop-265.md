# Desktop app start context: the Wave 1 cuts in the desktop app's own settings

Date: 2026-11-19. Ticket: [software-factory#265](https://github.com/ThangVuNguyenViet/software-factory/issues/265). Follows [wave 1](start-context-261119-wave1-pruning.md).

## Result

The desktop app already starts about 10k lighter than the 100,656 measured before wave 1: wave 1's cuts in `~/.claude` reach desktop sessions too. A software-factory desktop session today starts at **90,707 to 91,016** tokens (five sessions started 07:41, briefs of 2.2k to 3k characters; this ticket's own session: 90,846). What is left from the desktop app's own settings is small:

| Desktop-only load | Where it is switched | Measured | State |
|---|---|---:|---|
| 9 claude.ai plugins (cargo, remotion, data, design, product-management, engineering, mattpocock-skills, pdf-viewer, cowork-plugin-management) | the owner's claude.ai account plugins (Customize → Plugins, or the desktop app's plugin list) | **1,125** together | **ready-for-human**: an account setting, [software-factory#295](https://github.com/ThangVuNguyenViet/software-factory/issues/295) |
| Wispr Flow and Claude Docs connectors (24 deferred tools) | `deniedMcpServers` in `~/.claude/settings.json`, under the desktop's names | not yet: needs a new desktop session | done here, the same cut wave 1 approved |

The remaining ~39k over the CLI's 51,690 is the desktop app's own prompt and tools (Code tab, browser, session, artifact and computer-use guidance), which no setting removes.

## Where the desktop app loads them

- **Plugins.** The desktop app does not read `enabledPlugins`: the `…@synced: false` keys wave 1 set in `~/.claude/settings.json` do not match these plugins, which are installed on the claude.ai account (`installedBy: user`, `installationPreference: available`) and synced into `~/Library/Application Support/Claude/local-agent-mode-sessions/<account>/<org>/rpm/` (its `manifest.json` lists them; `ListPlugins` shows all nine enabled). The app passes them to every Code session it starts. Hand-editing that folder would be overwritten at the next sync, so the switch is the account's.
- **Connectors.** In a desktop session the claude.ai connectors are named `Wispr Flow` and `Claude Docs` (server names `8eaacd08-…` and `1a59c906-…` in tool names), not `claude.ai Wispr Flow` as in the CLI, so wave 1's deny entries missed them: this session still listed both as connected. The plain names and both ids are now in `deniedMcpServers` (backup: `~/.claude/backups/desktop-265-20261119/settings.json`).

## How it was measured

- Desktop first turns: `bin/machine start-context --transcript <session>.jsonl` (new here) sums input, cache-write and cache-read tokens of a transcript's first model reply, the same sum the headless rows use.
- Plugin cost: wave 1's method (`claude -p`, haiku, a one-word reply, empty folder, median of 3) with each plugin's synced folder passed as `--plugin-dir`, one at a time and all nine together. Raw rows: [start-context-261119-desktop-265.jsonl](start-context-261119-desktop-265.jsonl). The sum of the single rows (1,442) is above the all-nine row because the skill list is cut to a fixed budget.

The desktop's first-turn numbers move about ±1k with the length of the opening brief, so the after number should come from a session with the same opening message as the before one.

## Not done here

- Turning off the nine claude.ai plugins is the owner's (an account setting), and the after number comes from the first desktop session started after it, read with `bin/machine start-context --transcript` and compared with 100,656 and 90,846: [software-factory#295](https://github.com/ThangVuNguyenViet/software-factory/issues/295), `ready-for-human` with the exact steps.

## How to undo

- Connectors: copy `~/.claude/backups/desktop-265-20261119/settings.json` back to `~/.claude/settings.json`.
- Plugins: re-enable them on claude.ai.
