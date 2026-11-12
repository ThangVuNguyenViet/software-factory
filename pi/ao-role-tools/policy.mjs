import shellQuote from 'shell-quote';
import { fileURLToPath } from 'node:url';

/** software-factory's bin/factory-status, beside this package; the orchestrator types the bare word. */
export const FACTORY_STATUS = fileURLToPath(new URL('../../bin/factory-status', import.meta.url));

/** Tools a codemode script may call for the orchestrator (nested calls). */
export const NESTED_TOOLS = Object.freeze(['read', 'bash', 'grep', 'find', 'ls']);
/** The orchestrator's loadout: the nested tools plus the outer codemode call. */
export const ORCHESTRATOR_TOOLS = Object.freeze([...NESTED_TOOLS, 'codemode']);
export const FILTERS = Object.freeze(['head', 'tail', 'grep', 'rg', 'jq', 'wc', 'sort', 'uniq', 'cut']);

const ALLOWED_FORMS = 'factory-status [--json] [--project ID] [--hours N] (the fresh PR state of every project), ao … (ao pr merge only with --url and a 40-hex --expected-head-sha), gh issue …, gh pr view|list|diff|checks, gh pr merge N --squash --match-head-commit <40 hex>, GET-only gh api, read-only git status|log|show|diff|branch, ls, pwd';
const PIPE_HINT = `Pipes go only into ${FILTERS.join(', ')}, reading piped input (no file arguments, no output options).`;
const REDIRECT = `Redirection is not allowed except one trailing 2>&1 on the first command. ${PIPE_HINT}`;
const CHAIN = 'Run one command per call: ;, &&, ||, & and unquoted newlines are not allowed. Put multi-line text inside quotes.';
const EXPANSION = 'Shell expansion ($VAR, ${…}, $(…), backticks) is not allowed, including inside double quotes. Use single quotes for literal text and pass explicit values.';
const GLOB = 'Unquoted globs, braces, ~ and # are not allowed. Quote them.';

class PolicyError extends Error {}
const fail = (reason) => { throw new PolicyError(reason); };

/** Split one command line into pipeline segments of shell words. Only a
 * single unquoted `|` and a trailing `2>&1` on the first segment are accepted;
 * every other operator, redirection and expansion is rejected with a reason.
 * Double quotes do not make $() or backticks literal in bash, so they fail.
 */
export function parseCommand(command) {
  if (typeof command !== 'string') fail('The bash command must be a string.');
  if (command.includes('\0')) fail('NUL bytes are not allowed in commands.');
  if (command.includes('\r')) fail(CHAIN);
  const segments = [];
  let text = '';
  let stderr = false;
  let afterRedirect = false;
  let quote = '';
  let wordStart = true;
  const finish = () => {
    const words = shellQuote.parse(text);
    if (!words.length) fail(segments.length ? `A pipe needs a command on both sides. ${PIPE_HINT}` : 'Empty command.');
    if (words.some((word) => typeof word !== 'string')) fail(CHAIN);
    segments.push({ words, text: text.trim(), stderr });
  };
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
    if (c === '|') {
      if (command[i + 1] === '|') fail(CHAIN);
      if (command[i + 1] === '&') fail(REDIRECT);
      finish();
      text = '';
      stderr = false;
      afterRedirect = false;
      wordStart = true;
      continue;
    }
    if (wordStart && command.startsWith('2>&1', i) && /^(?:$|[ \t|])/u.test(command.slice(i + 4))) {
      if (segments.length || stderr) fail(REDIRECT);
      stderr = true;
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
  finish();
  return segments;
}

/** Words of a single plain command (no pipe, no 2>&1). */
export function shellWords(command) {
  const segments = parseCommand(command);
  if (segments.length !== 1 || segments[0].stderr) fail('Expected a single command.');
  return segments[0].words;
}

/** Generic option check: `flags` take no value, `valued` take one, `valued2` take two. */
function checkOptions(label, args, spec) {
  let positional = 0;
  let pattern = false;
  const reject = (arg) => fail(`${label} option ${arg} is not allowed here. ${spec.hint}`);
  const needValue = (arg) => fail(`${label} option ${arg} needs a value.`);
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === '--') { positional += args.length - i - 1; break; }
    if (arg === '-' || !arg.startsWith('-')) { if (arg !== '-') positional++; continue; }
    if (spec.flags.has(arg) || (spec.numeric && /^-\d+$/u.test(arg))) continue;
    if (arg.startsWith('--')) {
      const eq = arg.indexOf('=');
      const flag = eq < 0 ? arg : arg.slice(0, eq);
      if (spec.valued?.has(flag)) {
        if (eq < 0 && args[++i] === undefined) needValue(flag);
        if (spec.patternFlags?.has(flag)) pattern = true;
      } else if (eq < 0 && spec.valued2?.has(flag)) {
        if (args[i + 1] === undefined || args[i + 2] === undefined) needValue(flag);
        i += 2;
      } else reject(arg);
      continue;
    }
    for (let j = 1; j < arg.length; j++) {
      const flag = `-${arg[j]}`;
      if (spec.flags.has(flag)) continue;
      if (!spec.valued?.has(flag)) reject(arg);
      if (j === arg.length - 1 && args[++i] === undefined) needValue(flag);
      if (spec.patternFlags?.has(flag)) pattern = true;
      break;
    }
  }
  const expected = spec.pattern ? (pattern ? 0 : 1) : spec.positional ?? 0;
  if (positional !== expected) fail(spec.positionalReason);
}

