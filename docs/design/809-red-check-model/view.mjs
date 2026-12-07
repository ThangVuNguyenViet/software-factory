export const title = "One Red test in the evidence check";
const L = { at_commit: "Run at its commit", at_head: "Run at the head" };
export const state = (v) => {
  if (v.phase === "done") return ({ evidence: "Counted as red evidence", problem: { never_red: "Problem: never red", wrong_reason: "Problem: wrong reason", fails_at_head: "Problem: fails at head", timed_out: "Problem: timed out, run again" }[v.why] })[v.verdict];
  return L[v.phase] + (v.reruns ? " (again)" : "");
};
export const group = (v) => v.phase === "done" ? (v.verdict === "evidence" ? "pass" : "problem") : "run";
export const colors = { run: "blue", pass: "teal", problem: "orange" };
export const step = (a) => ({
  FailsOnBehaviour: "the test fails on its assertion", PassesAtCommit: "the test passes", FailsOnImport: "it fails on a missing import",
  TimesOutAtCommit: "the run hits its time limit", PassesAtHead: "the test passes", FailsAtHead: "the test fails", TimesOutAtHead: "the run hits its time limit", Done: null,
})[a] ?? null;
export const short = { "the test fails on its assertion": "fails", "the test passes": "passes", "it fails on a missing import": "import error", "the run hits its time limit": "time limit", "the test fails": "fails" };
