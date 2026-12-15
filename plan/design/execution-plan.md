# EMEngine v1.0 — Execution Plan

> **Status:** Revised after EGM Stages 5–9 — ready for final readiness re-audit
> **Owner:** Project lead
> **Sources:** `docs/EMEngine_Master_Plan.docx` §3–§9, `docs/EMEngine.docx` §4–§6, `plan/project-overview.md`, `plan/architecture.md`, `plan/code-standards.md`, `plan/ui-context.md`, `plan/ai-workflow-rules.md`, `plan/progress-tracker.md`, `plan/design/contract-decisions.md`, `plan/feature-specs/F-001…F-008`, scaffold `README.md` files, `benchmarks/README.md`
> **Last updated:** 2026-12-13

## 0. Document Control

| Term | Meaning |
| --- | --- |
| Process 1 | Native Code - OSS workbench fork; TypeScript/Electron/Three.js |
| Process 2 | Long-lived Python kernel: RPC, schemas, CAD, EDA, CLI, MCP, index |
| Process 3 | Isolated MIT runner shims for GPL/Apache/public-domain solvers |
| `IEMEngineClient` | The only TypeScript boundary between UI and kernel; published in F-001 |
| DI swap | Changing the registered implementation from `MockEMEngineClient` to `RpcEMEngineClient`; no UI component edits |
| Contract fixtures | Synthetic, frozen payloads in `fixtures/contract/`; consumed by Stage 2 |
| Reference fixtures | Solver-generated outputs in `fixtures/reference/`; checksum-pinned, never consumed by Stage 2 |
| Transcript | JSONL request/response corpus in `fixtures/contract/rpc_transcript/`; drives the mock and conformance suite |
| `round(12)` | Round every float to 12 decimal places after SI conversion; `-0.0` becomes `0.0` |
| `_FACE_ID` | `UNSIGNED_INT` vertex attribute indexing `face_map` in a `.glb` mesh |
| Platform matrix | Declared OS × CPU/GPU combinations that Stage 4 must pass |
| Installed build | Unpacked Electron app produced by `vscode/scripts/package-stage2.ps1`; runs with no Python on `PATH` |
| Vertical slice | One domain profile exercised end to end through the real kernel: health, load, one inspector, solve, results |
| Gate N | The exit gate of Stage N |
| Stage 5–9 | EGM review stages, not build stages |

## 1. Context and Starting State

EMEngine is specified but not implemented. The workspace contains `docs/` (28 source documents plus `README.md`), `plan/` (this plan, context, specs, reviews), `elephant-goldfish-model/` (review tooling), and scaffold directories containing only README contracts: `vscode/`, `python/`, `runners/`, `fixtures/`, `benchmarks/`, `packaging/`. No Pydantic model, RPC server, wire schema, fixture, codegen, or CI file exists. The master plan calls Stage 1 "Complete / Frozen"; that describes the contract text at `1.0.0`, not a repository.

Building the mock UI against undocumented payloads would encode assumptions the kernel later contradicts. That is an accepted prediction `[⏳ ACK]`, and its scheduled empirical test is the 1R-09 contract/reference parity run.

## 2. Product Definition and Problem

EMEngine is a GUI-first, procedural EM simulation IDE that orchestrates validated open-source solvers behind one frozen interface. Commercial suites are quoted per seat, keep designs in closed formats, and resist version control and automation. Raw open-source solvers are free and uncapped but require 100–300-line scripts, manual meshing, and Linux/WSL setup. EMEngine competes on authoring, reproducibility, cross-solver verification, and programmatic access, not on writing a new Maxwell solver. Full thesis: `plan/project-overview.md` § One-Line Thesis.

## 3. Goals and Non-Goals

Goals:
1. Materialize the contract at `1.0.1`: domain models, wire models, run-contract schemas, contract/reference fixtures, generated TypeScript, CI.
2. Deliver every normative UI surface against `IEMEngineClient` with no Python on `PATH` and no kernel process.
3. Implement Process 2, five runner shims, CLI, MCP, and signed-package client; swap DI with zero UI component edits.
4. Pass six benchmarks on the declared platform matrix.
5. Ship native installers for Windows, macOS, and Linux with no Docker, WSL, or admin rights.

Non-goals: live CRDT collaboration; cloud hosting; a custom Maxwell/FEM/FDTD kernel; MEEP/Elmer backends; mobile or browser-only clients; multi-tenant deployment; GPU acceleration as a release requirement (optional, Q8).

## 4. Frozen Constraints

- **Seven module files across five project directories**: `parameters.json`, `geometry.json`, `stackup.json`, `materials.json`, `setup.json`, `solver.json`, `post.json`, plus the manifest. "Five" is the directory count.
- SI storage (m, Hz, S/m, W, kg/m³, rad); display units at the UI edge only.
- UUIDv7 IDs; deterministic JSON: sorted keys, 2-space indent, `round(value, 12)`, `-0.0` → `0.0`; atomic writes (temp file + `os.replace`).
- Wire version `1.0.1` per `plan/design/contract-decisions.md`; RPC methods, notifications, and error codes `-32001`…`-32016` closed. JSON-RPC protocol faults use standard codes (`-32700`, `-32601`) outside the domain set.
- glTF 2.0 `.glb`, Z-up, `_FACE_ID`, one primitive per `GeometryNode`; raw little-endian Float32 field/SAR payloads.
- Process 2 never imports GPL solvers/meshers, directly or via `ctypes`/dynamic loading; runner shims are MIT and never import `emengine.*`.
- Solver routing: `override_solver ?? solver.json.engine ?? manifest.active_solver` (first non-null wins).
- Paths from project JSON and payloads resolve under the project root; absolute paths and `..` escapes are rejected.
- No credentials or SSH hostnames in project JSON; SSH profiles are user-local.
- No Docker, WSL, admin-rights install, or hand-edited generated files.

