# AGENTS.md

The owner's shared skills, templates and stack defaults. No orchestrator, daemon or hook lives here: Claude Code Projects runs the work (coordinator plus threads). Attach this repo to every Claude project so its `.claude/skills/` load in every thread; then read the target repo's own AGENTS.md.

## Layout
| Path | What it is |
| --- | --- |
| `.claude/skills/<name>/` | Skills every thread loads by description. Helper scripts sit in the skill's own `scripts/`, documented in its `SKILL.md`. |
| `templates/claude-project-instructions.md` | The text to paste into each claude.ai project's instructions. |
| `templates/` | Files a new repo starts from: `AGENTS.repo.md`, `justfile`, `.worktreeinclude`, `cloud-setup.sh`. |
| `standards/` | Stack defaults (TypeScript, Flutter + Serverpod, deployment). |

The custom factory (dispatcher, god, loop, bin/, libexec/) is at the tag `archive/v1-custom-factory`; the Orca era (Foreman soul, Orca templates, review-artifact, pr-draft) is at commit `d734ece`.

## Skills
| Skill | Use |
| --- | --- |
| `visual-review` | Hand a non-trivial PR to the owner: fresh reviewer, screenshots, clickable system graph, verdict line. |
| `research-and-product-design` | Steal before inventing a new screen, flow or architecture. |
| `ui-research` | Full crawl of peer products for big UI work (local thread: the owner signs in). |
| `interactive-explainer` | One interactive page explaining a domain or use case (needs Archify: local thread). |
| `statechart` | Check a TLA+ or Lean model and draw it. |
| `no-comments`, `unslop` | Strip comment slop from a diff; cut AI tells from prose. |
| `correct` | Turn a repeated agent mistake into a failing check. |
| `maintain-verification-skill` | Keep a repo's verify skill honest. |

## Repos
| Repo | GitHub | Note |
| --- | --- | --- |
| carehub | Braise-Lab/carehub | Cloud threads; full checks and releases run on the owner's Mac |
| paino | Braise-Lab/paino | macOS app: builds and fdb need a local Mac thread |
| recsys | Braise-Lab/recsys | |
| braise-ai | Braise-Lab/braise-ai | |
| baron, braise | ThangVuNguyenViet/baron, ThangVuNguyenViet/braise | |
| nestle-vn, kfc | Braise-Lab/nestle-vn, Braise-Lab/kfc | |

## Checks (diff-only)
Run the tests of the skill whose scripts you changed; there is no repo-wide build.

```sh
cd .claude/skills/visual-review/scripts && pnpm install --frozen-lockfile && node --test
cd .claude/skills/interactive-explainer/scripts && pnpm install --frozen-lockfile && node --test
python3 -m py_compile .claude/skills/ui-research/scripts/*.py .claude/skills/research-and-product-design/scripts/*.py
```

## Rules
- Keep skills portable: no paths into a machine. When a skill needs a local-only tool (Archify, a signed-in browser), its `SKILL.md` says so, so a cloud thread can say what it could not do.
- No blocking hooks (`{"decision": "block"}`), no daemons, no polling loops. Safety checks are advisory.
- Skills describe preferences and outcomes, not gates. Never add a pre-build approval step.
- Setup scripts fail loudly: no `|| true` that hides a broken step.
- Third-party skill text keeps its license in `NOTICE`.
