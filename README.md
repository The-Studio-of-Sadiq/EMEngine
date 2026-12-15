# EMEngine Blueprint

## System Overview

EMEngine is an open-source, procedural electromagnetics simulation IDE: a native Code - OSS workbench (Process 1) over a long-lived Pydantic-validated Python kernel (Process 2), which orchestrates isolated GPL/Public-Domain solver subprocesses through MIT-licensed runner shims (Process 3). It targets RF 3D, PCB/RFIC, Bio-SAR, and EMC/EMI work without Docker or WSL.

The product thesis, frozen contracts, and stage gates live in `docs/EMEngine_Master_Plan.docx`. Project planning artifacts live in `plan/`. The Elephant-Goldfish Model plugin used for design review lives in `elephant-goldfish-model/`.

## Subdirectories & System Boundaries

- `docs/`: Research corpus and frozen architecture source. Read-only evidence.
- `plan/`: Project context, standards, tracker, specs, designs, and review reports.
- `elephant-goldfish-model/`: Vendored EGM plugin checkout (`0ea9ff6`). Tooling only.
- `vscode/`: Process 1, native Code - OSS workbench contributions. See `./vscode/README.md`.
- `python/`: Process 2, AGPL-3.0 kernel, CLI, MCP, schema, CAD, EDA, index. See `./python/README.md`.
- `runners/`: Process 3, five standalone MIT solver/mesher shims. See `./runners/README.md`.
- `fixtures/`: Contract fixtures for the Stage 2 mock and solver-generated reference fixtures. See `./fixtures/README.md`.
- `tests/`: Python and client test suites, including fixture validation and mock/RPC parity.
- `tools/` and `scripts/`: CI isolation audit and schema/TypeScript codegen.
- `.github/workflows/`: Stage 1R and Stage 2 CI jobs.
- `benchmarks/`: Stage 4 physics parity suites. See `./benchmarks/README.md`.
- `packaging/`: Inno Setup, DMG, AppImage/deb, relocatable runtimes. See `./packaging/README.md`.

## Global Invariants

- Persisted values use fixed SI units (m, Hz, S/m, W, kg/m^3, rad). Display units never enter the JSON.
- Every entity carries a stable UUIDv7 `id`.
- JSON is serialized with sorted keys, 2-space indentation, and `round(value, 12)` normalization; `-0.0` becomes `0.0`.
- Schema, RPC, binary payload, and error-code contracts are frozen at `1.0.1` (baseline `1.0.0` plus the Stage 1R corrections in `plan/design/contract-decisions.md`). Changes require a version bump and a new review.
- Process 2 never imports GPL-2.0 (EMerge, Gmsh) or GPL-3.0+ (openEMS) libraries in-process.
- Runner shims are MIT-licensed, never import `emengine.*`, and communicate only through the documented subprocess contract.
- The viewport uses the canonical Z-up convention; payloads are binary glTF 2.0 (`.glb`) plus raw little-endian Float32 files.

## Global Side Effects

- Process 1 spawns and supervises `python -m emengine.rpc --stdio`.
- Process 2 writes project JSON atomically and creates immutable `runs/<run_id>/` snapshots.
- Process 3 writes `progress.jsonl`, `solver_raw.log`, and solver artifacts under the run directory.
- `emengine-mcp` mutates projects through the running kernel or acquires `.emengine.lock` in headless mode.
- `palace_ssh` opens SSH sessions with `BatchMode=yes` and host-key trust UI.

## System Verification

- Stage 1: schema JSON round-trip, codegen diff, fixture integrity.
- Stage 2: UI against `MockEMEngineClient` with zero RPC calls.
- Stage 3: contract conformance across all RPC methods and runner shims.
- Stage 4: the six-benchmark physics gate in `./benchmarks/README.md`.
- Commands are recorded per directory; none are implemented yet in this scaffold.