## 5. Alternatives Considered

| Decision | Chosen | Rejected alternatives | Why |
| --- | --- | --- | --- |
| Contract materialization | Stage 1R: models, wire types, fixtures, CI | Code against the `.docx` text; build a stub kernel first | The text contains defects and no machine-checkable surface; a stub kernel hides the same gaps behind working code |
| Shell | Native Code - OSS fork | VS Code extension + webview; Tauri shell | Webviews add serialization overhead and secondary UX for a 3D viewport; Tauri lacks the workbench extension ecosystem |
| Mock strategy | Transcript-backed mock | Generated fake kernel; per-panel mocks | One transcript corpus gives both clients the same contract and makes parity testable |
| Integration | Contract-first all-at-once plus one vertical slice | Strict per-module integration; no slice | All-at-once follows the DI seam; the slice exposes contract errors before the 61 planned tasks finish |
| Fixtures | Two tiers: contract vs reference | One "golden" tree | Synthetic data is needed before solvers run; generated data must keep solver provenance |
| Packaging | One installer with notices and source offer | Per-engine side-load packages | Side-load is the fallback only if legal review requires separation (Q10) |

**Source governance:** `docs/EMEngine_Master_Plan.docx` governs architecture and contracts. `docs/EMEngine.docx` is background; its earlier recommendations for a VS Code extension/webview and mandatory Docker are rejected by master plan §2 and do not govern. Conflicts are recorded in `contract-decisions.md`.

## 6. Proposed Architecture

Three processes with a compile-time client seam. Process 1 → Process 2 uses LSP-framed JSON-RPC over stdio; `health` answers within 5 seconds; the supervisor restarts the kernel at most 3 times. Process 2 → Process 3 uses an immutable snapshot plus `run_spec.json`; events go to `progress.jsonl`; FD 1/2 redirect to `solver_raw.log`; Job Objects on Windows, process groups on POSIX. `IEMEngineClient` is the only UI boundary; Stage 2 registers the mock, Stage 3 registers the RPC client. Full detail: `plan/architecture.md` §1–§11.

## 7. Workstreams

| ID | Workstream | Owner role | Output | Primary paths |
| --- | --- | --- | --- | --- |
| W1 | Workbench UI | UI lead | Panels, viewport, DI client, mock behavior | `vscode/src/vs/workbench/contrib/emengine/` |
| W2 | Kernel | Kernel lead | RPC, schemas, CAD, EDA, project writes | `python/emengine/` |
| W3 | Runners | Runners lead | Five MIT shims + shared harness | `runners/emengine-runner-*/` |
| W4 | Contracts & codegen | Architecture lead | Models, wire schemas, JSON Schema, TS types, isolation audit | `python/emengine/schema/`, `scripts/`, `tools/ci/`, `.github/workflows/` |
| W5 | Interfaces | Interfaces lead | CLI + MCP | `python/emengine/{cli,mcp}/` |
| W6 | Fixtures & mocks | Test lead | Contract/reference fixtures, transcript, parity | `fixtures/{contract,reference}/`, `tests/python/fixtures/` |
| W7 | Packaging, CI, benchmarks | Release lead; Physics lead (benchmarks) | Runtimes, installers, benchmark deck/harness, platform CI | `packaging/`, `benchmarks/`, `.github/workflows/` |
| W8 | Package index | Kernel lead | Client, trust root, catalog | `python/emengine/index/` |

**Ordering:** 1R is serial. Until Gate 2 passes, only W1 and W6 are active. W2/W3/W5/W8 implementation starts after Gate 2; W7 CI work starts in 1R, packaging after W3.

## 8. Stage Gates

Gate N is the exit gate of Stage N.

| Gate | Entry criteria | Exit criteria (observable) |
| --- | --- | --- |
| **1R — Contract Re-baseline** | Plan approved; decision log accepted | `1.0.1` models, wire, run-contract schemas round-trip; contract fixtures validate; codegen drift check passes; isolation audit passes both directions; reference register and matrix declared; 1R review recorded |
| **2 — UI/UX Placeholder** | 1R exit; fork pinned and compiling | Installed build on a host with no Python on `PATH`: all 14 normative surfaces reachable, `IEMEngineClient` returns transcript data, zero child processes and zero sockets, conformance suite green, accessibility checklist complete |
| **3 — All-at-once Wire-up** | Gate 2 exit | Vertical slice plus one end-to-end project per domain profile; all five shims emit valid events; CLI/MCP/index contract tests pass; DI swap changes no file under `contrib/emengine/` except `common/clientRegistry.ts` |
| **4 — Test, Fix, Ship** | Gate 3 exit; matrix and references declared | Every declared benchmark pair green; installers verified on Windows/macOS/Linux; notices and source offer present; mock unavailable in release |

## 9. Detailed Implementation Plan

