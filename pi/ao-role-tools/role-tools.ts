import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { ORCHESTRATOR_TOOLS, guardToolCall, hardenGitCommand } from './policy.mjs';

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

/** `registerCodemode` is Pi's createCodemodeExtension(); extension.ts passes it. */
export function createAoRoleTools(registerCodemode: Registrar) {
  return function aoRoleTools(pi: ExtensionAPI) {
    let orchestrator = false;

    pi.on('session_start', async (_event, ctx) => {
      orchestrator = false;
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
      const codemode = ensureCodemode(pi, registerCodemode);
      if (orchestrator) {
        pi.setActiveTools(ORCHESTRATOR_TOOLS.filter((name) => name !== 'codemode' || codemode));
      } else if (codemode) {
        pi.setActiveTools([...new Set([...pi.getActiveTools(), 'codemode'])]);
      }
      if (!codemode) ctx.ui.notify('codemode could not be registered in this Pi host; the other tools are unchanged.', 'warning');
    });

    // Nested calls from codemode scripts arrive here too, with parentToolCallId.
    pi.on('tool_call', (event) => {
      if (!orchestrator) return;
      const blocked = guardToolCall(event);
      if (blocked) return blocked;
      if (event.toolName === 'bash') {
        event.input.command = hardenGitCommand(event.input.command as string);
      }
    });
  };
}

