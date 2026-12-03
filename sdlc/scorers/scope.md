# Rubric: scope kept

Score 0 to 5: does the diff stay inside the task?

- 5: every changed file serves the spec; nothing unrelated, no drive-by refactor, no new abstraction without a use.
- 3: one unrelated file or a small drive-by change.
- 0: broad rewrite, files the task never named, or a change to something the spec said not to touch.

Compare the changed files with the spec. One line: the file that is out of scope, or "all files serve the spec". Failure tag when low: `scope-creep`.
