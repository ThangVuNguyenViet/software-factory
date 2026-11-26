Draw what this change does behind the screens, for the owner, who reviews pictures and graphs, never code. You did not build it; you
have the builder's summary and the diff below. Your answer is the graphs.

The builder's summary: {summary}

{diff}

The report folder {report} holds diff.patch. Read the changed code, then choose the charts the change needs from archify's types
(~/.agents/skills/archify/SKILL.md, its Type router): `architecture` for a new module, script or service and how it connects; `sequence`
for a call to another service or API, with its replies; `erd` for tables or stored fields a migration adds or changes; `workflow` or
`dataflow` for a pipeline or the steps of a run; `lifecycle` for states and the moves between them; `class`, `tree`, `timeline` or
`waterfall` when one of those is the clearest picture. Draw as many as the change needs, and at least these, which code found in the
diff:

{needs}

Write each chart as archify's own JSON for its type: read the type's schema (~/.agents/skills/archify/schemas/<type>.schema.json) and
its example in the Type router before you write it, and run `node ~/.agents/skills/archify/bin/archify.mjs validate <type> <file>
--json` on it until it passes. Label everything in the owner's words, not code names; tag what this change adds or alters `changed`.

When the change touches states or transitions, also write a /statechart model (~/.agents/skills/statechart/SKILL.md): a TLA+ spec of
the states and moves the change touches, each rule the owner would agree to as an INVARIANT, its TLC config, and a view module whose
`state()` and `step()` give the owner's words. Code runs the check and puts its report, the shortest path to any broken rule, on the
page.

Answer with `graphs`: one JSON string of {"graphs": [{"type": "<archify type>", "title": "<the owner's words>", "candidate": {<archify
JSON>}}], "statechart": {"spec": "<TLA+>", "cfg": "<config>", "view": "<view module>"}}, leaving out `statechart` when no state changes.
