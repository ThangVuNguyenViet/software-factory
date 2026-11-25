import { existsSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, relative, resolve, sep } from 'node:path';
import shellQuote from 'shell-quote';
import { RESEARCH_PROCEDURE, hasPageMarker, matchAny, referenceFiles, referenceProblems, uiConfig, uiGlob } from './references.mjs';

/**
 * The worker's tool_call gate: the owner rules a worker breaks by acting, refused before the tool runs.
 *
 * - UI before research (owner rules O2, W7): WRITING a UI file needs a references.json with at least 3 studied references in
 *   the session's research folder, $AO_DATA_DIR/artifacts/$AO_SESSION_ID/research[/<topic>]/references.json. UI files are the
 *   project's ship.json `ui.globs` and any .html written into the session artifact folder, except an owner-reading page:
 *   one carrying the page marker (<meta name="review-page"> or <meta name="explainer">, or the shared review stylesheet that
 *   bin/ship review-page and the explainer renderer inline) or named by `ui.explainers` (default *explainer*, *walkthrough*,
 *   *report* pages). Viewing is never gated: ao preview, ao render, ao artifact add and ao report --artifact of a file that
 *   is already built pass, because the write that built it was the gated step (owner, 2026-11-12).
 * - No nested subagents (W1): subagent tools are refused.
 * - No merge (W5, C4): `gh pr merge`, `ao pr merge`, the merge API, a push to main or master.
 * - No unpinned force push (C3): --force, -f, +refspec, --force-with-lease without =<branch>:<sha>.
 * - One code review per head (W12): `ao review trigger --rerun` and a review on another `--harness` are refused; bin/ship starts
 *   AO's one native review, and AO itself refuses a plain trigger on a head it already reviewed.
 *
 * Bash is read as shell words split at operators. A command that hides its target (a script that writes the file
 * itself, eval, variables) is not caught: the gate stops the plain path, not a determined bypass.
 */

export const SUBAGENT_TOOLS = Object.freeze(['task', 'Task', 'subagent', 'subagents', 'agent', 'Agent', 'spawn_agent', 'delegate']);
const WRITE_TOOLS = new Set(['write', 'edit']);
const block = (reason) => ({ block: true, reason: `Blocked: ${reason}` });

/** The session's artifact folder: $AO_DATA_DIR/artifacts/$AO_SESSION_ID. */
export function artifactDir(env = process.env) {
  if (!env.AO_SESSION_ID) return undefined;
  return join(env.AO_DATA_DIR || join(homedir(), '.ao', 'data'), 'artifacts', env.AO_SESSION_ID);
}

/** The repository root above `cwd` (the folder holding .git), or `cwd`. */
export function repoRoot(cwd) {
  for (let dir = resolve(cwd); ; dir = dirname(dir)) {
    if (existsSync(join(dir, '.git'))) return dir;
    if (dirname(dir) === dir) return resolve(cwd);
  }
}

const inside = (child, parent) => !!parent && (child === parent || child.startsWith(parent + sep));
const posix = (path) => path.split(sep).join('/');

/** Whether the page about to be written is an owner-reading page: `content` (the new text, when known) or its file name says so. */
function readingPage(rel, content, config) {
  if (matchAny(rel, config.explainers)) return true;
  return typeof content === 'string' && hasPageMarker(content);
}

/**
 * Why writing `path` is a UI write, or undefined. `content` is the text being written when the tool call carries it
 * (write), or the file it comes from (edit of an existing page, cp source); a page with the marker is not UI.
 */
export function uiReason(path, { cwd, root, artifacts, config }, content) {
  const absolute = resolve(cwd, path);
  if (inside(absolute, artifacts)) {
    const rel = posix(relative(artifacts, absolute));
    if (!rel.endsWith('.html') || matchAny(rel, config.exempt) || readingPage(rel, content, config)) return undefined;
    return `${absolute} is a UI page in the session artifact folder`;
  }
  if (!inside(absolute, root)) return undefined;
  const rel = posix(relative(root, absolute));
  const glob = uiGlob(rel, config);
  // Research is for BIG UI work (ship.json ui.big): a new UI file is big, so it needs it; an edit of an existing file goes through,
  // and `bin/ship ui-references` counts the files and lines of the whole change where it ships.
  if (glob && existsSync(absolute)) return undefined;
  return glob ? `${rel} is a UI file (ship.json ui.globs: ${glob})` : undefined;
}

