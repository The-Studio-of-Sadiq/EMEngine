# emengine-runner-gmsh — Mesher Runner

## Overview

Standalone Gmsh runner for conformal tetrahedral meshes used by FEM engines. Gmsh was moved out of Process 2 to prevent GPL-2.0 contamination and C++ mesher crashes from taking down the kernel.

## Interface

- CLI: `emengine-runner-gmsh --run-dir <dir> --events-file <dir>/progress.jsonl`.
- Reads `run_spec.json` for geometry input, mesh size fields, refinement regions, and target quality.
- Writes mesh files and a `preview_mesh_path` payload for the viewport.
- Reports `cell_count`, `min_quality`, and `est_ram_mb`.

## Invariants

- Never imports `emengine.*`; GPL-2.0 code stays in this process.
- Geometry is consumed as an immutable snapshot; the runner cannot modify project files.
- Meshing failure returns `MESH_FAILED` (`-32007`) with the failing entity IDs, not a partial mesh marked valid.
- Output mesh units are metres.

## Side Effects

- Writes mesh artifacts under the run directory.
- CPU-bound; may allocate significant RAM for fine meshes.
- No network access.

## Verification

- Run: `pytest tests/gmsh`.
- Golden check: the benchmark geometry produces a watertight mesh above the quality threshold.
- Failure test: invalid geometry returns `MESH_FAILED`.
