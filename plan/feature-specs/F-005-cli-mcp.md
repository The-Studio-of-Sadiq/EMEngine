# F-005 — CLI and MCP Tool Surface

- **Status:** Draft
- **Owner:** Interfaces lead
- **Stage:** 3
- **Sources:** `docs/EMEngine_Master_Plan.docx` §7; `python/emengine/cli/README.md`, `python/emengine/mcp/README.md`; `plan/architecture.md` §10

## Problem

Headless automation and external AI agents need the same validated operations as the GUI, without a second write path or a solver dependency in the agent process.

## Goals / Non-goals

- Stable CLI commands with documented exit codes.
- Eight MCP tools over stdio.
- One write coordinator and one lock policy.
- Non-goal: a remote/network API.

## Requirements

1. CLI: `validate`, `run`, `export`, and (added in Stage 4) `benchmark`; `--json` output for automation.
2. Exit codes: `0` success, `2` validation, `3` solver failure, `4` cancelled, `5` lock conflict.
3. MCP tools: `get_project_summary`, `list_parameters`, `set_parameters`, `validate_project`, `run_simulation`, `get_sparam_metrics`, `get_sar_metrics`, `get_emc_margin`.
4. Live IDE: MCP forwards to Process 2 over the local socket/named pipe.
5. Headless: atomic `.emengine.lock` acquisition with a defined stale timeout.
6. All mutations validate through the schema layer; errors use frozen codes.
7. The MCP process never imports or runs a solver.

## Contracts Touched

- `python/emengine/cli/`, `python/emengine/mcp/`
- `.emengine.lock` policy
- Local socket/named-pipe ACL

## Acceptance Criteria

- CLI smoke test exits 0 on a contract fixture.
- `--json` output matches its schema.
- MCP client lists all eight tools and completes a validate/mutate round-trip.
- Two headless writers: second exits 5 without corruption.
- Stale-lock recovery test passes.

## Open Questions

- Stale-lock timeout value.
- Socket/named-pipe ACL mechanism per OS.
