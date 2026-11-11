import shellQuote from 'shell-quote';

/** The orchestrator delegates; it does not read, search or inspect anything itself. */
export const ORCHESTRATOR_TOOLS = Object.freeze(['bash']);

/**
 * `ao` subcommands the orchestrator may run, mapped to their allowed
 * sub-subcommands (`null` = any). Everything here starts, routes, inspects the
 * status of, or stops workers. Browsing, previews, renders, artifacts, PR
 * merges and project or app administration are worker or owner work.
 */
const AO_COMMANDS = Object.freeze({
  spawn: null,
  send: null,
  status: null,
  report: null,
  version: null,
  automation: null,
  session: ['ls', 'list', 'get', 'kill', 'restore', 'rename', 'exit-agent', 'resume-agent', 'claim-pr', 'cleanup'],
  orchestrator: ['ls', 'list'],
  project: ['ls', 'list', 'get'],
  agent: ['ls'],
  review: ['ls', 'trigger', 'cancel'],
});
// `ao help …` and `--help`/`-h` print usage without running anything.
const HELP_FLAGS = new Set(['--help', '-h']);
// Reading a worker's conversation is checking the work; workers report back instead.
const TRANSCRIPT_FLAGS = ['--transcript', '--before', '--cap'];

const DELEGATE = 'Delegate it: start a worker with ao spawn, or hand it to an existing worker with ao send.';
const ALLOWED_FORMS = `Bash runs one ao command: ${Object.entries(AO_COMMANDS)
  .map(([name, subs]) => (subs ? `ao ${name} ${subs.join('|')}` : `ao ${name}`))
  .join(', ')}.`;
const PIPE = 'Pipes are not allowed. Run the ao command on its own.';
const REDIRECT = 'Redirection is not allowed except one trailing 2>&1.';
const CHAIN = 'Run one command per call: ;, &&, ||, & and unquoted newlines are not allowed. Put multi-line text inside quotes.';
const EXPANSION = 'Shell expansion ($VAR, ${…}, $(…), backticks) is not allowed, including inside double quotes. Use single quotes for literal text and pass explicit values.';
const GLOB = 'Unquoted globs, braces, ~ and # are not allowed. Quote them.';

class PolicyError extends Error {}
const fail = (reason) => { throw new PolicyError(reason); };

/** Shell words of one plain command. A quote-aware lexical pass accepts only a
 * trailing `2>&1` and rejects every other operator, redirection, expansion,
 * glob and line continuation. Double quotes do not make $() or backticks
 * literal in bash, so they fail; single quotes keep everything literal.
 */
export function shellWords(command) {
  if (typeof command !== 'string') fail('The bash command must be a string.');
  if (command.includes('\0')) fail('NUL bytes are not allowed in commands.');
  if (command.includes('\r')) fail(CHAIN);
  let text = '';
  let afterRedirect = false;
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
      if (afterRedirect) fail(REDIRECT);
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
    if (c === '|') fail(command[i + 1] === '|' ? CHAIN : PIPE);
    if (wordStart && command.startsWith('2>&1', i) && /^[ \t]*$/u.test(command.slice(i + 4))) {
      afterRedirect = true;
      i += 3;
      continue;
    }
    if (afterRedirect) fail(REDIRECT);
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
  return words;
}

function checkAo([program, command, sub, ...rest]) {
  if (program !== 'ao') fail(`${program} is not available to the orchestrator. ${ALLOWED_FORMS} ${DELEGATE}`);
  if (command === undefined || command === 'help' || HELP_FLAGS.has(command)) return;
  if (!Object.hasOwn(AO_COMMANDS, command)) fail(`ao ${command} is not available to the orchestrator. ${ALLOWED_FORMS} ${DELEGATE}`);
  const subs = AO_COMMANDS[command];
  const args = [sub, ...rest].filter((arg) => arg !== undefined);
  if (args.some((arg) => HELP_FLAGS.has(arg))) return;
  if (subs && !subs.includes(sub)) fail(`ao ${command} ${sub ?? ''} is not available to the orchestrator; only ao ${command} ${subs.join('|')}. ${DELEGATE}`.replace(/ {2}/gu, ' '));
  if (command === 'session' && args.some((arg) => TRANSCRIPT_FLAGS.some((flag) => arg === flag || arg.startsWith(`${flag}=`)))) {
    fail(`Reading a worker's transcript is not available to the orchestrator. Use ao session get without ${TRANSCRIPT_FLAGS.join('/')} for status; ask the worker with ao send if you need more.`);
  }
}

/** Undefined when allowed, otherwise the specific reason. */
export function commandBlockReason(command) {
  try {
    checkAo(shellWords(command));
    return undefined;
  } catch (error) {
    if (error instanceof PolicyError) return error.message;
    return 'The command could not be parsed.';
  }
}

export const isAllowedCommand = (command) => commandBlockReason(command) === undefined;

export function guardToolCall(event) {
  if (!ORCHESTRATOR_TOOLS.includes(event.toolName)) {
    return { block: true, reason: `Blocked: ${event.toolName} is not available to the orchestrator. It only routes work with ao commands through bash. ${DELEGATE}` };
  }
  const reason = commandBlockReason(event.input?.command);
  if (reason) return { block: true, reason: `Blocked: ${reason}` };
}

/** True when `cwd` is inside an AO orchestrator checkout:
 * `<AO data dir>/worktrees/<project>/orchestrator/...`. */
export function isOrchestratorWorkspace(cwd, dataDir) {
  if (typeof cwd !== 'string' || typeof dataDir !== 'string' || !dataDir) return false;
  const root = `${dataDir.replace(/\/+$/u, '')}/worktrees/`;
  if (!cwd.startsWith(root)) return false;
  const [project, role] = cwd.slice(root.length).split('/');
  return Boolean(project) && role === 'orchestrator';
}
