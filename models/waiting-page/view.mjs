export const title = "An owner page on the waiting list while its machine drops off";
export const state = (v) => {
  if (v.answered) return v.listed || v.needs ? "Answered, still listed" : "Answered";
  const where = v.machine === "down" ? "machine down" : (v.page === "dead" ? "page dead" : "page up");
  if (!v.listed) return v.needs ? `Off the list (${where})` : `Gone from Needs you (${where})`;
  if (!v.needs) return `Listed, not in Needs you (${where})`;
  return v.reachable ? `Listed (${where})` : `Listed, unreachable (${where})`;
};
export const group = (v) => v.answered ? "done" : (!v.listed || !v.needs) ? "trouble" : "ok";
export const colors = { ok: "teal", trouble: "orange", done: "tan" };
const L = {
  MachineDrops: "the machine drops off", MachineBack: "the machine answers again", TickLists: "the tick writes the waiting list",
  TickPasses: "the task leaves its gate", KeeperReserves: "the keeper reopens and serves the page", KeeperFails: "the keeper cannot reach it",
  NeedsYouSync: "Needs you follows the list", OwnerAnswers: "the owner answers", Done: null,
};
export const step = (a) => L[a] ?? a;
export const short = {
  "the machine drops off": "drops", "the machine answers again": "back", "the tick writes the waiting list": "tick",
  "the task leaves its gate": "passes", "the keeper reopens and serves the page": "re-serve", "the keeper cannot reach it": "keeper fails",
  "Needs you follows the list": "sync", "the owner answers": "answers",
};