const set = (...items) => new Set(items);
const FILTER_SPECS = (() => {
  const lines = { flags: set(), valued: set('-n', '-c', '--lines', '--bytes'), numeric: true };
  const search = (flags) => ({
    flags, valued: set('-e', '--regexp', '-A', '-B', '-C', '-m', '--max-count'),
    patternFlags: set('-e', '--regexp'), pattern: true,
  });
  return {
    head: lines,
    tail: lines,
    grep: search(set('-i', '-v', '-n', '-c', '-E', '-F', '-w', '-x', '-o', '-q', '-s', '--color=never', '--ignore-case', '--invert-match', '--count', '--line-number', '--fixed-strings', '--extended-regexp')),
    rg: search(set('-i', '-v', '-n', '-N', '-c', '-F', '-w', '-x', '-o', '-q', '-s', '-S', '--color=never', '--no-heading', '--ignore-case', '--invert-match', '--count', '--fixed-strings', '--smart-case')),
    jq: {
      flags: set('-r', '-c', '-e', '-s', '-S', '-j', '-n', '-a', '-M', '--raw-output', '--compact-output', '--slurp', '--sort-keys', '--join-output', '--exit-status', '--null-input', '--tab', '--ascii-output', '--monochrome-output'),
      valued2: set('--arg', '--argjson'), positional: 1,
    },
    wc: { flags: set('-l', '-c', '-w', '-m', '--lines', '--bytes', '--words', '--chars') },
    sort: { flags: set('-n', '-r', '-u', '-h', '-V', '-f', '-b', '-g', '-s', '-M', '--numeric-sort', '--reverse', '--unique', '--human-numeric-sort', '--version-sort', '--ignore-case', '--stable'), valued: set('-k', '-t', '--key', '--field-separator') },
    uniq: { flags: set('-c', '-d', '-u', '-i', '--count', '--repeated', '--unique', '--ignore-case'), valued: set('-f', '-s', '-w', '--skip-fields', '--skip-chars', '--check-chars') },
    cut: { flags: set('-s', '--complement', '--only-delimited'), valued: set('-d', '-f', '-c', '-b', '--delimiter', '--fields', '--characters', '--bytes') },
  };
})();

function checkFilter([program, ...args]) {
  const spec = FILTER_SPECS[program];
  if (!spec) fail(`${program} cannot follow a pipe. ${PIPE_HINT}`);
  const what = program === 'jq' ? 'exactly one filter' : spec.pattern ? 'exactly one pattern (or -e)' : 'no file arguments';
  checkOptions(`${program} (after a pipe)`, args, { ...spec, hint: PIPE_HINT, positionalReason: `${program} after a pipe reads piped input only and takes ${what}. ${PIPE_HINT}` });
}

