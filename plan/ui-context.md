# UI Context — EMEngine

> **Status:** Draft — pending EGM Goldfish review
> **Owner:** UI lead
> **Sources:** `docs/EMEngine_Master_Plan.docx` §3, §6.3, §8; `docs/EMEngine.docx` §4–§5
> **Last updated:** 2026-12-13

## 1. Shell

Native Code - OSS workbench fork, AGPL-3.0 over a MIT base. EMEngine contributes `src/vs/workbench/contrib/emengine/` with first-class editors, menus, and Start Page control. Webviews are explicitly rejected for the 3D viewport and editors because of iframe serialization overhead and secondary-citizen UX.

## 2. Screens and Panels

| Surface | Purpose |
| --- | --- |
| Start Page | Entry point; recent projects, templates, runtime status |
| New Project Wizard | Four domain templates (`rf_3d`, `pcb_rfic`, `bio_sar`, `emc_emi`) |
| 3D CAD / Field Viewport | Native Z-up rendering of B-rep geometry, meshes, fields |
| Parameter Inspector | Named parameters, expressions, evaluated SI value, display unit |
| Material Inspector | PEC/PMC, isotropic, Debye/Cole-Cole, sheet impedance |
| Stackup Inspector | PCB/RFIC conductor, dielectric, via layers |
| Port Inspector | Waveport, lumped port, voltage-gap wire, plane wave |
| Boundary Inspector | PML, MUR ABC, PEC/PMC, impedance, periodic |
| Solver Inspector | Engine, analysis type, sweep, mesh, hardware/SSH profile |
| Post-Processor | S-parameters, Smith chart, 3D radiation, SAR table, EMC limit lines |
| Solver Monitor | Live stage/metric/artifact events, cancel, log access |
| Packages Browser | Signed parametric models, material libraries, PDK stackups, benchmarks |
| JSON Module Editor | Schema-aware editing of the seven module files with validate/debounced rebuild |
| Check Python Runtime | `emengine/health` status for kernel and solver runtimes |

## 3. Viewport Contract

- Canonical coordinate system: Z-up. The Three.js camera is configured Z-up; do not rotate models at load time.
- Mesh payload: binary glTF 2.0 (`.glb`), one primitive per `GeometryNode`, `node.extras = { node_id, material_id, kind }`.
- Picking uses `_FACE_ID` (`UNSIGNED_INT`) into the `face_map` returned by `emengine/geometry/build`.
- Preview meshes encode element quality in `COLOR_0`.
- Field slices and SAR volumes arrive as raw little-endian Float32 files referenced by path; the renderer reads them directly, not through JSON arrays of numbers.
- Parameter edits trigger a debounced `emengine/geometry/build`; changed node IDs limit the rebuild.

## 4. Client Boundary and Stage 2 Mock

- All panels consume `IEMEngineClient` from `contrib/emengine/common/emengineClient.ts`.
- Stage 2 registers `MockEMEngineClient`, backed by `fixtures/contract/`, with `emengine.useMockBackend=true`.
- Stage 2 must work with no Python runtime, no solver, and no RPC process.
- Stage 3 changes only DI registration to `RpcEMEngineClient`; panel code does not change.
- Long operations return run IDs and stream events; never block the UI thread on a solver.

## 5. Interaction and Feedback

- Every validation error maps to a `Diagnostic` with severity, file pointer, optional node ID, and quick fix.
- Solver events arrive as `emengine/solve/event` notifications with stage, metric, artifact, complete, and error kinds.
- Cancel is explicit and must confirm both local and remote termination.
- Runtime health is visible before a run; missing runtimes return actionable messages, not generic failures.
- Product language is plain and technical; no marketing adjectives in UI copy.

## 6. Visual and Accessibility Constraints

- Native workbench theming; no custom chrome that ignores the active theme.
- Accessibility target: WCAG 2.2 AA. Every panel has a keyboard path; focus is never trapped by the viewport.
- 3D views must have a non-visual summary (node list, bounding box, selected entity details) so the UI is usable without WebGL.
- Color must not be the only carrier of mesh quality, severity, or selection state.
- Keyboard navigation for every inspector and dialog; focus is never trapped by the viewport.
- Conformance target: WCAG 2.2 AA, verified per panel in Stage 2.

## 7. Performance Budgets

- Kernel health response within 5 seconds of startup.
- Geometry rebuild is debounced; only changed nodes are rebuilt.
- Viewport streams mesh payloads by path; multi-gigabyte meshes are never serialized through the RPC JSON channel.
- Solver telemetry is append-only JSONL; UI log panes tail the file rather than buffering the full log.

## Open Questions

- Whether the viewport uses WebGL2 only or also WebGPU in v1.0.
- Minimum supported display size and DPI behavior.
- Accessibility conformance level and testing method.
- Exact quick-fix interaction pattern for diagnostics.
