# GOD's memory wiki

`index.md` plus one page per topic (`<topic>.md`). It replaces the flat `MEMORY.md`, whose stale claims kept resurfacing. Tool: `libexec/god-wiki`.

- **Read** `index.md` first, then the pages it points to. Answer from the newest claim; a claim marked superseded is history.
- **Write history, not the present.** Every claim has a date. A claim about code cites the commit it was true at (`@abc1234`).
- **A change adds a new dated claim** and marks the old one superseded (`god-wiki add PAGE TEXT --supersedes eNN`). Nothing is deleted.
- **Ingest** goes into a page, never into MEMORY.md; the index is refreshed by the tool.

Entry line (one line each):

    - [e012] 2026-10-09: claim text {key: topic-key} {src: path} @abc1234 · superseded by e020 · supersedes e003

`{key}` names the fact a claim is about: two live claims with one key are a contradiction. `{src}` is a file the claim came from: a claim older than its source's last change is stale. A claim with no date reads `undated:`.

Commands: `migrate MEMORY.md` (keeps `MEMORY.md.pre-wiki`, every entry accounted for), `lint` (undated, superseded, contradiction, orphan, dangling, stale, malformed), `add`, `supersede`. The weekly lint worker is frozen by ADR 0046 (8 Dec 2026): no agent runs `lint` on a schedule.
