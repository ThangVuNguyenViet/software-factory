# Rubric: correctness against the spec

Score 0 to 5: does the merged diff do what the ticket or spec asked, no more and no less in behaviour?

- 5: every requirement in the spec is met and you can name where (`file:line`); edge cases the spec names are handled.
- 3: the main requirement is met; one named requirement is missing or only partly done.
- 0: the diff does not do what was asked, or does something else.

Read the spec and the PR diff, not the author's summary. One line of reason: the requirement you checked and what you saw. Failure tag when low: `wrong-behaviour`, `missed-requirement`.
