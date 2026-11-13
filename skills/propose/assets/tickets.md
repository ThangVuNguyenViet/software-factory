# Write the tickets

The owner approved the idea: {idea}
Explainer: {explainer_url}. Research: {research_file}. Flow promises: {flow}.
The map: {map}. Its frontier and body:

{frontier}

The owner's answers:

{answers}

Write `{folder}/tickets.yaml` for `bin/file-tickets` (its header in the software-factory repository shows the whole format):

```yaml
repo: <owner/name where the code lives; the map's notes say which repository code tickets go to>
map: <the map issue as owner/name#n, or leave it out when there is none>
tickets:
  - key: <short name>
    title: <what will be true when it is done, in plain words>
    type: task            # research, prototype, grilling or task
    blocked_by: [<keys of tickets above, or issue numbers>]
    body: |
      ## Why
      ## What changes
      ## Acceptance
      - [ ] ...
```

Cut the idea into tickets an agent can finish one at a time, each one shippable and reviewable on its own. Each body says why, what changes and how it is accepted. Link the approved explainer in the first ticket's body. Turn every ❓ assumption on the explainer that is still open into an open point on the ticket it touches. When the flow-promises check ran, give each promise it found broken its own ticket for the owner's decision on the fix, naming the path and its replay test; when it was skipped only because nobody answered the offer, add one `research` ticket that runs it. Set a ticket's `blocked_by` only when it cannot start before the other is done.

File nothing yourself: the next step files them, with the labels `ready-for-agent` and `wayfinder:<type>`, as sub-issues of the map, with their blockers.

Return JSON with `tickets`: the path of the tickets.yaml.
