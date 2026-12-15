# F-002 — Frozen Schema Surface and Wire Models

- **Status:** Draft
- **Owner:** Kernel lead
- **Stage:** 1R
- **Sources:** `docs/EMEngine_Master_Plan.docx` §5.2, §6.1, §6.3; `plan/architecture.md` §3–§5; `plan/code-standards.md` §2–§4

## Problem

The contract exists only as prose and a code listing. Several frozen definitions do not validate or cannot express required physics. Without a materialized, versioned schema package and wire models, neither the mock nor the kernel can be tested against the contract.

## Goals / Non-goals

- Materialize every domain model in Pydantic v2 and export JSON Schema.
- Add request/response and notification models for the RPC surface.
- Define a contract decision log for defects found while materializing.
- Non-goal: new physics features beyond what the frozen contract requires.

## Requirements

1. All models listed in `docs/EMEngine_Master_Plan.docx` §5.2 exist with exact field names and discriminators.
2. `schema/wire.py` defines params and results for all 14 RPC methods and 3 notifications.
3. `run_spec.json`, `metadata.json`, and `progress.jsonl` records have versioned schemas.
4. Serialization is deterministic: sorted keys, 2-space indent, `round(value, 12)` to 12 decimal places, `-0.0` → `0.0`.
5. `face_map` uses string keys on the wire; code normalizes to integers. Documented in the schema.
6. Contract defects are recorded in `plan/design/contract-decision-log.md` with fix/defer disposition.
7. Any wire-visible correction bumps `schema_version` and schedules a Stage 1 reopen review.

## Known Contract Defects (from review)

- `SolverConfig.hardware` default `ssh_profile_id: None` is outside `int | str`; fails re-validation.
- `face_map: Record<int, TopologicalRef>` cannot have integer JSON keys.
- `PrimitiveNode.params` and `mesh_settings` are freeform maps; missing/misspelled dimensions validate.
- `PortSpec` cannot express plane-wave incidence or polarization.
- `RunMetadata` has no solver version field.
- `TopologicalRef.semantic_tag` is optional even for `selector_kind="semantic_tag"`.

## Contracts Touched

- `python/emengine/schema/models.py`, `wire.py`, `errors.py`, `export.py`
- `python/emengine/schema/generated/*.schema.json`
- Generated TypeScript types
- `plan/design/contract-decision-log.md`

## Acceptance Criteria

- Every model round-trips through `model_dump(mode="json")` → `model_validate`.
- JSON Schema export twice produces no diff.
- Codegen drift check fails on stale output.
- Every contract defect has a disposition and either a fix or a documented workaround.
- Wire conformance tests pass for all methods and notifications.

## Open Questions

- Whether to adopt `1.0.1` corrections in Stage 1R or defer typed primitive params to v1.1.
- Whether plane-wave fields are optional additions or a new port kind.
