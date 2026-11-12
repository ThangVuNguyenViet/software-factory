// A session killed while a tool ran (a daemon restart, a crash) keeps the
// assistant's tool call but never gets its result. Anthropic then rejects every
// later request: "tool_use ids were found without tool_result blocks immediately
// after". Pi's providers add placeholder results; the claude-code provider does
// not. This adds one before each request, without changing the session file.

export const INTERRUPTED = 'Interrupted: the session stopped while this tool call was running, so its result was lost. Check what it did before you run it again.';

/**
 * Insert a toolResult for every tool call that has none, right after the
 * results its assistant message does have. Tool calls with a real result are
 * never touched, and a repaired list repairs to itself.
 * @param messages the request's messages (system messages already removed)
 * @param note extra text per tool call id, such as a job that is still running
 * @returns the same array when nothing is missing, otherwise a new one
 */
export function repairOrphanToolCalls(messages, note = () => undefined) {
  const answered = new Set(messages.filter((m) => m?.role === 'toolResult').map((m) => m.toolCallId));
  let out;
  for (let i = 0; i < messages.length; i++) {
    const message = messages[i];
    // Providers drop errored and aborted assistant messages; a result for one of
    // their calls would itself be an orphan.
    const replayed = message?.role === 'assistant' && message.stopReason !== 'error' && message.stopReason !== 'aborted';
    const calls = replayed && Array.isArray(message.content)
      ? message.content.filter((block) => block?.type === 'toolCall' && !answered.has(block.id))
      : [];
    if (calls.length === 0) {
      out?.push(message);
      continue;
    }
    out ??= messages.slice(0, i);
    out.push(message);
    // Keep the results that exist, then add the missing ones, before the next turn.
    while (i + 1 < messages.length && messages[i + 1]?.role === 'toolResult') out.push(messages[++i]);
    for (const call of calls) {
      const extra = note(call.id);
      out.push({
        role: 'toolResult',
        toolCallId: call.id,
        toolName: call.name,
        content: [{ type: 'text', text: extra ? `${INTERRUPTED}\n${extra}` : INTERRUPTED }],
        isError: true,
        timestamp: message.timestamp ?? 0,
      });
      answered.add(call.id);
    }
  }
  return out ?? messages;
}
