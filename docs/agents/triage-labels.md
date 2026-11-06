# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to
the label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |
| (ours)                     | `parked`             | Set aside for now, not on the frontier   |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the
corresponding label string from this table.

The label is applied to the GitHub issue with `gh issue edit <n> --add-label "..."`. A legacy
ticket file records it on its `Status:` line. A ticket's type is a separate `wayfinder:<type>`
label ([issue-tracker.md](issue-tracker.md)). `wontfix` also closes the issue as not planned.

Edit the right-hand column if the vocabulary changes.