function checkApi(args) {
  const values = set('--hostname', '--jq', '-q', '--template', '-t', '--header', '-H', '--cache');
  const switches = set('--paginate', '--slurp', '--silent', '--include', '-i', '--verbose');
  const fields = /^(?:-f|-F|--field|--raw-field|--input)/u;
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (!arg.startsWith('-')) continue;
    if (fields.test(arg)) fail('gh api request bodies are not allowed (-f, -F, --field, --raw-field, --input). Delegate API writes via ao spawn.');
    const eq = arg.indexOf('=');
    const flag = eq < 0 ? arg : arg.slice(0, eq);
    if (flag === '-X' || flag === '--method' || arg.startsWith('-X')) {
      const method = eq >= 0 ? arg.slice(eq + 1) : arg.startsWith('-X') && arg.length > 2 ? arg.slice(2) : args[++i];
      if (method !== 'GET') fail(`gh api allows only GET (got ${method ?? 'no method'}). Delegate API writes via ao spawn.`);
    } else if (values.has(flag)) {
      if (eq < 0 && args[++i] === undefined) fail(`gh api option ${flag} needs a value.`);
    } else if (!(arg.startsWith('-H') && arg.length > 2) && !switches.has(arg)) {
      fail(`gh api option ${arg} is not allowed here; use GET with --jq, -H, --paginate or --hostname.`);
    }
  }
}

const GIT_FLAGS = {
  status: set('--short', '-s', '--branch', '-b', '--porcelain', '--porcelain=v1', '--porcelain=v2', '--ignored', '--untracked-files', '--untracked-files=all', '--untracked-files=no', '--untracked-files=normal', '-uno', '-uall', '-z', '--no-renames'),
  log: set('--oneline', '--all', '--graph', '--decorate', '--no-decorate', '--stat', '--name-only', '--name-status', '-p', '--patch', '--no-patch', '--no-color', '--color=never', '--no-ext-diff', '--no-textconv', '--reverse', '--first-parent', '--merges', '--no-merges'),
  show: set('--oneline', '--stat', '--name-only', '--name-status', '-p', '--patch', '--no-patch', '--no-color', '--color=never', '--no-ext-diff', '--no-textconv'),
  diff: set('--stat', '--numstat', '--shortstat', '--name-only', '--name-status', '--check', '--cached', '--staged', '-p', '--patch', '--no-patch', '--no-color', '--color=never', '--no-ext-diff', '--no-textconv', '--exit-code', '--quiet', '--word-diff', '--ignore-space-at-eol', '--ignore-all-space', '-w'),
};
const GIT_HINT = 'git is read-only here: status, log, show, diff, and branch listing with the listed options.';
const GIT_DELEGATE = `${GIT_HINT} Delegate repository changes via ao spawn.`;

function checkGit([subcommand, ...args]) {
  if (subcommand === 'branch') {
    const flags = set('--list', '-l', '-a', '--all', '-r', '--remotes', '-v', '-vv', '--verbose', '--show-current', '--no-color', '--color=never');
    for (const arg of args) {
      if (!flags.has(arg) && (arg.startsWith('-') || !args.includes('--list'))) fail(`git branch ${arg} is not allowed (patterns need --list). ${GIT_HINT}`);
    }
    return;
  }
  const flags = GIT_FLAGS[subcommand];
  if (!flags) fail(`git ${subcommand ?? ''} is not allowed. ${GIT_DELEGATE}`.replace('git  ', 'git '));
  let paths = false;
  for (const arg of args) {
    if (arg === '--') { paths = true; continue; }
    if (paths || !arg.startsWith('-') || flags.has(arg)) continue;
    if (subcommand === 'log' && (/^-[0-9]+$/u.test(arg) || /^--(max-count|since|until|author|grep|format|pretty|date)=.+$/u.test(arg))) continue;
    if (subcommand === 'show' && /^--(format|pretty)=.+$/u.test(arg)) continue;
    fail(`git ${subcommand} option ${arg} is not allowed. ${GIT_HINT}`);
  }
}

