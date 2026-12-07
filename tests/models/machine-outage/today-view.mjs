export const title = "Today: a tick while brother-vm's Orca does not answer";
export const state = (v) => v.filed ? "Fix issue filed" : (v.vm === "down" ? (v.noted ? "Down, noted once" : "VM Orca down") : (v.noted ? "Up, note kept" : "VM Orca up"));
export const step = (a) => ({OrcaGoesDown: "the VM's Orca stops answering", OrcaComesBack: "the VM's Orca answers again", TickReadsFine: null, TickNotesOnce: "a tick notes the error once", TickFilesFix: "the next tick files a fix issue", Done: null})[a] ?? a;
export const short = {"the VM's Orca stops answering": "goes down", "the VM's Orca answers again": "comes back", "a tick notes the error once": "noted", "the next tick files a fix issue": "files fix"};
export const group = (v) => v.filed ? "bad" : (v.vm === "down" ? "down" : "up");
export const colors = { up: "teal", down: "orange", bad: "pink" };
