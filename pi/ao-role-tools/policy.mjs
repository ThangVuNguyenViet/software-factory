import shellQuote from 'shell-quote';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/**
 * The orchestrator delegates and keeps worker status current; it does not read, search, inspect or explain (owner, 2026-11-12).
 * Its one tool is bash, and bash runs one command from the list below. No read, grep, find, ls, codemode, git, gh, python, node,
 * pipes or file reads: a worker does those.
 */
export const ORCHESTRATOR_TOOLS = Object.freeze(['bash']);

/** software-factory's own scripts, beside this package. The orchestrator types the bare name; the guard runs this copy. */
export const FACTORY_BIN = Object.freeze({
  'orchestrator-status': fileURLToPath(new URL('../../libexec/orchestrator-status', import.meta.url)),
  'factory-status': fileURLToPath(new URL('../../libexec/factory-status', import.meta.url)),
  'session-archive': fileURLToPath(new URL('../../libexec/session-archive', import.meta.url)),
});

/** `ao` commands the orchestrator may run, with their allowed subcommands (`null` = any arguments). */
const AO_COMMANDS = Object.freeze({
  spawn: null,
  send: null,
  status: null,
  report: null,
  session: ['ls', 'list', 'get', 'restore'],
  review: ['ls', 'trigger', 'cancel'],
  project: ['ls', 'list', 'get'],
  pr: ['merge'],
});
// Reading a worker's conversation is checking its work; the worker reports, or is asked with ao send.
const TRANSCRIPT_FLAGS = ['--transcript', '--before', '--cap'];

const DELEGATE = 'Delegate it: start a worker with ao spawn, or hand it to a running worker with ao send.';
export const ALLOWED_FORMS = 'Bash runs one command: orchestrator-status [--project ID] [--hours N] (the status view), factory-status [--project ID] [--hours N], '
  + 'session-archive [--apply] [--json] ID... (retire a worker), ao spawn, ao send, ao status, ao report, ao session ls|get|restore, ao review ls|trigger|cancel, ao project ls|get, '
  + 'ao pr merge N --url URL --expected-head-sha <40 hex>.';
const REDIRECT = 'Redirection is not allowed except one trailing 2>&1.';
const PIPE = 'Pipes are not allowed. Run the command on its own; orchestrator-status is already short.';
const CHAIN = 'Run one command per call: ;, &&, ||, & and unquoted newlines are not allowed. Put multi-line text inside quotes.';
const EXPANSION = 'Shell expansion ($VAR, ${…}, $(…), backticks) is not allowed, including inside double quotes. Use single quotes for literal text and pass explicit values.';
const GLOB = 'Unquoted globs, braces, ~ and # are not allowed. Quote them.';

class PolicyError extends Error {}
const fail = (reason) => { throw new PolicyError(reason); };

/** One plain command: { words, stderr }. A quote-aware lexical pass accepts only a trailing `2>&1` and rejects every other
 * operator, pipe, redirection, expansion, glob and line continuation. Double quotes do not make $() or backticks literal in
 * bash, so they fail; single quotes keep everything literal. */
export function parseCommand(command) {
  if (typeof command !== 'string') fail('The bash command must be a string.');
  if (command.includes('\0')) fail('NUL bytes are not allowed in commands.');
  if (command.includes('\r')) fail(CHAIN);
  let text = '';
  let stderr = false;
  let quote = '';
  let wordStart = true;
  for (let i = 0; i < command.length; i++) {
    const c = command[i];
    if (quote === "'") {
      text += c;
      if (c === "'") quote = '';
      continue;
    }
    if (c === '\\') {
      const next = command[i + 1];
      if (next === undefined || next === '\n') fail('A trailing backslash or line continuation is not allowed. Put multi-line text inside quotes.');
      if (stderr) fail(REDIRECT);
      text += c + next;
      i++;
      wordStart = false;
      continue;
    }
    if (quote === '"') {
      if (c === '$' || c === '`') fail(EXPANSION);
      if (c === '"') quote = '';
      text += c;
      continue;
    }
    if (c === ' ' || c === '\t') {
      text += c;
      wordStart = true;
      continue;
    }
    if (c === '|') fail(command[i + 1] === '|' ? CHAIN : command[i + 1] === '&' ? REDIRECT : PIPE);
    if (wordStart && !stderr && command.startsWith('2>&1', i) && /^[ \t]*$/u.test(command.slice(i + 4))) {
      stderr = true;
      i += 3;
      continue;
    }
    if (stderr) fail(REDIRECT);
    if (c === '\n' || c === ';' || c === '&') fail(CHAIN);
    if (c === '>' || c === '<') fail(REDIRECT);
    if (c === '$' || c === '`') fail(EXPANSION);
    if (c === '(' || c === ')') fail('Subshells and process substitution are not allowed. Quote literal parentheses.');
    if ('#{}*?~['.includes(c)) fail(GLOB);
    if (c === "'" || c === '"') quote = c;
    text += c;
    wordStart = false;
  }
  if (quote) fail('Unclosed quote.');
  const words = shellQuote.parse(text);
  if (!words.length) fail('Empty command.');
  if (words.some((word) => typeof word !== 'string')) fail(CHAIN);
  return { words, stderr };
}

