# emengine-runner-emerge — 3D FEM Runner

## Overview

Wraps EMerge + SPARTA for 3D frequency-domain FEM: Helmholtz solves, adaptive mesh refinement, waveports, eigenmodes, and coupled RF heating. CPU and AMD Vulkan / Apple Metal GPU.

## Interface

- CLI: `emengine-runner-emerge --run-dir <dir> --events-file <dir>/progress.jsonl`.
- Reads `run_spec.json` (`AnalysisType`, ports, boundaries, mesh settings, hardware threads/GPU backend).
- Supports `driven_frequency` and `eigenmode`; geometry kinds `primitive`, `boolean`, `transform`, `import_cad`, `import_eda`; ports `waveport`, `lumped_port`, `plane_wave`.
- Emits stage/metric/artifact events, including per-AMR-pass RAM projections.

## Invariants

- Refuses unsupported feature combinations before meshing with `UNSUPPORTED_FEATURE` (`-32005`).
- After each AMR pass, checks `current_rss + projected sparse fill-in` against an 80% host-RAM ceiling; aborts cleanly with `OOM_RISK` (`-32008`) and partial results.
- Never imports `emengine.*`; GPL-2.0 code stays inside this process.
- All paths resolve inside `--run-dir`.

## Side Effects

- Writes field/S-parameter artifacts and `solver_raw.log`.
- Allocates large RAM and optional GPU memory.
- Appends to `progress.jsonl`; no stdout telemetry.

## Verification

- Run: `pytest tests/emerge`.
- Golden check: WR-90 waveguide benchmark produces TE10 cutoff within ±0.5% of 6.557 GHz.
- Guardrail test: a forced RAM projection above 80% yields `OOM_RISK`, not an OS kill.
