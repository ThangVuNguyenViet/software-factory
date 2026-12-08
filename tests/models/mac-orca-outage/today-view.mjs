export const title = "Today: a tick while Orca on the Mac is not running";
export const state = (v) => v.filed ? "Fix issue filed" : (v.mac === "down" ? (v.noted ? "Down, noted once" : "Orca not running") : (v.noted ? "Running, note kept" : "Orca running"));
export const step = (a) => ({OrcaQuits: "Orca on the Mac stops running", OrcaRuns: "Orca runs again", TickReadsFine: null, TickNotesOnce: "a tick notes the error on each task", TickFilesFix: "the next tick files a fix issue", Done: null})[a] ?? a;
export const short = {"Orca on the Mac stops running": "quits", "Orca runs again": "runs", "a tick notes the error on each task": "noted", "the next tick files a fix issue": "files fix"};
export const group = (v) => v.filed ? "bad" : (v.mac === "down" ? "down" : "up");
export const colors = { up: "teal", down: "orange", bad: "pink" };
