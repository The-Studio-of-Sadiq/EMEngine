# emengine/schema — Pydantic v2 Contracts

## Overview

Defines every persisted and wire-level model, validates project files, and exports JSON Schema for TypeScript codegen. This is the source of truth for `1.0.1` (baseline `1.0.0` plus the Stage 1R corrections in `plan/design/contract-decisions.md`).

## Interface

Models (frozen):
`UnitsDisplayConfig`, `ProjectManifest`, `ParameterEntry`, `BoundingBoxSI`, `TopologicalRef`, `GeometryNodeBase`, `PrimitiveNode`, `BooleanNode`, `TransformNode`, `ImportCadNode`, `ImportEdaNode`, `VoxelPhantomNode`, `GeometryNode` (discriminated union on `kind`), `PoleSpec`, `MaterialSpec`, `StackupLayer`, `StackupSpec`, `PortSpec`, `BoundarySpec`, `ProbeSpec`, `SolverConfig`, `PostProcessConfig`, `RunMetadata`, `PackageManifest`.

- Export: `generated/*.schema.json` consumed by `json-schema-to-typescript`.
- Project modules: `parameters.json`, `geometry.json`, `stackup.json`, `materials.json`, `setup.json`, `solver.json`, `post.json`, manifest `<project>.emengine`.

## Invariants

- Fixed SI units in storage; `UnitsDisplayConfig` affects presentation only.
- `schema_version` is the literal `"1.0.1"`.
- IDs are UUIDv7. Unit-bearing fields carry an `_si` or unit suffix in their name.
- Discriminated unions use `kind`; adding a variant is a schema version change.
- Serialization is deterministic: sorted keys, 2-space indent, `round(value, 12)`, `-0.0` → `0.0`.
- Parameter expressions allow only `+ - * / **`, `sin cos tan asin acos atan2 sqrt exp log10`, constants `pi c0 eps0 mu0`, numeric literals with optional unit suffix, and previously defined parameter names. Cycles return `PARAM_CYCLE`.

## Side Effects

- Writes `generated/*.schema.json` during export.
- Validators produce `Diagnostic` objects; they do not mutate input data.

## Verification

- Run: `pytest tests/schema`.
- Round-trip: every golden project loads, dumps, and reloads byte-identically.
- Codegen: exporting schemas twice yields no diff.
