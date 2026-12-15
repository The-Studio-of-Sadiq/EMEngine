# emengine-runner-openems — 3D FDTD Runner

## Overview

Wraps openEMS + CSXCAD for 3D time-domain EC-FDTD: graded Cartesian/cylindrical meshes, NF2FF, dispersive media, voxel SAR phantoms, and broadband sweeps.

## Interface

- CLI: `emengine-runner-openems --run-dir <dir> --events-file <dir>/progress.jsonl`.
- Reads `run_spec.json` for `time_domain_broadband`, geometry (including `voxel_phantom`), materials, ports, boundaries, and probes.
- Emits sparam, radiation, field-slice, SAR, and EMC artifacts.
- Material Compiler: converts `dispersive_cole_cole` and constant `tan_d` into a causal N-pole Debye fit across `[f_start_hz, f_stop_hz]`, or a narrowband `eps_r(f0), sigma(f0)` lock for single-frequency SAR.

## Invariants

- Never imports `emengine.*`; GPL-3.0+/LGPL code is confined to this process.
- Material fit error is logged to `solver_raw.log` and surfaced in events.
- Mesh resolution and PML convergence warnings are emitted before results are marked complete.
- Voxel phantoms stream from NIfTI/HDF5/raw; no full-volume in-memory copy beyond the declared dims.

## Side Effects

- Writes Touchstone, field dumps, SAR volumes, and logs.
- Reads phantom and material files from the snapshot.
- Uses CPU threads; GPU is not assumed.

## Verification

- Run: `pytest tests/openems`.
- Golden check: 2.4 GHz patch and IEEE 1528 flat phantom within the benchmark tolerances.
- Fit test: Cole-Cole input produces a causal Debye fit with reported max error.
