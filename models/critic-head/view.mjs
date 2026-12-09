export const title = "One PR version: from the critic decision to the merge";
export const state = (v) => {
  if (v.merged) return v.shouldFix === "filed" ? "Merged, list filed" : "Merged, list unfiled";
  if (v.refused && v.records === 0) return v.tools === "missing" ? "Refused: tools missing" : "Tools installed";
  if (v.records === 0) return v.tools === "missing" ? "Tools missing" : "Tools present";
  const twice = v.records > 1 ? " (x2)" : "";
  if (v.critic === "none") return (v.tools === "missing" ? "No critic" : "Script copied") + twice;
  if (v.shouldFix === "none") return "Critic" + twice;
  return (v.shouldFix === "filed" ? "List filed" : "List by hand") + twice;
};
export const step = (a, from, to) => state(from) === state(to) ? null : ({ Decide: "the worker decides big", Install: "the machine gets the tools", 
  FileShouldFix: "the critic reports, the worker lists its Should-Fix", Merge: "the owner merges", Done: null }[a] ?? a);
export const group = (v) => v.merged ? "end" : v.critic === "none" ? "decide" : "review";
export const colors = { decide: "orange", review: "blue", end: "teal" };
export const short = { "the worker decides big": "decide", "the machine gets the tools": "tools", "the critic reports": "reports",
  "the critic reports, the worker lists its Should-Fix": "list", "the owner merges": "merge" };
