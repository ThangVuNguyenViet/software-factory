export const title = "A PR at the merge gate while main moves";
export const state = (v) => {
  if (v.phase === "merged") return "Merged";
  if (v.phase === "updating") return "Updating with main";
  if (v.phase === "verifying") return "Verifying";
  const a = v.approved ? " + Merge" : "";
  if (v.conflict && v.ticked) return "Conflict known" + a;
  if (v.conflict) return "Main moved" + a;
  return "Page waits" + a;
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
};
