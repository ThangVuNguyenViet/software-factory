# GOD gate pack

GOD's review loop and launch gates (item 68), moved out of GOD's bot home into a tested, versioned pack.

> **Advisory since 2026-12-03 (owner: "remove any kind of checks & restriction" for now).** Every gate below still runs and still finds its problems, but `queue.mjs`, `review-gate.mjs`, `item-needs-you.mjs`, `spec.mjs`, `assemble.mjs` and `check.mjs` print them as `ADVISORY (not blocked)` and carry on (exit 0, the verdict or card is recorded, an approval keeps the list as `advisories`). Still stopping a command: malformed arguments, a manifest or approval that is not JSON, a PR with no queued round to settle, a brief that is missing or empty, the resource gate (`spawn-gate.sh`) with the spawn rate limit, and the gate lock. "Refused" in the rules below describes what each gate did before; the code and tests are kept so a refusal can be switched back on.

- `skill/god-review-gates/` — the skill GOD and workers read: `SKILL.md`, `scripts/` (`spec`, `assemble`, `check`, `blocked`, `report`; read-only towards the gate state), `templates/`.
- `privileged/bin/` — installed separately and read-only: `queue.mjs` (launch gate, durable briefs, round counter, blockers), `review-gate.mjs` (the only approval and findings writer), `item-needs-you.mjs` (PR card gate), `spawn-gate.sh`. `privileged/lib` and `privileged/templates` are links in this repo only; `install.sh` copies them.
- `docs/trust-boundary.md` — who may run and write what, and what is not enforced yet.
- `docs/cutover.md` — GOD's cutover steps and rollback (GOD runs them after independent review).

Rules in code: two full review rounds, then only a re-verify of open Must-Fix ids; the cap is never approval; a card needs the approval of the live head from the last counted round; fixes go only to the recorded original implementor; reviewers are fresh Pi `claude-code/claude-opus-5-5` at medium and every new worker is Pi; a UI review needs the reviewer's `uiCheck` and a visual verdict (hierarchy, spacing, clipping, consistency, accessibility at three named widths), a fail being Must-Fix; briefs under `/tmp` or missing are refused at enqueue, and a brief lost later fails once with a blocker on its Item.

```sh
cd god && pnpm install --frozen-lockfile
pnpm exec tsc -p jsconfig.json        # typecheck the shipped code
node --test tests/*.test.mjs          # fake orca, gh and spawn gate; no live launches
```
