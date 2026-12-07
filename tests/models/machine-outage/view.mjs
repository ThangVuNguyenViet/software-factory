export const title = "Proposed: a machine whose Orca does not answer is waited out";
export const state = (v) => v.vm === "up" ? "VM Orca up" : (v.line ? "Down, line on waiting list" : "Down, tasks wait");
export const step = (a) => ({OrcaGoesDown: "the VM's Orca stops answering", OrcaComesBack: "the VM's Orca answers again", TickWaits: "a tick skips its tasks", PlaceWork: null, Settle: null, Done: null})[a] ?? a;
export const short = {"the VM's Orca stops answering": "goes down", "the VM's Orca answers again": "comes back", "a tick skips its tasks": "30 min down"};
export const group = (v) => v.vm === "up" ? "up" : (v.line ? "told" : "down");
export const colors = { up: "teal", down: "orange", told: "yellow" };
