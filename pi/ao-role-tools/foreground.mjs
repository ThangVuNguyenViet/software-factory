// Commands that exist to wait: `sleep 295; tail -2 gate.log`, a polling loop,
// `watch`, `wait`. In the foreground they hold the worker for as long as they
// wait, and a prompt rule does not stop a model from writing them. The bash
// tool runs any command this flags as a background job at once.
//
// A lexical check, not a shell parser. Text inside quotes is ignored, so
// `echo "sleep 300"` and `ao send --message 'wait'` pass. It errs toward
// flagging: a flagged command still runs, only in the background.

export const FOREGROUND_LIMIT_SECONDS = 20;

// Words that run the next word as the command.
const WRAPPERS = new Set(['time', 'nohup', 'nice', 'command', 'exec', 'builtin', 'env', 'timeout', 'gtimeout', 'caffeinate']);
// Shell keywords that may start a segment before the command word.
const KEYWORDS = new Set(['do', 'then', 'else', 'elif', '!', '{', '}']);
const UNITS = { s: 1, m: 60, h: 3600, d: 86400 };

/** Seconds a `sleep` argument stands for; Infinity for `infinity`, a variable or anything unreadable. */
export function sleepSeconds(args) {
  const values = args.filter((arg) => !arg.startsWith('-'));
  if (values.length === 0) return 0;
  let total = 0;
  for (const value of values) {
    if (/^inf(inity)?$/iu.test(value)) return Infinity;
    const match = /^(\d+(?:\.\d+)?|\.\d+)([smhd]?)$/u.exec(value);
    if (!match) return Infinity;
    total += Number(match[1]) * UNITS[match[2] || 's'];
  }
  return total;
}

/** The command with quoted text emptied, so words inside quotes are not commands. */
function stripQuotes(command) {
  let out = '';
  let quote;
  for (let i = 0; i < command.length; i++) {
    const c = command[i];
    if (quote) {
      if (c === '\\' && quote === '"') { i++; continue; }
      if (c === quote) { out += c; quote = undefined; }
      continue;
    }
    if (c === '\\') { out += ' '; i++; continue; }
    if (c === "'" || c === '"') { quote = c; out += c; continue; }
    if (c === '#' && (i === 0 || /\s/u.test(command[i - 1]))) {
      while (i < command.length && command[i] !== '\n') i++;
      out += '\n';
      continue;
    }
    out += c;
  }
  return out;
}

/** Simple commands as word lists: split on ; & | newline ( ) $( and backticks. */
function segments(command) {
  return stripQuotes(command)
    .split(/[;&|\n()`]+/u)
    .map((part) => part.trim().split(/\s+/u).filter(Boolean))
    .filter((words) => words.length > 0);
}

/** The command word of a segment, past keywords, VAR=value and wrappers like `timeout 300`. */
function commandWords(words) {
  let i = 0;
  for (;;) {
    while (i < words.length && (KEYWORDS.has(words[i]) || /^[A-Za-z_][A-Za-z0-9_]*=/u.test(words[i]))) i++;
    if (i >= words.length || !WRAPPERS.has(words[i])) return words.slice(i);
    const wrapper = words[i++];
    while (i < words.length && words[i].startsWith('-')) i++;
    if (/timeout$/u.test(wrapper) && i < words.length && /^\d/u.test(words[i])) i++;
  }
}

/**
 * Why `command` would wait in the foreground for more than `limit` seconds, or undefined.
 * @returns {string | undefined} a short reason the model is shown
 */
export function foregroundWait(command, limit = FOREGROUND_LIMIT_SECONDS) {
  if (typeof command !== 'string') return undefined;
  const parts = segments(command).map(commandWords).filter((words) => words.length > 0);
  // `while read line` reads input; it is not a poll.
  const loop = parts.find(([word, ...rest]) => (word === 'while' || word === 'until') && !commandWords(rest).includes('read'));
  const forLoop = parts.some(([word]) => word === 'for' || word === 'select');
  let sleeping = 0;
  for (const [word, ...args] of parts) {
    if (word === 'watch') return '`watch` repeats until it is stopped';
    if (word === 'wait') return '`wait` holds until the background processes end';
    if (word === 'sleep') sleeping += sleepSeconds(args);
    if ((word === 'tail' || word === 'less') && args.some((arg) => /^-[a-zA-Z]*[fF]/u.test(arg) || arg === '--follow' || arg.startsWith('--follow='))) {
      return `\`${word} -f\` follows the file until it is stopped`;
    }
  }
  if (loop) return `a \`${loop[0]}\` loop polls until its condition changes`;
  if (forLoop && sleeping > 0) return 'a loop that sleeps on every pass';
  if (sleeping > limit) return Number.isFinite(sleeping) ? `it sleeps ${sleeping} s` : 'it sleeps for an unknown or endless time';
  return undefined;
}

/** `sleep N` and nothing else. */
export function isBareSleep(command) {
  const parts = typeof command === 'string' ? segments(command).map(commandWords) : [];
  return parts.length === 1 && parts[0][0] === 'sleep';
}
