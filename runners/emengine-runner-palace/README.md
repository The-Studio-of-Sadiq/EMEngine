# emengine-runner-palace — AWS Palace Runner

## Overview

Wraps AWS Palace for parallel 3D FEM with MPI, iterative solvers, AMR, and CUDA/HIP GPU. Runs natively on Linux/macOS, or on a remote Linux host over SSH. No Docker or WSL.

## Interface

- CLI: `emengine-runner-palace --run-dir <dir> --events-file <dir>/progress.jsonl`.
- Modes: `palace_local`, `palace_ssh`.
- SSH contract: `BatchMode=yes`, `StrictHostKeyChecking=accept-new` with host-key trust UI, detached launch (`nohup`/SLURM), recorded remote PID/job ID, reconnectable polling, explicit remote kill on cancel.
- Supports `driven_frequency`, `time_domain_broadband`, `eigenmode`; ports `waveport`, `lumped_port`, `plane_wave`.

## Invariants

- Credentials never enter project JSON; SSH profiles are user-local references.
- A dropped connection pauses polling; it never marks the run complete or failed prematurely.
- Cancel sends an explicit remote kill and verifies job termination.
- Never imports `emengine.*`; Apache-2.0 code is confined to this process.

## Side Effects

- Opens outbound SSH connections and starts remote jobs.
- Streams remote logs/events into the local run directory.
- Allocates cluster CPU/GPU resources.

## Verification

- Run: `pytest tests/palace`.
- Local check: a small eigenmode fixture completes and emits `RunMetadata`.
- SSH failure test: unreachable host returns `SSH_CONNECTION_FAILED` (`-32014`) without hanging.
