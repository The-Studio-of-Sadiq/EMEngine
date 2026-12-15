# python/emengine

## Overview

The AGPL-3.0 Python package set for Process 2. Each subpackage has one responsibility and a frozen contract. Cross-package imports follow the dependency order below; no subpackage imports solver code.

## Subdirectories & Boundaries

- `./rpc/README.md` — pygls JSON-RPC server, method dispatch, diagnostics, event relay.
- `./schema/README.md` — Pydantic v2 models, validation, JSON Schema export.
- `./cad/README.md` — build123d B-rep evaluation, OCCT history, glTF `.glb` export.
- `./eda/README.md` — KiCad `.kicad_pcb` and GDSII layer import into 2.5D sheets.
- `./cli/README.md` — headless commands `validate`, `run`, `export`, `benchmark`.
- `./mcp/README.md` — local FastMCP server for external AI agents.
- `./index/README.md` — `emengine-index` Ed25519 signature verification and install.

## Dependency Direction

`schema` → `cad`, `eda` → `rpc`, `cli`, `mcp` → `index` (independent). Nothing in this tree imports from `runners/`.

## Verification

- Run: `pytest`.
- Import audit: fail CI if any solver/mesher module is imported from `emengine.*`.
