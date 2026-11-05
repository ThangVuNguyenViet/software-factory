# Hub plan: one Harness, one Superagent per project

Decided 2026-11-04. Only the personal Harness (3080) runs; ports 3082–3085 and the launchd supervisor are gone.

## Target layout (Workspaces list)

```
▾ <project>
   ◉ Superagent · <status>
      ● <worker> · <calls> · <last action> · <age>
```

One per project (paino, hackathon, nestle-vn, braise). Tapping the Superagent row opens that project's panel with the Workers board on top.

## Findings that shape it

- The plugin is one tenant per instance: one `stateDir`, one main Session (`masterId`), one repository. Ticket ids are hashes that include a timestamp, so they do not collide across projects; the main Session id derives from the state dir.
- `Runtime` extends a Cordis `Service` named `orchestrator` and registers `/orchestrator/api/*` itself, so several instances collide on name and route.
- `Setup` writes the GitHub login, git config and PATH shims into `process.env`. One process can hold only one project's account. Today all four repos use one account; that is not guaranteed.
- Slots: no seat on a workspace row. Session rows have `sidebar.session.row.leading` and `.hover`. The Superagent row is therefore the project's main Session, created in the project's own workspace.

## Phases

1. Server: `projects: [{ name, stateDir, workspacePath }]` in the plugin config (single `stateDir` still works). One `Runtime` per project, unique Service name per project, routes `/orchestrator/<project>/api/*`, plus `GET /orchestrator/projects`. Main Session created in `workspacePath`, titled "Superagent". Guard: refuse to start a project whose GitHub login differs from the first project's, with a clear message, until per-session environments exist.
2. Client: the panel reads the project from its route and prefixes every call. Superagent row status from `sidebar.session.row.leading`. Opening the row's session selects the panel for that project.
3. Workers nested under the Superagent row: place ticket directories inside the project workspace so DSH's tree grouping nests them. Spike first; if tree grouping does not nest them, fall back to the Workers board in the panel only.
4. Profile and launch: one profile with the four projects; manage.py starts one process; remove the per-project profiles after the move.
5. Verify in the browser from DOM text (the working model cannot read images), then annotated screenshots for the owner.

## Open limits

- One GitHub account for all projects until DSH's `bash` tool takes a per-session environment.
