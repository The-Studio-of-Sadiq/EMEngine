# Design Documents — Index

> **Status:** Active
> **Last updated:** 2026-12-13

Design documents turn approved specs into a reviewed implementation approach. They are written by the Elephant and reviewed by fresh-context Goldfish reviewers.

## Active Documents

| Document | Scope | Status | Review |
| --- | --- | --- | --- |
| `execution-plan.md` | Stage 1R–4 roadmap; Stage 2 detailed; workstreams W1–W8 | Revised after Stage 9 | `../changes/reviews/2026-12-13/` |
| `contract-decisions.md` | `1.0.1` corrections and precedence rule | Active | Pending 1R reopen review |
| `benchmark-reference-register.md` | Benchmark 3/4/6 reference methods, sources, and procedure | Approved | Applied at 1R-12 |

## Naming and Lifecycle

1. `concepts_brief.md` — brainstorm output: problem, options, trade-offs, chosen direction.
2. `design_draft.md` — draft specification; section-by-section approval.
3. Review reports live in `../changes/reviews/YYYY-MM-DD/`.
4. Approved document keeps its name; unresolved findings are listed in the review report.
5. Superseded documents move to `../changes/superseded/` with a pointer from this index.

## Requirements for Every Design

- Context, goals, non-goals, and frozen constraints.
- Change targets marked `Create`, `Modify`, or `Delete`.
- A `## Detailed Implementation Plan` section with testable acceptance checks.
- Risks, open questions, and out-of-scope items.
- Citations to `docs/` or scaffold contracts for every current-state claim.

## Review Gate

- All Blockers resolved or explicitly accepted by the human.
- Every Major finding has a disposition.
- Review reports are linked from `../progress-tracker.md`.
- No design is approved by the author alone; the Goldfish pass must run in fresh contexts.
