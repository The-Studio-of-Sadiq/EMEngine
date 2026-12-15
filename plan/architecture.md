# Architecture — EMEngine

> **Status:** Draft — pending EGM Goldfish review
> **Owner:** Architecture lead
> **Sources:** `docs/EMEngine_Master_Plan.docx` §3–§7, `docs/EMEngine.docx` §4
> **Last updated:** 2026-12-13

## 1. Three-Process Isolation

| Process | Stack | License | Responsibility |
| --- | --- | --- | --- |
| 1 — Workbench | TypeScript, Electron, Code - OSS, Three.js | AGPL-3.0 over MIT base | Native UI, editors, 3D viewport, post-processor, solver monitor |
| 2 — Kernel | Python, pygls, Pydantic v2, build123d/OCCT | AGPL-3.0 (+ LGPL/permissive deps) | Validation, schemas, parametric DAG, CAD, EDA import, package verification, write coordination |
| 3 — Runners | Five standalone shims | MIT | GPL/Apache/public-domain solvers and Gmsh, each in its own OS process |

Why three processes: fault isolation (a C++ solver crash or segfault cannot kill the IDE) and license isolation (Process 2 never links GPL code; runners never import `emengine.*`).

Transport: Process 1 → Process 2 is LSP `Content-Length`-framed JSON-RPC over stdin/stdout (`python -m emengine.rpc --stdio`). Startup handshake must answer `emengine/health` within 5 seconds. On crash, Process 1 restarts the kernel at most 3 times with a status-bar notice.

## 2. Domain Model and Frozen Project Layout

Four domain profiles (`rf_3d`, `pcb_rfic`, `bio_sar`, `emc_emi`) share seven module files across five project directories plus additive presets. All stored values are SI (m, Hz, S/m, W, kg/m^3, rad); display units are presentation-only.

```text
<project_name>/
├── <project_name>.emengine          # ProjectManifest
├── 01_Geometry/
│   ├── parameters.json              # ParameterTable
│   ├── geometry.json                # GeometryDAG
│   └── stackup.json                 # optional StackupSpec
├── 02_Materials/materials.json      # MaterialLibrary
├── 03_Boundaries_Ports/setup.json   # ExcitationBoundarySetup
├── 04_Mesh_Solver/solver.json       # SolverConfig
├── 05_PostProcessing/post.json      # PostProcessConfig
└── runs/<run_id>/                   # input_snapshot/, run_spec.json, metadata.json,
                                     # progress.jsonl, solver_raw.log, outputs
```

Serialization: sorted keys, 2-space indent, `round(value, 12)`, `-0.0` → `0.0`. Every entity has a UUIDv7 `id`.

## 3. Frozen Schema Surface

Pydantic v2 models in `python/emengine/schema/`:
- Project: `UnitsDisplayConfig`, `ProjectManifest`, `ParameterEntry`.
- Geometry: `BoundingBoxSI`, `TopologicalRef`, `GeometryNodeBase`, `PrimitiveNode`, `BooleanNode`, `TransformNode`, `ImportCadNode`, `ImportEdaNode`, `VoxelPhantomNode`, `GeometryNode` (discriminated union on `kind`).
- Materials/stackup: `PoleSpec`, `MaterialSpec`, `StackupLayer`, `StackupSpec`.
- Setup: `PortSpec`, `BoundarySpec`, `ProbeSpec`.
- Solver/post: `SolverConfig`, `PostProcessConfig`, `RunMetadata`.
- Registry: `PackageManifest`.

Discriminator values, field names, and `schema_version = "1.0.1"` are frozen. `1.0.0` is the documented baseline; the Stage 1R corrections are listed in `contract-decisions.md`. TypeScript types are generated from exported JSON Schema, never hand-written.

## 4. IPC Contract

| Method | Purpose |
| --- | --- |
| `emengine/health` | Python version + runtime availability (kernel, emerge, openems, nec2c, gmsh, build123d) |
| `emengine/project/create` | Create project from a domain template |
| `emengine/project/load` | Load manifest and all modules |
| `emengine/module/save` | Validate + atomically save one module, with `expected_etag` |
| `emengine/project/validate` | Diagnostics, estimated RAM, warnings |
| `emengine/geometry/build` | B-rep build, `.glb`, `face_map`, bbox |
| `emengine/mesh/preview` | Preview mesh, cell count, quality, RAM estimate |
| `emengine/eda/import` | KiCad/GDSII → stackup + sheets + candidate ports |
| `emengine/solve/start` | Snapshot + launch runner; returns `run_id`, `pid`, paths |
| `emengine/solve/cancel` | Cancel a run, including remote jobs |
| `emengine/runs/list` | Run metadata list |
| `emengine/results/load` | Typed post-processing query |
| `emengine/packages/list` / `install` | Signed package catalog operations |

Notifications: `emengine/solve/event`, `emengine/project/diagnostics`, `emengine/geometry/updated`.

Error taxonomy (`-32001` … `-32016`): `SCHEMA_INVALID`, `PARAM_SYNTAX`, `PARAM_CYCLE`, `TOPO_REF_UNRESOLVED`, `UNSUPPORTED_FEATURE`, `CAD_BUILD_FAILED`, `MESH_FAILED`, `OOM_RISK`, `PROCESS_KILLED_OOM`, `PROCESS_CRASHED`, `SOLVER_NOT_FOUND`, `SOLVER_DIVERGED`, `SOLVER_CANCELLED`, `SSH_CONNECTION_FAILED`, `PKG_SIGNATURE_INVALID`, `WRITE_CONFLICT`.

## 5. Binary Payloads

