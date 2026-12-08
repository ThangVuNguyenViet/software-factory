export const state = (v) => {
  if (v.top === "onMain") return "On main, done";
  if (v.top === "inBase") return v.onMain ? "Reached main with base" : (v.done ? "In base branch, closed" : "In base branch, open");
  const bleed = !v.retargeted && v.topHas > v.baseHas;
  if (v.retargeted) return v.top === "building" ? "Building on main" : "PR on main";
  if (v.top === "building") return bleed ? "Building, took main" : "Building on base";
  return bleed ? "PR shows main's commits" : "PR shows own change";
};
export const step = (a) => ({
  MainMoves: "another PR merges into main",
  BaseTakesMain: "the base takes main",
  TopTakesMain: "the implementor merges main",
  TopTakesBase: "the implementor merges the base",
  WorkerDone: "worker-done opens the PR",
  TopMergesIntoBase: "the PR merges into the base branch",
  BaseMerges: "the base merges into main",
  BaseClosed: "the base is rescoped or closed",
  TopMerges: "the PR merges into main",
  Settled: null,
})[a] ?? a;
export const short = {
  "another PR merges into main": "main moves",
  "the base takes main": "base takes main",
  "the implementor merges main": "merges main",
  "the implementor merges the base": "merges base",
  "worker-done opens the PR": "worker-done",
  "the PR merges into the base branch": "merged into base",
  "the base merges into main": "base merges",
  "the base is rescoped or closed": "base closed",
  "the PR merges into main": "merges",
};
export const group = (v) => (v.top === "onMain" || v.onMain) ? "done" : (v.top === "inBase" ? "lost" : "work");
export const colors = { done: "teal", lost: "orange", work: "blue" };
