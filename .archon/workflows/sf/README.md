# sf-ticket on Archon (trial, sf#414, T-43)

`sf-ticket/sf-ticket.yaml` is `pane/profiles/sf-ticket.profile.yaml` as an [Archon](https://github.com/coleam00/Archon) workflow, for a
one-day trial of Archon as the runner Pane's removed Profiles engine was. The profile is unchanged; nothing else reads this folder.

## Run it

```bash
# Archon from source (bun at /opt/homebrew/bin/bun): git clone https://github.com/coleam00/Archon ~/tools/archon && cd ~/tools/archon && bun install
# ~/tools/bin/archon is `DO_NOT_TRACK=1 exec bun ~/tools/archon/packages/cli/src/cli.ts "$@"`
archon validate workflows sf-ticket
archon workflow test sf-ticket                     # the old profile's sample runs, as stub fixtures, no tokens
.archon/workflows/sf/bin/run-sf-ticket --branch archon/sf-415 "ThangVuNguyenViet/software-factory#415"
archon workflow runs                               # then: archon workflow respond <run> <option> [text] at each ask
archon workflow resume <run>                       # after a crash or a kill
```

The run works in its own Archon worktree (`~/.archon/workspaces/<owner>/<repo>/worktrees/<branch>`) and its scratch goes in
`.pane/scratch/archon-runs/<run id>/` of the Pane it was started from (`runpane panels open --file` opens only files there).

## How the profile maps

| Profile | Archon |
| --- | --- |
| `run:` step, outcomes by exit code | `bash:` node calling `bin/step <sf-step name> <first> <second>`: the same `pane/steps/sf-step`, printing `{"outcome": ...}` |
| agent step reporting an outcome | Pi `prompt:` node with `output_format` `{outcome: enum, summary}` (implementer and qa-lead on Sonnet 5.5, code-reviewer on Opus 5.5) |
| `outcomes:` edges | `when:` on `$node.output.outcome`; every join after branches is `bin/route`, since a `when:` that reads a skipped node fails |
| preflight red → implement, `loopLimit` | `loop_group` `build` (route → implement → preflight → verdict → unblock), `max_iterations: 6` |
| `ask:` steps | `wait: attention` with `form: select` (answered with `archon workflow respond`) |
| `runpane profiles runs` (sf-step reads its run) | `bin/runpane-shim`: the run built from `$ARGUMENTS`, `$WORKFLOW_ID` and `$NODE_OUTCOMES_FILE` |
| `ship` (merge) | holds: `sf-step merge` runs only with `SF_ARCHON_ALLOW_MERGE=1` |
| `new-run` (`sf-step changes`) | `bin/new-run`: prints the next round's `archon workflow run`; starts it only with `SF_ARCHON_AUTO_NEXT=1` |

Pi through Archon on the Claude plan (`claude-code/<model>`) needs a `systemPrompt` on every agent node: with Pi's default system prompt
Anthropic answers "Third-party apps now draw from your extra usage".
