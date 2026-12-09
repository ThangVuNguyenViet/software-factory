# GOD's worker tools

What a build worker needs to run its critic and file its Should-Fix (carehub#1216 q1 A, sf#697): `review-gate.mjs`, `queue.mjs`,
`spawn-gate.sh`, `lib/`, `ops/` and the reviewer `templates/`. They lived only in the Mac's `~/.orca/bots/god`; this folder is now
their source. `bin/sf-install` (run by every tick on every machine in dispatcher.yaml) copies them byte for byte into
`~/.orca/bots/god/bin` (templates into `~/.orca/bots/god/templates`), keeps the mode, and never deletes a file only GOD's home has.

Change a tool here and merge it; the next tick installs it everywhere. An edit made in a GOD home is undone on the next tick: copy it
back first with `bin/sf-install --pull-worker-tools <checkout>` and commit it.