File column: `C` = create, `M` = modify, `D` = delete. All paths are repository-relative to `C:\Users\rashe\Documents\EMS`. The 2-01 fork import is exempt from the write allowlist because it imports the upstream tree. Task IDs are stable labels, not execution order; execute by the Depends column. Glob entries name a primary file set expanded by the owning task. Generated TypeScript under `vscode/src/vs/workbench/contrib/emengine/common/generated/` is emitted by 2-02a and is never authored by hand.

### Stage 1R — Contract Re-baseline (serial)

| ID | WS | Owner | Files (C/M/D) | Depends | Acceptance |
| --- | --- | --- | --- | --- | --- |
| 1R-00 | W4 | Architecture lead | M `plan/progress-tracker.md`, `plan/project-overview.md`, `plan/ai-workflow-rules.md`; C `plan/design/contract-decisions.md` | — | 1R row exists; Stage 1 status reads "contract text frozen, artifacts absent"; each target's change is stated; all 12 decisions have dispositions |
| 1R-01 | W4 | Kernel lead | C `python/pyproject.toml`, `python/emengine/__init__.py`, `tests/python/smoke/test_import.py` | 1R-00 | Python 3.12 pinned; dependencies pinned (pydantic v2, pygls, build123d, cryptography, pygltflib, jsonschema); console scripts `emengine` and `emengine-mcp` declared; editable install; import smoke test passes |
| 1R-02 | W4 | Architecture lead | C `python/emengine/schema/models.py`, `tests/python/schema/test_models.py` | 1R-01 | All §5.2 models at `1.0.1`; CD-001…008 validators; dump/re-validate round-trip |
| 1R-02a | W4 | Architecture lead | C `python/emengine/schema/serialize.py`, `tests/python/schema/test_serialize.py` | 1R-02 | Sorted keys, 2-space indent, 12-decimal rounding, `-0.0` → `0.0`; byte-stable output test |
| 1R-02b | W4 | Architecture lead | C `python/emengine/schema/expression.py`, `tests/python/schema/test_expression.py` | 1R-02 | Sandboxed AST evaluator: `+ - * / **`, listed functions/constants, unit suffixes; `PARAM_SYNTAX` (`-32002`) and `PARAM_CYCLE` (`-32003`) tested |
| 1R-03 | W4 | Architecture lead | C `python/emengine/schema/errors.py`, `tests/python/schema/test_errors.py` | 1R-02 | 16 codes and `Diagnostic` match §6.2; `loc` tuple → RFC 6901 `json_pointer` mapping tested |
| 1R-04 | W4 | Architecture lead | C `python/emengine/schema/wire.py`, `tests/python/schema/test_wire.py` | 1R-02, 1R-03 | 14 requests, 14 responses, 3 notifications, error envelope; `results/load` `query` enum `sparam/radiation/field_slice/sar/emc` |
| 1R-05 | W4 | Architecture lead | C `python/emengine/schema/run_contract.py`, `python/emengine/schema/generated/json/runspec.schema.json`, `.../event.schema.json`, `.../metadata.schema.json`, `tests/python/schema/test_run_contract.py` | 1R-02 | Versioned run-spec, metadata, and five event kinds; stub spec validates |
| 1R-06 | W4 | Architecture lead | C `python/emengine/schema/export.py`, `scripts/codegen_ts.mjs`, `python/emengine/schema/generated/json/*.schema.json`, `python/emengine/schema/generated/typescript/*.ts`, `tests/python/schema/test_export.py` | 1R-02…1R-05 | One pipeline: export JSON Schema, then `json-schema-to-typescript`; deterministic; drift check fails on stale output |
| 1R-07 | W6 | Test lead | C `fixtures/contract/{rf3d_wr90_waveguide,rf3d_patch_2g4,wire_dipole_halfwave,pcb_microstrip_50ohm,bio_sar_flat_phantom,emc_slotted_enclosure}/**`, `fixtures/contract/health.json`, `fixtures/contract/rpc_transcript/*.jsonl`, `fixtures/contract/error_cases/*.json`, `fixtures/contract/manifest.json`, `tests/python/fixtures/test_contract.py` | 1R-05, 1R-06 | Every fixture validates at `1.0.1`; all 14 surfaces and 16 error codes covered; checksums recorded |
| 1R-08 | W6 | Test lead | C `fixtures/reference/{rf3d_wr90_waveguide,rf3d_patch_2g4,wire_dipole_halfwave}/**`, `fixtures/reference/manifest.json`, `tools/reference/generate.py`, `tests/python/fixtures/test_reference.py` | 1R-05, 1R-08a, 1R-12 | Pinned nec2c, openEMS, and EMerge run benchmark decks 1–3; every `run.json` records solver version, platform, deck hash; no hand-edited reference data. Cases 4–6 are generated by 4-01 |
| 1R-09 | W6 | Test lead | C `tests/python/fixtures/test_parity.py` | 1R-07, 1R-08 | Structural diffs zero; numeric deltas ≤ half the benchmark tolerance; exceptions listed |
| 1R-10 | W4 | Architecture lead | C `tools/ci/check_isolation.py`, `tests/python/tools/test_isolation.py` | 1R-01 | Fails on `emengine` → GPL/solver imports (including `ctypes`/`add_dll_directory`) and runners → `emengine.*`; wheel-license inventory |
| 1R-11 | W4 | Architecture lead | C `.github/workflows/ci.yml` | 1R-06…1R-10 | Install, pytest, export determinism, codegen drift, fixture validation, isolation audit run in CI |
| 1R-12 | W7 | Release lead | C `plan/design/benchmark-reference-register.md`; M `benchmarks/README.md` | 1R-00 | Matrix declared; reference policy applied (analytical for 3/4/6, published/commercial anchor for patch gain, CISPR/FCC limits); numerical values, deck hashes, and sources recorded; Q8/Q9 dispositions |
| 1R-08a | W7 | Physics lead | C `benchmarks/decks/01_dipole.json`, `02_wr90.json`, `03_patch.json`, `04_microstrip.json`, `05_sar.json`, `06_slotted_enclosure.json`, `plan/design/benchmark-decks.md` | 1R-12 | Every deck defines geometry, frequency, materials, mesh settings, feed/port, solver, and deck hash; referenced by 1R-08 and 4-02…4-07 |
| 1R-13 | W4 | Architecture lead | C `plan/changes/reviews/2026-12-13/1r_reopen_report.md` | 1R-01…1R-12, 1R-02a, 1R-02b, 1R-08a | Fresh-context review of `1.0.1`; zero unresolved Blockers |
| 1R-14 | W4 | Project lead | M `plan/progress-tracker.md`, `plan/changes/README.md` | 1R-01…1R-13, 1R-02a, 1R-02b, 1R-08a | 1R complete with evidence and review links |

