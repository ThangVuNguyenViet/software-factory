export const title = "A new issue on the dispatcher's tick";
const base = (v) => {
  if (v.status === "new") return v.separate ? "Reopened, marked separate" : "New issue";
  if (v.status === "own") return "Own design session";
  if (v.status === "folded") return v.separate ? "Folded again" : "Folded into a task";
  return v.separate ? "Routed again" : "Routed to a session";
};
// a planned child (it names its parent, or an open issue lists it on a "- #n" line) is its own column of states
export const state = (v) => (v.planned ? `Planned child: ${base(v).toLowerCase()}` : base(v));
export const step = (a, from, to) => ({
  Fold: "the fold check closes it",
  Route: "the routing check closes it",
  StartOwn: "its own design session starts",
  OwnerReopensSeparate: "the owner adds separate and reopens",
  Done: null,
}[a]);
export const short = {
  "the fold check closes it": "folded",
  "the routing check closes it": "routed",
  "its own design session starts": "starts",
  "the owner adds separate and reopens": "separate + reopen",
};
export const group = (v) => v.status === "own" ? "ok" : (v.status === "new" ? "wait" : "closed");
export const colors = { ok: "teal", wait: "yellow", closed: "orange" };