/** Undefined when the session's research is done, else the block for `why`. */
export function researchBlock(why, artifacts, config) {
  if (!artifacts) return block(`${why}, and no AO session is known, so there is no research folder to check. Work inside an AO worker session.`);
  const files = referenceFiles(join(artifacts, 'research'));
  const problems = files.map((file) => referenceProblems(file, config.minReferences));
  if (problems.some((list) => list.length === 0)) return undefined;
  const expected = join(artifacts, 'research', '<topic>', 'references.json');
  const detail = files.length ? problems.flat().slice(0, 6).join('; ') : `${expected} does not exist`;
  return block(
    `${why}. UI is built only after its references are studied (owner rules O2, W7). Missing: ${detail}. ` +
    `Run the ui-research procedure first (software-factory ${RESEARCH_PROCEDURE}): it screenshots at least ${config.minReferences} ` +
    `real products with ao browser screenshot and writes ${expected}, each reference with "url", "screenshot", "takeaway" and "avoid".`,
  );
}

/** Shell words per command, split at operators; output redirections stay as words. */
function segments(command) {
  let words;
  try {
    words = shellQuote.parse(command, (name) => `$${name}`);
  } catch {
    return [];
  }
  const out = [[]];
  for (const word of words) {
    if (typeof word === 'string') out.at(-1).push(word);
    else if (word.op && ['>', '>>', '>|'].includes(word.op)) out.at(-1).push(word.op);
    else if (word.op) out.push([]);
  }
  return out.filter((segment) => segment.length);
}

const REDIRECTS = ['>', '>>', '>|'];

/** Files a command writes, each with the file its text comes from when the command copies one: redirections, tee, cp/mv/install/rsync. */
function writtenFiles(words) {
  const files = [];
  words.forEach((word, i) => { if (REDIRECTS.includes(word) && words[i + 1]) files.push({ file: words[i + 1] }); });
  const [program, ...args] = words;
  const plain = args.filter((arg, i) => !arg.startsWith('-') && !REDIRECTS.includes(arg) && !REDIRECTS.includes(args[i - 1]));
  if (program === 'tee') files.push(...plain.map((file) => ({ file })));
  if (['cp', 'mv', 'install', 'rsync'].includes(program) && plain.length >= 2) files.push({ file: plain.at(-1), from: plain.length === 2 ? plain[0] : undefined });
  return files;
}

// `ao artifact add`, `ao report --artifact`, `ao preview` and `ao render` only show a file that already exists: never gated.

