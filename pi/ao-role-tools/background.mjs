// A bash tool that never holds the agent: a command can start in the
// background, a long one moves there by itself, and a message that arrives for
// the agent moves it there at once, so the agent reads the message mid-turn.
// `bash_job` reads, waits on and kills those jobs.
import { tmpdir } from 'node:os';
import { delimiter, join } from 'node:path';
import { JobRegistry } from './jobs.mjs';
import { describeWaiting } from './inbox.mjs';
import { INTERRUPTED, repairOrphanToolCalls } from './repair.mjs';
import { FOREGROUND_LIMIT_SECONDS, foregroundWait, isBareSleep } from './foreground.mjs';

export const YIELD_AFTER_SECONDS = 120;
export const MAX_WAIT_SECONDS = 120;
const POLL_MS = 250;
const OUTPUT_BYTES = 50_000;
const DROPPED_ENV = ['PI_SESSION_ID', 'PI_SESSION_FILE', 'PI_PROVIDER', 'PI_MODEL', 'PI_REASONING_LEVEL'];

export const BACKGROUND_GUIDELINES = [
  'bash: set background: true for a server, a watcher or a long build or test run; it returns a job id at once. Read it later with bash_job.',
  'bash: a command still running after yield_after seconds (default 120) moves to the background and keeps running; the result gives its job id. Do not run it again.',
  `bash: a command that only waits (sleep over ${FOREGROUND_LIMIT_SECONDS} s, a polling loop, watch, wait, tail -f) runs in the background at once. To wait for a gate or a build, start it with background: true and poll with bash_job wait; never sleep in bash.`,
  'bash: when a message for you arrives while a command runs, the command moves to the background and the result shows the message. Act on the message first.',
  'bash_job: action status lists jobs; output returns new log output since the last read; wait blocks up to `seconds` (max 120) and returns early when the job ends or a message arrives; kill stops the job and its children.',
];

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const withStatus = (text, status) => `${text ? `${text.replace(/\n+$/u, '')}\n\n` : ''}${status}`;
const resolveMs = (seconds, fallback) => (Number.isFinite(seconds) && seconds > 0 ? seconds * 1000 : fallback);

function jobSummary(job) {
  const ended = job.state === 'running' ? 'running' : job.state === 'exited' ? `exited ${job.exitCode}` : job.state;
  return `${job.id} [${ended}] pid ${job.pid}, started ${job.startedAt}: ${job.command.length > 120 ? `${job.command.slice(0, 117)}...` : job.command}`;
}

/** Shell env like Pi's bash tool (utils/shell.js getShellEnv): Pi's bin dir on PATH, the session's PI_* values. */
function shellEnv(pi, ctx, getAgentDir) {
  const env = { ...process.env };
  if (getAgentDir) {
    const bin = join(getAgentDir(), 'bin');
    const entries = (env.PATH ?? '').split(delimiter).filter(Boolean);
    if (!entries.includes(bin)) env.PATH = [bin, ...entries].join(delimiter);
  }
  for (const key of DROPPED_ENV) delete env[key];
  try {
    env.PI_SESSION_ID = ctx.sessionManager.getSessionId();
    const file = ctx.sessionManager.getSessionFile();
    if (file) env.PI_SESSION_FILE = file;
    if (ctx.model) {
      env.PI_PROVIDER = ctx.model.provider;
      env.PI_MODEL = ctx.model.id;
    }
    const level = pi.getThinkingLevel?.();
    if (level) env.PI_REASONING_LEVEL = level;
  } catch {}
  return env;
}

/**
 * @param pi ExtensionAPI
 * @param opts.createBashToolDefinition Pi's, for the parameters, renderers and result shape
 * @param opts.getShellConfig Pi's, so jobs run in the shell Pi's bash would use
 * @param opts.inbox an Inbox (inbox.mjs)
 * @param opts.enabled () => boolean; false keeps Pi's own bash (the orchestrator)
 * @param opts.jobsRoot where job logs and records live, one directory per session
 */
