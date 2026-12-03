#!/usr/bin/env node
// Coverage helper for the review page. Plain node, no model call, never refuses (always exits 0).
//
//   node coverage.mjs --base <sha> --head <sha> [--repo <dir>] [--accounting coverage.json] [--out coverage.result.json]
//
// It lists every changed file and hunk (git diff -M -U0) and checks the author's accounting file
// against that list. It proves each hunk is ACCOUNTED FOR, not that the explanation is right.
//
// coverage.json (written by the page author, from the diff, never from memory):
//   { "entries": [
//       { "file": "src/a.ts", "lines": "10-40", "figure": "the lane toggle" },   // covered by a named figure
//       { "file": "src/b.ts",               "note":   "renames the prop, no behaviour change" }, // one plain line; no "lines" = whole file
//       { "file": "docs/*.md",              "mechanical": "generated" }          // rename, generated, lockfile, binary
//   ] }
// "file" is a path or a pattern with * ; "lines" ("10-40" or "12") is optional and matches the new or old side of a hunk.
// Binary files, lockfiles and pure renames are listed as mechanical on their own.
import { execFileSync } from "node:child_process"
import { readFileSync, writeFileSync, existsSync } from "node:fs"

const arg = (n, d) => { const i = process.argv.indexOf("--" + n); return i > 0 ? process.argv[i + 1] : d }
const base = arg("base"), head = arg("head")
const repo = arg("repo", process.cwd())
const accountingPath = arg("accounting", "coverage.json")
const outPath = arg("out", "coverage.result.json")
if (!base || !head) { console.error("usage: coverage.mjs --base <sha> --head <sha> [--repo dir] [--accounting coverage.json] [--out coverage.result.json]"); process.exit(0) }

const git = (...a) => execFileSync("git", ["-c", "core.quotepath=false", "-C", repo, ...a], { encoding: "utf8", maxBuffer: 1 << 28 })
const diff = git("diff", "-M", "-U0", "--no-color", "--no-ext-diff", `${base}...${head}`)

const LOCK = /(^|\/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|Cargo\.lock|pubspec\.lock|poetry\.lock|Gemfile\.lock|composer\.lock|go\.sum)$/
const range = (s, c) => [s, s + Math.max(Number(c ?? 1), 1) - 1]
const units = [] // { file, lines, kind: "hunk" | "file", why? }
let cur = null
const flush = () => {
  if (!cur) return
  if (cur.hunks.length) for (const h of cur.hunks) units.push({ file: cur.path, kind: "hunk", lines: h.label, ranges: h.ranges })
  else units.push({ file: cur.path, kind: "file", lines: "whole file", why: cur.binary ? "binary" : cur.renamed ? "pure rename" : cur.mode ? "mode change only" : "empty change" })
  cur = null
}
for (const line of diff.split("\n")) {
  let m
  if (line.startsWith("diff --git ")) {
    flush()
    m = /^diff --git a\/(.*) b\/(.*)$/.exec(line)
    cur = { path: m ? m[2] : line.slice(11), hunks: [], binary: false, renamed: false, mode: false }
  } else if (!cur) continue
  else if ((m = /^rename to (.*)$/.exec(line))) { cur.path = m[1]; cur.renamed = true }
  else if (/^Binary files /.test(line) || line === "GIT binary patch") cur.binary = true
  else if (/^(old|new) mode /.test(line)) cur.mode = true
  else if ((m = /^\+\+\+ b\/(.*)$/.exec(line))) cur.path = m[1]
  else if ((m = /^--- a\/(.*)$/.exec(line))) { if (!cur.path) cur.path = m[1] }
  else if ((m = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line))) {
    const o = range(+m[1], m[2]), n = range(+m[3], m[4])
    cur.hunks.push({ label: `${n[0]}-${n[1]}`, ranges: [o, n] })
  }
}
flush()

let entries = []
if (existsSync(accountingPath)) {
  try { entries = JSON.parse(readFileSync(accountingPath, "utf8")).entries ?? [] } catch (e) { console.error(`cannot read ${accountingPath}: ${e.message}`) }
} else console.error(`no accounting file at ${accountingPath}: every hunk will show as not covered`)

const glob = (p) => new RegExp("^" + p.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*") + "$")
const parsed = entries.map((e) => {
  let r = null
  if (e.lines != null) { const [a, b] = String(e.lines).split("-"); r = [+a, +(b ?? a)] }
  return { ...e, re: glob(e.file ?? ""), r, used: false }
})
const overlaps = (r, ranges) => ranges.some(([a, b]) => r[0] <= b && a <= r[1])

const covered = [], mechanical = [], notCovered = []
for (const u of units) {
  const auto = u.kind === "file" && u.why !== "empty change" ? u.why : LOCK.test(u.file) ? "lockfile" : null
  const hit = parsed.find((e) => e.re.test(u.file) && (e.r == null || u.kind === "file" || overlaps(e.r, u.ranges)))
  if (hit) {
    hit.used = true
    if (hit.mechanical) mechanical.push({ file: u.file, lines: u.lines, why: hit.mechanical === true ? "mechanical" : hit.mechanical })
    else covered.push({ file: u.file, lines: u.lines, by: hit.figure ? { figure: hit.figure } : { note: hit.note ?? "" } })
  } else if (auto) mechanical.push({ file: u.file, lines: u.lines, why: auto })
  else notCovered.push({ file: u.file, lines: u.lines })
}

const total = units.length
const result = {
  base, head,
  counts: { total, covered: covered.length, mechanical: mechanical.length, notCovered: notCovered.length, accountedFor: covered.length + mechanical.length, files: new Set(units.map((u) => u.file)).size },
  covered, mechanical, notCovered,
  unusedEntries: parsed.filter((e) => !e.used).map(({ file, lines, figure, note, mechanical: mc }) => ({ file, lines, figure, note, mechanical: mc })),
  note: "A hunk or hunkless file counts as one unit. This proves each unit is accounted for, not that the explanation is right.",
}
writeFileSync(outPath, JSON.stringify(result, null, 2) + "\n")
console.log(`${result.counts.accountedFor} of ${total} hunks accounted for (${covered.length} covered, ${mechanical.length} mechanical), ${notCovered.length} not covered, in ${result.counts.files} files`)
if (mechanical.length) console.log("mechanical:\n" + mechanical.map((m) => `  ${m.file}  ${m.lines}  (${m.why})`).join("\n"))
console.log(notCovered.length ? "not covered:\n" + notCovered.map((n) => `  ${n.file}  ${n.lines}`).join("\n") : "not covered: none")
if (result.unusedEntries.length) console.log("accounting entries that match no hunk:\n" + result.unusedEntries.map((e) => `  ${e.file} ${e.lines ?? ""}`).join("\n"))
console.log(`wrote ${outPath}`)
