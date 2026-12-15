# python — Process 2 (Long-Lived RPC & CAD Kernel)

## Overview

AGPL-3.0 Python kernel. It owns project schemas, validation, parametric evaluation, B-rep geometry, EDA import, package verification, and project write coordination. It never links GPL solvers or meshers in-process.

## Interface

- Entry points: `python -m emengine.rpc --stdio` (LSP-framed JSON-RPC), `emengine` (headless CLI), `emengine-mcp` (FastMCP over stdio).
- Subpackages:
  - `./emengine/rpc/README.md` — JSON-RPC server and transport.
  - `./emengine/schema/README.md` — Pydantic v2 models and JSON Schema export.
  - `./emengine/cad/README.md` — build123d/OCCT geometry and glTF export.
  - `./emengine/eda/README.md` — KiCad and GDSII 2.5D import.
  - `./emengine/cli/README.md` — `validate | run | export | benchmark`.
  - `./emengine/mcp/README.md` — local MCP tools for external agents.
  - `./emengine/index/README.md` — Ed25519 package index client.
- Allowed dependency licenses: AGPL-3.0 for this package, plus LGPL and permissive dependencies only.

## Invariants

- Never import `emerge`, `gmsh`, `openems`, `nec2c`, or `palace` Python/C APIs in-process. They run only through `runners/`.
- Pydantic v2 validation is the only path to persistence. No unvalidated dict writes.
- Project JSON is written atomically (temp file + `os.replace`) with sorted keys, 2-space indent, `round(value, 12)`, and `-0.0` coerced to `0.0`.
- Parameter expressions evaluate through a sandboxed AST visitor; `eval` and arbitrary execution are prohibited.
- Schema/`JSON Schema` outputs are frozen at `1.0.1`; TypeScript types are generated from them.
- Before any solver launch, write an immutable `runs/<run_id>/input_snapshot/` and a self-contained `run_spec.json`.

## Side Effects

- Writes project files and run directories.
- Spawns Process 3 subprocesses with `--events-file`.
- Opens a local Unix domain socket / Windows named pipe for `emengine-mcp`.
- Verifies Ed25519 package signatures and writes installed packages.

## Verification

- Run: `pytest` (suite to be created in Stage 3).
- Contract check: every RPC method in `./emengine/rpc/README.md` exists and matches its schema.
- Codegen check: `python -m emengine.schema.export` produces no diff.
