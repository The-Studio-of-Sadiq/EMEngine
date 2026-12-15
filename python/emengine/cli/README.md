# emengine/cli — Headless Commands

## Overview

Scriptable command surface for CI, batch sweeps, and AI agents: `emengine validate`, `emengine run`, `emengine export`, `emengine benchmark`.

## Interface

- `emengine validate <project_dir>` — schema + capability validation; exit non-zero on errors.
- `emengine run <project_dir> [--solver ENGINE]` — snapshot, launch runner, stream events, write `RunMetadata`.
- `emengine export <project_dir> --run <run_id>` — Touchstone, CSV, and field exports per `post.json`.
- `emengine benchmark <suite>` — run the physics parity suites and emit a pass/fail matrix.
- Shared options: `--json` for machine-readable output, `--verbose`.

## Invariants

- Headless mode acquires `.emengine.lock` atomically; a second writer exits cleanly with `WRITE_CONFLICT`.
- Exit codes are stable: `0` success, `2` validation error, `3` solver failure, `4` cancelled, `5` lock conflict.
- `run` never mutates the source project; it writes only under `runs/<run_id>/`.
- Output is deterministic for the same inputs and solver version.

## Side Effects

- Spawns Process 3 through the runner contract.
- Writes run directories, lock files, and exported artifacts.
- May open an SSH connection for `palace_ssh`.

## Verification

- Run: `pytest tests/cli`.
- Smoke: `emengine validate fixtures/contract/rf3d_wr90_waveguide` exits `0`.
- Contract: `--json` output matches the documented schema.