const SHA40 = /^[0-9a-f]{40}$/u;
const PR_NUMBER = /^[1-9][0-9]*$/u;
const PR_URL = /^https:\/\/github\.com\/[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+\/pull\/([1-9][0-9]*)$/u;
const AO_MERGE_FORM = 'ao pr merge <N> --url https://github.com/<owner>/<repo>/pull/<N> --expected-head-sha <40 hex>';
const GH_MERGE_FORM = 'gh pr merge <N> --squash --match-head-commit <40 hex>';

/** Exact flags, each once, value as the next word: returns { flag: value }. */
function pinnedFlags(args, valued, switches, form) {
  const seen = {};
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (switches.includes(arg) && !(arg in seen)) { seen[arg] = true; continue; }
    if (!valued.includes(arg) || arg in seen || args[i + 1] === undefined) fail(`Merges need exactly: ${form}. ${arg} is not allowed here.`);
    seen[arg] = args[++i];
  }
  return seen;
}

/** ao pr merge only with the PR url and a full head sha pin (orchestrator merges the owner approved). */
function checkAoMerge(args) {
  const [number, ...rest] = args;
  if (!PR_NUMBER.test(number ?? '')) fail(`Merges need exactly: ${AO_MERGE_FORM}.`);
  const flags = pinnedFlags(rest, ['--url', '--expected-head-sha'], [], AO_MERGE_FORM);
  const url = PR_URL.exec(flags['--url'] ?? '');
  if (!url || url[1] !== number) fail(`Merges need exactly: ${AO_MERGE_FORM} (the url must name PR ${number}).`);
  if (!SHA40.test(flags['--expected-head-sha'] ?? '')) fail(`Merges need exactly: ${AO_MERGE_FORM} (a full 40-character lowercase hex head sha).`);
}

/** gh pr merge only as a pinned squash: no --admin, --auto, --delete-branch or other flags. */
function checkGhMerge(args) {
  const [number, ...rest] = args;
  if (!PR_NUMBER.test(number ?? '')) fail(`gh pr merge needs exactly: ${GH_MERGE_FORM}.`);
  const flags = pinnedFlags(rest, ['--match-head-commit'], ['--squash'], GH_MERGE_FORM);
  if (!flags['--squash'] || !SHA40.test(flags['--match-head-commit'] ?? '')) fail(`gh pr merge needs exactly: ${GH_MERGE_FORM}.`);
}

const FACTORY_STATUS_FORM = 'factory-status [--json] [--project <id>]... [--hours <number>]';

/** factory-status is read-only: only its own flags, with plain values. */
function checkFactoryStatus(args) {
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === '--json') continue;
    if (arg === '--project' && /^[A-Za-z0-9._-]+$/u.test(args[i + 1] ?? '')) { i++; continue; }
    if (arg === '--hours' && /^[0-9]+(\.[0-9]+)?$/u.test(args[i + 1] ?? '')) { i++; continue; }
    fail(`factory-status takes only: ${FACTORY_STATUS_FORM}. ${arg} is not allowed here.`);
  }
}

