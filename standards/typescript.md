# TypeScript defaults
- TypeScript strict mode; no `any`.
- pnpm, with the lockfile committed.
- ESLint and `tsc --noEmit` run in `just verify`.
- Tests next to the code; run with the repo's own runner (vitest or `node --test`).
- Real integration checks over mocks for anything that touches a database or an API.
- Effect v4 (`effect`, one version across every `@effect/*` package) for new code that runs, waits, retries or holds resources: services and Layers, `Schema.TaggedError` for errors, `Effect.fn("Name.op")` for functions. Old code stays as it is until a change touches it; Promise callers reach Effect code through `Effect.runPromise` at the module edge only. The Effect language service (`effect-language-service diagnostics --strict` on TypeScript 5, `@effect/tsgo` on TypeScript 7) runs with the type check.