export function installBackgroundBash(pi, opts) {
  const { createBashToolDefinition, getShellConfig, getAgentDir, truncateTail, inbox, enabled = () => true } = opts;
  if (!createBashToolDefinition) throw new Error('installBackgroundBash needs Pi\'s createBashToolDefinition');
  const jobsRoot = opts.jobsRoot ?? join(tmpdir(), 'ao-pi-jobs');
  const yieldAfterDefault = opts.yieldAfterSeconds ?? YIELD_AFTER_SECONDS;
  const foregroundLimit = opts.foregroundLimitSeconds ?? FOREGROUND_LIMIT_SECONDS;
  let registry;
  /** Set while a message waits that the model was told about; ends with the turn. */
  let yielding = false;
  const offsets = new Map();

  const sessionDir = (ctx) => join(jobsRoot, String(ctx?.sessionManager?.getSessionId?.() ?? 'no-session'));
  const jobs = (ctx) => {
    const dir = sessionDir(ctx);
    if (registry?.dir !== dir) {
      let shell;
      try { shell = getShellConfig?.().shell; } catch {}
      registry = new JobRegistry(dir, shell ? { shell } : {});
    }
    return registry;
  };

  /** Run until the job exits, it is time to yield, or the tool is aborted. */
  async function watch(job, reg, { ctx, signal, yieldAt, shortYieldAt, onUpdate }) {
    let streamed = 0;
    for (;;) {
      // Wait first: a quick command ends here and never costs an AO call.
      await reg.waitExit(job, POLL_MS);
      if (job.state !== 'running') return { why: 'exited' };
      if (signal?.aborted) return { why: 'aborted' };
      if (yieldAt !== undefined && Date.now() >= yieldAt) return { why: 'timeout' };
      const waiting = await inbox.check(ctx);
      if (waiting) return { why: 'message', waiting };
      // A message is queued (one the model was already told about counts too): do not wait the long limit.
      if (shortYieldAt !== undefined && Date.now() >= shortYieldAt && (inbox.steer || inbox.announced.size > 0)) return { why: 'timeout', short: true };
      if (onUpdate) {
        const chunk = reg.readFrom(job, streamed);
        if (chunk.length > 0) {
          streamed += chunk.length;
          const { text } = reg.tail(job, OUTPUT_BYTES);
          onUpdate({ content: [{ type: 'text', text }], details: undefined });
        }
      }
    }
  }

  function output(reg, job) {
    const { text, truncated, size } = reg.tail(job, OUTPUT_BYTES);
    const shown = truncateTail ? truncateTail(text) : { content: text, truncated: false };
    return { text: shown.content, truncated: truncated || shown.truncated, size };
  }

  function movedResult(reg, job, outcome) {
    const { text, size } = output(reg, job);
    offsets.set(job.id, size);
    const why = outcome.why === 'message'
      ? 'A message arrived for you, so this command moved to the background and keeps running.'
      : outcome.why === 'waits'
        ? `Not run in the foreground: ${outcome.reason}, which would hold you for the whole wait. It runs in the background instead.\nDo not sleep in bash to wait. Poll with bash_job { action: "wait", job: "${job.id}", seconds: 60 }, which returns early when the job ends or a message arrives.`
        : outcome.why === 'started'
          ? 'Started in the background.'
          : `The command did not finish within ${outcome.seconds}s and moved to the background; it keeps running.`;
    const parts = [text, `${why}\nJob ${job.id} (pid ${job.pid}). Log: ${job.log}\nRead it with bash_job { action: "output", job: "${job.id}" }; stop it with action "kill".`];
    if (outcome.waiting) parts.push(describeWaiting(outcome.waiting));
    const body = parts.filter(Boolean).join('\n\n');
    return {
      content: [{ type: 'text', text: body }],
      details: { job: job.id, log: job.log, background: true },
      structuredContent: { output: body, truncated: false, exit_code: -1, wall_time_seconds: 0, job: job.id, background: true },
    };
  }

  function yieldTo(waiting) {
    yielding = true;
    inbox.markAnnounced(waiting);
  }

  const base = createBashToolDefinition(process.cwd());
  const { Type } = opts;
  const parameters = Type
    ? Type.Object({
      ...base.parameters.properties,
      background: Type.Optional(Type.Boolean({ description: 'Start in the background and return a job id at once' })),
      yield_after: Type.Optional(Type.Number({ description: `Seconds before a running command moves to the background (default ${yieldAfterDefault})` })),
    })
    : base.parameters;

  pi.registerTool({
    ...base,
    parameters,
    description: `${base.description} A long command moves to the background after yield_after seconds (default ${yieldAfterDefault}); background: true starts it there. Background jobs are read and stopped with bash_job.`,
    promptGuidelines: [...(base.promptGuidelines ?? []), ...BACKGROUND_GUIDELINES],
    outputSchema: Type && base.outputSchema
      ? Type.Object({
        ...base.outputSchema.properties,
        job: Type.Optional(Type.String({ description: 'Set when the command runs on in the background; read it with bash_job' })),
        background: Type.Optional(Type.Boolean()),
      })
      : base.outputSchema,
    async execute(toolCallId, params, signal, onUpdate, ctx) {
      const run = () => createBashToolDefinition(ctx.cwd ?? process.cwd()).execute(toolCallId, { command: params.command, timeout: params.timeout }, signal, onUpdate, ctx);
      // The orchestrator keeps Pi's bash exactly: no jobs that outlive the call.
      if (!enabled()) return run();
      const reg = jobs(ctx);
      const env = shellEnv(pi, ctx, getAgentDir);
      const job = reg.start({ command: params.command, cwd: ctx.cwd ?? process.cwd(), env, toolCallId });
      // A command that exists to wait never holds the worker, whatever the model asked for.
      const waits = params.background ? undefined : foregroundWait(params.command, foregroundLimit);
      if (waits) {
        offsets.set(job.id, 0);
        const waiting = await inbox.check(ctx);
        if (waiting) yieldTo(waiting);
        const result = movedResult(reg, job, { why: 'waits', reason: waits, waiting });
        return { ...result, isError: true };
      }
      if (params.background) {
        if (params.timeout) reg.deadline(job, params.timeout * 1000);
        offsets.set(job.id, 0);
        const waiting = await inbox.check(ctx);
        if (waiting) yieldTo(waiting);
        return movedResult(reg, job, { why: 'started', waiting, seconds: 0 });
      }
      // A bare sleep, or any queued message, gets the short limit instead of the default.
      const defaultYield = isBareSleep(params.command) ? Math.min(yieldAfterDefault, foregroundLimit) : yieldAfterDefault;
      const yieldSeconds = Math.min(params.yield_after ?? defaultYield, params.timeout ?? Infinity);
      const started = Date.now();
      const shortYieldAt = params.yield_after === undefined && foregroundLimit < yieldSeconds ? started + foregroundLimit * 1000 : undefined;
      const outcome = await watch(job, reg, { ctx, signal, yieldAt: started + yieldSeconds * 1000, shortYieldAt, onUpdate });
      if (outcome.why === 'aborted') {
        await reg.kill(job.id);
        const { text } = output(reg, job);
        reg.discard(job);
        throw new Error(withStatus(text, 'Command aborted'));
      }
      if (outcome.why === 'timeout' && params.timeout !== undefined && params.timeout <= yieldSeconds) {
        // An explicit timeout the caller asked for still means stop.
        await reg.kill(job.id);
        const { text } = output(reg, job);
        reg.discard(job);
        throw new Error(withStatus(text, `Command timed out after ${params.timeout} seconds`));
      }
      if (outcome.why === 'timeout' || outcome.why === 'message') {
        if (outcome.waiting) yieldTo(outcome.waiting);
        return movedResult(reg, job, { ...outcome, seconds: outcome.short ? foregroundLimit : yieldSeconds });
      }
      const { text, truncated } = output(reg, job);
      const exitCode = job.exitCode;
      const wall = Math.round((Date.parse(job.endedAt) - Date.parse(job.startedAt)) / 100) / 10;
      reg.discard(job);
      const body = text || '(no output)';
      const structuredContent = { output: text, truncated, exit_code: exitCode, wall_time_seconds: wall };
      if (exitCode !== 0) {
        return { content: [{ type: 'text', text: withStatus(body, `Command exited with code ${exitCode}`) }], details: undefined, structuredContent, isError: true };
      }
      return { content: [{ type: 'text', text: body }], details: undefined, structuredContent };
    },
  });

  pi.registerTool({
    name: 'bash_job',
    label: 'bash job',
    description: 'Background bash jobs: status lists them; output returns log output since the last read; wait blocks up to `seconds` (max 120) and returns when the job ends or a message for you arrives; kill stops a job and its children.',
    promptSnippet: 'Read, wait on, or stop background bash jobs',
    promptGuidelines: BACKGROUND_GUIDELINES.filter((line) => line.startsWith('bash_job')),
    parameters: Type
      ? Type.Object({
        action: Type.Union([Type.Literal('status'), Type.Literal('output'), Type.Literal('wait'), Type.Literal('kill')]),
        job: Type.Optional(Type.String({ description: 'Job id; status without one lists every job' })),
        seconds: Type.Optional(Type.Number({ description: `wait: at most this many seconds (max ${MAX_WAIT_SECONDS}, default 30)` })),
      })
      : { type: 'object', properties: { action: { type: 'string' }, job: { type: 'string' }, seconds: { type: 'number' } }, required: ['action'] },
    async execute(_toolCallId, params, signal, _onUpdate, ctx) {
      const reg = jobs(ctx);
      const text = (body, details = {}) => ({ content: [{ type: 'text', text: body }], details });
      if (params.action === 'status' && !params.job) {
        const all = reg.list();
        return text(all.length ? all.map(jobSummary).join('\n') : 'No background jobs.', { jobs: all.map((job) => job.id) });
      }
      const job = params.job ? reg.get(params.job) : undefined;
      if (!job) throw new Error(`No job ${params.job ?? ''}. Run bash_job { action: "status" } to list them.`);
      reg.refresh(job);
      if (params.action === 'kill') {
        await reg.kill(job.id);
        return text(`${jobSummary(job)}\n\n${output(reg, job).text}`.trim(), { job: job.id, state: job.state });
      }
      let waiting;
      if (params.action === 'wait') {
        const until = Date.now() + Math.min(resolveMs(params.seconds, 30_000), MAX_WAIT_SECONDS * 1000);
        while (reg.refresh(job).state === 'running' && Date.now() < until && !signal?.aborted) {
          waiting = await inbox.check(ctx);
          if (waiting) break;
          await reg.waitExit(job, Math.min(POLL_MS, until - Date.now()));
        }
        if (waiting) yieldTo(waiting);
      }
      if (params.action === 'status') return text(jobSummary(job), { job: job.id, state: job.state, exitCode: job.exitCode });
      // output and wait: what was written since the last read.
      const from = offsets.get(job.id) ?? 0;
      const chunk = reg.readFrom(job, from, OUTPUT_BYTES * 4);
      offsets.set(job.id, from + chunk.length);
      const fresh = chunk.toString('utf8');
      const shown = truncateTail ? truncateTail(fresh).content : fresh;
      const parts = [jobSummary(job), shown || '(no new output)'];
      if (waiting) parts.push(describeWaiting(waiting));
      return text(parts.join('\n\n'), { job: job.id, state: job.state, exitCode: job.exitCode });
    },
  });

  // Inside one codemode script, a message must end the script: once the model
  // was told a message waits, further nested calls fail until the turn ends.
  pi.on('tool_call', (event) => {
    if (!yielding || event.parentToolCallId === undefined) return;
    return { block: true, reason: 'Blocked: a message for you is waiting. End this script now and read the message; then continue the work.' };
  });
  pi.on('turn_end', () => { yielding = false; inbox.endTurn(); });
  // A steer (Pi UI, or `ao send --steer` through AO patch 0002) passes here on its way into Pi's queue.
  pi.on('input', (event) => {
    if (event.streamingBehavior === 'steer') inbox.noteSteer();
  });

  pi.on('context', (event) => {
    const reg = registry;
    const messages = repairOrphanToolCalls(event.messages, (toolCallId) => {
      const job = reg?.byToolCall(toolCallId);
      if (!job) return undefined;
      reg.refresh(job);
      return job.state === 'running'
        ? `Its command still runs as job ${job.id} (log ${job.log}); read it with bash_job.`
        : `Its command ran as job ${job.id} (${job.state}${job.exitCode !== undefined ? ` ${job.exitCode}` : ''}); output: bash_job { action: "output", job: "${job.id}" }.`;
    });
    if (messages !== event.messages) return { messages };
  });

  pi.on('session_start', (_event, ctx) => {
    if (!enabled()) return;
    const adopted = jobs(ctx).adopt();
    if (adopted.length) ctx.ui?.notify?.(`Adopted ${adopted.length} background job(s) still running from before the restart.`, 'info');
  });
  pi.on('session_shutdown', async () => {
    await registry?.killAll();
  });

  return { jobs: () => registry, isYielding: () => yielding, INTERRUPTED };
}
