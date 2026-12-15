# fixtures/reference — Solver-Generated Reference Fixtures

## Overview

Outputs produced by recorded solver runs for the benchmark cases. They carry provenance and are used for parity checks and benchmark baselines, never as Stage 2 mock data.

Task `1R-08` generated benchmark cases 1 to 3 (`wire_dipole_halfwave`, `rf3d_wr90_waveguide`, `rf3d_patch_2g4`). Cases 4 to 6 are not in this tree yet. The generator, the file formats, and each case's set-up are described in `tools/reference/README.md`.

## Interface

- One directory per benchmark case, mirroring `fixtures/contract/` names. A case solved by two engines (`rf3d_patch_2g4`) holds one sub-run per engine under `runs/<engine>/` and a case summary `run.json` that compares them.
- Each run directory contains `run.json` (solver, solver version, platform, deck file, deck hash, date, command lines, measured quantities, pass criteria), `progress.jsonl`, `mesh.glb`, `outputs/` (`sparam.json` + `sparam.s<N>p`, `radiation.json`, `field_slice.json` + `field_slice.f32`, as far as the case produces them; file names as in `fixtures/contract/<case>/runs/<run_id>/outputs/`), and `raw/<mesh level>/` (solver input and output).
- `manifest.json` records path, SHA-256, schema version, case ID, generator, and `"provenance": "reference"` for every file, and a `units` table that names every case module of the generator, whether its output is present, its reported mesh level, and the mesh levels that could not be completed, with the reason.
- A run that did not reach the deck's reporting mesh level `finer_2` says so in its `run.json` (`mesh_levels_not_completed`, `reported_level_is_deck_reported_level`), and its pass criteria are recorded as `evaluated_below_reported_level` with `passed: null`: they are not deck verdicts. In the recorded runs this applies to the EMerge sub-run of `rf3d_patch_2g4` (it reports `finer_1`; `finer_2` was not solved because its estimated solver memory is above the installed RAM, which is an estimate and not a measurement) and therefore to the cross-engine criteria of the case summary. The openEMS sub-run reports `finer_2`. See `tools/reference/README.md`, "Mesh levels that were not completed".

## Invariants

- Generated only by `1R-08` or the Stage 4 harness; never hand-edited.
- Each fixture names a pinned solver version and platform.
- Reference fixtures are not consumed by `MockEMEngineClient` or any Stage 2 code.
- Regeneration replaces the unit directory and updates the manifest; old outputs are not mixed in. The generator refuses to regenerate one engine of a multi-engine case while the case directory holds anything else than the case summary and valid `runs/<engine>/` sub-runs, and it does not write the manifest while any file is not named by a run record (`outputs`, `raw_files`, `artifact` events) or a named file is missing.
- Every file under `outputs/` and every measured quantity can be rebuilt from the kept `raw/<mesh level>/` files with the case module's functions; `tests/python/fixtures/test_reference.py` does that and compares bytes.
- The measured values, with fixture path and solver version of each unit, are cited in `plan/design/benchmark-reference-register.md` (section "1R-08 Measured"); a test keeps that table equal to the fixtures. `benchmarks/README.md` does not cite the fixtures: it holds the frozen benchmark definitions and is changed only with owner sign-off.

## Side Effects

- Written only by the reference-generation spike and the benchmark harness.

## Verification

- Run: `pytest tests/python/fixtures`.
- Provenance check: every `run.json` names solver, version, platform, and deck hash.
- Parity check: contract vs reference structural diffs zero; numeric deltas within half the benchmark tolerance; exceptions listed in `tests/python/fixtures/test_parity.py` and in `tools/reference/README.md`.
