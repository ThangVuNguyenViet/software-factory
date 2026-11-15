import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { ORCHESTRATOR_TOOLS, capToolOutput, guardToolCall, isOrchestratorWorkspace, resolveFactoryCommand } from './policy.mjs';
import { installBackgroundBash } from './background.mjs';
import { Inbox } from './inbox.mjs';
import { guardWorkerCall } from './worker-gate.mjs';
import { ReportFilter } from './report-filter.mjs';
import { splitDelivery } from './delivery-split.mjs';
import { capacityBlock } from './capacity-guard.mjs';
import { installVisuals } from './visuals.mjs';
import { ReplyGuard } from './reply.mjs';
import { digestContext, digestPrompt } from './report-digest.mjs';

export type Registrar = (pi: ExtensionAPI) => void;

/**
 * The Pi CLI loads codemode as a built-in extension. SDK hosts such as AO's
 * pi-acp pass no built-in extensions, so the tool is never registered and
 * activating it is a silent no-op. Register Pi's own implementation then.
 */
function ensureCodemode(pi: ExtensionAPI, register: Registrar): boolean {
  const registered = () => pi.getAllTools().some((tool) => tool.name === 'codemode');
  if (registered()) return true;
  try {
    register(pi);
  } catch {
    return false;
  }
  return registered();
}

async function lookupKind(pi: ExtensionAPI, sessionId: string): Promise<'worker' | 'orchestrator'> {
  const result = await pi.exec('ao', ['session', 'get', sessionId, '--json'], { timeout: 10_000 });
  if (result.code !== 0 || result.killed || result.truncated) throw new Error('AO lookup failed');
  const payload: unknown = JSON.parse(result.stdout);
  // AO CLI wraps the session; also accept a direct session record.
  const session = payload && typeof payload === 'object' && 'session' in payload ? payload.session : payload;
  if (!session || typeof session !== 'object' || !('kind' in session)) throw new Error('Missing AO role');
  if (session.kind === 'worker' || session.kind === 'orchestrator') return session.kind;
  throw new Error('Unknown AO role');
}

/** Pi helpers the background bash tool builds on; extension.ts passes Pi's own. */
export type PiHelpers = Record<string, unknown> & { createBashToolDefinition?: unknown; env?: NodeJS.ProcessEnv };

/** `registerCodemode` is Pi's createCodemodeExtension(); extension.ts passes it. */
export function createAoRoleTools(registerCodemode: Registrar, helpers: PiHelpers = {}) {
  return function aoRoleTools(pi: ExtensionAPI) {
    let orchestrator = false;
    // Until the role is known, bash behaves as Pi's own (the orchestrator's) bash.
    let worker = false;
    let replies = new ReplyGuard();
    if (helpers.createBashToolDefinition) {
      const inbox = new Inbox({ exec: (cmd: string, args: string[], options: object) => pi.exec(cmd, args, options), sessionId: process.env.AO_SESSION_ID });
      installBackgroundBash(pi, { ...helpers, inbox, enabled: () => worker, jobsRoot: process.env.AO_PI_JOBS_DIR });
    }
    // A terminal reply with Mermaid or picture paths becomes one zoomable page, opened and linked (visuals.mjs). Any role.
    installVisuals(pi, { env: helpers.env ?? process.env });

    pi.on('session_start', async (_event, ctx) => {
      orchestrator = false;
      worker = false;
      replies = new ReplyGuard();
      const sessionId = process.env.AO_SESSION_ID;
      if (!sessionId) return;
      // The orchestrator checkout path is a local signal: it restricts the session even when the AO lookup fails.
      const inOrchestratorCheckout = isOrchestratorWorkspace(ctx?.cwd ?? process.cwd(), process.env.AO_DATA_DIR);
      let kind: 'worker' | 'orchestrator' | undefined;
      try {
        kind = await lookupKind(pi, sessionId);
      } catch {
        kind = undefined;
      }
      if (inOrchestratorCheckout || kind === 'orchestrator') {
        // The guard is on before the loadout changes. The orchestrator gets bash and nothing else: no codemode, no read tools.
        orchestrator = true;
        pi.setActiveTools([...ORCHESTRATOR_TOOLS]);
        return;
      }
      if (kind !== 'worker') {
        ctx.ui.notify('AO role lookup failed; tool selection is unchanged. Retry with /reload once AO is available.', 'warning');
        return;
      }
      worker = true;
      if (ensureCodemode(pi, registerCodemode)) {
        pi.setActiveTools([...new Set([...pi.getActiveTools(), 'codemode'])]);
      } else {
        ctx.ui.notify('codemode could not be registered in this Pi host; the other tools are unchanged.', 'warning');
      }
    });

    // Another session's `ao send` typed into the owner's half-written prompt: send only the delivery, give the owner's text back.
    // TUI only: in RPC (chat) hosts the delivery arrives as its own prompt and there is no editor to restore into. Registered before
    // the report filter, so Pi's chained transforms hand that filter the delivery alone.
    pi.on('input', (event, ctx) => {
      if (ctx?.mode !== 'tui' || event.source !== 'interactive') return;
      const split = splitDelivery(event.text);
      if (!split) return;
      ctx.ui.setEditorText(split.draft);
      return { action: 'transform', text: split.deliveries };
    });

    // Worker reports reach the orchestrator as prompts; each is shown once, and marked STALE when factory-status has read a newer
    // state of the PR it describes (reports.mjs says why).
    const reports = new ReportFilter({ sessionId: process.env.AO_SESSION_ID });
    pi.on('input', (event: { text: string }) => {
      if (!orchestrator || typeof event.text !== 'string') return;
      const text = reports.filter(event.text);
      if (text !== event.text) return { action: 'transform', text };
    });

    // Nested calls from codemode scripts arrive here too, with parentToolCallId.
    // Every ao spawn, from either role, first asks bin/machine capacity for room (capacity-guard.mjs).
    const exec = (cmd: string, args: string[], options: object) => pi.exec(cmd, args, options);
    const spawnGuard = (event: { toolName?: string; input?: { command?: unknown } }) =>
      event.toolName === 'bash' ? capacityBlock(event.input?.command, { exec }) : undefined;
    pi.on('tool_call', async (event, ctx) => {
      if (worker) return guardWorkerCall(event, { cwd: ctx?.cwd }) ?? (await spawnGuard(event));
      if (!orchestrator) return;
      const blocked = guardToolCall(event) ?? (await spawnGuard(event));
      if (blocked) return blocked;
      event.input.command = resolveFactoryCommand(event.input.command as string);
    });

    // Whatever an allowed command prints, the orchestrator keeps a short head of it.
    pi.on('tool_result', (event) => (orchestrator ? capToolOutput(event) : undefined));

    // Worker reports: one line each, with the session link to the full text (report-digest.mjs says why this is in Pi).
    pi.on('input', (event: { text: string }) => {
      if (!orchestrator) return;
      const text = digestPrompt(event.text);
      if (text !== event.text) return { action: 'transform', text };
    });
    pi.on('context', (event: { messages: unknown[] }) => (orchestrator ? digestContext(event.messages) : undefined));

    // Replies: status lines and links only (reply.mjs).
    pi.on('agent_start', () => { if (orchestrator) replies.onAgentStart(); });
    pi.on('message_start', (event) => { if (orchestrator) replies.onStart(event); });
    pi.on('message_update', (event) => { if (orchestrator) replies.onUpdate(event); });
    pi.on('message_end', (event) => (orchestrator ? replies.onEnd(event) : undefined));
    pi.on('turn_end', (event) => (orchestrator ? replies.onTurnEnd(event) : undefined));
  };
}
