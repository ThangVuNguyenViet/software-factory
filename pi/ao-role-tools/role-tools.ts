import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { ORCHESTRATOR_TOOLS, guardToolCall, hardenGitCommand, resolveFactoryStatus } from './policy.mjs';
import { installBackgroundBash } from './background.mjs';
import { Inbox } from './inbox.mjs';
import { guardWorkerCall } from './worker-gate.mjs';
import { ReportFilter } from './report-filter.mjs';
import { splitDelivery } from './delivery-split.mjs';
import { capacityBlock } from './capacity-guard.mjs';
import { installVisuals } from './visuals.mjs';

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

/** Pi helpers the background bash tool builds on; extension.ts passes Pi's own. */
export type PiHelpers = Record<string, unknown> & { createBashToolDefinition?: unknown; env?: NodeJS.ProcessEnv };

/** `registerCodemode` is Pi's createCodemodeExtension(); extension.ts passes it. */
export function createAoRoleTools(registerCodemode: Registrar, helpers: PiHelpers = {}) {
  return function aoRoleTools(pi: ExtensionAPI) {
    let orchestrator = false;
    // Until the role is known, bash behaves as Pi's own (the orchestrator's) bash.
    let worker = false;
    if (helpers.createBashToolDefinition) {
      const inbox = new Inbox({ exec: (cmd: string, args: string[], options: object) => pi.exec(cmd, args, options), sessionId: process.env.AO_SESSION_ID });
      installBackgroundBash(pi, { ...helpers, inbox, enabled: () => worker, jobsRoot: process.env.AO_PI_JOBS_DIR });
    }
    // A terminal reply with Mermaid or picture paths becomes one zoomable page, opened and linked (visuals.mjs). Any role.
    installVisuals(pi, { env: helpers.env ?? process.env });

    pi.on('session_start', async (_event, ctx) => {
      orchestrator = false;
      worker = false;
      const sessionId = process.env.AO_SESSION_ID;
      if (!sessionId) return;
      let kind: unknown;
      try {
        const result = await pi.exec('ao', ['session', 'get', sessionId, '--json'], { timeout: 10_000 });
        if (result.code !== 0 || result.killed || result.truncated) throw new Error('AO lookup failed');
        const payload: unknown = JSON.parse(result.stdout);
        // AO CLI wraps the session; also accept a direct session record.
        const session = payload && typeof payload === 'object' && 'session' in payload ? payload.session : payload;
        if (!session || typeof session !== 'object' || !('kind' in session)) throw new Error('Missing AO role');
        kind = session.kind;
        if (kind !== 'worker' && kind !== 'orchestrator') throw new Error('Unknown AO role');
      } catch {
        ctx.ui.notify('AO role lookup failed; tool selection is unchanged. Retry with /reload once AO is available.', 'warning');
        return;
      }
      // The guard is on before codemode can be registered or activated.
      orchestrator = kind === 'orchestrator';
      worker = kind === 'worker';
      const codemode = ensureCodemode(pi, registerCodemode);
      if (orchestrator) {
        pi.setActiveTools(ORCHESTRATOR_TOOLS.filter((name) => name !== 'codemode' || codemode));
      } else if (codemode) {
        pi.setActiveTools([...new Set([...pi.getActiveTools(), 'codemode'])]);
      }
      if (!codemode) ctx.ui.notify('codemode could not be registered in this Pi host; the other tools are unchanged.', 'warning');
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
    // Every ao spawn, from either role, first asks bin/capacity for room (capacity-guard.mjs).
    const exec = (cmd: string, args: string[], options: object) => pi.exec(cmd, args, options);
    const spawnGuard = (event: { toolName?: string; input?: { command?: unknown } }) =>
      event.toolName === 'bash' ? capacityBlock(event.input?.command, { exec }) : undefined;
    pi.on('tool_call', async (event, ctx) => {
      if (worker) return guardWorkerCall(event, { cwd: ctx?.cwd }) ?? (await spawnGuard(event));
      if (!orchestrator) return;
      const blocked = guardToolCall(event) ?? (await spawnGuard(event));
      if (blocked) return blocked;
      if (event.toolName === 'bash') {
        event.input.command = resolveFactoryStatus(hardenGitCommand(event.input.command as string));
      }
    });
  };
}

