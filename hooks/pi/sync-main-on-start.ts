// Pi extension: bring the software-factory mirror up to origin/main when a Pi session starts (owner, 2026-12-03). Plain code, no model:
// it runs libexec/sync-main (the mirror's copy, ~/.local/bin/sf-sync-main) in the background with a 20 s limit and prints one line
// in the interactive TUI. It never delays the session, never blocks, and registers no tool, so a bot's tool list is unchanged.
// It skips a run when the sync log was written in the last 60 s (workers and sub-agents start in bursts).
// Install: ln -sfn <mirror>/hooks/pi/sync-main-on-start.ts ~/.pi/agent/extensions/sync-main-on-start.ts
// Remove:  rm ~/.pi/agent/extensions/sync-main-on-start.ts
import { spawn } from "node:child_process";
import { readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const MIRROR = process.env.SF_MIRROR || join(homedir(), "Workspace", "software-factory-main");
// Same default as libexec/sync-main: the state folder, never a file next to the mirror in ~/Workspace.
const STATE = process.env.XDG_STATE_HOME || join(homedir(), ".local", "state");
const LOG = process.env.SF_SYNC_LOG || join(STATE, "software-factory", `${basename(MIRROR)}.sync.log`);
const SCRIPT = join(homedir(), ".local", "bin", "sf-sync-main");

export default function (pi: ExtensionAPI) {
  pi.on("session_start", async (event, ctx) => {
    if (event.reason !== "startup") return;
    try {
      if (Date.now() - statSync(LOG).mtimeMs < 60_000) return;
    } catch {}
    try {
      const child = spawn(SCRIPT, [MIRROR], { stdio: "ignore", detached: true });
      child.on("error", () => {});
      const killer = setTimeout(() => { try { child.kill("SIGTERM"); } catch {} }, 20_000);
      killer.unref();
      child.on("exit", () => {
        clearTimeout(killer);
        if (!ctx.hasUI) return;
        try {
          const lines = readFileSync(LOG, "utf8").trim().split("\n");
          const last = lines[lines.length - 1] || "";
          const note = last.replace(/^\S+\s+/, "");
          ctx.ui.notify(`sync-main: ${note}`, /ok|unchanged/.test(note) ? "info" : "warning");
        } catch {}
      });
      child.unref();
    } catch {}
  });
}
