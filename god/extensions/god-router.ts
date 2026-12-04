// GOD's front-desk router (ADR 0006). Worker mail, nudges and the owner's quick replies go to bin/dispatch with no model turn:
// the Pi `input` event returns "handled" (docs/research/orca-dispatcher-facts-261204.md, question a). Only what needs GOD's
// judgement (an ask, an escalation, the owner's own words) continues to the model.
import { spawnSync } from "node:child_process"
import { appendFileSync, mkdirSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"
import { route } from "../router/core.mjs"

const SF = process.env.SOFTWARE_FACTORY ?? join(homedir(), "Workspace/software-factory")
const STATE = process.env.DISPATCH_STATE ?? join(homedir(), ".orca/bots/god")

function run(args: string[], stdin: string) {
  const done = spawnSync(join(SF, "bin/dispatch"), ["--state", STATE, ...args], { input: stdin, encoding: "utf8" })
  return { code: done.status ?? 1, stdout: done.stdout ?? "" }
}

export default function (pi: any) {
  pi.on("input", async (event: { text: string }) => {
    const result = route(event.text, run)
    if (!result.handled) return { action: "continue" }
    // a handled mail leaves no model note: GOD answers "what happened" from this file
    mkdirSync(STATE, { recursive: true })
    appendFileSync(join(STATE, "router.log"), `${new Date().toISOString()} ${result.log}`)
    return { action: "handled" }
  })
}
