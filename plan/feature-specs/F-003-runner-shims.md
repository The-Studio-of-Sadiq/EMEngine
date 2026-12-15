# F-003 — Runner Shims and Subprocess Contract

- **Status:** Draft
- **Owner:** Runners lead
- **Stage:** 1R / 3
- **Sources:** `docs/EMEngine_Master_Plan.docx` §3, §4, §6.2; `plan/architecture.md` §6–§8; `runners/README.md`

## Problem

Five solver/mesher backends carry incompatible licenses and failure modes. The kernel must launch them without linking their code and must receive trustworthy telemetry even when they crash or are OOM-killed.

## Goals / Non-goals

- Five MIT shims: emerge, openems, nec2c, palace, gmsh.
- A versioned `run_spec.json`, event stream, and `metadata.json`.
- Lifecycle control: cancel, crash detection, OOM classification, no orphans.
- Non-goal: modifying solver internals or writing physics.

## Requirements

1. Each shim is an independent MIT package and never imports `emengine.*`.
2. Common CLI: `--run-dir`, `--events-file`; inputs resolve inside the run directory.
3. `run_spec.json` carries schema version, engine, analysis type, snapshot paths, hardware, and expected artifacts.
4. Events are append-only JSONL with kinds `stage`, `metric`, `artifact`, `complete`, `error`.
5. FD 1/2 are redirected to `solver_raw.log`; no telemetry on stdout.
6. Windows: Job Object kill-on-close. POSIX: new session + process-group kill.
7. Unexpected exit maps to `PROCESS_CRASHED` or `PROCESS_KILLED_OOM`.
8. Palace SSH supports detached launch, reconnect polling, and explicit remote kill.
9. Emerge enforces the 80% RAM ceiling between AMR passes.

## Contracts Touched

- `runspec.schema.json`, `event.schema.json`, `metadata.schema.json`
- `runners/emengine-runner-*/`
- `python/emengine/rpc/` solve start/cancel

## Acceptance Criteria

- Each shim emits a valid event stream for a stub run spec.
- Import audit proves no `emengine.*` import and no GPL dependency inside Process 2.
- Killing a shim leaves no child process on Windows or POSIX.
- Cancel terminates local and remote jobs and records the outcome.
- Event schema drift fails CI.

## Open Questions

- Shared harness package versus copied template per shim.
- Remote SSH test harness availability.
