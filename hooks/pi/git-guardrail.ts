// Pi extension: the git guardrail for Pi agent sessions (owner, 2026-12-03). The Pi twin of hooks/claude/git-guardrail, which only
// Claude Code runs. It blocks `git reset --hard`, `git branch -D` and the removal of an open task's workspace (below), and nothing else (the push-to-main block was removed on the owner's order, 4 Dec 2026: "remove this guard. I never wanted this"). Every
// other command passes, and the other git checks (clean -f, checkout ., push --force) stay advisory, so they are not here.
//
// Who it blocks: an agent session, never the owner at his own keyboard. Pi runs the owner's `!cmd` / `!!cmd` through `user_bash`, which
// never reaches `tool_call`, so his typed commands are never seen. A model-issued call (the bash tool, bg_run, or either one called from
// codemode) is blocked when the session is an agent session: Orca's native chat or a worker (ORCA_STRUCTURED_SESSION is set), or any
// Pi that is not the interactive TUI (rpc, json and print: dispatched workers, sub-agents, `pi -p`). In an interactive TUI that Orca
// did not start as a structured session (the owner's own terminal), the model's calls pass.
//
// One more block (ADR 0030, sf#701): `orca worktree rm` and `git worktree remove` on an open dispatcher task's workspace, judged by
// `libexec/wt-cap --open-task` (GUARDRAIL_WT_CAP replaces it in tests), so an agent's hand sweep never removes a workspace whose task
// is open; the dispatcher's cleanup removes it once the task closes. The removal runs only when the check answers "not a task's"
// (exit 1); when it cannot tell (Orca down, a timeout, no answer) it is refused too (sf#744).
//
// Installed by copying this one file to ~/.pi/agent/extensions/git-guardrail.ts (no imports; it needs nothing else). Remove it with
// `rm ~/.pi/agent/extensions/git-guardrail.ts`. The same rules, kept in step by hooks/pi/git-guardrail.test.mjs, which runs both.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const OPERATORS = new Set([";", "&", "|", "(", ")", "\n"]);
const GLOBAL_WITH_VALUE = new Set(["-C", "-c", "--git-dir", "--work-tree", "--namespace"]);
const TOOLS_WITH_A_COMMAND = new Set(["bash", "bg_run"]);

/** The simple commands of a shell line, each a list of words (quotes removed), split at ; & | ( ) and newlines. */
export function commands(text: string): string[][] {
  const out: string[][] = [];
  let words: string[] = [];
  let word: string | null = null;
  const endWord = () => { if (word !== null) words.push(word); word = null; };
  const endCommand = () => { endWord(); if (words.length) out.push(words); words = []; };
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === "'") {
      const j = text.indexOf("'", i + 1);
      if (j < 0) return fallback(text);
      word = (word ?? "") + text.slice(i + 1, j);
      i = j;
    } else if (c === '"') {
      let s = "";
      let j = i + 1;
      for (; j < text.length && text[j] !== '"'; j++) {
        if (text[j] === "\\" && j + 1 < text.length && (text[j + 1] === '"' || text[j + 1] === "\\")) j++;
        s += text[j];
      }
      if (j >= text.length) return fallback(text);
      word = (word ?? "") + s;
      i = j;
    } else if (c === "\\") {
      if (i + 1 >= text.length) return fallback(text);
      word = (word ?? "") + text[++i];
    } else if (c === " " || c === "\t" || c === "\r") endWord();
    else if (OPERATORS.has(c)) endCommand();
    else word = (word ?? "") + c;
  }
  endCommand();
  return out;
}

// An unbalanced quote: split on whitespace, as the Python guardrail does, and read what is left.
function fallback(text: string): string[][] {
  const out: string[][] = [];
  let current: string[] = [];
  for (const token of text.split(/\s+/).filter(Boolean)) {
    if ([...token].every((c) => OPERATORS.has(c))) { if (current.length) out.push(current); current = []; }
    else current.push(token);
  }
  if (current.length) out.push(current);
  return out;
}

/** The words after `git` and its global options, or null when this command is not git. */
function gitArgs(input: string[]): string[] | null {
  let words = input;
  while (words.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(words[0])) words = words.slice(1);
  if (!words.length || words[0].split("/").pop() !== "git") return null;
  let rest = words.slice(1);
  while (rest.length && rest[0].startsWith("-")) rest = GLOBAL_WITH_VALUE.has(rest[0]) ? rest.slice(2) : rest.slice(1);
  return rest;
}


/** Why this command is blocked, or null. Only the two blocks: reset --hard, branch -D. */
export function blockReason(command: string): string | null {
  for (const words of commands(command)) {
    const args = gitArgs(words);
    if (!args || !args.length) continue;
    const [verb, ...rest] = args;
    const shorts = rest.filter((w) => w.startsWith("-") && !w.startsWith("--")).map((w) => w.slice(1)).join("");
    if (verb === "reset" && rest.includes("--hard")) return "git reset --hard throws away uncommitted work";
    if (verb === "branch" && (shorts.includes("D") || (rest.includes("--delete") && rest.includes("--force")))) return "git branch -D deletes a branch with unmerged commits";
  }
  return null;
}

