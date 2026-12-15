# AI Workflow Rules — EMEngine

> **Status:** Active — governs all AI-assisted design and implementation
> **Owner:** Project lead
> **Sources:** `elephant-goldfish-model/` (Apache-2.0), `docs/EMEngine_Master_Plan.docx` §8–§9
> **Last updated:** 2026-12-13

## 1. The EGM Model

Two roles, deliberately separated:

| Role | Context | Responsibility |
| --- | --- | --- |
| **Elephant** | Project history, requirements, earlier decisions | Explore the problem and draft the specification |
| **Goldfish** | Only the document and referenced material; no conversation history | Find missing assumptions, unclear requirements, and implementation risks |
| **Human** | Goals and constraints | Resolve trade-offs, approve the design, decide what to build |

A review run in the same context as the draft is not a Goldfish review. If fresh subagents are unavailable, stop and say so rather than simulating a review.

## 2. Required Sequence

1. **Brainstorm** — test the idea, record trade-offs in `plan/feature-specs/`.
2. **Draft** — write the design in `plan/design/`; pause after each major section for feedback.
3. **Review** — five stages with fresh reviewers:
   1. Initial zoom-out + inventive catalyst.
   2. Comprehension (verbatim paraphrase tests).
   3. Critic review (design, structural, style).
   4. Intermediate zoom-out.
   5. Implementation readiness (readiness, codebase details, style).
4. **Resolve** — classify each finding `PROPOSE FIX`, `CONTEST`, `ESCALATE`, or `DECLINE`.
5. **Implement** — only after explicit approval.

Artifacts are files, not chat dumps: drafts, briefs, reports, and consolidated findings go under `plan/design/` or `plan/changes/`, and chat only links the path.

## 3. Interaction Rules

- At a decision gate, ask one question and wait. Do not bundle questions.
- Approval is explicit. "Proceed" after a checklist is valid; silence or a changed topic is not.
- Present what is wrong, missing, or risky before any merits.
- Do not use validating adjectives (`brilliant`, `great`, `smart`, `correct`, `perfect`, `excellent`) about the user's input. State technical corrections directly, without apology.
- Plain English. Explain mechanisms concretely; no buzzwords or promotional adjectives.

## 4. Evidence Rules

- Cite source documents by path and section, or a short quote. Do not infer behavior from file or directory names.
- Mark siloed external claims `[⚠️ UNVERIFIED]`; mark accepted-but-unproven assumptions `[⏳ ACK]` with a scheduled empirical test.
- Proposed files are proposals, not defects. Do not flag a planned file as missing. Each change target is marked `Create`, `Modify`, or `Delete`.
- Never claim a file was written or a command ran without evidence.

## 5. Design-Only Discipline

While a design workflow is active:
- Do not write production source files (`.py`, `.ts`, `.json`). Illustrative code belongs in a markdown block or the session scratchpad.
- Do not commit, push, or rewrite history.
- If the request contradicts an earlier decision, stop and ask for resolution instead of editing files.
- Documentation scaffolds (`README.md`, `plan/*.md`) are in scope; implementation is not.

## 6. Stage and Contract Gates

- Stage 1 baseline contracts are documented at `1.0.0`. Stage 1R materializes them at `1.0.1`; every correction is recorded in `plan/design/contract-decisions.md`. A later schema/RPC/error-code change bumps the version and requires a fresh review.
- Gate N is the exit gate of Stage N. No Stage 3 wire-up until Gate 2 passes; no Stage 4 sign-off until every declared benchmark pair passes.
- License boundaries are non-negotiable: Process 2 never imports GPL solvers; runners never import `emengine.*`.

## 7. Adaptation to This Harness (Command Code)

- Goldfish reviewers are spawned as fresh-context `agent` subagents with the persona file path, the document standard, the draft, and a reading list. They receive no conversation history.
- The Elephant is the main session; it writes artifacts with file tools and presents paths.
- The human reviews the consolidated report and approves changes; then the Elephant applies approved edits.
- Report storage: `plan/changes/reviews/YYYY-MM-DD/<stage>_report.md` and `consolidated_review_report.md`.
- Drift checks compare `plan/` documents against the scaffold and later the code; discrepancies go to `plan/changes/<date>_DRIFT_REPORT.md`.

## 8. Definition of Done for a Design

- Every requirement has an acceptance check.
- Every blocker and major finding is resolved or explicitly accepted with rationale.
- Terms, units, IDs, and error codes match the frozen contracts.
- The human has approved the document and the next implementation step.
