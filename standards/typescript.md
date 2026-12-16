# TypeScript defaults
- TypeScript strict mode; no `any` without a comment saying why.
- pnpm, with the lockfile committed.
- ESLint and `tsc --noEmit` run in `just verify`.
- Tests next to the code; run with the repo's own runner (vitest or `node --test`).
- Real integration checks over mocks for anything that touches a database or an API.
