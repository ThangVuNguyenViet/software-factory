# review-manifest.json (v1)

The reviewer writes it. `bin/review-gate.mjs verify --manifest <path>` checks it and records the verdict (warnings only).
Relative `path`s resolve from the manifest's directory.

```json
{
  "version": 1,
  "repo": "Braise-Lab/nestle-vn",
  "pr": "Braise-Lab/nestle-vn#323",
  "base": "<40-char base sha the reviewer diffed against>",
  "head": "<40-char frozen head sha>",
  "reviewer": { "dispatch": "ctx_<reviewer>", "model": "claude-code/claude-opus-5-5" },
  "verdict": "approve | must-fix",
  "mustFix": [{ "where": "path:line", "what": "...", "seen": "command or screenshot" }],
  "shouldFix": [{ "where": "path:line", "what": "...", "priority": "P0 | P1 | P2 | P3" }],
  "claims": [{ "claim": "...", "verified": true, "how": "..." }],
  "checks": [{ "command": "pnpm test", "outcome": "pass 120/120", "alsoOnBase": false }],
  "ui": {
    "scenarios": [{
      "id": "s1", "name": "Batch review desk, empty state",
      "viewport": { "width": 1440, "height": 900 },
      "before": { "path": "evidence/s1-before.png", "sha256": "<hex>", "commit": "<base sha>" },
      "after":  { "path": "evidence/s1-after.png",  "sha256": "<hex>", "commit": "<head sha>" }
    }],
    "flowGraph": {
      "path": "evidence/flow.md", "sha256": "<hex>", "commit": "<head sha>",
      "entry": ["Today tab"], "states": ["empty", "loading", "list", "error"], "exits": ["Approve", "Back"]
    },
    "golden": { "status": "covered | added | missing | not-applicable", "files": [] },
    "attestation": { "reviewerDispatch": "ctx_<reviewer>", "inspected": ["s1", "flow"] }
  }
}
```

Omit `ui` (or set `"ui": false`) only for PRs with no UI change.

What `verify` warns about (it refuses nothing, owner 2026-12-03): wrong version; repo/PR mismatch; head or base not the live PR's; no reviewer queued by GOD for
that PR and head; reviewer dispatch not the queued one, or not finished;
approve with Must-Fix items or must-fix without any; no checks. For UI: no scenarios; a scenario without name or
viewport; a missing before/after/flow file; a sha256 that does not match; a before not captured at base or an after
or flow not captured at head; a flow graph without entry, states or exits; no golden status, or approve with
goldens missing; no attestation, an attestation not signed by the reviewer dispatch, or one that does not cover
every scenario and the flow.

The checker proves provenance and completeness. It cannot prove a person or model looked at the images.
