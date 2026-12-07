export const title = "An owner's click after #717: the page server's hook, the tick as backstop";
export const state = (v) => {
  if (!v.saved) return v.server === "up" ? "Waiting for a click" : "Page down";
  if (v.handled) return "Handled";
  if (v.runner !== "none") return v.acted ? "Carried out, recording" : "Being handled";
  return v.carried ? "Carried out, not recorded" : "Saved";
};
export const group = (v) => (v.handled ? "done" : v.saved ? "saved" : "wait");
export const colors = { done: "teal", saved: "orange", wait: "blue" };
export const step = (a) => ({
  OwnerClicks: "the owner clicks",
  HookRuns: "the page server runs the hook",
  TickRuns: "the next tick handles it",
  CarryOut: "the answer is carried out",
  MarkHandled: "the click is recorded as handled",
  HookCrashes: "the hook crashes",
  ServerStops: "the page server stops",
  ServerStarts: "the tick starts the page server",
  Done: null,
})[a] ?? null;
export const short = {
  "the owner clicks": "click", "the page server runs the hook": "hook", "the next tick handles it": "tick",
  "the answer is carried out": "carry out", "the click is recorded as handled": "record", "the hook crashes": "crash", "the page server stops": "server stops", "the tick starts the page server": "server starts",
};
