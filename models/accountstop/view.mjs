export const title = "A worker's turn stops";
export const state = (v) => {
  if (v.worker === "done") return "Finished";
  if (v.disp === "filedFix") return "Fix ticket + design session";
  if (v.mail !== "none") return v.mail === "refused" ? "Stop report: account refused" : "Stop report: silent";
  if (v.disp === "asked") return "Worker asked: waiting?";
  if (v.disp === "waiting") {
    if (v.worker === "working") return "Resumed, running";
    return v.line ? "Waiting to resume, on the owner's list" : "Waiting to resume";
  }
  return v.account === "up" ? "Working" : "Working, account refusing";
};
const L = {
  AccountRefuses: "the AI account starts refusing",
  AccountBack: "the AI account works again",
  WorkerHitsRefusal: "the model call is refused and the turn ends",
  WorkerStopsSilently: "the turn ends with no report",
  WorkerFinishes: "the worker sends worker_done",
  AskedWorkerCarriesOn: "the worker answers and carries on",
  AskedWorkerStopsAgain: "the worker stops again",
  DispatcherReadsStop: "the dispatcher reads the stop mail",
  TickResumes: "15 minutes on, the tick resumes the worker",
  WaitEnds: "the worker mails or runs again",
  Done: null,
};
export const step = (a) => L[a] ?? a;
export const short = {
  "the AI account starts refusing": "account refuses",
  "the AI account works again": "account back",
  "the model call is refused and the turn ends": "refused",
  "the turn ends with no report": "silent stop",
  "the worker sends worker_done": "done",
  "the worker answers and carries on": "carries on",
  "the worker stops again": "stops again",
  "the dispatcher reads the stop mail": "read stop",
  "15 minutes on, the tick resumes the worker": "resume",
  "the worker mails or runs again": "wait ends",
};
export const group = (v) => (v.disp === "filedFix" && v.why === "account") || (v.disp === "asked" && v.why === "account") ? "bad"
  : (v.line ? "owner" : "flow");
export const colors = { flow: "blue", owner: "orange", bad: "pink" };
