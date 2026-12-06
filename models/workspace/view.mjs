export const title = "A task's workspace, worker and owner page";
export const state = (v) => {
  if (v.task === "closed") return v.ws === "removed" ? "Closed, cleaned" : "Closed";
  const dead = v.page === "dead";
  if (v.ws === "removed") return v.answer === "unheard" ? "Folder gone, answer lost" : (dead ? "Folder gone, page dead" : "Folder gone");
  if (v.worker === "gone") return v.answer === "unheard" ? "No worker, answer waits" : (dead ? "No worker, page dead" : "No worker");
  if (v.docpr === "merged" && !dead) return "Working, doc merged";
  return dead ? "Working, page dead" : "Working";
};
export const group = (v) => v.task === "closed" ? "done" : (v.ws === "removed" || v.answer === "unheard" || v.page === "dead") ? "trouble" : "ok";
export const colors = { ok: "teal", trouble: "orange", done: "tan" };
const L = {
  DocMerges: "the design doc PR merges", WtCapRemoves: "the cleanup removes the workspace", SweepRemoves: "an agent's sweep removes it",
  WorkerEnds: "the worker session ends", PageDies: "the page stops answering", KeeperRestores: "the tick serves the page again",
  OwnerAnswers: "the owner answers on the page", Resume: "the tick resumes a fresh worker", CloseTask: "the task closes", Done: null,
};
export const step = (a) => L[a] ?? a;
export const short = {
  "the design doc PR merges": "doc merges", "the cleanup removes the workspace": "cleanup", "an agent's sweep removes it": "sweep",
  "the worker session ends": "worker ends", "the page stops answering": "page dies", "the tick serves the page again": "re-serve",
  "the owner answers on the page": "answers", "the tick resumes a fresh worker": "resume", "the task closes": "close",
};