### Stage 2 — UI/UX Placeholder

| ID | WS | Owner | Files (C/M/D) | Depends | Acceptance |
| --- | --- | --- | --- | --- | --- |
| 2-01 | W1 | UI lead | C `vscode/` upstream fork (import exemption), `vscode/PINNED_CODE_OSS`, `vscode/src/vs/workbench/contrib/emengine/README.md` | 1R-06, 1R-11 | Stable Code - OSS tag recorded; `npm run compile` passes; clean-build time recorded; build host vs installed runtime documented |
| 2-02 | W1 | UI lead | C `vscode/src/vs/workbench/contrib/emengine/common/emengineClient.ts`, `vscode/tsconfig.json`, `vscode/.eslintrc.cjs`, `tests/client/unit/client.test.ts` | 2-02a, 1R-06 | F-001 interface implemented; all 14 methods + 3 notifications; generated wire types imported; no `any`; lint gate |
| 2-02a | W1 | UI lead | C `vscode/scripts/sync-types.mjs`; M `vscode/package.json` | 2-01, 1R-06 | Copies `python/emengine/schema/generated/typescript/` into `.../common/generated/`; emits no diff on a clean tree; fork tsconfig path mapping resolves |
| 2-03 | W1 | UI lead | C `.../common/mockEMEngineClient.ts`, `tests/client/mock/replay.test.ts` | 2-02, 1R-07 | Replays transcript; error injection for all 16 codes (`errors.jsonl` is injection-only) and the protocol-error records of `protocol_errors.jsonl` (CD-060); no process, socket, or network |
| 2-04 | W6 | Test lead | C `tests/client/conformance/*.ts` (consumes `fixtures/contract/rpc_transcript/*.jsonl`) | 2-03, 2-04a | All transcript cases pass against the mock; the same suite is reused for RPC in 3-16 |
| 2-04a | W1 | UI lead | C `vscode/vitest.config.ts`; M `vscode/package.json` | 2-01 | `npm test` runs `tests/client/**`; CI can invoke the same command |
| 2-05 | W1 | UI lead | C `.../common/clientRegistry.ts`, `.../common/supervisor.ts`; M `vscode/package.json` | 2-04 | Flag selects mock; mock mode spawns nothing; DI registration is the only selection point |
| 2-06 | W1 | UI lead | C `.../browser/startPage.ts`, `.../browser/checkPythonRuntime.ts`; M `vscode/package.json` | 2-05, 1R-07 | Six runtime booleans; Check Python Runtime is a distinct command |
| 2-07 | W1 | UI lead | C `.../browser/newProjectWizard.ts`, `.../common/templates/*.json` | 2-05, 1R-07 | Four templates map to the six contract cases; diagnostics render |
| 2-08 | W1 | UI lead | C `.../browser/viewport/viewport.ts`, `.../browser/viewport/gltfLoader.ts`, `.../browser/projectProtocol.ts` | 2-01, 2-05, 1R-07 | `.glb`, Z-up, `_FACE_ID` picking with string-key normalization; quality colors; WebGL2 only; payloads load through the registered project scheme |
| 2-09 | W1 | UI lead | C `.../browser/inspectors/parameterInspector.ts`, `.../materialInspector.ts`, `.../stackupInspector.ts`, `.../portInspector.ts`, `.../boundaryInspector.ts`, `.../solverInspector.ts` | 2-05, 2-11 | Every field maps to a model; edits validate before dispatch |
| 2-10 | W1 | UI lead | C `.../browser/moduleEditor.ts`, `.../common/editCoordinator.ts` | 2-05, 2-09 | Seven modules edit/save/validate; external edit validates then rebuilds after 500 ms; invalid JSON never persists |
| 2-11 | W1 | UI lead | C `.../common/units.ts`, `tests/client/unit/units.test.ts` | 2-02 | All nine conversion factors covered; SI ↔ display round-trip |
| 2-12 | W1 | UI lead | C `.../browser/postProcess/sparam.ts`, `.../smith.ts`, `.../radiation.ts`, `.../sar.ts`, `.../emc.ts` | 2-05, 2-11, 1R-07 | S-params, Smith, radiation, SAR, EMC render with correct units, axes, limits |
| 2-13 | W1 | UI lead | C `.../browser/solverMonitor.ts` | 2-05, 1R-07 | All five event kinds; cancel affordance |
| 2-14 | W1 | UI lead | C `.../browser/packagesBrowser.ts` | 2-05, 1R-07 | Lists manifests; install disabled with an explicit message |
| 2-15 | W1 | UI lead | C `plan/design/accessibility-checklist.md`; M `.../browser/startPage.ts`, `.../checkPythonRuntime.ts`, `.../newProjectWizard.ts`, `.../viewport/viewport.ts`, `.../inspectors/parameterInspector.ts`, `.../inspectors/materialInspector.ts`, `.../postProcess/sparam.ts`, `.../solverMonitor.ts`, `.../packagesBrowser.ts`, `.../moduleEditor.ts` | 2-06…2-14 | WCAG 2.2 AA checklist complete per panel; theme respected; focus never trapped |
| 2-16 | W1 | UI lead | C `vscode/scripts/package-stage2.ps1`, `tests/client/smoke/process-audit.ps1`, `tests/client/smoke/stage2.md` | 2-01…2-15 | Installed build on a host with no Python on `PATH`; 14 surfaces reachable; audit script proves zero child processes and zero sockets |
| 2-17 | W1 | UI lead | M `.github/workflows/ci.yml` | 2-01, 2-16, 1R-11 | Fork compile and generated-type drift run in CI |

