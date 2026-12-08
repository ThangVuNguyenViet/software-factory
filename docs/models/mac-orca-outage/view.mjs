export const title = "The Mac's Orca stops answering: what the dispatcher does";
export const state = (v) => {
  let base = v.orca === "up" ? "Orca running" : (v.downTicks >= 3 ? "Down 30 min+" : "Orca down");
  const marks = [];
  if (v.fixIssues > 0) marks.push("fix issue filed");
  else if (v.note) marks.push("resume notes on tasks");
  if (v.orca === "down" && v.filedThis) marks.push("outage filed");
  return marks.length ? `${base}, ${marks.join(", ")}` : base;
};
export const group = (v) => (v.fixIssues > 0 || v.note ? "noise" : (v.orca === "up" ? "ok" : "waiting"));
export const colors = { ok: "teal", waiting: "yellow", noise: "orange" };
export const step = (a, from, to) => {
  if (a === "OrcaStops") return "Orca quits or restarts";
  if (a === "OrcaBack") return "Orca answers again";
  if (a === "TickWhileDown") {
    if (to.fixIssues > from.fixIssues) return "a tick files a fix issue";
    if (to.note && !from.note) return "a tick writes resume notes";
    if (to.outageIssues > from.outageIssues) return "a tick files one outage issue [past 30 min]";
    return "a tick waits";
  }
  if (a === "Done") return null;
  return a;
};
export const short = {
  "Orca quits or restarts": "Orca stops",
  "Orca answers again": "back",
  "a tick files a fix issue": "fix issue",
  "a tick writes resume notes": "notes",
  "a tick files one outage issue [past 30 min]": "outage issue",
  "a tick waits": "wait",
};
