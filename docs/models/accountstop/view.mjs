export const title = "A worker's turn stops";
export const state = (v) => {
  if (v.worker === "done") return "Finished";
  if (v.disp === "filedFix") return "Fix ticket + design session";
  if (v.disp === "paged") return "Owner paged: account down";
  if (v.disp === "asked") return "Worker asked: waiting?";
  if (v.disp === "waitingRetry") return v.account === "up" ? "Waiting to resume (account back)" : "Waiting to resume";
  if (v.worker === "stopped") return v.why === "account" ? "Stopped: account refused" : "Stopped silently";
  return v.account === "up" ? "Working" : "Working, account refusing";
};
const L = {
  AccountRefuses: "the AI account starts refusing",
  AccountBack: "the AI account works again",
  WorkerHitsRefusal: "the model call is refused and the turn ends",
  WorkerStopsSilently: "the turn ends with no report",
  WorkerFinishes: "the worker sends worker_done",
  DispatcherReadsStop: "the dispatcher reads the stop mail",
  AskedWorkerCarriesOn: "the worker answers and carries on",
  AskedWorkerSilentAgain: "the worker stops again",
  RetryFindsAccountBack: "the timer fires and resumes the worker",
  RetryFindsAccountDown: "the timer fires, account still refusing",
  RetriesRunOut: "the last retry fails",
  Done: null,
};
export const step = (a) => L[a] ?? a;
export const short = {
  "the AI account starts refusing": "account refuses",
  "the AI account works again": "account back",
  "the model call is refused and the turn ends": "refused",
  "the turn ends with no report": "silent stop",
  "the worker sends worker_done": "done",
  "the dispatcher reads the stop mail": "read stop",
  "the worker answers and carries on": "carries on",
  "the worker stops again": "stops again",
  "the timer fires and resumes the worker": "resume",
  "the timer fires, account still refusing": "retry later",
  "the last retry fails": "give up",
};
export const group = (v) => (v.disp === "filedFix" && v.why === "account") ? "bad" : (v.disp === "paged" ? "owner" : "flow");
export const colors = { flow: "blue", owner: "orange", bad: "pink" };
