// Pi extension: records the exact patch of every edit and write the agent makes, including the ones made inside
// codemode (tools.edit / tools.write in a script), whose tool result carries no patch and whose nested calls are not
// in the session transcript (owner, 4 Dec 2026, software-factory#546). Pi runs a nested call through the same
// tool_call and tool_result handlers as a model-issued one, with parentToolCallId set, so one pair of handlers sees both.
//
// For each edit/write: tool_call reads the file as it is, tool_result reads it again and, when it changed, appends one
// JSON line {session, cwd, path, patch, ts, tool, parent} to ~/.pi/agent/diff-stream/edits.jsonl. The Diff Stream
// plugin tails that file on each machine. Secret-looking files are never read. No network, no model calls.
//
// Installed by symlinking this one file into ~/.pi/agent/extensions/ (like git-guardrail.ts); it needs nothing else.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { execFileSync } from "node:child_process";
import { appendFileSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { isAbsolute, join, resolve } from "node:path";

const OUT = process.env.DIFF_STREAM_EDIT_LOG ?? join(homedir(), ".pi", "agent", "diff-stream", "edits.jsonl");
const TOOLS = new Set(["edit", "write"]);
const MAX_BYTES = 512 * 1024;
const MAX_LOG_BYTES = 5 * 1024 * 1024;
const SECRET = /(^|\/)(\.env(\..*)?|id_(rsa|dsa|ecdsa|ed25519)[^/]*|auth\.json|credentials(\.json)?|\.npmrc|\.netrc|\.pypirc|[^/]*\.(pem|key|p12|pfx))$|(^|\/)\.(ssh|aws|gnupg|kube)\/|secret/i;

function pathOf(input: unknown): string | null {
  const i = input as Record<string, unknown> | null;
  const p = i && (i.path ?? i.file_path ?? i.filePath);
  return typeof p === "string" && p ? p : null;
}

/** The file's text, "" when it does not exist yet, null when it is too big, binary or secret. */
function read(abs: string): string | null {
  if (SECRET.test(abs)) return null;
  try {
    const st = statSync(abs);
    if (!st.isFile() || st.size > MAX_BYTES) return null;
    const buf = readFileSync(abs);
    return buf.includes(0) ? null : buf.toString("utf8");
  } catch {
    return "";
  }
}

/** Unified diff of two texts, titled with the file's path. */
export function unifiedPatch(path: string, before: string, after: string): string {
  const dir = mkdtempSync(join(tmpdir(), "ds-edit-"));
  try {
    const a = join(dir, "a");
    const b = join(dir, "b");
    writeFileSync(a, before);
    writeFileSync(b, after);
    let out = "";
    try {
      execFileSync("git", ["diff", "--no-index", "--no-color", "--no-ext-diff", "-U3", "--", a, b], { encoding: "utf8", maxBuffer: 16 * 1024 * 1024 });
    } catch (err) {
      out = String((err as { stdout?: string }).stdout ?? ""); // exit 1 means "differs"
    }
    const body = out.slice(out.indexOf("@@"));
    if (!out.includes("@@")) return "";
    const rel = path.replace(/^\//, "");
    return `--- ${before === "" ? "/dev/null" : `a/${rel}`}\n+++ b/${rel}\n${body}`;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

export default function (pi: ExtensionAPI) {
  const before = new Map<string, { abs: string; text: string }>();
  pi.on("tool_call", (event, ctx) => {
    try {
      if (!TOOLS.has(event.toolName)) return;
      const p = pathOf(event.input);
      if (!p) return;
      const abs = isAbsolute(p) ? p : resolve(ctx.cwd, p);
      const text = read(abs);
      if (text !== null) before.set(event.toolCallId, { abs, text });
    } catch {}
  });
  pi.on("tool_result", (event, ctx) => {
    try {
      const was = before.get(event.toolCallId);
      if (!was) return;
      before.delete(event.toolCallId);
      if (event.isError) return;
      const now = read(was.abs);
      if (now === null || now === was.text) return;
      const patch = unifiedPatch(was.abs, was.text, now);
      if (!patch) return;
      mkdirSync(join(OUT, ".."), { recursive: true });
      try {
        if (statSync(OUT).size > MAX_LOG_BYTES) renameSync(OUT, OUT + ".1"); // the plugin tails from the end: old lines are dead weight
      } catch {}
      appendFileSync(
        OUT,
        JSON.stringify({
          session: ctx.sessionManager.getSessionId(),
          cwd: ctx.cwd,
          path: was.abs,
          patch,
          ts: Date.now(),
          tool: event.toolName,
          parent: (event as { parentToolCallId?: string }).parentToolCallId ?? null
        }) + "\n"
      );
    } catch {}
  });
}
