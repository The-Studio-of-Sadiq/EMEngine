# vscode — Process 1 (Native Code - OSS Workbench)

## Overview

AGPL-3.0 native workbench fork over a MIT Code - OSS base. All EMEngine UI is a first-class workbench contribution under `src/vs/workbench/contrib/emengine/`, not a webview. The contribution owns the Start Page, project wizard, inspectors, 3D viewport, post-processor, solver monitor, package browser, and runtime health check.

## Interface

- `src/vs/workbench/contrib/emengine/common/emengineClient.ts`: the only boundary to Process 2. Stage 2 registers `MockEMEngineClient`; Stage 3 swaps to `RpcEMEngineClient`.
- Generated types: `src/vs/workbench/contrib/emengine/common/` from `python/emengine/schema/generated/*.schema.json` via `json-schema-to-typescript`.
- Panels: Start Page; New Project Wizard (4 domain templates); Native 3D CAD/Field Viewport; Parameter, Material, Stackup, Port, Boundary, and Solver Inspectors; Post-Processor (S-parameters, Smith chart, 3D radiation, SAR table, EMC limit lines); Solver Monitor; Packages Browser; Check Python Runtime.
- Transport: LSP `Content-Length` framed JSON-RPC over stdin/stdout to `python -m emengine.rpc --stdio`.
- Configuration flag: `emengine.useMockBackend`.

## Invariants

- No UI component calls a solver, reads project JSON directly, or bypasses `IEMEngineClient`.
- No webview for the 3D viewport or editors; use native workbench editors.
- Startup health must answer `emengine/health` within 5 seconds.
- On unexpected kernel exit, restart at most 3 times and show a status-bar notification.
- Viewport is Z-up; mesh primitives map one-to-one to `GeometryNode` with `node.extras = { node_id, material_id, kind }`; `_FACE_ID` is `UNSIGNED_INT` and indexes `face_map`.
- Stage 2 must render every screen from `fixtures/contract/` with the RPC process absent.

## Side Effects

- Spawns and supervises the Process 2 subprocess.
- Registers workbench commands, menus, and Start Page entries.
- Writes UI preferences through the normal workbench settings service (not project JSON).

## Verification

- Run: `npm run compile` and the EMEngine workbench test target (to be defined with the fork).
- Codegen check: regenerate types from schemas and fail on diff.
- Stage 2 check: launch with `emengine.useMockBackend=true` and no Python runtime installed.
