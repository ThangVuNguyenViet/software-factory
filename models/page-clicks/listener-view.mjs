export const title = "An owner's click before #717: one listener process per page";
export const state = (v) => {
  const who = v.listener === "running" ? "listener up" : v.listener === "gone" ? "listener gone" : "zombie";
  if (!v.saved) return `No click, ${who}`;
  return v.handled ? "Handled" : `Saved, ${who}`;
};
export const group = (v) => (v.handled ? "done" : v.listener === "zombie" ? "stuck" : "wait");
export const colors = { done: "teal", stuck: "pink", wait: "blue" };
export const step = (a) => ({ OwnerClicks: "the owner clicks", ListenerHandles: "the listener handles it", ListenerExits: "the listener exits (never reaped)", ListenerDies: "the listener exits (reaped)", TickRestarts: "the tick restarts the listener", Done: null })[a] ?? null;
export const short = { "the owner clicks": "click", "the listener handles it": "handle", "the listener exits (never reaped)": "exits", "the listener exits (reaped)": "dies", "the tick restarts the listener": "restart" };