### Stage 3 — All-at-once Wire-up

| ID | WS | Owner | Files (C/M/D) | Depends | Acceptance |
| --- | --- | --- | --- | --- | --- |
| 3-01 | W2 | Kernel lead | C `python/emengine/rpc/server.py`, `.../rpc/transport_stdio.py`, `.../rpc/dispatcher.py`, `.../rpc/__main__.py`, `tests/python/rpc/test_server.py` | 1R-04, 1R-10 | `python -m emengine.rpc --stdio` starts; LSP framing; `emengine/health` < 5 s; unknown method returns JSON-RPC `-32601`; domain errors use `-32001…-32016`; every transport default error path is overridden so only the 21 contract codes and the `data.diagnostics` shape leave the kernel, with tests for a raised non-`EMEngineError` and a cancelled request (CD-066); protocol codes follow `wire.PROTOCOL_ERROR_CONDITIONS` (CD-060) |
| 3-01a | W1 | UI lead | C `tests/client/supervisor/restart.test.ts`; M `.../common/supervisor.ts` | 3-01 | Crash test proves 3 restarts and a status-bar notice, then a terminal error |
| 3-02 | W2 | Kernel lead | C `python/emengine/project/io.py`, `.../project/validate.py`, `.../project/lock.py`, `.../project/paths.py`, `tests/python/rpc/test_project.py` | 3-01, 1R-02 | Atomic writes; etag = SHA-256 of the module file bytes on disk (canonical bytes for files the kernel writes; CD-037 amended 2026-12-15); stale-lock timeout 30 s; path allowlist; `WRITE_CONFLICT` (`-32016`); `project/load` returns `etags` and create-only saves use `ABSENT_ETAG` (CD-054); `project/validate` answers `UNSUPPORTED_FEATURE` for the deferred kinds and for combinations outside `CAPABILITY_MATRIX` (CD-049, CD-050, CD-051, CD-053) |
| 3-02a | W2 | Kernel lead | C `python/emengine/project/estimate.py`, `tests/python/project/test_estimate.py` | 3-02 | One documented RAM model (mesh cells, unknowns, solver factor) with unit tests; consumed by `project/validate`, `mesh/preview`, and the 3-08 guard |
| 3-03 | W2 | Kernel lead | C `python/emengine/cad/build.py`, `.../cad/gltf.py`, `.../cad/topology.py`, `tests/python/cad/test_build.py` | 1R-02, 1R-02b, 3-02 | Contract geometry builds; semantic tag first, geometric-signature fallback; `face_map` string keys; `CAD_BUILD_FAILED` on bad input |
| 3-04 | W2 | Kernel lead | C `python/emengine/cad/preview.py`, `tests/python/cad/test_preview.py` | 3-03, 3-12, 3-02a | Preview mesh is produced by the same Gmsh runner and parameters as the solve mesh; `estimated_ram_mb` uses `project/estimate.py` |
| 3-05 | W2 | Kernel lead | C `python/emengine/eda/kicad.py`, `.../eda/gdsii.py`, `tests/python/eda/test_import.py` | 3-01, 3-02 | KiCad via `kiutils` (MIT), GDSII via `gdstk` (BSL); layers/ports; no silent drops |
| 3-06 | W2 | Kernel lead | C `python/emengine/rpc/solve.py`, `.../rpc/results.py`, `tests/python/rpc/test_solve.py` | 3-01, 3-02, 3-07, 3-11 | Snapshot + `run_spec.json`; local and remote cancel; runs list (finished runs only, CD-061); typed results; the kernel appends the terminal `error` and `complete` events when a runner ends without them (CD-061) |
| 3-07 | W3 | Runners lead | C `runners/emengine-runner-harness/pyproject.toml`, `runners/emengine-runner-harness/src/runner_harness/__init__.py`, `.../events.py`, `.../process.py`, `.../runspec.py`, `.../fd.py`, `tests/python/runners/test_harness.py` | 1R-05, 1R-10 | Shared MIT package vendored into each shim wheel; event writer, FD redirect, Job Object/process group, run-spec parser; no `emengine` import |
| 3-08 | W3 | Runners lead | C `runners/emengine-runner-emerge/pyproject.toml`, `.../src/emengine_runner_emerge/__init__.py`, `.../runner.py`, `tests/python/runners/test_emerge.py` | 3-07, 3-02a | WR-90 reaches solver stage; 80% RAM guard uses `project/estimate.py`, emits `OOM_RISK`, and agrees with the pre-run estimate within 25% on benchmark traces |
| 3-09 | W3 | Runners lead | C `runners/emengine-runner-openems/pyproject.toml`, `.../src/emengine_runner_openems/__init__.py`, `.../runner.py`, `.../material_compiler.py`, `tests/python/runners/test_openems.py` | 3-07 | Touchstone output; causal Debye fit error logged; SAR path |
| 3-10 | W3 | Runners lead | C `runners/emengine-runner-nec2c/pyproject.toml`, `.../src/emengine_runner_nec2c/__init__.py`, `.../runner.py`, `tests/python/runners/test_nec2c.py` | 3-07 | Dipole impedance/pattern; non-wire rejection |
| 3-11 | W3 | Runners lead | C `runners/emengine-runner-palace/pyproject.toml`, `.../src/emengine_runner_palace/__init__.py`, `.../runner.py`, `.../ssh.py`, `tests/python/runners/test_palace.py`, `tools/test-ssh/mock_ssh_server.py` | 3-07 | Local run; reconnect after drop; explicit remote kill; `-32014`; `palace_local` refused on Windows |
| 3-12 | W3 | Runners lead | C `runners/emengine-runner-gmsh/pyproject.toml`, `.../src/emengine_runner_gmsh/__init__.py`, `.../runner.py`, `tests/python/runners/test_gmsh.py` | 3-07 | Watertight mesh; quality ≥ 0.2; `MESH_FAILED` (`-32007`) on failure |
| 3-13 | W5 | Interfaces lead | C `python/emengine/cli/main.py`, `.../cli/commands.py`, `.../cli/__main__.py`, `tests/python/cli/test_cli.py` | 3-02, 3-06 | `validate`, `run`, `export`; `--json`; exit codes 0/2/3/4/5 |
| 3-14 | W5 | Interfaces lead | C `python/emengine/mcp/server.py`, `.../mcp/acl.py`, `.../mcp/__main__.py`, `tests/python/mcp/test_mcp.py` | 3-01, 3-02 | 8 tools; per-user ACL; headless lock; no solver import |
| 3-15 | W8 | Kernel lead | C `python/emengine/index/client.py`, `.../index/trusted_keys.json`, `tests/python/index/test_index.py` | 1R-04, 3-01, 3-02 | Pinned Ed25519 key; rotation documented; offline cache; tampered signature `PKG_SIGNATURE_INVALID` (`-32015`) |
| 3-16 | W1 | UI lead | C `tools/ci/check_ui_allowlist.py`, `tests/client/parity/*.ts`; M `.../common/clientRegistry.ts` | 2-01…2-17, 3-01…3-15 | Zero structural diffs mock vs RPC; every domain end to end; only `clientRegistry.ts` changes under `contrib/emengine/` |
| 3-17 | W2 | Kernel lead | C `tests/integration/test_vertical_slice.py` | 3-01, 3-02, 3-06, 3-07, 3-08, 3-12 | One `rf_3d` project: health → load → inspector → solve → results |

