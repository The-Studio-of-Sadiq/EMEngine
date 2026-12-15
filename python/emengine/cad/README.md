# emengine/cad — B-rep Geometry & glTF Export

## Overview

Evaluates the `GeometryDAG` with build123d (Open CASCADE, Apache-2.0/LGPL) and exports binary glTF 2.0 for the native viewport. Runs inside Process 2; the CAD kernel is not exposed to the workbench.

## Interface

- Inputs: `GeometryDAG`, `ParameterTable`, optional `StackupSpec`, changed node IDs.
- Outputs: `mesh_binary_path`, `face_map: Record<int, TopologicalRef>`, `bbox_si`, `build_ms`.
- Supported nodes: `primitive`, `boolean`, `transform`, `import_cad`, `import_eda`, `voxel_phantom`.
- `.glb` convention: Z-up, one primitive per node, `extras = { node_id, material_id, kind }`, `_FACE_ID` (`UNSIGNED_INT`) indexing `face_map`.

## Invariants

- Geometry is rebuilt from parameter values, never from cached display units.
- Boolean operations fail with `CAD_BUILD_FAILED` (`-32006`) rather than emitting partial geometry.
- `face_map` entries use `semantic_tag` or `geometric_signature`; a missing target returns `TOPO_REF_UNRESOLVED` (`-32004`).
- Rebuilds are incremental: unchanged node subtrees are reused by content hash.
- glTF vertex data is little-endian and deterministic for identical inputs.

## Side Effects

- Writes `.glb` and mesh artifacts under the project's cache/run area.
- Reads imported CAD/EDA/phantom files by relative path.
- Spawns no solver processes.

## Verification

- Run: `pytest tests/cad`.
- Contract check: rebuilding each `fixtures/contract/` project produces the same B-rep hash and `face_map` IDs.
- Viewport check: `.glb` loads in the workbench with Z-up orientation and correct face picking.
