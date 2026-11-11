// Draws FLOW.mmd from TLC's full state graph when the model has more states than /statechart's chart budget (flow-promises step 5):
// each state gets the label of the view's state(), each step the label of the view's step(), and one arrow joins each pair of labels.
// The check and its report still run on the full model; this only draws fewer states.
//
//   java -cp tla2tools.jar tlc2.TLC -workers 1 -dump dot,actionlabels GRAPH ticket_loop.tla -config ticket_loop.cfg
//   node merge-chart.mjs GRAPH.dot view.mts FLOW.mmd [--breaks "PROMISE=chart label"]...
//
// Each --breaks marks the chart state where TLC's path for a broken promise ends: the class breaks, and the promise in the Legend.
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [dotFile, viewFile, outFile, ...rest] = process.argv.slice(2);
if (!dotFile || !viewFile || !outFile) {
  console.error("Usage: merge-chart.mjs GRAPH.dot VIEW.mts OUT.mmd [--path labels]...");
  process.exit(2);
}
const marks = [];
for (let i = 0; i < rest.length; i += 2) if (rest[i] === "--breaks") marks.push(rest[i + 1].split("="));
const view = await import(pathToFileURL(path.resolve(viewFile)).href);

// A TLC state label: "/\ name = value" lines. Values here are booleans, integers and strings.
const parse = (text) =>
  Object.fromEntries(
    text
      .split("\\n")
      .map((line) => line.match(/^\/\\\\ (\w+) = (.*)$/))
      .filter(Boolean)
      .map(([, name, value]) => [name, value === "TRUE" ? true : value === "FALSE" ? false : /^-?\d+$/.test(value) ? Number(value) : value.replace(/^\\"|\\"$/g, "")]),
  );

const dot = fs.readFileSync(dotFile, "utf8");
const states = new Map();
let initial;
for (const match of dot.matchAll(/^(-?\d+) \[label="(.*)"(,style = filled)?\]/gm)) {
  const vars = parse(match[2]);
  states.set(match[1], { label: view.state(vars), group: view.group?.(vars) });
  if (match[3]) initial = match[1];
}
const arrows = new Map();
for (const match of dot.matchAll(/^(-?\d+) -> (-?\d+) \[label="(\w+)"/gm)) {
  const from = states.get(match[1]).label;
  const to = states.get(match[2]).label;
  const words = view.step(match[3]);
  if (from === to || words === null) continue;
  const key = `${from}\u0000${to}`;
  if (!arrows.has(key)) arrows.set(key, new Set());
  arrows.get(key).add(words);
}
const labels = [...new Set([...states.values()].map((s) => s.label))];
const id = new Map(labels.map((label, i) => [label, `s${i}`]));
const groups = new Map();
for (const s of states.values()) {
  if (!groups.has(s.label)) groups.set(s.label, new Set());
  groups.get(s.label).add(s.group);
}
const escape = (text) => text.replace(/[#<>;"]/g, (c) => ({ "#": "#35;", "<": "#lt;", ">": "#gt;", ";": "#59;", '"': "#quot;" })[c]);
const lines = ["---", `title: "${view.title}"`, "---", "stateDiagram-v2"];
if (marks.length) {
  lines.push('  state "Legend" as legend {', `    lg0: Breaks ${escape([...new Set(marks.map(([p]) => p))].join(", "))}`, "  }", "  class lg0 breaks");
}
for (const label of labels) lines.push(`  ${id.get(label)}: ${escape(label)}`);
lines.push(`  [*] --> ${id.get(states.get(initial).label)}`);
for (const [key, words] of arrows) {
  const [from, to] = key.split("\u0000");
  lines.push(`  ${id.get(from)} --> ${id.get(to)}: ${escape([...words].join(" or "))}`);
}
for (const label of labels) {
  const [only, ...more] = groups.get(label);
  if (!more.length && only && view.colors?.[only]) lines.push(`  class ${id.get(label)} ${view.colors[only]}`);
}
const byState = new Map();
for (const [promise, label] of marks) {
  if (!id.has(label)) {
    console.error(`No chart state is labelled ${label}.`);
    process.exit(2);
  }
  byState.set(label, [...(byState.get(label) ?? []), promise]);
}
for (const [label, promises] of byState) {
  lines[lines.findIndex((line) => line === `  ${id.get(label)}: ${escape(label)}`)] = `  ${id.get(label)}: ${escape(label)} (breaks ${promises.join(", ")})`;
  lines.push(`  class ${id.get(label)} breaks`);
}
if (marks.length) lines.push("  classDef breaks fill:#ffecee,stroke:#e72e3b,stroke-width:2.5px,color:#cd2834");
fs.writeFileSync(outFile, lines.join("\n") + "\n");
console.log(`${states.size} model states and ${[...dot.matchAll(/ -> /g)].length} steps drawn as ${labels.length} chart states and ${arrows.size} arrows.`);
