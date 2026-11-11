import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { ORCHESTRATOR_TOOLS, guardToolCall, hardenGitCommand } from './policy.mjs';

export default function aoRoleTools(pi: ExtensionAPI) {
  let orchestrator = false;

  pi.on('session_start', async (_event, ctx) => {
    orchestrator = false;
    const sessionId = process.env.AO_SESSION_ID;
    if (!sessionId) return;
    try {
      const result = await pi.exec('ao', ['session', 'get', sessionId, '--json'], { timeout: 10_000 });
      if (result.code !== 0 || result.killed || result.truncated) throw new Error('AO lookup failed');
      const payload: unknown = JSON.parse(result.stdout);
      // AO CLI wraps the session; also accept a direct session record.
      const session = payload && typeof payload === 'object' && 'session' in payload ? payload.session : payload;
      if (!session || typeof session !== 'object' || !('kind' in session)) throw new Error('Missing AO role');
      if (session.kind === 'worker') {
        pi.setActiveTools([...new Set([...pi.getActiveTools(), 'codemode'])]);
      } else if (session.kind === 'orchestrator') {
        orchestrator = true;
        pi.setActiveTools([...ORCHESTRATOR_TOOLS]);
      } else {
        throw new Error('Unknown AO role');
      }
    } catch {
      orchestrator = false;
      ctx.ui.notify('AO role lookup failed; tool selection is unchanged. Retry with /reload once AO is available.', 'warning');
    }
  });

  pi.on('tool_call', (event) => {
    if (!orchestrator) return;
    const blocked = guardToolCall(event);
    if (blocked) return blocked;
    if (event.toolName === 'bash') {
      event.input.command = hardenGitCommand(event.input.command as string);
    }
  });
}