### Stage 4 — Test, Fix, Ship

| ID | WS | Owner | Files (C/M/D) | Depends | Acceptance |
| --- | --- | --- | --- | --- | --- |
| 4-01 | W7 | Release lead | C `benchmarks/harness/run.py`, `.../harness/report.py`, `python/emengine/cli/benchmark.py`; M `python/emengine/cli/main.py` | 3-08…3-13 | Runs suite; generates reference outputs for cases 4–6; records solver version/platform; emits pass/fail matrix |
| 4-02 | W7 | Physics lead | C `benchmarks/cases/01_dipole/deck.json`, `.../expected/`, `tests/python/benchmarks/test_case_01.py` | 4-01, 1R-08, 1R-08a, 1R-12 | §10 criteria met |
| 4-03 | W7 | Physics lead | C `benchmarks/cases/02_wr90/deck.json`, `.../expected/`, `tests/python/benchmarks/test_case_02.py` | 4-01, 1R-08, 1R-08a, 1R-12 | §10 criteria met |
| 4-04 | W7 | Physics lead | C `benchmarks/cases/03_patch/deck.json`, `.../expected/`, `tests/python/benchmarks/test_case_03.py` | 4-01, 1R-08, 1R-08a, 1R-12 | §10 criteria met |
| 4-05 | W7 | Physics lead | C `benchmarks/cases/04_microstrip/deck.json`, `.../expected/`, `tests/python/benchmarks/test_case_04.py` | 4-01, 1R-08a, 1R-12, 3-05 | §10 criteria met, including zero-diagnostic 2.5D import |
| 4-06 | W7 | Physics lead | C `benchmarks/cases/05_sar/deck.json`, `.../expected/`, `tests/python/benchmarks/test_case_05.py` | 4-01, 1R-08a, 1R-12, 3-09 | §10 criteria met, Material Compiler active and logged |
| 4-07 | W7 | Physics lead | C `benchmarks/cases/06_emc/deck.json`, `.../expected/`, `tests/python/benchmarks/test_case_06.py` | 4-01, 1R-08a, 1R-12 | §10 criteria met vs analytical slot model |
| 4-08 | W7 | Release lead | C `packaging/inno/emengine.iss`, `packaging/macos/build_dmg.sh`, `packaging/linux/build_appimage.sh`, `packaging/linux/emengine.desktop`, `packaging/runtimes/manifest.json` | 3-01, 3-13, 3-14, 3-17 | Fresh-VM install, uninstall, relocation, low-privilege, DLL-collision tests per OS |
| 4-08a | W7 | Release lead | C `THIRD_PARTY_NOTICES.md`, `packaging/license/source-offer.md`, `packaging/sbom/*.json`, `packaging/signing/README.md` | 4-08 | Notices, source offer, SBOM present; artifacts signed or release blocked |
| 4-08b | W7 | Release lead | C `vscode/src/vs/workbench/contrib/emengine/common/releaseFlags.ts`, `packaging/release-exclude.json` | 4-08 | Release build removes the mock entry point; fixture export disabled |
| 4-09 | W7 | Release lead | C `.github/workflows/release-matrix.yml` | 4-02…4-08, 4-08a, 4-08b, 1R-12 | Matrix runs on declared OS/CPU/GPU; failures block the affected pair |
| 4-10 | W7 | Project lead | M `plan/progress-tracker.md`; C `plan/changes/reviews/2026-12-13/release_report.md` | 4-01…4-09, 4-08a, 4-08b | Every declared pair green; human sign-off recorded; residual risks listed |

