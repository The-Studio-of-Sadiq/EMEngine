# runners — Process 3 (Isolated Solver & Mesher Shims)

## Overview

Five standalone MIT-licensed packages that wrap GPL, Apache-2.0, and public-domain solvers. Each runs as a separate OS process, receives a self-contained `run_spec.json`, and returns structured events. License isolation and crash isolation both depend on this boundary.

## Interface

- Common invocation: `emengine-runner-<engine> --run-dir <runs/<run_id>> --events-file <runs/<run_id>/progress.jsonl>`.
- Inputs: `run_spec.json`, immutable `input_snapshot/`, optional hardware/SSH profile.
- Outputs: engine-native artifacts, `solver_raw.log`, JSON-lines events (`stage`, `metric`, `artifact`, `complete`, `error`).
- Shims: `./emengine-runner-emerge/README.md`, `./emengine-runner-openems/README.md`, `./emengine-runner-nec2c/README.md`, `./emengine-runner-palace/README.md`, `./emengine-runner-gmsh/README.md`.

## Invariants

- Never import `emengine.*`. Shims are independently installable and MIT-licensed.
- Never write telemetry to stdout. FD 1 and FD 2 are redirected with `os.dup2` into `solver_raw.log`.
- Every run writes an append-only `progress.jsonl`; partial lines are invalid.
- Event stream rules (CD-061): `seq` starts at 0 and increases by exactly 1 per event; a runner that ends normally writes exactly one `complete` event, last. A line is any valid JSON object that passes `event.schema.json`, ended by LF (key order and number text are free, except that `seq` must be an integer literal: the kernel validates `seq` in strict mode and refuses `1.0`, which the JSON Schema accepts (CD-064); the kernel forwards the canonical form). A reader of `progress.jsonl` ends a record at LF only, never at U+0085, U+2028 or U+2029 (CD-058). When a runner ends without a `complete` event (crash, kill, cancel), the kernel appends the fatal `error` event and the `complete` event to the same file with the next `seq` values.
- `--events-file` is the file a runner writes events to. The kernel always passes `<run-dir>/<paths.events_file>` of `run_spec.json` there, so the two never differ; a runner does not derive the events path from `run_spec.json`.
- On Windows, children are placed in a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`; on POSIX, `start_new_session=True` and `os.killpg` on cancel.
- Unexpected exit maps to `PROCESS_CRASHED` (`-32010`) or `PROCESS_KILLED_OOM` (`-32009`), never a silent success.
- Relative paths in `run_spec.json` are resolved against the run directory only.

## Side Effects

- Writes solver artifacts, logs, and events under the run directory.
- Consumes CPU/GPU/RAM; `emerge` enforces the 80% host-RAM ceiling between AMR passes.
- `palace_ssh` opens detached remote jobs and records remote PID/job ID.

## Verification

- Run: `pytest tests/runners` (per shim).
- Contract test: a stub `run_spec.json` produces a valid event stream and clean exit.
- Isolation test: importing a shim does not import `emengine`, and killing it leaves no orphan process.
