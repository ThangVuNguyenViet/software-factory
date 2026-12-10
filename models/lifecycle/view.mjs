// The reader's words for the dispatcher's task lifecycle (tests/test_lifecycle_model.py draws it with the statechart skill).
const NAMES = {
  grill: "Design session", prototype: "Prototype", "prototype-gate": "Prototype page", build: "Build",
  verify: "Review", "merge-gate": "Review page", done: "Merged",
};
export const title = "A task in the dispatcher, from design session to merge";
export const state = (v) => (v.stopped ? "Stopped for the owner" : NAMES[v.step]);
export const group = (v) => (v.stopped ? "stop" : ["grill", "prototype", "prototype-gate"].includes(v.step) ? "design" : v.step === "done" ? "end" : "build");
export const colors = { design: "blue", build: "orange", end: "teal", stop: "pink" };
const STEPS = {
  ApproveGrill: "you approve the spec", ApprovePrototype: "you approve the prototype", ApproveMerge: "you press Merge",
  SendBack: "you send it back", WorkerDone: "the worker reports done", ReviewApproves: "the reviewer approves",
  ReviewRequestsChanges: "the reviewer requests changes", VerifyFails: "the test evidence fails", BaseMerges: "the base PR merges", InheritPrototype: "it inherits the approved prototype", NoScreens: "it has no screens after all",
  TickMove: "the dispatcher moves it on", TickBack: "back to the implementor", TickMerge: "the dispatcher merges", TickStop: "the rework cap is reached",
  SettleSignal: "a signal ticket is settled at intake", StillFiring: "the error is still firing", SecondMiss: "the second fix missed too", OwnerSendsBackMiss: "you ask for one more fix",
};
export const step = (action) => (action === "Finished" ? null : STEPS[action] ?? action);
export const short = {
  "you approve the spec": "approve", "you approve the prototype": "approve", "you press Merge": "Merge", "you send it back": "send back",
  "the worker reports done": "done", "the reviewer approves": "approve", "the reviewer requests changes": "changes",
  "the test evidence fails": "fail", "back to the implementor": "fix", "the base PR merges": "base merged", "it inherits the approved prototype": "inherit", "it has no screens after all": "no screens", "the dispatcher moves it on": "next",
  "the dispatcher merges": "merge", "the rework cap is reached": "cap",
  "a signal ticket is settled at intake": "settled", "the error is still firing": "still firing", "the second fix missed too": "second miss", "you ask for one more fix": "one more",
};
