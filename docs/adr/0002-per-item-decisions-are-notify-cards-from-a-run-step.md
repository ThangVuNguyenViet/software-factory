# Per-item decisions are notify cards posted by a run step, not profile ask steps

Status: accepted (owner, grill round 1, 2026-11-21)

A decision with one question per item (each PR of a batch, each UI reference) is posted by a `run:` step that calls `runpane notify --ui options --questions`, up to four items a card, and blocks until the owner answers. A profile `ask` step is used only for a decision whose choices are known when the profile is written.

A profile `ask` has fixed choices in the YAML, so it cannot ask one question per PR. The batch decision used one typed reply parsed by regex instead, and an unreadable reply went round again. Waiting for Pane to allow dynamic questions in `ask` steps would block the work; it is recorded as a Pane gap. The typed-reply ask stays only as the fallback when `notify` returns `unavailable`.
