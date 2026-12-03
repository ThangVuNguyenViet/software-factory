# review-manifest.json (v2)

The reviewer writes it. The privileged `review-gate.mjs verify --manifest <path>` checks it fail-closed.
Relative `path`s resolve from the manifest's directory.

```json
{
  "version": 2,
  "repo": "Braise-Lab/nestle-vn",
  "pr": "Braise-Lab/nestle-vn#323",
  "base": "<40-char base sha the reviewer diffed against>",
  "head": "<40-char frozen head sha>",
  "round": 2,
  "kind": "full | reverify",
  "reviewer": { "dispatch": "ctx_<reviewer>", "model": "claude-code/claude-opus-5-5" },
  "verdict": "approve | must-fix",
  "mustFix": [{ "id": "MF1", "where": "path:line", "what": "...", "seen": "command or screenshot", "visual": "clipping (only for a visual fail)" }],
  "shouldFix": [{ "where": "path:line", "what": "...", "priority": "P0 | P1 | P2 | P3" }],
  "reverify": [{ "id": "MF1", "result": "fixed | not-fixed", "seen": "..." }],
  "claims": [{ "claim": "...", "verified": true, "how": "..." }],
  "checks": [{ "command": "pnpm test", "outcome": "pass 120/120", "alsoOnBase": false }],
  "uiCheck": { "derived": "yes | no (copy from the spec)", "reviewer": "yes | no", "why": "what in the diff a person sees, or why nothing" },
  "designCheck": { "reviewer": "yes | no", "why": "which service, API, data model, queue, workflow or dataflow the diff changes, or why none (advice: not checked by verify)" },
  "design": { "diagrams": [{ "kind": "system | workflow | dataflow", "which": "before | after", "path": "evidence/flow-after.svg", "sha256": "<hex>", "commit": "<base or head sha>" }] },
  "ui": {
    "scenarios": [{
      "id": "desk-phone", "name": "Review desk, phone",
      "viewport": { "width": 390, "height": 844 },
      "before": { "path": "evidence/desk-phone-before.png", "sha256": "<hex>", "commit": "<base sha>" },
      "after":  { "path": "evidence/desk-phone-after.png",  "sha256": "<hex>", "commit": "<head sha>" }
    }],
    "flowGraph": {
      "path": "evidence/flow.svg", "sha256": "<hex>", "commit": "<head sha>",
      "entry": ["Today tab"], "states": ["empty", "loading", "list", "error"], "exits": ["Approve", "Back"]
    },
    "golden": { "status": "covered | added | missing | not-applicable", "files": [] },
    "visual": {
      "widths": [{ "name": "phone", "width": 390 }, { "name": "tablet", "width": 834 }, { "name": "desktop", "width": 1440 }],
      "hierarchy":     { "result": "pass | fail", "note": "what you checked" },
      "spacing":       { "result": "pass | fail", "note": "..." },
      "clipping":      { "result": "pass | fail", "note": "..." },
      "consistency":   { "result": "pass | fail", "note": "..." },
      "accessibility": { "result": "pass | fail", "note": "..." }
    },
    "attestation": { "reviewerDispatch": "ctx_<reviewer>", "inspected": ["desk-phone", "flow"] }
  }
}
```

- `round` and `kind` are the spec's. A `reverify` round reports every Must-Fix id the spec lists in `reverify`; a `not-fixed` one is listed again in `mustFix` with the same id.
- `designCheck` and `design` are advice: `verify` does not check them. A design Must-Fix is a `mustFix` item with `"design": "<what>"` and the same `path:line` rule. The review page reuses `design.diagrams`.
- `uiCheck` is required on every review. Omit `ui` only when `uiCheck.reviewer` is `no`.
- Every `visual.widths[].width` must be the viewport width of at least one scenario. A `fail` needs verdict `must-fix` and a Must-Fix item with `"visual": "<criterion>"`.
- `shouldFix` never reopens review. Its items appear on the artifact and are filed with their priority after the owner's Merge.

What `verify` refuses: wrong version; repo/PR mismatch; head or base not the live PR's; no queued round for that PR and head, a round or kind that differs; a reviewer dispatch that is not the queued one, is the implementor, or reviewed an earlier round; Orca's record of the reviewer not `pi` + `claude-code/claude-opus-5-5` + `medium`, a reused terminal, the implementor's worktree, or not finished; a Pi session that answered with another model; approve with Must-Fix items or must-fix without any; Must-Fix items without id, where, what or seen; Should-Fix without a priority; no checks; a missing or inconsistent `uiCheck`; for UI, every evidence, flow, golden, attestation and visual verdict rule above.

The checker proves provenance and completeness. It cannot prove a person or model looked at the images.
