// Pi extension: the git guardrail for Pi agent sessions (owner, 2026-12-03). The Pi twin of hooks/claude/git-guardrail, which only
// Claude Code runs. It blocks exactly two things and nothing else: `git reset --hard` and `git branch -D` (the push-to-main block was removed on the owner's order, 4 Dec 2026: "remove this guard. I never wanted this"). Every
// other command passes, and the other git checks (clean -f, checkout ., push --force) stay advisory, so they are not here.
//
// Who it blocks: an agent session, never the owner at his own keyboard. Pi runs the owner's `!cmd` / `!!cmd` through `user_bash`, which
// never reaches `tool_call`, so his typed commands are never seen. A model-issued call (the bash tool, bg_run, or either one called from
// codemode) is blocked when the session is an agent session: Orca's native chat or a worker (ORCA_STRUCTURED_SESSION is set), or any
// Pi that is not the interactive TUI (rpc, json and print: dispatched workers, sub-agents, `pi -p`). In an interactive TUI that Orca
// did not start as a structured session (the owner's own terminal), the model's calls pass.
//
// Installed by copying this one file to ~/.pi/agent/extensions/git-guardrail.ts (no imports; it needs nothing else). Remove it with
// `rm ~/.pi/agent/extensions/git-guardrail.ts`. The same three rules, kept in step by hooks/pi/git-guardrail.test.mjs, which runs both.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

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

/** STUB(#701): implemented in the next commit. */
export function workspaceBlock(command: string, cwd: string, env: Record<string, string | undefined> = process.env): string | null {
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
  });
}
