---
name: to-spec
description: "Turn the current conversation into a spec in plans/spec/spec.md and publish it to the project issue tracker, with an Interfaces & Seams section; stop before filing tickets."
disable-model-invocation: true
---

> **ADR 0022 (owner, 2026-12-04):** `/batch-grill-me` no longer calls this skill. Its design session writes interfaces and seams, the test plan and out of scope into the design doc, and that doc is the spec the owner approves in the last round. Use this skill only when the owner asks for it by name, or to turn a conversation that was not a design session into a spec.

This skill takes the current conversation context and codebase understanding and produces a spec. Do NOT interview the user; just synthesize what you already know.

The issue tracker and triage label vocabulary should have been provided to you. If not, read [`../setup-matt-pocock-skills/SKILL.md`](../setup-matt-pocock-skills/SKILL.md), run it, then continue.

## Process

1. Explore the repo to understand the current state of the codebase, if you haven't already. Use the project's domain glossary vocabulary throughout the spec, and respect any ADRs in the area you're touching.

2. If `plans/spec/spec-feedback.md` exists, read it first and address every revision note in it when updating the spec.

3. Sketch out the seams at which you're going to test the feature. Existing seams should be preferred to new ones. Use the highest seam possible. If new seams are needed, propose them at the highest point you can. The fewer seams across the codebase, the better — the ideal number is one.

4. Write the spec using the template below, including a prominent **`## Interfaces & Seams`** section showing the proposed code look & feel:
   - Module boundaries and file/package seams
   - Public types, interfaces, data models, and function/widget signatures in **fenced language-tagged code blocks** (`ts`, `tsx`, `dart`, `py`, `yaml`, `sql`, `go`, `rs`, etc.)
   - Data flow / sequence diagram (using `mdxcn` framed ASCII in an untagged or `text` fenced block where helpful)
   - Prototype snippets when `prototype` was run to validate a state or UI question

5. Write the full spec to **`plans/spec/spec.md`** (and publish or update the spec issue on the project's issue tracker when appropriate, applying `ready-for-agent`). Include the spec issue URL in `spec.md` when published.

<spec-template>

## Interfaces & Seams

- **Module boundaries & seams:** Which modules own what, where the seam sits, and which files/packages change.
- **Public types, interfaces & signatures:** Concrete code blocks with language tags (`ts`, `dart`, `py`, `yaml`, `sql`, `go`, `rs`, etc.) showing the data shapes, interfaces, and function/widget signatures callers and tests interact with.
- **Data flow:** Framed ASCII diagram (`mdxcn`) showing request/state/event flow across seams.
- **Prototype validation (if run):** Key snippet and what the throwaway prototype proved.

## Problem Statement

The problem that the user is facing, from the user's perspective.

## Solution

The solution to the problem, from the user's perspective.

## User Stories

A LONG, numbered list of user stories. Each user story should be in the format of:

1. As an <actor>, I want a <feature>, so that <benefit>

<user-story-example>
1. As a mobile bank customer, I want to see balance on my accounts, so that I can make better informed decisions about my spending
</user-story-example>

This list of user stories should be extremely extensive and cover all aspects of the feature.

## Implementation Decisions

A list of implementation decisions that were made. This can include:

- The modules that will be built/modified
- The interfaces of those modules that will be modified
- Technical clarifications from the developer
- Architectural decisions
- Schema changes
- API contracts
- Specific interactions

## Screens affected

The screens and states this work touches, by their names in the repo's screen map (`docs/ui/journeys.json` where it exists), or `none`. Mark it in the grill. It is the trigger for loading the UI skills in the build and for the UI part of the independent review (`sdlc/WORKFLOW.md`, step 7); the repo's affected-screens script confirms it from the diff. For `none`, no UI skill is loaded.

## Testing Decisions

A list of testing decisions that were made. Include:

- A description of what makes a good test (only test external behavior, not implementation details)
- Which modules will be tested
- Prior art for the tests (i.e. similar types of tests in the codebase)

## Constraints

One line per limit, filter, cap, expiry, redaction or staff-managed control the spec adds, each marked with the owner's words that decided it or `proposed`, or `None` when there are none (ADR 0040). Each `proposed` line is put to the user as its own yes/no question before the spec is approved; a "no" is removed.

## Out of Scope

A description of the things that are out of scope for this spec.

## Further Notes

Any further notes about the feature.

</spec-template>

## After the spec

When this ran from `/batch-grill-me` in one session, do not wait for the user to type the next command. Show the spec (and, for screen work, the prototype) for the user's review and answers. Once they approve it, small and medium work goes straight on to `/implement` in this same session; large work goes to `/to-tickets`, one worker per ticket. A change the user makes along the way is folded into the spec.
