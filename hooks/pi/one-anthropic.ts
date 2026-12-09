// Pi names Claude models one way, anthropic/<model> (owner, 9 Dec 2026: "we have anthropic/ and claude-code/, which is very confusing
// for PI ... consolidate back to 1 so switching should feel seemless"). sf-install (dispatcher/install.py, pi_provider_items) removes the
// claude-code and cliproxy providers, which were the same proxy under other names. A chat saved on one of them would then resume on
// Pi's default model ("Could not restore model claude-code/..."); this puts it back on the same model under anthropic/.
// Linked into every Pi session by sf-install (hooks/pi).

export const RETIRED = ["claude-code", "cliproxy"]
export const ONE = "anthropic"

type Entry = { type: string; provider?: string; modelId?: string }

// The anthropic model id a session should resume on, or null when its last chosen model is not under a retired name.
export function resumeOn(branch: Entry[], current?: { provider: string; id: string }): string | null {
  const last = [...branch].reverse().find((e) => e.type === "model_change")
  if (!last || !last.modelId || !RETIRED.includes(last.provider ?? "")) return null
  if (current && current.provider === ONE && current.id === last.modelId) return null
  return last.modelId
}

export default function (pi: any) {
  pi.on("session_start", async (_event: unknown, ctx: any) => {
    const id = resumeOn(ctx.sessionManager.getBranch(), ctx.model)
    if (!id) return
    const model = ctx.modelRegistry.find(ONE, id)
    if (!model) return
    if (await pi.setModel(model)) ctx.ui?.notify?.(`Resumed on ${ONE}/${id} (claude-code/ and cliproxy/ are now anthropic/)`, "info")
  })
}
