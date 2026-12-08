export const title = "An approved PR while main moves under it";
export const state = (v) => {
  if (v.pc === "merged") {
    if (v.conflictJoined && !v.tested) return "Untested join";
    if (v.cleanJoined) return "Unseen join";
    return "Merged";
  }
  if (v.pc === "build") return "Resolving";
  if (v.pc === "pushed") return v.tested ? "Fix + test" : "Fix, no test";
  if (v.stale === "conflict") return "Conflict";
  if (v.stale === "sameCode" || v.stale === "other") return "Clean move";
  return "Approved";
};
export const step = (a, from, to) => ({
  MainMoves: "another PR merges into main",
  TryMerge: "the dispatcher merges the PR",
  BranchUpdate: "GitHub updates the branch with main",
  MergeConflicts: "the merge conflicts: back to the worker",
  WorkerResolves: "the worker merges main, runs the tests, pushes",
  WorkerDone: "worker-done takes the fix",
  WorkerAddsTest: "worker-done refuses: the worker writes the joint test",
  Done: null,
})[a] ?? a;
export const short = {
  "another PR merges into main": "main moves",
  "the dispatcher merges the PR": "merge",
  "GitHub updates the branch with main": "branch update",
  "the merge conflicts: back to the worker": "conflict",
  "the worker merges main, runs the tests, pushes": "resolves",
  "worker-done takes the fix": "worker-done",
  "worker-done refuses: the worker writes the joint test": "joint test",
};
export const group = (v) => v.pc === "merged" ? ((v.conflictJoined && !v.tested) || v.cleanJoined ? "bad" : "done") : (v.pc === "gate" ? "wait" : "work");
export const colors = { done: "teal", bad: "orange", wait: "blue", work: "purple" };
