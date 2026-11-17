# Brief lines never drift from the build: how others trace requirements (16 Nov 2026)

For the map [sf#203](https://github.com/ThangVuNguyenViet/software-factory/issues/203) and its tickets
[sf#204](https://github.com/ThangVuNguyenViet/software-factory/issues/204) (brief ledger),
[sf#205](https://github.com/ThangVuNguyenViet/software-factory/issues/205) (start gate `Covers:`) and
[sf#206](https://github.com/ThangVuNguyenViet/software-factory/issues/206) (coverage on the review page, STUBs and gaps need tickets).
The cause is the retro on the Nestlé brief drift (https://claude.ai/artifact/LviyFQBM7YKNSQw6SF7Ay8): of the 62 lines in the five focus
briefs, 7 were built. Lines nobody ticketed vanished, a ticket's acceptance tested the technology instead of the brief, and a PR that
said "not yet written by the model" merged with no ticket for the gap.

## What others do

| Tool | How a requirement is kept | How coverage is proved | What we take | What we leave |
| --- | --- | --- | --- | --- |
| Doorstop (open source, Python) | One YAML file per requirement in git, with a stable UID (`REQ001`) and links to parents | `doorstop` fails when a link is broken or an item changed after its children were reviewed (the "suspect link" fingerprint) | Requirements as files in the repo with stable ids; a changed line is suspect until someone re-reviews what covers it | One file per line (too many files); its own publishing tool |
| OpenFastTrace (open source, Java) | Specification items in Markdown with ids like `req~brief-line~1` | Tags in code and tests (`[impl->req~brief-line~1]`); `oft trace` reports every item not covered and fails | Coverage proved by scanning the code for tags, so a stub is declared where it lives (our `STUB(SALES-1.L09)`) | Its version-numbered ids and coverage types; Java |
| Sphinx-needs (open source) | `.. req::` directives in docs, with `:links:` | `needtable` and `needflow` show coverage; filters fail on open items | A coverage table next to the thing being reviewed | Sphinx as the only place requirements live |
| Jama Connect, Polarion, IBM DOORS (commercial) | A requirements database; each line has a status and owner | Trace matrices from requirement to test; suspect flags when a parent changes | The matrix idea: one row per brief line with status built, part, not; a change to the line resets it | A separate database and UI the owner must learn (we keep JSON in the repo) |
| Jira with Xray or Zephyr (commercial) | Requirement issues linked to tests | Requirement coverage report: covered, not covered, failing | The status words and the per-requirement count on the review | Ticket-only storage: a line that never became a ticket is invisible, which is the failure we had |

The shared pattern: every requirement line has a stable id stored next to the code, a change to the line marks what covered it as
suspect, and coverage is computed by a script from links in tickets, code and tests, never written by hand.

## What we build

- `bin/brief-ledger` keeps `requirements/<case>.json` in the client's repository: one row per brief line (`SALES-1.L03`), quoted word
  for word from the saved brief, with status built, part, not or parked, its tickets and, for parked, the owner's decision with a link.
  `diff` compares the live brief with the saved copy (Doorstop's suspect link): a changed line goes back to `not`. `handoff` pulls every
  message a person wrote from Claude Code, Pi and AO transcripts, so no harness move drops an ask.
- The start gate reads a `Covers:` line on a use-case ticket (sf#205), so acceptance quotes the brief.
- The review page shows the case's coverage and every `STUB(<row>)` in the head, and a stated gap needs a ticket (sf#206), like
  OpenFastTrace's tags in code.

Invented here, because nothing above fits: the handoff extraction across agent harnesses. No tool we found reads agent transcripts.
