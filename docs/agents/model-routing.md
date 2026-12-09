# Model routing

Which model a Pi agent runs on. Every model id is `anthropic/<model>`, served through the cliproxy on the Mac (`~/.pi/agent/models.json`, provider `anthropic`). The `claude-code/<model>` ids belong to the old Claude Code provider (legacy-ok: names the retired id); never write them in a brief, a script or a setting.

| Model | Work |
| --- | --- |
| Opus (`anthropic/claude-opus-5-5`), always at medium effort | design sessions, implementors, diagnosis, review (the reviewer is never Sonnet) |
| Sonnet (`anthropic/claude-sonnet-5-5`) | Pi's default model; the pi-subagents `researcher` and `scout`; research when Antigravity is blocked |
| Haiku (`anthropic/claude-haiku-5-5`) | GOD (owner, 8 Dec 2026: "GOD needs to be Haiku"); pure page reads |
| Fable (`anthropic/claude-fable-5-2`) | code-heavy animation only (`dispatcher.yaml` `roles.animation`) |
| Antigravity (`--agent antigravity --model gemini-4-hydrogen-high`) | research and scouting, on the Mac (owner, 6 Dec 2026) |

Claude models have one name in Pi: `anthropic/<model>` (owner, 9 Dec 2026). `claude-code/` and `cliproxy/` were the same local proxy
under other names; `bin/sf-install` folds them into `anthropic` on every machine (`dispatcher/install.py`, `pi_provider_items`), and
`hooks/pi/one-anthropic.ts` resumes a chat saved on an old name on the same model under `anthropic/`.

**Claude goes only through the local proxy; never add Claude accounts to Pi itself** (owner, 9 Dec 2026). CLIProxyAPI on
127.0.0.1:8317 holds every Claude login and picks between them; it is the only Claude multilogin. Add an account with
`cliproxyapi -claude-login` on the Mac; the sync copies it to the VMs. A Claude login in Pi (`/login`, or a `/multilogin` account in
pi-multiprovider) wins over the proxy key and the proxy answers 401 Invalid API key (the Mac, 9 Dec 14:00 to 14:14). `pi/one-provider`
removes any such login on every machine (sf-install).

The pi-subagents roles are pinned in `~/.pi/agent/settings.json` `subagents.agentOverrides` (`reviewer` is Opus). Name the model when starting a worker (`orca orchestration worker-start --agent pi --model anthropic/<model>`) and say why in its brief.

## Measuring

`libexec/model-spend <start> <end>` reads Pi's session files and prints orchestrator and work spend, the coordination / work ratio (baseline 0.49, target 0.25), Claude spend by model and the Opus share. Orchestrator means an Orca bot (`~/.orca/bots/*`); everything else is work.
