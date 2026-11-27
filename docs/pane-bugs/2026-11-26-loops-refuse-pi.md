# Pane bugs: a loop cannot run Pi, and nothing in Pane limits which agent a worker starts on

Pane `runpane 2.4.253`, 2026-11-26, found while building software-factory#415 ("Every worker is Pi"). The owner's rule
is that every worker is Pi, never Claude Code or Codex. On that day eight Claude Code workers were started anyway.

## Bug 1: `runpane loops create --agent pi` is refused

**Steps to reproduce**

```sh
runpane loops create --repo software-factory --name pi-check --cron "0 * * * *" --agent pi --prompt "x" --dry-run --yes --json
```

**Expected:** a loop that starts a Pi agent each run. Pi is a built-in agent everywhere else in Pane: `panes create`,
`panels create`, `agents start` and `sessions set-agent` all accept `--agent <codex|claude|cursor|opencode|pi>`.

**Actual:**

```json
{
  "ok": false,
  "error": {
    "code": "ERR_RUNPANE_FAILED",
    "message": "Loops run claude, codex, cursor, or any command with --tool-command; got --agent pi."
  }
}
```

`runpane loops create --help` lists `--agent <claude|codex|cursor>` too. A loop that should start Pi has to
write its own `--tool-command pi ...`. That loses the built-in template's prompt delivery and its report wiring.

## Bug 2: no setting limits which agents a workspace may start

**Steps to reproduce**

1. Decide that a workspace only runs Pi.
2. Look for a setting in Settings, `config.json` or `runpane --help`.

**Expected:** one setting, for example "allowed agents: pi", that `panes create`, `panels create`, `agents start`,
`profiles launch` (`--harness`, `--agent-harness`), `loops create` and Autopilot all respect.

**Actual:** there is no such setting. Every caller has to check `--agent` itself. software-factory now does this
in `pane/pi_only.py`, and it adds a runpane shim (`<PANE_DIR>/sf-bin/runpane`) that orchestrators have to find first
on PATH. Pane rewrites `<PANE_DIR>/bin/runpane` at startup ("pane-managed-runpane-shim v1: ... edits are lost"), so
the check cannot sit in Pane's own runpane. Any tab whose PATH puts `<PANE_DIR>/bin` first can still go around it.

**Impact:** the owner's rule only holds for callers that go through software-factory's guard. When an orchestrator
or Autopilot calls Pane directly, a worker can still start on Claude Code or Codex.
