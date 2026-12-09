# Model routing

Which model a Pi agent runs on. One rule: the cheapest model that does the task, and the next one up only on evidence.

| Model | Task class | Work |
| --- | --- | --- |
| haiku (`claude-haiku-4-5-20251001`) | `mechanical` | status checks, cleanup, relabel or comment, posting a card or page, moving files |
| sonnet (`claude-sonnet-5-5`) | `coding` (default when unsure) | coding and test-first implementation |
| opus (`claude-opus-5-5`) | `planning`, `architecture`, `risky-review`, `hard-debug` | planning, architecture, review of a risky diff, a failing step after one sonnet attempt |

Claude models have one name in Pi: `anthropic/<model>` (owner, 9 Dec 2026). `claude-code/` and `cliproxy/` were the same local proxy
under other names; `bin/sf-install` folds them into `anthropic` on every machine (`dispatcher/install.py`, `pi_provider_items`), and
`hooks/pi/one-anthropic.ts` resumes a chat saved on an old name on the same model under `anthropic/`.

**Claude goes only through the local proxy; never add Claude accounts to Pi itself** (owner, 9 Dec 2026). CLIProxyAPI on
127.0.0.1:8317 holds every Claude login and picks between them; it is the only Claude multilogin. Add an account with
`cliproxyapi -claude-login` on the Mac; the sync copies it to the VMs. A Claude login in Pi (`/login`, or a `/multilogin` account in
pi-multiprovider) wins over the proxy key and the proxy answers 401 Invalid API key (the Mac, 9 Dec 14:00 to 14:14). `pi/one-provider`
removes any such login on every machine (sf-install).

Never fable, unless the person asks for it in their own words: the launcher refuses it without `--person-said "<quote>"`.
Profile YAMLs pin their own models per step; leave those alone.

## Orchestrators

Pi's default model (`defaultModel` in `~/.pi/agent/settings.json`) is Sonnet. Pane starts an orchestrator with an empty
`launchCommand`, so it takes that default. A Session that needs Opus gets it by its own choice: set the Session's `launchCommand` to
`pi --model anthropic/claude-opus-5-5`. `pane/setup check` notes the effective default; `pane/setup install --pi-default-model`
sets it to Sonnet and keeps every other key.

## Workers

Start every worker with `libexec/worker-start start --task-class <class> --reason "<one line>" --name N --prompt P ...`. It builds
`runpane agents start --agent pi --tool-command "pi --model anthropic/<model>"` and writes one line to
`~/.dsh/state/worker-models.jsonl` (`SF_WORKER_MODELS_LEDGER` moves it): ts, session, todo, pane, panel, task_class, model, reason,
attempt, escalated_from. A launch without a reason is refused.

## Escalation

A worker that fails twice on its model (`worker-start failed --todo T-n --model M`) is rerun once on the next model up
(haiku, sonnet, opus). After that there is no further retry: `worker-start start` exits 3 and the worker reports blocked to the
orchestrator. Opus failing twice stops the same way. No silent loop.

## Measuring

`libexec/model-spend <start> <end>` reads Pi's session files and prints orchestrator and work spend, the coordination / work ratio
(baseline 0.49, target 0.25), Claude spend by model and the Opus share. Orchestrator means a Pane Session folder or an Orca bot
(`~/.orca/bots/*`); everything else is work.

`pane/setup`, `libexec/worker-start` and `libexec/model-report` were removed with Pane (027d64f). Until Orca has its own launcher,
the rubric above is applied by hand: name the model when starting a worker and say why in its brief.
