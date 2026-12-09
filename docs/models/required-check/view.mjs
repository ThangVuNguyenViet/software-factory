export const title = "A PR at the merge gate while its required check runs";
export const state = (v) => {
  if (v.phase === "merged") return v.mergedci === "green" ? "Merged" : v.unchecked ? "Merged on word" : "Merged unchecked";
  if (v.phase === "fixing") return v.wasted ? "Build for outage" : "Back to build";
  return ({ running: "Check running", green: "Check green", failed: "Check failed", outage: "Jobs cancelled", down: v.unchecked ? "CI down, merge OK" : v.said ? "CI down said" : "CI down" })[v.ci];
};
export const group = (v) => (v.phase === "merged" ? "done" : v.phase === "fixing" ? "agents" : "owner");
export const colors = { done: "teal", owner: "blue", agents: "tan" };
export const step = (action, from, to) => ({
  CIEnds: to.ci === "green" ? "the check passes" : "a check fails",
  CIStalls: "no runner for 30 minutes",
  CICancels: "GitHub cancels the queued jobs",
  CIRecovers: to.ci === "green" ? "a runner or our machine runs it green" : "a runner or our machine runs it red",
  OwnerMerge: "the owner clicks Merge",
  TickSeesFailed: "a tick sends it back to build",
  TickSeesDown: "a tick says CI down",
  WorkerFixes: "the worker fixes it and pushes",
  Promote: "the baseline commit is pushed",
  OwnerMergesUnchecked: "after 4 hours you answer: merge without the check",
  TryMerge: "the merge runs [after the owner's Merge]",
  Done: null,
})[action];
export const short = {
  "the check passes": "green", "a check fails": "red", "no runner for 30 minutes": "stalls",
  "GitHub cancels the queued jobs": "cancelled", "a runner or our machine runs it green": "runs green",
  "a runner or our machine runs it red": "runs red", "the owner clicks Merge": "Merge", "a tick sends it back to build": "back",
  "a tick says CI down": "say once", "the worker fixes it and pushes": "fix", "the baseline commit is pushed": "baseline", "after 4 hours you answer: merge without the check": "you: merge", "the merge runs [after the owner's Merge]": "merge",
};
