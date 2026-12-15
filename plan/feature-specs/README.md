# Feature Specs — Index

> **Status:** Active
> **Last updated:** 2026-12-13

Feature specs describe what a capability must do before any design or code exists. One file per feature: `F-###-<slug>.md`.

## Index

| ID | Feature | Stage | Status | Spec |
| --- | --- | --- | --- | --- |
| F-001 | `IEMEngineClient` boundary and Mock/RPC implementations | 2 / 3 | Draft | `F-001-iemengineclient.md` |
| F-002 | Frozen schema surface and JSON Schema export | 1R | Draft | `F-002-schema-surface.md` |
| F-003 | Five standalone runner shims and subprocess protocol | 1R / 3 | Draft | `F-003-runner-shims.md` |
| F-004 | Contract/reference fixtures and Stage 2 mock parity | 1R / 2 | Draft | `F-004-golden-fixtures.md` |
| F-005 | CLI and MCP tool surface | 3 | Draft | `F-005-cli-mcp.md` |
| F-006 | Native packaging, runtimes, and license compliance | 4 | Draft | `F-006-packaging.md` |
| F-007 | Six-benchmark physics gate and harness | 4 | Draft | `F-007-benchmark-gate.md` |
| F-008 | JSON module editor and external-edit flow | 2 | Draft | `F-008-json-module-editor.md` |

All specs are drafts. The execution plan is provisional until the specs are reviewed and approved; task IDs cite the spec they implement.

Status values: `Draft`, `In review`, `Approved`, `Frozen contract`, `Implemented`, `Superseded`.

## Spec Template

```markdown
# F-### — <Feature>

- Status:
- Owner:
- Stage:
- Sources:

## Problem
## Goals / Non-goals
## Requirements
## Contracts touched (schemas, RPC, files, error codes)
## Acceptance criteria
## Open questions
```

## Rules

- Every requirement is testable. "Fast" or "robust" alone is not a requirement.
- Reference frozen contracts; do not restate them inconsistently.
- A spec that changes a frozen schema/RPC item must say so and reopen Stage 1.
- Specs are reviewed before designs; designs are reviewed before code.
- Approved specs do not get rewritten in place — supersede with a new version and a link.
