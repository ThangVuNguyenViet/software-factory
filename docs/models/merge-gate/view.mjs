export const title = "A PR at the merge gate while main moves and its checks run";
export const state = (v) => {
  if (v.phase === "merged") return "Merged";
  if (v.phase === "updating") return "Updating with main";
  if (v.phase === "fixing") return "Fixing a failed check";
  if (v.phase === "verifying") return "Verifying";
  const a = v.approved ? " + Merge" : "";
  const c = { running: "", green: ", checks green", failed: ", check failed", down: v.reported ? ", CI down said" : ", CI down" }[v.ci];
  if (v.conflict && v.ticked) return "Conflict known" + a + c;
  if (v.conflict) return "Main moved" + a + c;
  return "Page waits" + a + c;
};
export const group = (v) => (v.phase === "merged" ? "done" : v.phase === "waiting" ? "owner" : "agents");
export const colors = { done: "teal", owner: "blue", agents: "tan" };
export const step = (action, from, to) => ({
  MainMoves: "another PR merges",
  GitHubUpdates: "GitHub merges main into the branch",
  TickSeesConflict: to.phase === "updating" ? "a tick sees the conflict, back to build" : "a tick runs, sees nothing",
  OwnerMerge: "the owner clicks Merge",
  TryMerge: to.phase === "merged" ? "the merge runs" : "the merge fails, back to build",
  WorkerUpdates: "the worker merges main and pushes",
  Verified: "the new head is verified",
  CIEnds: to.ci === "green" ? "the check passes" : "the check fails",
  CIStalls: "no runner for 30 minutes",
  CIRecovers: "a runner takes the checks",
  TickSeesFailedCheck: "a tick sees the failed check, back to build",
  TickSeesCIDown: "a tick says CI down once",
  WorkerFixes: "the worker fixes it and pushes",
  Done: null,
})[action];
export const short = {
  "another PR merges": "main moves",
  "GitHub merges main into the branch": "branch update",
  "a tick sees the conflict, back to build": "tick: conflict",
  "a tick runs, sees nothing": "tick",
  "the owner clicks Merge": "Merge",
  "the merge runs": "merged",
  "the merge fails, back to build": "merge fails",
  "the worker merges main and pushes": "update",
  "the new head is verified": "verified",
  "the check passes": "green",
  "the check fails": "red",
  "no runner for 30 minutes": "stalls",
  "a runner takes the checks": "runs",
  "a tick sees the failed check, back to build": "tick: failed",
  "a tick says CI down once": "tick: CI down",
  "the worker fixes it and pushes": "fix",
};
