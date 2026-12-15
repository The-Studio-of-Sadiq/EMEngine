# emengine/mcp — Local MCP Server

## Overview

`emengine-mcp` exposes EMEngine operations to external AI agents over stdio using FastMCP. It contains no physics logic and no LLM API dependency.

## Interface

Tools: `get_project_summary`, `list_parameters`, `set_parameters`, `validate_project`, `run_simulation`, `get_sparam_metrics`, `get_sar_metrics`, `get_emc_margin`.

- Live IDE: forwards mutations to Process 2 over the local Unix domain socket / Windows named pipe.
- Headless: acquires `.emengine.lock` and calls the same kernel APIs directly.

## Invariants

- Every mutation is validated by `emengine/schema` before write; no raw JSON edits.
- The MCP server never imports a solver or runs a solver in-process.
- Tool names and payload shapes are frozen in `1.0.1`.
- Errors return the frozen `ErrorCode` taxonomy, not ad-hoc strings.

## Side Effects

- Mutates the open project through Process 2.
- Starts/cancels solver runs.
- Reads run results for metric tools.

## Verification

- Run: `pytest tests/mcp`.
- Protocol check: an MCP client lists all eight tools and completes `validate_project` on a golden fixture.
- Concurrency check: headless lock prevents a second writer.
