import "./styles.css"
import * as React from "react"
import { createRoot } from "react-dom/client"
import { GraphFlow } from "@/registry/default/graph-flow/graph-flow"
import { Step, Steps } from "@/registry/default/steps/steps"
import { GraphCompare } from "@/registry/default/graph-compare/graph-compare"
import { GraphCheck } from "@/registry/default/graph-check/graph-check"
import { GraphDiff } from "@/registry/default/graph-diff/graph-diff"
import { GraphStat } from "@/registry/default/graph-stat/graph-stat"
// diffdata.json: { "stat": git diff --stat, "diff": key hunks }, written by the author before the build.
import data from "./diffdata.json"
// coverage.result.json: written by assets/coverage.mjs from the same base and head.
import coverage from "./coverage.result.json"

const PR = 1060
const REPO = "ThangVuNguyenViet/hackathon"
const BRANCH = "ThangVuNguyenViet/715-order-note-staff-task"
const CODE_HEAD = "2ee6f8062"
const MAIN = "97b2d8f90"
const MERGE = `gh pr merge ${PR} -R ${REPO} --squash --delete-branch`

function Section({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <section id={id} className="mt-12">
      <h2 className="mb-5 font-mono text-[11px] font-medium tracking-[0.14em] text-[var(--muted-fg)] uppercase">{label}</h2>
      {children}
    </section>
  )
}

function Copy({ text }: { text: string }) {
  const [done, setDone] = React.useState(false)
  return (
    <button
      type="button"
      onClick={() => { void navigator.clipboard?.writeText(text); setDone(true); setTimeout(() => setDone(false), 1400) }}
      className="shrink-0 cursor-pointer rounded border border-[var(--border)] px-2 py-1 font-mono text-[11px] text-[var(--muted-fg)] hover:border-[var(--accent)] hover:text-[var(--accent)]"
    >
      {done ? "copied" : "copy"}
    </button>
  )
}

/** The three ways a note ends, side by side; one is chosen at a time on narrow screens. */
function FlowLanes() {
  const lanes = [
    { key: "before", title: "BEFORE", caption: "main today: a note the marketplace did not keep goes to staff as a question.",
      rows: [{ nodes: [{ label: "not saved" }, { label: "ask_staff", tone: "accent" as const }, { label: "needs staff" }, { label: "30 min wait", tone: "muted" as const }, { label: "bot turn" }] }] },
    { key: "after", title: "AFTER", caption: "this PR, Store task tool on: a task with the note as the text staff enter. The bot keeps the chat.",
      rows: [{ nodes: [{ label: "not saved" }, { label: "staff task", tone: "accent" as const }, { label: "staff add note" }, { label: "order read", tone: "accent" as const }, { label: "done" }] }] },
    { key: "same", title: "UNCHANGED", caption: "a saved note, the task tool off, and a retried turn behave as on main.",
      rows: [
        { nodes: [{ label: "note saved" }, { label: "on the order" }, { label: "nothing for staff", tone: "muted" as const }] },
        { nodes: [{ label: "tool off" }, { label: "ask_staff question" }, { label: "as before", tone: "muted" as const }] },
        { nodes: [{ label: "retried turn" }, { label: "claim found" }, { label: "no second task", tone: "muted" as const }] },
      ] },
  ]
  const [pick, setPick] = React.useState<"before" | "after" | "same">("all" as never)
  return (
    <div>
      <div className="mb-4 inline-flex rounded-md border border-[var(--border)] p-0.5 font-mono text-xs" role="tablist">
        {lanes.map((lane) => (
          <button key={lane.key} role="tab" aria-selected={pick === lane.key} type="button" onClick={() => setPick(lane.key as typeof pick)}
            className={"cursor-pointer rounded px-3 py-1.5 " + (pick === lane.key ? "bg-[var(--accent)] text-[var(--bg)]" : "text-[var(--muted-fg)] hover:text-[var(--fg)]")}>
            {lane.title.toLowerCase()}
          </button>
        ))}
        <button type="button" onClick={() => setPick("all" as never)} className={"cursor-pointer rounded px-3 py-1.5 " + ((pick as string) === "all" ? "bg-[var(--accent)] text-[var(--bg)]" : "text-[var(--muted-fg)] hover:text-[var(--fg)]")}>all three</button>
      </div>
      <div className="flex flex-col gap-8">
        {lanes.filter((lane) => (pick as string) === "all" || lane.key === pick).map((lane) => (
          <figure key={lane.key} className="m-0">
            <GraphFlow title={lane.title} rows={lane.rows} />
            <figcaption className="mt-3 text-[13px] text-[var(--muted-fg)]">{lane.caption}</figcaption>
          </figure>
        ))}
      </div>
    </div>
  )
}

