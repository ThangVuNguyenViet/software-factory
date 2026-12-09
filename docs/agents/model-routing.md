# Model routing

Which model a Pi agent runs on. Every model id is `anthropic/<model>`, served through the cliproxy on the Mac (`~/.pi/agent/models.json`, provider `anthropic`). The `claude-code/<model>` ids belong to the old Claude Code provider (legacy-ok: names the retired id); never write them in a brief, a script or a setting.

| Model | Work |
| --- | --- |
| Opus (`anthropic/claude-opus-5-5`), always at medium effort | design sessions, implementors, diagnosis, review (the reviewer is never Sonnet) |
| Sonnet (`anthropic/claude-sonnet-5-5`) | Pi's default model; the pi-subagents `researcher` and `scout`; research when Antigravity is blocked |
| Haiku (`anthropic/claude-haiku-5-5`) | GOD (owner, 8 Dec 2026: "GOD needs to be Haiku"); pure page reads |
| Fable (`anthropic/claude-fable-5-2`) | code-heavy animation only (`dispatcher.yaml` `roles.animation`) |
| Antigravity (`--agent antigravity --model gemini-4-hydrogen-high`) | research and scouting, on the Mac (owner, 6 Dec 2026) |

The pi-subagents roles are pinned in `~/.pi/agent/settings.json` `subagents.agentOverrides` (`reviewer` is Opus). Name the model when starting a worker (`orca orchestration worker-start --agent pi --model anthropic/<model>`) and say why in its brief.

## Measuring

`libexec/model-spend <start> <end>` reads Pi's session files and prints orchestrator and work spend, the coordination / work ratio (baseline 0.49, target 0.25), Claude spend by model and the Opus share. Orchestrator means an Orca bot (`~/.orca/bots/*`); everything else is work.
