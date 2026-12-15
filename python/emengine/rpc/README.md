# emengine/rpc — JSON-RPC Server

## Overview

pygls server that exposes the frozen EMEngine API to Process 1 over `Content-Length` framed JSON-RPC on stdin/stdout, and relays structured solver telemetry. It is the only entry point the workbench may call.

## Interface

- Requests:
  - `emengine/health` → `{ python_version, runtimes: { kernel, emerge, openems, nec2c, gmsh, build123d } }`
  - `emengine/project/create` → `{ project_file, manifest }`
  - `emengine/project/load` → manifest + all seven module files
  - `emengine/module/save` → `{ saved, etag, diagnostics }`
  - `emengine/project/validate` → `{ valid, diagnostics, estimated_ram_mb, warnings }`
  - `emengine/geometry/build` → `{ mesh_binary_path, face_map, bbox_si, build_ms }`
  - `emengine/mesh/preview` → `{ preview_mesh_path, cell_count, min_quality, est_ram_mb }`
  - `emengine/eda/import` → `{ stackup_path, imported_layers, geometry_node_id, candidate_ports }`
  - `emengine/solve/start` → `{ run_id, pid, log_path, snapshot_dir }`
  - `emengine/solve/cancel` → `{ cancelled }`
  - `emengine/runs/list` → `{ runs: RunMetadata[] }`
  - `emengine/results/load` → typed payload (`sparam`, `radiation`, `field_slice`, `sar`, `emc`)
  - `emengine/packages/list` → `{ packages: PackageManifest[] }`
  - `emengine/packages/install` → `{ installed_path, verified_ed25519, verified_sha256 }`
- Notifications: `emengine/solve/event`, `emengine/project/diagnostics`, `emengine/geometry/updated`.
- Error codes `-32001` to `-32016` exactly as frozen in `docs/EMEngine_Master_Plan.docx` §6.2. `Diagnostic` carries `code`, `severity`, `file_rel_path`, `json_pointer`, optional `node_id`, `message`, optional `quick_fix`.

## Invariants

- `emengine/health` must answer within 5 seconds of process start.
- All request/response objects validate against `emengine/schema` before dispatch or return.
- `module/save` honors `expected_etag` and returns `WRITE_CONFLICT` (`-32016`) on mismatch.
- Solver stdout/stderr never enter the JSON-RPC channel.
- No method blocks the event loop on a solver run; launches return immediately with `run_id`.

## Side Effects

- Mutates project JSON through the schema layer.
- Creates run snapshots and starts/terminates Process 3 children.
- Emits notifications to the workbench.

## Verification

- Run: `pytest tests/rpc`.
- Protocol test: an LSP-framed client can complete `health`, `project/create`, `project/validate` against a golden fixture.