## 10. Benchmark Gate

`benchmarks/README.md` is normative. This table restates it for planning and adds the convergence rule that 1R-12 writes into the README.

| # | Case / deck | Solver | Measured quantity | Pass criteria |
| --- | --- | --- | --- | --- |
| 1 | Half-wave dipole (wire radius and segmentation recorded) | nec2c | Resonant input impedance | `73 + j42.5 Ω` within ±3% per component; symmetric doughnut pattern |
| 2 | WR-90 waveguide | emerge | TE10 cutoff, passband insertion loss | 6.557 GHz ±0.5%; `\|S21\| > -0.1 dB` |
| 3 | 2.4 GHz inset-fed patch | openems vs emerge | Resonant f0, peak gain | f0 ±1.5%; peak gain ±0.5 dB |
| 4 | 50 Ω microstrip + coupled-line filter (KiCad/GDSII) | openems and emerge | Zero-diagnostic 2.5D import; `S11` on the 50 Ω line; passband parity | Import passes; `\|S11\| < -15 dB`; passband within ±2% |
| 5 | IEEE 1528 flat phantom | openems | 1g/10g peak spatial-average SAR; Material Compiler active | Within ±10% of the IEEE reference |
| 6 | Slotted metallic enclosure | openems and emerge | Shielding-effectiveness dip; CISPR 32 / FCC Part 15 margin | Dip ±2 dB vs analytical slot model; margins reported |

Convergence: two successively finer meshes; f0 ≤ 0.75%, gain ≤ 0.25 dB, SAR ≤ 5%, impedance ≤ 1.5% per component. A failure blocks that solver/platform pair; release requires every declared pair green. A pair can be excluded only by explicit human sign-off in 4-10.

## 11. Verification Strategy

- Unit: `pytest tests/python/<pkg>`; TypeScript tests under `tests/client/`.
- Contract: model round-trip, wire schema conformance, codegen drift, isolation audit both directions.
- Stage 2: `vscode/scripts/package-stage2.ps1` build on a host with no Python on `PATH`; process/socket audit; conformance suite.
- Stage 3: vertical slice, per-domain end-to-end, differential mock/RPC parity, runner lifecycle, crash/cancel/OOM, CLI/MCP/index contract tests.
- Stage 4: benchmark matrix, per-OS install/uninstall/relocation, mock-fencing, license artifacts, regression vs prior matrix.
- Evidence: each gate links test output and review reports in `plan/progress-tracker.md`.

## 12. Security and Trust Boundaries

- Project-relative path allowlist at the RPC boundary; reject absolute paths and `..` escapes for mesh, slice, SAR, and import paths.
- Renderer loads payloads through an allowlisted project scheme, not arbitrary `file://` paths.
- IPC socket/named pipe uses a per-user ACL; stale-lock timeout is 30 seconds.
- SSH: `BatchMode=yes`, host-key trust UI and persistence, no credentials in project JSON.
- Package install requires a pinned Ed25519 key from `python/emengine/index/trusted_keys.json`, a valid signature, and a matching SHA-256.
- No arbitrary code execution from project files, packages, or imported CAD/EDA/phantom data.

## 13. Risks

