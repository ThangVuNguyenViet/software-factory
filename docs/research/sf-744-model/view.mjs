export const title = "Removing a task's workspace";
export const state = (v) => {
  const t = v.task === "open" ? "Task open" : "Task closed";
  if (v.ws === "removed") return v.local && v.by === "cleanup" ? "Cleaned, commits unpushed" : `${t}, removed`;
  if (v.task === "closed") return t;
  if (v.check === "fails") return `${t}, check failed`;
  if (v.check === "open" || v.check === "notopen") return `${t}, check answered`;
  return t;
};
export const group = (v) => (v.ws === "removed" && (v.task === "open" || (v.local && v.by === "cleanup"))) ? "trouble" : v.ws === "removed" ? "done" : "ok";
export const colors = { ok: "teal", trouble: "orange", done: "tan" };
const L = { HookAsks: "an agent removes it; the hook checks", HookAllows: "the hook lets it run", HookBlocks: "the hook refuses",
  Cleanup: "the cleanup removes it", CloseTask: "the task closes", Done: null };
export const step = (a) => L[a] ?? a;
export const short = { "an agent removes it; the hook checks": "agent rm", "the hook lets it run": "allowed", "the hook refuses": "no",
  "the cleanup removes it": "cleanup", "the task closes": "close" };
