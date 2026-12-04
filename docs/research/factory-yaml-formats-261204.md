# Formats for a declarative software factory: Warp Factories, BAML, GitHub Agentic Workflows, Symphony

Date: 2026-12-04, for software-factory#598. Warp Factories is in `docs/research/warp-factories.md` (read it first; not repeated here). Facts carry a source link; **Inference** marks our reading.

## BAML (BoundaryML)
- BAML v0 is a DSL for typed LLM functions: `class` output types, `function X(args) -> Type { client ...; prompt #"..."# }`, compiled into a `baml_client` for Python, TypeScript, Go and others, with tolerant JSON parsing, retries and built-in tests ([what is BAML](https://docs.boundaryml.com/guide/introduction/what-is-baml.md)).
- The docs site now calls v0 the legacy DSL; v1 is a separate general programming language in public beta ([same page](https://docs.boundaryml.com/guide/introduction/what-is-baml.md), [repo README](https://github.com/BoundaryML/baml)).
- **Inference:** BAML types the return value of one model call. Our stage outputs are artifacts in git and GitHub (a PR, a review page, a design doc, a label), checked by code after a long agent session, not parsed from a single completion. BAML fits a small judgement call (the critic's big/small decision, a scorer verdict), not the stage graph. A second toolchain and a legacy-or-beta choice buy little for the factory file itself.

## GitHub Agentic Workflows (gh-aw)
- A workflow is Markdown with YAML frontmatter (triggers, permissions, tools, engine, `safe-outputs`); `gh aw compile` validates it and generates the `.lock.yml` Actions workflow ([README](https://github.com/github/gh-aw), [reference](https://raw.githubusercontent.com/github/gh-aw/main/.github/aw/github-agentic-workflows.md)).
- Engines include Copilot, Claude Code, Codex, Gemini and Pi. The agent job is read-only and sandboxed; every GitHub write (comment, PR, label) goes through a `safe-outputs` job with scoped permissions and validation ([README](https://github.com/github/gh-aw)).
- **Inference:** the steal is `safe-outputs`: the stage declares which writes it may make and a separate deterministic step performs and validates them. It maps onto our "worker_done is refused unless the declared artifacts exist". A compile step (source to lock file) is the model for generating WORKFLOW.md and AGENTS.md blocks from the one file.

## OpenAI Symphony
- `WORKFLOW.md` in the repo: YAML front matter for config plus a prompt template body (rendered per issue); the service reloads it dynamically, validates at dispatch, polls a tracker, runs one agent per issue workspace, retries with backoff, reconciles, and treats a handoff state such as Human Review as a valid end of a run ([SPEC.md sections 5, 6, 7, 8](https://raw.githubusercontent.com/openai/symphony/main/SPEC.md)).
- Tracker writes (state, comments, PR links) are done by the agent through tools; the spec does not check that they happened ([SPEC.md 11.5](https://raw.githubusercontent.com/openai/symphony/main/SPEC.md)). It is a scheduler, "not a general-purpose workflow engine" (2.2).
- **Inference:** Symphony has no stage graph and no output checks. Our dispatcher already has the graph. The gap is exactly what Symphony also leaves open: what a stage must have produced.

## Warp Factories (summary of our earlier file)
- `factory.yaml` plus a tree of worker, automation, runner, scorer and benchmark files. Blueprint `inputs`, `outputs` and `when` edges are prose judged by the coordinating model; only schema validation, ACLs, gate holding and scoring are mechanical ([warp-factories.md](warp-factories.md)).

## Where the four agree and differ
- All four keep the definition in git, as YAML (frontmatter or file). None of them has typed outputs checked by plain code except gh-aw's safe-outputs for writes.
- Only Warp has scorers, benchmarks and a self-improvement loop; we already have `sdlc/roles/score.md`, `sdlc/scorers/` and the retro worker.
- **Recommendation to the grill:** one `factory.yaml`, plain YAML validated by our own loader, with `outputs` as named checks that code runs (the gap all four leave); prompts as files referenced from stages; BAML only if a stage needs a typed model answer later; WORKFLOW.md, the AGENTS.md block and the role docs generated from the file.