| Risk | Severity | Owner | Mitigation |
| --- | --- | --- | --- |
| Contract defects block 1R | High | Architecture lead | Decision log; `1.0.1`; reopen review |
| Fixture provenance/divergence | High | Test lead | Two tiers; reference spike; parity test; checksums |
| Distribution-license obligations | High | Release lead | NOTICE, source offer, SBOM, signing, release audit |
| Path traversal / untrusted project data | High | Kernel lead | Path allowlist; renderer scheme; ACL; schema validation |
| Code - OSS fork drift/build cost | High | UI lead | Pin one release; measured build; Stage 2 CI |
| Solver version drift | High | Physics lead | Version pinned in fixtures, register, and `RunMetadata` |
| Geometry crash / non-watertight imports | Medium | Kernel lead | Process isolation; healing; watertightness gate |
| Local RAM/OOM on FEM | High | Runners lead | 80% ceiling; calibrated estimator; switch to openEMS/SSH |
| SSH/HPC behavior untested | Medium | Runners lead | Mock SSH harness; reconnect and remote-kill tests |
| UI scope creep | High | UI lead | 14-surface list; new surfaces need a spec |
| Mock data presented as real | High | UI lead | Release fencing; export disabled; installer test |
| Cross-platform packaging | Medium | Release lead | Per-OS CI and fresh-VM tests |
| GPU claims untested | Medium | Release lead | CPU-only minimum; optional GPU check if enabled (Q8) |

## 14. Open Questions

| ID | Question | Decision / owner | Resolve by | Status |
| --- | --- | --- | --- | --- |
| Q1 | Python and minimum OS versions | Python 3.12; Windows 11, Ubuntu 22.04+, macOS 14+ | 1R-01 | Closed |
| Q2 | Code - OSS pin and rebase cadence | Pin the current stable tag at 2-01 in `vscode/PINNED_CODE_OSS`; rebase quarterly | 2-01 | Closed |
| Q3 | Platform matrix | Windows 11 x86-64, Ubuntu 22.04 x86-64, macOS 14 arm64; CPU baseline | 1R-12 | Closed |
| Q4 | Index hosting, key provisioning/rotation | Static signed index on GitHub Releases; pinned key file; rotation with overlap in a new release | 3-15 | Closed |
| Q5 | References for benchmarks 3, 4, 6 | Closed by policy: analytical for f0/passband/shielding; published or commercial anchor for patch gain; CISPR/FCC limits; numerical values recorded at 1R-12 | 1R-12 | Closed |
| Q6 | Renderer | Three.js WebGL2 only | 2-08 | Closed |
| Q7 | Accessibility level | WCAG 2.2 AA | 2-15 | Closed |
| Q8 | GPU policy | CPU-only minimum; GPU optional, and if enabled one case must match CPU within tolerance | 1R-12 | Closed |
| Q9 | `nec2c` upstream license | Release lead verifies upstream; if GPL, ship under GPL terms with notices | 1R-12 | `[⚠️ UNVERIFIED]` |
| Q10 | Installer form | One installer with notices and source offer; per-engine side-load only if legal review requires | 4-08 | Closed |

## 15. Out of Scope

Live CRDT collaboration; cloud compute/hosting; a custom Maxwell/FEM/FDTD solver; MEEP and Elmer backends; mobile or browser-only clients; multi-tenant deployment; Docker/WSL as required runtimes; GPU acceleration as a release requirement.

## 16. Sizing, Ownership, and Critical Path

Sizes: S ≤ 1 week, M ≤ 3 weeks, L > 3 weeks. Sizes are planning estimates, not commitments.

| Workstream | Owner | Size | Notes |
| --- | --- | --- | --- |
| W4 Contracts | Architecture lead | M | Gates everything; serial with W6 |
| W6 Fixtures | Test lead | M | Contract tier before Stage 2; reference tier after the spike |
| W1 UI | UI lead | L | 14 normative surfaces; fork bootstrap is the largest unknown |
| W2 Kernel | Kernel lead | L | RPC, CAD, EDA, writes |
| W3 Runners | Runners lead | L | Five packages plus shared harness |
| W5 Interfaces | Interfaces lead | M | CLI + MCP |
| W7 Packaging/CI | Release lead; Physics lead (benchmarks) | L | Per-OS installers, license artifacts, decks, matrix |
| W8 Index | Kernel lead | M | Client + trust root |

Critical path: `1R-00 → 1R-01 → 1R-02 → 1R-03/1R-04/1R-05 → 1R-06 → 1R-07 → 1R-12 → 1R-08a → 1R-08 → 2-01 → 2-02 → 2-03 → 2-16 → 3-01 → 3-02 → 3-07 → 3-08 → 3-17 → 4-01 → 4-02…4-07 → 4-08 → 4-08a/4-08b → 4-09 → 4-10`. Fork bootstrap duration is recorded in 2-01.

## 17. Evidence

- Architecture and stages: `docs/EMEngine_Master_Plan.docx` §3–§9.
- Commercial baseline: `docs/00_Overview/Master_Comparison_Table.docx`.
- Open-source limits: `docs/06_Open_Source_Alternatives/Comparison_With_Commercial.docx`.
- Review record: `plan/changes/reviews/2026-12-13/`.
- Contract decisions: `plan/design/contract-decisions.md`.
- Scaffold contracts: `README.md`, `vscode/README.md`, `python/**/README.md`, `runners/**/README.md`, `fixtures/**/README.md`, `benchmarks/README.md`, `packaging/README.md`.
- Feature specs: `plan/feature-specs/F-001…F-008`.