/** Words of one plain command. */
export const shellWords = (command) => parseCommand(command).words;

const SHA40 = /^[0-9a-f]{40}$/u;
const PR_NUMBER = /^[1-9][0-9]*$/u;
const PR_URL = /^https:\/\/github\.com\/[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+\/pull\/([1-9][0-9]*)$/u;
const PROJECT_ID = /^[A-Za-z0-9._-]+$/u;
const AO_MERGE_FORM = 'ao pr merge <N> --url https://github.com/<owner>/<repo>/pull/<N> --expected-head-sha <40 hex>';

/** ao pr merge only with the PR url and a full head sha pin (the orchestrator merges what the owner approved). */
function checkAoMerge(args) {
  const [number, ...rest] = args;
  if (!PR_NUMBER.test(number ?? '')) fail(`Merges need exactly: ${AO_MERGE_FORM}.`);
  const seen = {};
  for (let i = 0; i < rest.length; i++) {
    const arg = rest[i];
    if (!['--url', '--expected-head-sha'].includes(arg) || arg in seen || rest[i + 1] === undefined) fail(`Merges need exactly: ${AO_MERGE_FORM}. ${arg} is not allowed here.`);
    seen[arg] = rest[++i];
  }
  const url = PR_URL.exec(seen['--url'] ?? '');
  if (!url || url[1] !== number) fail(`Merges need exactly: ${AO_MERGE_FORM} (the url must name PR ${number}).`);
  if (!SHA40.test(seen['--expected-head-sha'] ?? '')) fail(`Merges need exactly: ${AO_MERGE_FORM} (a full 40-character lowercase hex head sha).`);
}

function checkAo(args) {
  const [command, sub, ...rest] = args;
  if (!Object.hasOwn(AO_COMMANDS, command ?? '')) fail(`ao ${command ?? ''} is not available to the orchestrator. ${ALLOWED_FORMS} ${DELEGATE}`.replace('ao  ', 'ao '));
  if (command === 'session' && sub === 'kill') {
    fail('ao session kill can lose a worker\'s unsaved work (owner rule O9). Run session-archive --apply <id>: it refuses an active session and pushes unsaved work to rescue/<id>-<topic> first.');
  }
  const subs = AO_COMMANDS[command];
  if (subs && !subs.includes(sub)) fail(`ao ${command} ${sub ?? ''} is not available to the orchestrator; only ao ${command} ${subs.join('|')}. ${DELEGATE}`.replace(/ {2}/gu, ' '));
  if (command === 'pr') return checkAoMerge(rest);
  if (command === 'spawn' && args.some((arg, i) => (arg === '--mode' && args[i + 1] === 'tui') || arg === '--mode=tui')) {
    fail('ao spawn --mode tui starts a Pi session that can never switch to Chat (owner rule O7). Spawn without --mode, or with --mode chat.');
  }
  if (command === 'session' && rest.some((arg) => TRANSCRIPT_FLAGS.some((flag) => arg === flag || arg.startsWith(`${flag}=`)))) {
    fail(`Reading a worker's transcript is a worker's job, not the orchestrator's. Use orchestrator-status for state; ask the worker with ao send if you need more.`);
  }
}

/** session-archive takes --apply, --json and session ids; never --pre-remove (AO's hook) or --worktree. */
function checkArchive(args) {
  const form = 'session-archive [--apply] [--json] <session id>...';
  if (!args.some((arg) => !arg.startsWith('-'))) fail(`session-archive needs a session id: ${form}.`);
  for (const arg of args) {
    if (arg === '--apply' || arg === '--json' || (!arg.startsWith('-') && PROJECT_ID.test(arg))) continue;
    fail(`session-archive takes only: ${form}. ${arg} is not allowed here.`);
  }
}

/** orchestrator-status and factory-status take only their read flags, with plain values; session-archive its own. */
function checkFactory(program, args) {
  if (program === 'session-archive') checkArchive(args);
  const form = `${program} [--project <id>]... [--hours <number>]`;
  for (let i = 0; i < args.length && program !== 'session-archive'; i++) {
    const arg = args[i];
    if (arg === '--project' && PROJECT_ID.test(args[i + 1] ?? '')) { i++; continue; }
    if (arg === '--hours' && /^[0-9]+(\.[0-9]+)?$/u.test(args[i + 1] ?? '')) { i++; continue; }
    if (program === 'factory-status' && arg === '--json') fail('factory-status --json prints every row as JSON into your context. Run orchestrator-status, the short view.');
    fail(`${program} takes only: ${form}. ${arg} is not allowed here.`);
  }
  if (!existsSync(FACTORY_BIN[program])) fail(`${program} is not installed in this software-factory checkout (${FACTORY_BIN[program]}). Run orchestrator-status, or ask a worker.`);
}

/** Undefined when allowed, otherwise the specific reason. */
export function commandBlockReason(command) {
  try {
    const [program, ...args] = shellWords(command);
    if (program === 'ao') checkAo(args);
    else if (Object.hasOwn(FACTORY_BIN, program)) checkFactory(program, args);
    else fail(`${program} is not available to the orchestrator. ${ALLOWED_FORMS} ${DELEGATE}`);
    return undefined;
  } catch (error) {
    if (error instanceof PolicyError) return error.message;
    return 'The command could not be parsed.';
  }
}

export const isAllowedCommand = (command) => commandBlockReason(command) === undefined;

/** The allowed bare `orchestrator-status` and `factory-status` run software-factory's copies beside this package, whatever the PATH. */
export function resolveFactoryCommand(command, bins = FACTORY_BIN) {
  const { words, stderr } = parseCommand(command);
  if (!Object.hasOwn(bins, words[0])) return command;
  return shellQuote.quote([bins[words[0]], ...words.slice(1)]) + (stderr ? ' 2>&1' : '');
}

/** The orchestrator's tool_call guard. Only `bash`, only direct calls (no codemode scripts), only the commands above. */
export function guardToolCall(event) {
  const name = event.toolName;
  if (event.parentToolCallId !== undefined) {
    return { block: true, reason: `Blocked: ${String(name)} was called from inside another tool. The orchestrator runs one bash command per call. ${DELEGATE}` };
  }
  if (typeof name !== 'string' || !ORCHESTRATOR_TOOLS.includes(name)) {
    return { block: true, reason: `Blocked: ${String(name)} is not available to the orchestrator. It only delegates and keeps worker status current, with one bash command per call. ${ALLOWED_FORMS} ${DELEGATE}` };
  }
  if (event.input?.background !== undefined || event.input?.yield_after !== undefined) {
    return { block: true, reason: 'Blocked: background jobs are for workers. Run one short command, or delegate long work via ao spawn.' };
  }
  const reason = commandBlockReason(event.input?.command);
  if (reason) return { block: true, reason: `Blocked: ${reason}` };
}

/** True when `cwd` is inside an AO orchestrator checkout, `<AO data dir>/worktrees/<project>/orchestrator[/...]`: a local signal
 * that restricts the session even when the AO role lookup fails. */
export function isOrchestratorWorkspace(cwd, dataDir) {
  if (typeof cwd !== 'string' || typeof dataDir !== 'string' || !dataDir) return false;
  const root = `${dataDir.replace(/\/+$/u, '')}/worktrees/`;
  if (!cwd.startsWith(root)) return false;
  const [project, role] = cwd.slice(root.length).split('/');
  return Boolean(project) && role === 'orchestrator';
}

/** Characters of one bash result the orchestrator keeps; the rest is cut before it enters context. */
export const OUTPUT_LIMIT = 2500;

/** A tool_result patch that cuts long orchestrator output, or undefined. */
export function capToolOutput(event, limit = OUTPUT_LIMIT) {
  if (!Array.isArray(event.content)) return undefined;
  const text = event.content.filter((block) => block?.type === 'text').map((block) => block.text).join('\n');
  if (text.length <= limit) return undefined;
  const note = `\n[output cut at ${limit} of ${text.length} characters: the orchestrator keeps only short status. Run orchestrator-status, or ask a worker.]`;
  return { content: [{ type: 'text', text: text.slice(0, limit) + note }] };
}