// Owner, 2026-11-13 (W11): hosted CI is optional and the local gate is the truth. A GitHub Actions job refused for billing or never
// started is "CI not run" (loop/scripts/ci_state.py), never a blocker, so no worker report may call it one.
const HOSTED_CI = /\b(billing|spending limit|payments have failed|actions minutes|github actions|hosted ci|ci (?:is )?(?:red|failing|failed|blocked))\b/iu;
const AS_BLOCKER = /\b(block|blocked|blocker|blocking|stuck|cannot merge|can't merge|waiting on)\b/iu;
const CI_NOT_RUN =
  'Hosted CI is optional and the local gate is the truth (owner rule W11): a GitHub Actions job refused for billing or never started is CI not run, never a blocker. Report the local gate result instead.';

/** The blocker report one `ao report` makes about hosted CI or Actions billing, as a reason. */
function hostedCiBlockerReason(words) {
  if (words[0] !== 'ao' || words[1] !== 'report') return undefined;
  const text = words.slice(2).map((arg) => (arg.startsWith('--note=') ? arg.slice(7) : arg)).filter((arg) => !arg.startsWith('--')).join(' ');
  if (!HOSTED_CI.test(text)) return undefined;
  const asBlocker = words.includes('--stuck') || words.includes('--needs-input') || AS_BLOCKER.test(text);
  return asBlocker ? `a report that calls hosted CI a blocker. ${CI_NOT_RUN}` : undefined;
}

const MERGE = 'Workers never merge (owner rules W5, C4): the owner merges the reviewed commit. Push the branch and report the PR head.';
const UNPINNED = 'Push a rewritten branch only with --force-with-lease=<branch>:<old-head-sha> (owner rule C3).';
const GIT_VALUED = new Set(['-C', '-c', '--git-dir', '--work-tree', '--namespace']);

const ONE_REVIEW = "One code review per head (owner rule W12): bin/ship starts AO's native review once the gate passes; push a new head for a new review.";

/** The merge, unpinned force push or second review one command makes, as a reason. */
function gitPolicyReason([program, ...args]) {
  if ((program === 'gh' || program === 'ao') && args[0] === 'pr' && args[1] === 'merge') return `${program} pr merge. ${MERGE}`;
  if (program === 'ao' && args[0] === 'review' && ['trigger', 'execute', 'restart'].includes(args[1])) {
    if (args.includes('--rerun')) return `ao review ${args[1]} --rerun reviews a head again. ${ONE_REVIEW}`;
    if (args.some((arg) => arg === '--harness' || arg.startsWith('--harness=') || arg === '--agent' || arg.startsWith('--agent='))) {
      return `ao review ${args[1]} with a second reviewer agent. ${ONE_REVIEW}`;
    }
  }
  if (program === 'gh' && args[0] === 'api' && args.some((arg) => /\/pulls\/\d+\/merge\b/u.test(arg))) return `the GitHub merge API. ${MERGE}`;
  if (program !== 'git') return undefined;
  let at = 0;
  while (at < args.length && args[at].startsWith('-')) at += GIT_VALUED.has(args[at]) ? 2 : 1;
  if (args[at] !== 'push') return undefined;
  const rest = args.slice(at + 1);
  const refs = rest.filter((arg) => !arg.startsWith('-')).slice(1);
  if (refs.some((ref) => /(^|:)(refs\/heads\/)?(main|master)$/u.test(ref))) return `a push to the default branch. ${MERGE}`;
  const pinned = rest.some((arg) => /^--force-with-lease=[^:]+:[0-9a-f]{7,40}$/u.test(arg));
  if (rest.some((arg) => arg === '--force' || /^-[a-zA-Z]*f[a-zA-Z]*$/u.test(arg))) return `git push --force. ${UNPINNED}`;
  // --force-if-includes only narrows a lease; on its own it adds nothing, beside a pinned lease it is harmless.
  if (rest.includes('--force-if-includes') && !pinned) return `git push --force-if-includes without a pinned lease. ${UNPINNED}`;
  if (rest.some((arg) => arg === '--force-with-lease' || (arg.startsWith('--force-with-lease=') && !/^--force-with-lease=[^:]+:[0-9a-f]{7,40}$/u.test(arg)))) {
    return `git push --force-with-lease without <branch>:<sha>. ${UNPINNED}`;
  }
  if (refs.some((ref) => ref.startsWith('+'))) return `a +refspec force push. ${UNPINNED}`;
  return undefined;
}

/**
 * The worker's guard. `context` is { cwd, env }. Returns { block, reason } or undefined.
 * Nested codemode calls arrive here too and get the same answer.
 */
export function guardWorkerCall(event, context = {}) {
  const cwd = context.cwd ?? process.cwd();
  const env = context.env ?? process.env;
  const name = event?.toolName;
  if (SUBAGENT_TOOLS.includes(name)) {
    return block(`${name} starts a nested subagent; workers use none (owner rule W1). Ask the orchestrator for another worker with ao send.`);
  }
  let where;
  const place = () => {
    if (!where) { const root = repoRoot(cwd); where = { cwd, root, artifacts: artifactDir(env), config: uiConfig(root) }; }
    return where;
  };
  const read = (file) => {
    try { return readFileSync(resolve(cwd, file), 'utf8'); } catch { return undefined; }
  };
  const check = (file, content) => {
    const why = uiReason(file, place(), content);
    return why ? researchBlock(why, where.artifacts, where.config) : undefined;
  };
  if (WRITE_TOOLS.has(name)) {
    const path = event.input?.path;
    if (typeof path !== 'string') return undefined;
    // write carries the new text; an edit keeps the page's head, so the file on disk says what it is.
    return check(path, name === 'write' ? event.input.content : read(path));
  }
  if (name !== 'bash' || typeof event.input?.command !== 'string') return undefined;
  for (const words of segments(event.input.command)) {
    const policy = gitPolicyReason(words) ?? hostedCiBlockerReason(words);
    if (policy) return block(policy);
    for (const { file, from } of writtenFiles(words)) {
      const blocked = check(file, from ? read(from) : undefined);
      if (blocked) return blocked;
    }
  }
  return undefined;
}