- CAD/preview meshes: binary glTF 2.0 (`.glb`), canonical Z-up, one primitive per `GeometryNode`, `extras = { node_id, material_id, kind }`, custom `_FACE_ID` (`UNSIGNED_INT`) indexing `face_map`. Preview meshes encode element quality in `COLOR_0`.
- `sparam`: `freqs_hz[]`, `n_ports`, `z0_ohm[]`, complex `s[freq][out][in]`.
- `radiation`: `freq_hz`, `theta_rad[]`, `phi_rad[]`, `gain_dbi[][]`, `peak_gain_dbi`, `efficiency`.
- `field_slice`: grid dims, origin and axes, min/max, path to little-endian Float32 `[nx*ny]`.
- `sar`: mass (1 g or 10 g), peak W/kg, peak location, Float32 volume path, dims, bbox.
- `emc`: frequencies, `e_field_dbuv_m[]`, limit mask ID, limit values, minimum margin, worst frequency.

## 6. Solver Stack, Routing, and Capabilities

| Engine | Method | Packaging | Shim license | Best fit |
| --- | --- | --- | --- | --- |
| `emerge` | 3D FEM (Helmholtz, AMR, waveports, eigenmodes) | Windows/Linux/macOS wheels | GPL-2.0 | Waveguides, cavity filters, patches, RFIC/PCB, EMC |
| `openems` | 3D EC-FDTD (graded mesh, NF2FF, dispersive, voxel SAR) | Native binaries | GPL-3.0+ / LGPL-3.0+ | Broadband/UWB, multilayer PCB, large structures, SAR, EMC |
| `nec2c` | Wire MoM | Static C binary | Public domain | Dipoles, Yagis, wire arrays |
| `palace_local` / `palace_ssh` | Parallel 3D FEM, MPI, AMR, CUDA/HIP | Native Linux/macOS; Windows via SSH only | Apache-2.0 | Multi-million-DoF RFICs, large high-Q arrays |

Routing precedence: `override_solver ?? solver.json.engine ?? manifest.active_solver`.

Capability matrix is enforced by `emengine/project/validate`: analysis type, geometry kind, material kind, and port kind are checked per engine before launch. Unsupported combinations return `UNSUPPORTED_FEATURE`.

Physics guardrails:
- openEMS Material Compiler converts Cole-Cole and constant `tan_d` to a causal N-pole Debye fit, or a narrowband `eps_r(f0), sigma(f0)` lock for single-frequency SAR. Max fit error goes to `solver_raw.log`.
- EMerge checks `current_rss + projected sparse fill-in` against an 80% host-RAM ceiling after each AMR pass and aborts with `OOM_RISK` and partial results.

## 7. Runtimes and Packaging

- Isolated runtime dirs: `runtimes/kernel/`, `runtimes/emerge/`, `runtimes/openems/`, `runtimes/nec2c/`.
- Windows: `os.add_dll_directory()` at runner startup; Inno Setup per-user install; avoid MSIX; redirect `PYTHONPYCACHEPREFIX` and Vulkan/SPARTA shader caches to `%LOCALAPPDATA%\EMEngine\cache`.
- macOS `.dmg`; Linux `.AppImage`/`.deb`.
- No Docker or WSL requirement.

## 8. Subprocess Lifecycle and Telemetry

- Runners receive `--events-file` and append JSON lines to `progress.jsonl`.
- OS FD 1/2 are redirected with `os.dup2` into `solver_raw.log` so C-level output cannot corrupt telemetry.
- Windows: Win32 Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
- POSIX: `start_new_session=True` plus `os.killpg` on cancel.
- Process 2 monitors exit codes and peak RSS, synthesizing `PROCESS_KILLED_OOM` or `PROCESS_CRASHED`.
- SSH: `BatchMode=yes`, `StrictHostKeyChecking=accept-new` with host-key trust UI, detached job, recorded PID/job ID, reconnectable polling, explicit remote kill.

## 9. Repository Map and Codegen

```text
EMEngine/
├── vscode/src/vs/workbench/contrib/emengine/
├── python/emengine/{rpc,schema,cad,eda,cli,mcp,index}/
├── runners/emengine-runner-{emerge,openems,nec2c,palace,gmsh}/
├── fixtures/contract/                         # synthetic payloads for Stage 2 mock
├── fixtures/reference/                        # solver-generated, checksum-pinned
├── tests/                                     # tests/python/<pkg>, tests/client
├── tools/ci/                                  # isolation audit
├── scripts/                                   # schema + TypeScript codegen
├── .github/workflows/                         # CI
├── benchmarks/
└── packaging/
```

TypeScript types under `.../contrib/emengine/common/` are generated by CI from `emengine/schema/generated/*.schema.json` via `json-schema-to-typescript`; drift fails the build. The authoritative TypeScript output is `python/emengine/schema/generated/typescript/`; `vscode/scripts/sync-types.mjs` emits the fork copy, which is never hand-edited.

## 10. Concurrency and Headless Writes

- IDE open: `emengine-mcp` forwards mutations to Process 2 over a Unix domain socket / Windows named pipe.
- Headless: acquire `.emengine.lock` with atomic temp-file + `os.replace`.
- Raw JSON edits through "Reopen Editor With…" trigger `emengine/project/validate`, then a debounced `emengine/geometry/build`.

## 11. Stage Seam

`IEMEngineClient` is the compile-time boundary. Stage 2 registers `MockEMEngineClient` backed by `fixtures/contract/`, toggled by `emengine.useMockBackend`. Stage 3 flips the registration to `RpcEMEngineClient` with zero UI component edits.

## Open Questions

- No schema for `estimated_ram_mb` derivation is specified. `[⚠️ UNVERIFIED]`
- The `.emengine.lock` stale-lock timeout is undefined.
- SSH host-key trust persistence format is undefined.
- The exact JSON Schema export file naming is not specified; the repo map says `generated/*.schema.json`.
