import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { ORCHESTRATOR_TOOLS, guardToolCall, isOrchestratorWorkspace } from './policy.mjs';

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

export default function aoRoleTools(pi: ExtensionAPI) {
  let orchestrator = false;

  pi.on('session_start', async (_event, ctx) => {
    orchestrator = false;
    const sessionId = process.env.AO_SESSION_ID;
    if (!sessionId) return;
    // The orchestrator checkout path is a local, deterministic signal: it
    // restricts the session even when the AO lookup below fails.
    const inOrchestratorWorkspace = isOrchestratorWorkspace(ctx.cwd ?? process.cwd(), process.env.AO_DATA_DIR);
    let kind: 'worker' | 'orchestrator' | undefined;
    try {
      kind = await lookupKind(pi, sessionId);
    } catch {
      kind = undefined;
    }
    if (inOrchestratorWorkspace || kind === 'orchestrator') {
      orchestrator = true;
      pi.setActiveTools([...ORCHESTRATOR_TOOLS]);
    } else if (kind === 'worker') {
      pi.setActiveTools([...new Set([...pi.getActiveTools(), 'codemode'])]);
    } else {
      ctx.ui.notify('AO role lookup failed; tool selection is unchanged. Retry with /reload once AO is available.', 'warning');
    }
  });

  pi.on('tool_call', (event) => {
    if (!orchestrator) return;
    return guardToolCall(event);
  });
}
