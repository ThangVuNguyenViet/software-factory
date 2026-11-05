Status: wontfix
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# The Ticket Loop Is Drawn As A Statechart From Its YAML

Moved to [issue #4](https://github.com/ThangVuNguyenViet/software-factory/issues/4).

## Why

Owner, 2026-11-05 ("agree"), from `/mnt/project-files/research/review-artifact-vs-markdown-2026-11-05.md`. The owner asked about pstack's state graph. The pstack pack (github.com/michael-denyer/pstack-claude) has a `statechart` skill that draws a Mermaid statechart from a TLA+ model or a hand-written chart, labelling each state by what the reader can observe. We reuse its output (a Mermaid `stateDiagram-v2`) and its labelling rule, without TLA+: `loop.yaml` already lists every event and step, so a script can draw it and the picture can never drift from the rule.

## What changes

- A script (`.claude/skills/ticket-loop/scripts/statechart.py`) reads `loop.yaml` and prints a Mermaid `stateDiagram-v2`: each event, its `run` steps in order, the `agent` tasks with their `when:` as transition labels, and `then:` hand-offs (start goes to ship-review). States are named by what the owner sees (for example "Ticket queued", "Review page waiting for you"), taken from the YAML comments or a small label map in the YAML itself.
- `needs-review.md` (or the loop README) embeds the generated chart; a test fails when the embedded chart differs from the script's output.

## Acceptance

- [ ] A test generates the chart from `loop.yaml` and compares it with the committed one.
- [ ] The chart renders in a Markdown view (visual review shows it).