function checkFirst([program, ...args]) {
  if (program === 'factory-status') return checkFactoryStatus(args);
  if (program === 'ao' && args[0] === 'pr' && args[1] === 'merge') return checkAoMerge(args.slice(2));
  if (program === 'ao' && args[0] === 'spawn' && args.some((arg, i) => (arg === '--mode' && args[i + 1] === 'tui') || arg === '--mode=tui')) {
    fail('ao spawn --mode tui starts a Pi session that can never switch to Chat (owner rule O6). Spawn without --mode, or with --mode chat.');
  }
  if (program === 'ao' || program === 'ls') return;
  if (program === 'pwd') {
    if (args.length === 0 || (args.length === 1 && ['-L', '-P'].includes(args[0]))) return;
    fail('pwd takes no arguments here.');
  }
  if (program === 'git') return checkGit(args);
  if (program === 'gh') {
    if (args[0] === 'issue') return;
    if (args[0] === 'pr') {
      if (args[1] === 'merge') return checkGhMerge(args.slice(2));
      if (!['view', 'list', 'diff', 'checks'].includes(args[1])) fail(`gh pr ${args[1] ?? ''} is not allowed; only gh pr view|list|diff|checks and the pinned ${GH_MERGE_FORM}. Delegate PR changes via ao spawn.`);
      if (args.includes('--web') || args.includes('-w')) fail('gh pr --web opens a browser; read the PR in the terminal instead.');
      return;
    }
    if (args[0] === 'api') return checkApi(args.slice(1));
    fail(`gh ${args[0] ?? ''} is not allowed; only gh issue, gh pr view|list|diff|checks and GET-only gh api. Delegate other work via ao spawn.`);
  }
  fail(`${program} is not available to the orchestrator. Bash runs only: ${ALLOWED_FORMS}. Delegate implementation, tests and other commands via ao spawn.`);
}

/** Undefined when allowed, otherwise the specific reason. */
export function commandBlockReason(command) {
  try {
    const [first, ...filters] = parseCommand(command);
    checkFirst(first.words);
    filters.forEach((segment) => checkFilter(segment.words));
    return undefined;
  } catch (error) {
    if (error instanceof PolicyError) return error.message;
    return 'The command could not be parsed.';
  }
}

export const isAllowedCommand = (command) => commandBlockReason(command) === undefined;

/** The allowed bare `factory-status` runs software-factory's copy beside this package, whatever the PATH. */
export function resolveFactoryStatus(command, script = FACTORY_STATUS) {
  const [first, ...filters] = parseCommand(command);
  if (first.words[0] !== 'factory-status') return command;
  return [shellQuote.quote([script, ...first.words.slice(1)]) + (first.stderr ? ' 2>&1' : ''), ...filters.map((segment) => segment.text)].join(' | ');
}

/** Disable repository-configured executors during permitted git inspection. */
export function hardenGitCommand(command) {
  const [first, ...filters] = parseCommand(command);
  if (first.words[0] !== 'git') return command;
  const [, subcommand, ...args] = first.words;
  const diffFlags = ['log', 'show', 'diff'].includes(subcommand) ? ['--no-ext-diff', '--no-textconv'] : [];
  return [
    shellQuote.quote(['git', '--no-pager', '-c', 'core.fsmonitor=false', subcommand, ...diffFlags, ...args]) + (first.stderr ? ' 2>&1' : ''),
    ...filters.map((segment) => segment.text),
  ].join(' | ');
}

/** Exact registry names only: codemode resolves `tools.<identifier>` to the
 * registered name before `tool_call`, so aliases (`mcp__dev_radius__x`,
 * `bash_`, `Bash`) never match an allowed name. A call with a parent id came
 * from inside a codemode script and may use only NESTED_TOOLS. */
export function guardToolCall(event) {
  const name = event.toolName;
  const nested = event.parentToolCallId !== undefined;
  if (nested && name === 'codemode') {
    return { block: true, reason: 'Blocked: a codemode script cannot start another codemode script. Call tools.bash, tools.read, tools.grep, tools.find or tools.ls directly.' };
  }
  const permitted = nested ? NESTED_TOOLS : ORCHESTRATOR_TOOLS;
  if (typeof name !== 'string' || !permitted.includes(name)) {
    const where = nested ? `inside codemode scripts (only ${NESTED_TOOLS.join(', ')})` : `to the orchestrator (only ${ORCHESTRATOR_TOOLS.join(', ')})`;
    return { block: true, reason: `Blocked: ${String(name)} is not available ${where}. Delegate implementation via ao spawn.` };
  }
  if (event.toolName === 'bash') {
    if (event.input?.background !== undefined || event.input?.yield_after !== undefined) {
      return { block: true, reason: 'Blocked: background jobs are for workers. Run one short command, or delegate long work via ao spawn.' };
    }
    const reason = commandBlockReason(event.input?.command);
    if (reason) return { block: true, reason: `Blocked: ${reason}` };
  }
}
