export const title = "A stacked build and main";
export const state = (v) => ({
  waiting: "Blocker not ready", ready: "Blocker ready",
  building: v.top < v.mainAtStart ? "Building on a stale base" : "Building on a fresh base",
  gate: "At the merge gate", handback: "Back to its implementor", merged: "Merged",
})[v.phase];
export const group = (v) => (v.phase === "handback" ? "bad" : v.phase === "merged" ? "done" : "flow");
export const colors = { bad: "orange", done: "teal", flow: "blue" };
export const step = (a) => ({
  MainMoves: "another PR changes the shared file on main",
  BlockerReady: "the blocker's PR is ready",
  StartBuild: "the stacked build starts",
  BuildDone: "its PR is up",
  Merge: "it merges",
  Conflict: "main conflicts with it",
  FixConflict: "its implementor merges main",
  Done: null,
})[a];
export const short = {
  "another PR changes the shared file on main": "main moves",
  "the blocker's PR is ready": "ready",
  "the stacked build starts": "build",
  "its PR is up": "PR up",
  "it merges": "merge",
  "main conflicts with it": "conflict",
  "its implementor merges main": "fix",
};
