import shellQuote from 'shell-quote';

export const ORCHESTRATOR_TOOLS = Object.freeze(['read', 'bash', 'grep', 'find', 'ls']);
export const DELEGATE = 'Orchestrator tool limit: delegate implementation via ao spawn.';

/** A single simple shell command, not a shell program. Preserve quote/escape
 * semantics for shell-quote, but reject expansion and operators before parsing.
 * In particular, double quotes do NOT make $() or backticks literal in bash.
 */
export function shellWords(command) {
  if (typeof command !== 'string' || /[\0\r]/u.test(command)) throw new Error('Invalid command');
  let quote = '';
  for (let i = 0; i < command.length; i++) {
    const c = command[i];
    if (quote === "'") {
      if (c === "'") quote = '';
      continue;
    }
    if (c === '\\') {
      const next = command[++i];
      if (next === undefined || next === '\n') throw new Error('Incomplete escape');
      // Bash double quotes only escape these characters. The next character
      // cannot open a quote or operator either way, so advancing is safe.
      continue;
    }
    if (quote === '"') {
      if (c === '"') quote = '';
      else if (c === '$' || c === '`') throw new Error('Shell expansion');
      continue;
    }
    if (c === "'" || c === '"') quote = c;
    else if (';&|><`()\n$#{}*?~'.includes(c)) throw new Error('Shell syntax');
  }
  if (quote) throw new Error('Unclosed quote');
  const words = shellQuote.parse(command);
  if (!words.length || words.some(word => typeof word !== 'string')) throw new Error('Not a simple command');
  return words;
}

function apiReadOnly(args) {
  const values = new Set(['--hostname', '--jq', '-q', '--template', '-t', '--header', '-H', '--cache']);
  const switches = new Set(['--paginate', '--slurp', '--silent', '--include', '-i', '--verbose']);
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (!arg.startsWith('-')) continue;
    const [flag, ...tail] = arg.split('=');
    if (flag === '-X' || flag === '--method' || arg.startsWith('-X')) {
      const method = tail.length ? tail.join('=') : arg.startsWith('-X') && arg.length > 2 ? arg.slice(2) : args[++i];
      if (method !== 'GET') return false;
    } else if (values.has(flag)) {
      if (!tail.length && args[++i] === undefined) return false;
    } else if (arg.startsWith('-H') && arg.length > 2) {
      // Attached header value is supported by gh, but does not change the method.
    } else if (!switches.has(arg)) return false;
  }
  return true;
}

function gitReadOnly([subcommand, ...args]) {
  if (subcommand === 'branch') {
    // No branch names except patterns after --list: bare names create refs.
    const flags = new Set(['--list', '-l', '-a', '--all', '-r', '--remotes', '-v', '-vv', '--verbose', '--show-current', '--no-color', '--color=never']);
    return args.every(arg => flags.has(arg) || (!arg.startsWith('-') && args.includes('--list')));
  }
  const flags = {
    status: new Set(['--short', '-s', '--branch', '-b', '--porcelain', '--porcelain=v1', '--porcelain=v2', '--ignored', '--untracked-files', '--untracked-files=all', '--untracked-files=no', '--untracked-files=normal', '-uno', '-uall', '-z', '--no-renames']),
    log: new Set(['--oneline', '--all', '--graph', '--decorate', '--no-decorate', '--stat', '--name-only', '--name-status', '-p', '--patch', '--no-patch', '--no-color', '--color=never', '--no-ext-diff', '--no-textconv', '--reverse', '--first-parent', '--merges', '--no-merges']),
    show: new Set(['--oneline', '--stat', '--name-only', '--name-status', '-p', '--patch', '--no-patch', '--no-color', '--color=never', '--no-ext-diff', '--no-textconv']),
    diff: new Set(['--stat', '--numstat', '--shortstat', '--name-only', '--name-status', '--check', '--cached', '--staged', '-p', '--patch', '--no-patch', '--no-color', '--color=never', '--no-ext-diff', '--no-textconv', '--exit-code', '--quiet', '--word-diff', '--ignore-space-at-eol', '--ignore-all-space', '-w']),
  }[subcommand];
  if (!flags) return false;
  let paths = false;
  for (const arg of args) {
    if (arg === '--') { paths = true; continue; }
    if (paths || !arg.startsWith('-') || flags.has(arg)) continue;
    if (subcommand === 'log' && (/^-[0-9]+$/u.test(arg) || /^--(max-count|since|until|author|grep|format|pretty|date)=.+$/u.test(arg))) continue;
    if (subcommand === 'show' && /^--(format|pretty)=.+$/u.test(arg)) continue;
    return false;
  }
  return true;
}

export function isAllowedCommand(command) {
  try {
    const [program, ...args] = shellWords(command);
    if (program === 'ao' || program === 'ls') return true;
    if (program === 'pwd') return args.length === 0 || (args.length === 1 && ['-L', '-P'].includes(args[0]));
    if (program === 'git') return gitReadOnly(args);
    if (program !== 'gh') return false;
    if (args[0] === 'issue') return true;
    if (args[0] === 'pr') return ['view', 'list', 'diff', 'checks'].includes(args[1]) && !args.includes('--web') && !args.includes('-w');
    return args[0] === 'api' && apiReadOnly(args.slice(1));
  } catch {
    return false;
  }
}

/** Disable repository-configured executors during permitted git inspection. */
export function hardenGitCommand(command) {
  const words = shellWords(command);
  if (words[0] !== 'git') return command;
  const [, subcommand, ...args] = words;
  const diffFlags = ['log', 'show', 'diff'].includes(subcommand) ? ['--no-ext-diff', '--no-textconv'] : [];
  return shellQuote.quote(['git', '--no-pager', '-c', 'core.fsmonitor=false', subcommand, ...diffFlags, ...args]);
}

export function guardToolCall(event) {
  if (!ORCHESTRATOR_TOOLS.includes(event.toolName) ||
      (event.toolName === 'bash' && !isAllowedCommand(event.input?.command))) {
    return { block: true, reason: DELEGATE };
  }
}