function DiffLines({ text }: { text: string }) {
  return (
    <pre className="m-0 overflow-auto rounded-md border border-[var(--border)] bg-[var(--muted)] p-4 font-mono text-[12px] leading-[1.5]">
      {text.split("\n").map((line, index) => {
        const kind = line.startsWith("diff --git") ? "diff-file" : line.startsWith("@@") ? "diff-hunk"
          : line.startsWith("+") && !line.startsWith("+++") ? "diff-add" : line.startsWith("-") && !line.startsWith("---") ? "diff-del" : ""
        return <div key={index} className={kind}>{line || " "}</div>
      })}
    </pre>
  )
}

function App() {
  return (
    <main className="rv mx-auto max-w-[880px] px-6 py-10 font-sans text-[15px] leading-relaxed text-[var(--fg)]">
      <header>
        <p className="m-0 font-mono text-xs text-[var(--muted-fg)]">
          <a className="text-[var(--accent)] no-underline hover:underline" href={`https://github.com/${REPO}/pull/${PR}`}>{REPO}#{PR}</a>
          {" · "}{BRANCH}{" · code head "}<span className="text-[var(--fg)]">{CODE_HEAD}</span>{" on main "}{MAIN}{" · #715 slice T3, #771"}
        </p>
        <h1 className="mt-3 mb-3 text-[26px] leading-tight font-semibold tracking-tight">
          A note the marketplace did not keep becomes a staff task, and the order read closes it
        </h1>
        <p className="m-0 max-w-[68ch] text-[var(--muted-fg)]">
          When <code className="font-mono text-[13px] text-[var(--fg)]">add_order_note</code> cannot save a note, staff now get a task instead of a question. A saved note is unchanged.
        </p>
        <div className="mt-5 flex items-center gap-3 rounded-md border border-[var(--border)] bg-[var(--muted)] px-3 py-2">
          <code className="min-w-0 flex-1 overflow-x-auto font-mono text-[12.5px] whitespace-nowrap">{MERGE}</code>
          <Copy text={MERGE} />
        </div>
      </header>

      <Section id="flow" label="What changes · pick a lane">
        <FlowLanes />
      </Section>

      <Section id="read-back" label="How the task closes">
        <Steps title="READ BACK">
          <Step title="The fallback assigns one task" state="done">
            The note is the text staff enter, the connector's code is why the bot could not. The model is told assigned_to_staff and promises nothing.
          </Step>
          <Step title="Its timers start in DBOS" state="done">
            A reminder 2 h before due, then due. The row stays the record.
          </Step>
          <Step title="A later order read checks it" state="now">
            On a bot turn or when staff open the order panel. Note on the order: done by read_back. Cancelled, or shipped past its ship-by: can't do by system, with no staff reply asked. Anything else: stays open for staff.
          </Step>
          <Step title="Closing ends the timers" state="next">
            A done close also sends the silent Đã xử lý push.
          </Step>
        </Steps>
        <div className="mt-8">
          <GraphCompare
            title="EVERY OUTCOME"
            columns={["before", "after"]}
            rows={[
              { label: "saved on the order", values: ["saved", "saved"] },
              { label: "cannot_write", values: ["question", "task"] },
              { label: "failed / not read back", values: ["question", "task"] },
              { label: "task tool off", values: ["question", "question"] },
              { label: "retried turn", values: ["nothing", "nothing"] },
              { label: "task refused (3 open)", values: ["–", "question note"] },
            ]}
          />
        </div>
      </Section>

      <Section id="checks" label="Checks · run on this Mac at 2ee6f8062">
        <GraphStat
          title="SUITE"
          items={[
            { value: "1639/1639", label: "tests pass", accent: true },
            { value: "171/171", label: "files" },
            { value: "10", label: "new cases, red first" },
          ]}
        />
        <div className="mt-8">
          <GraphCheck
            title="CHECKS"
            items={[
              { label: "pnpm test, services/carehub-inbox", done: true, note: "171 files, 1639 tests" },
              { label: "new tests failed before the code", done: true, note: "read-back, fallback, wiring" },
              { label: "tsc --noEmit", done: true, note: "2 errors, both test/recommendations.test.ts; none in files this PR touches" },
              { label: "eslint ratchet", done: true, note: "50 findings, all test/recommendations.test.ts; none in files this PR touches" },
              { label: "VI/EN screenshots", done: false, note: "no UI change in this slice" },
            ]}
          />
        </div>
      </Section>

      <Section id="reuse" label="Built on top of · reuse">
        <p className="m-0 mb-6 max-w-[68ch]">
          Extends <code className="font-mono text-[13px]">order-notes/action.ts</code> (claim, limit and kill switch kept),
          and uses T1's <code className="font-mono text-[13px]">StaffTasks.close</code> and timer, and T5's done push. The 6 modified src files keep 2,875 of 2,885 lines.
        </p>
        <GraphDiff
          title="FILES"
          rows={[
            { label: "order-notes/action.ts", value: "+32 −5", sign: "keep" },
            { label: "order-notes/live.ts", value: "+3 −1", sign: "keep" },
            { label: "staff-task-read-back.ts", value: "+50", sign: "add" },
            { label: "channel · app · main · routes", value: "+25 −4", sign: "keep" },
            { label: "CONTEXT.md", value: "+1 −1", sign: "keep" },
            { label: "tests, 4 files", value: "+153", sign: "add" },
          ]}
          footer={{ label: "12 files", value: "+264 −11" }}
        />
      </Section>

      <Section id="coverage" label="Coverage">
        {/* coverage.result.json from assets/coverage.mjs, built from the diff: base...head */}
        <GraphStat
          title="HUNKS"
          items={[
            { value: `${coverage.counts.accountedFor} of ${coverage.counts.total}`, label: "hunks accounted for", accent: true },
            { value: coverage.counts.covered, label: "covered by a figure or note" },
            { value: coverage.counts.mechanical, label: "mechanical: rename, generated, lockfile, binary" },
            { value: coverage.counts.notCovered, label: "not covered" },
          ]}
        />
        <p className="mt-4 mb-0 font-mono text-[13px] text-[var(--muted-fg)]">
          not covered: {coverage.notCovered.length ? coverage.notCovered.map((n: { file: string; lines: string }) => `${n.file} ${n.lines}`).join(" · ") : "none"}
        </p>
        <p className="mt-3 mb-0 text-[13px] text-[var(--muted-fg)]">Not in this PR: T6 (#774), and closing tasks from order events, since CareHub has no order webhook yet.</p>
      </Section>

      <Section id="diff" label="Diff">
        <details className="rounded-md border border-[var(--border)] px-4 py-3">
          <summary className="cursor-pointer font-mono text-sm">Diff (12 files, +264 −11) · stat and src</summary>
          <div className="mt-4 flex flex-col gap-4">
            <DiffLines text={data.stat} />
            <DiffLines text={data.diff} />
          </div>
        </details>
      </Section>
    </main>
  )
}

createRoot(document.getElementById("root")!).render(<App />)