/** The value of --name V or --name=V among words, or null. */
function option(words: string[], name: string): string | null {
  for (let i = 0; i < words.length; i++) {
    if (words[i] === name && i + 1 < words.length) return words[i + 1];
    if (words[i].startsWith(name + "=")) return words[i].slice(name.length + 1);
  }
  return null;
}

/** [selector, machine] when this command removes a workspace (`orca worktree rm`, `git worktree remove`), else null. */
function removal(input: string[], cwd: string): [string, string | null] | null {
  let words = input;
  while (words.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(words[0])) words = words.slice(1);
  if (!words.length) return null;
  const name = basename(words[0]);
  let rest = words.slice(1);
  if (name === "orca" && rest[0] === "worktree" && rest[1] === "rm") {
    const selector = option(rest, "--worktree");
    return selector ? [selector, option(rest, "--environment")] : null;
  }
  if (name !== "git") return null;
  let base = cwd;
  while (rest.length && rest[0].startsWith("-")) {
    if (rest[0] === "-C" && rest.length > 1) base = isAbsolute(rest[1]) ? rest[1] : join(base, rest[1]);
    rest = GLOBAL_WITH_VALUE.has(rest[0]) ? rest.slice(2) : rest.slice(1);
  }
  if (rest[0] !== "worktree" || rest[1] !== "remove") return null;
  const path = rest.slice(2).find((w) => !w.startsWith("-"));
  return path ? ["path:" + normalize(isAbsolute(path) ? path : join(base, path)), null] : null;
}

/** libexec/wt-cap of the software-factory checkout this file lives in (the installed copy is a symlink to it). */
function wtCap(env: Record<string, string | undefined>): string {
  if (env.GUARDRAIL_WT_CAP) return env.GUARDRAIL_WT_CAP;
  try {
    return join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "libexec", "wt-cap");
  } catch {
    return join(homedir(), "Workspace", "software-factory", "libexec", "wt-cap");
  }
}

/** The block message when this command removes a workspace and the check does not answer "not a task's" (exit 1): an open task's
 *  workspace (exit 0), or the check cannot tell (exit 3, any other exit, no answer; sf#744). Null when nothing here is refused. */
export function workspaceBlock(command: string, cwd: string, env: Record<string, string | undefined> = process.env): string | null {
  let here = cwd;
  for (const words of commands(command)) {
    if (words[0] === "cd" && words.length > 1) {   // `cd <workspace> && git worktree remove .`
      const dir = words[1].startsWith("~/") ? join(homedir(), words[1].slice(2)) : words[1];
      here = isAbsolute(dir) ? dir : join(here, dir);
      continue;
    }
    const found = removal(words, here);
    if (!found) continue;
    const [selector, machine] = found;
    const done = spawnSync(wtCap(env), ["--open-task", selector, ...(machine ? ["--environment", machine] : [])],
      { encoding: "utf8", env: { ...process.env, ...env }, timeout: 60_000 });
    if (done.status === 1) continue;
    const out = String(done.stdout ?? "").trim();
    if (done.status === 0 && out.includes("\t")) {
      const [task, repo] = out.split("\t");
      return `Blocked: workspace of open task ${task}; the cleanup removes it when the task closes: libexec/wt-cap --repo ${repo} --orca.`;
    }
    const timedOut = (done.error as NodeJS.ErrnoException | undefined)?.code === "ETIMEDOUT";
    const reason = timedOut ? "the check timed out" : done.error ? `the check did not run: ${wtCap(env)}`
      : done.status === 3 && out ? out.replace(/^cannot tell: /, "") : `the check exited ${done.status}`;
    return `Blocked: cannot tell whether ${selector} is an open task's workspace (${reason}); retry, or leave it to the cleanup: libexec/wt-cap --repo <repo> --orca.`;
  }
  return null;
}

/** An agent session: Orca's native chat or a worker, or any Pi that is not the interactive TUI. The owner's own terminal is none of those. */
export function isAgentSession(mode: string | undefined, env: Record<string, string | undefined>): boolean {
  return mode !== "tui" || Boolean(env.ORCA_STRUCTURED_SESSION);
}

export const message = (why: string) => `Blocked: ${why}. If the owner wants it, ask them to run it themselves outside the agent.`;

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", async (event: any, ctx: any) => {
    if (!isAgentSession(ctx?.mode, process.env)) return;
    if (!TOOLS_WITH_A_COMMAND.has(String(event.toolName).toLowerCase())) return;
    const command = event.input?.command;
    if (typeof command !== "string") return;
    const why = blockReason(command);
    if (why) return { block: true, reason: message(why) };
    const workspace = workspaceBlock(command, ctx?.cwd || process.cwd());
    if (workspace) return { block: true, reason: workspace };
  });
}
