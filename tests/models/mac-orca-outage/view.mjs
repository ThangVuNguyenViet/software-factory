export const title = "Proposed: Orca on the Mac not running is waited out";
export const state = (v) => v.mac === "up" ? "Orca running" : (v.line ? "Down, line on waiting list" : (v.reopens ? "Down, reopened once" : "Down, every task waits"));
export const step = (a, f, t) => ({OrcaQuits: "Orca on the Mac stops running", OrcaRuns: "Orca runs again", TickWaits: "a tick skips every task", TickReopens: (t.mac === "up" ? "the dispatcher reopens Orca [after 10 minutes]" : "a reopen does not bring it back"), Done: null})[a] ?? a;
export const short = {"Orca on the Mac stops running": "quits", "Orca runs again": "runs", "a tick skips every task": "waits", "the dispatcher reopens Orca [after 10 minutes]": "reopened", "a reopen does not bring it back": "still down"};
export const group = (v) => v.mac === "up" ? "up" : (v.line ? "told" : "down");
export const colors = { up: "teal", down: "orange", told: "yellow" };
