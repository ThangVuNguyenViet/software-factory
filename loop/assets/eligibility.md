# Answer the eligibility questions the decision model could not

The ticket loop's decision model (Fastino, through `{checkout}/loop/eligibility`) was unsure about these tickets or could not run, so it paused them for you: {pending}

For each one, read the ticket (`gh issue view <url> --comments` for an issue, the file for a legacy ticket) and decide one verdict:

- `ready`: the work is not built yet and nothing says it was replaced or dropped.
- `done`: the work is already built, merged or shipped. Look for a merged PR or commit that does it.
- `obsolete`: it was replaced, superseded, dropped or is no longer wanted.

`proposed` is the model's unsure guess, if it had one; check it, do not copy it. Answer each with:

    python3 {checkout}/loop/scripts/eligibility.py --answer '<key>' <verdict>

The key is the JSON key above. The answer is cached and resumes the paused run, so skill-run logs it as yours. A `done` or `obsolete` verdict only proposes to close the ticket in the owner's list; never close, relabel or edit a ticket here. Return `answered`: the keys you answered.
