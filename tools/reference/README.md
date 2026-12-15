# tools/reference — Reference Fixture Generator

## Overview

`generate.py` runs the pinned solvers on the benchmark decks in `benchmarks/decks/` and writes the reference tier `fixtures/reference/` (task `1R-08`, CD-012). Every number in that tree comes out of this tool; nothing there is edited by hand. A result that misses a deck criterion is recorded as it is.

`generate.py` runs in the kernel interpreter and never imports a solver. Each solver runs in its own runtime under `runtimes/` as a subprocess.

| Case | Deck | Engine | Module | Output |
| --- | --- | --- | --- | --- |
| `wire_dipole_halfwave` | `01_dipole.json` | `nec2c` | `cases/wire_dipole_halfwave.py` | `fixtures/reference/wire_dipole_halfwave/` |
| `rf3d_wr90_waveguide` | `02_wr90.json` | `emerge` | `cases/rf3d_wr90_waveguide.py` + `solver_scripts/rf3d_wr90_waveguide_emerge.py` | `fixtures/reference/rf3d_wr90_waveguide/` |
| `rf3d_patch_2g4` | `03_patch.json` | `openems` | `cases/rf3d_patch_2g4__openems.py` + `solver_scripts/rf3d_patch_2g4_openems.py` | `fixtures/reference/rf3d_patch_2g4/runs/openems/` |
| `rf3d_patch_2g4` | `03_patch.json` | `emerge` | `cases/rf3d_patch_2g4__emerge.py` + `solver_scripts/rf3d_patch_2g4_emerge.py` | `fixtures/reference/rf3d_patch_2g4/runs/emerge/` |

`fixtures/reference/rf3d_patch_2g4/run.json` is the case summary that compares the two patch sub-runs. Other cases are added as further modules in `cases/` (see "Adding a case").

In the recorded runs (Windows 11, 4 cores, 16 GB RAM, shared with other programs) three of the four units report the deck's reporting mesh level `finer_2`. The EMerge patch unit reports `finer_1`: its `finer_2` level was not solved because the solver memory estimated for it is about twice the installed RAM; see "Mesh levels that were not completed".

## How to run

From the repository root, with the kernel interpreter:

```powershell
python\.venv\Scripts\python.exe tools\reference\generate.py --list
python\.venv\Scripts\python.exe tools\reference\generate.py --case wire_dipole_halfwave
python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_patch_2g4 --engine openems --mesh-level finer_1
python\.venv\Scripts\python.exe tools\reference\generate.py --all
python\.venv\Scripts\python.exe tools\reference\generate.py --manifest-only
```

| Option | Meaning |
| --- | --- |
| `--case <case_id>` | Run every module of one case. |
| `--all` | Run every discovered module. A failing module does not stop the others; the exit code is then `1`. |
| `--list` | List the discovered modules and exit. |
| `--manifest-only` | Only rebuild `manifest.json` from the case directories on disk. |
| `--engine <engine>` | With a multi-engine case: run only that engine's module. |
| `--mesh-level <level>` | Run one deck mesh level: `base`, `finer_1`, `finer_2`, or the aliases `coarse` (= `base`) and `fine` (= `finer_2`). Without it the case module runs its default levels. |
| `--out <dir>` | Output root. Default `fixtures/reference`. Use a scratch directory for trial runs. |
| `--timeout-s <seconds>` | Replace the per-launch solver timeout of the case module. |
| `--keep-work` | Keep the scratch work directory of each run. |

Each run prints the solver version, the measured quantities, and `PASS` / `FAIL` / `NOT EVALUATED` for every deck criterion and convergence limit (`NO VERDICT (below finer_2; ...)` for a criterion computed at a coarser level), and one line `mesh level <level> NOT COMPLETED: <reason>` for every level that could not be completed. After a multi-engine case it prints the case summary (the cross-solver criteria).

The recorded fixtures were generated one unit at a time (`--case`, and `--engine` for the patch), with no other solve running: dipole under a second, WR-90 6.1 minutes, openEMS patch 56.2 minutes (`finer_1` 17.5 minutes, `finer_2` 38.6 minutes), EMerge patch 17.9 minutes. `--all` runs the same modules one after another and was not timed with the current modules. The run needs about 9.8 GB of memory for the solver process (EMerge patch `finer_1`; WR-90 `finer_2` needs 8.4 GB). openEMS chooses its number of threads by a speed test in the first minute of each FDTD launch; on a busy machine it settles on fewer threads (measured on the recording host: about 20 million cells per second with one thread against 45 to 66 with seven), so start a run on an otherwise quiet machine. A single `--case` run replaces only that unit and rebuilds the manifest.

## What one run does

1. Loads the deck and verifies `deck_hash`: SHA-256 of `emengine.schema.serialize.canonical_bytes` of the deck without the `deck_hash` key (CD-027). A mismatch stops the run.
2. Creates an empty staging directory next to the target and a scratch work directory in the system temp folder, and calls the module's `run_case(ctx)`.
3. Checks that `run.json` and `progress.jsonl` exist and that every event line parses with `run_contract.parse_event_line`.
4. Replaces the target directory with the staging directory. The old directory is removed completely, so files of an older run never mix in. If `run_case` raises, the old directory stays untouched and the partial output is moved to the work directory, whose path is printed.
5. For a multi-engine case, rebuilds the case summary `<case_id>/run.json` from the sub-runs on disk.
6. Rebuilds `manifest.json` from whatever case directories exist.

While a unit is generated, a lock file `.<name>.lock` next to it holds the process id. Two generator processes may work on different cases of the same output root at the same time; a second process on the same unit stops with an error. Do not run the two engines of one case at the same time: each process rebuilds the case summary after its own swap and may read the other sub-run while it is being replaced, and each rewrites `manifest.json`. After any concurrent use, run `--manifest-only` once; it re-checks the whole tree. A lock whose process no longer runs is taken over.

A run with `--mesh-level` replaces the unit with a directory that holds only that level. Convergence needs `finer_1` and `finer_2` from the same invocation.

## Output layout

One "unit" is what one module writes and what one run replaces.

```text
fixtures/reference/
  manifest.json                      rebuilt on every run
  <case_id>/                         unit of a single-engine case (module <case_id>.py)
    run.json                         run record, format emengine.reference_run/1
    progress.jsonl                   RunEvent lines (CD-024), real timestamps
    mesh.glb                         solver mesh of the reported level, where a mesh exists
    outputs/sparam.json              SparamPayload
    outputs/sparam.s<N>p             Touchstone v1, "# Hz S RI R <z0>", 2-port order S11 S21 S12 S22
    outputs/radiation.json           RadiationPayload
    outputs/field_slice.json + .f32  FieldSlicePayload + little-endian float32 data (CD-041)
    raw/<mesh level>/...             solver input and output of each level, as written by the solver
  <case_id>/                         multi-engine case (modules <case_id>__<engine>.py)
    run.json                         case summary, format emengine.reference_case/1
    runs/<engine>/                   unit of one engine; same content as a single-engine unit
```

File names under `outputs/` follow `fixtures/contract/<case>/runs/<run_id>/outputs/`, so the two tiers can be compared file by file. `outputs/` holds the payloads of the reported mesh level only; the other levels appear in `run.json` (measured quantities) and under `raw/`.

Keep `raw/` below about 20 MB per case. Large solver files (field dumps, time-domain volumes) go to `ctx.work_dir` and are named in `dropped_raw`.

### `run.json` (run record)

Canonical JSON. No host name, user name, or absolute path: repository files are written as `<repo>/...`.

| Key | Content |
| --- | --- |
| `record_format`, `schema_version`, `provenance`, `generator` | `emengine.reference_run/1`, `1.0.1`, `reference`, `tools/reference/generate.py` |
| `case_id`, `deck_file`, `deck_hash`, `deck_run_id` | The case and the deck run that was executed. |
| `solver`, `solver_version`, `solver_version_source` | Engine name; the version string the solver itself reported during this run; how it was obtained. |
| `runtime` | Executable or interpreter path, SHA-256 computed at run time, the pinned checksums. |
| `platform`, `host` | Platform string; OS, architecture, CPU, logical CPUs, RAM. |
| `date`, `started`, `timestamp` | UTC date, start, and end of the run. |
| `command_lines` | Every solver launch of the run, in order. |
| `mesh_level`, `mesh_settings` | The reported level and its deck mesh settings. `reported_level_is_deck_reported_level` is `false` when it is not `finer_2`. |
| `mesh_levels.<level>` | Per completed level: `mesh_settings`, `mesh_settings_hash`, `mesh` (solver mesh facts), `command_line`, `exit_code`, `wall_time_s`, `peak_rss_mb`, `measured_quantities`, `raw_files`, and case-specific extras. |
| `mesh_levels_not_completed.<level>` | Per deck level that was attempted or sized but has no result: `reason` (required), `mesh_settings`, and what the case module measured (mesh size, run-time estimate, memory, exit code, command line, raw files). Empty when every selected level completed. A level is never in both tables, and it has no `measured_quantities`. |
| `wall_time_s`, `peak_rss_mb` | Sum of the wall times and largest peak working set over every solver launch made for a mesh level: the solve of each completed level, a set-up-only launch, and the launches of levels that were not completed (`run_totals`). The `complete` event of `progress.jsonl` carries the same two numbers; `write_run_record` refuses a run where they differ. |
| `wall_time_completed_levels_s`, `peak_rss_completed_levels_mb` | The same, counting only the solve launches of the completed levels. |
| `outputs` | Paths of the payload, Touchstone, and mesh files. |
| `measured_quantities` | Deck quantity ids and values at the reported level. |
| `references` | The deck's reference rows, copied. |
| `pass_criteria` | One entry per deck criterion: `value` (the evaluated left side of the deck `rule`), `operator`, `bound`, `passed`, `status`, `missing`, `measured`, `reference_value`, `quantity_mesh_levels`, `rule_holds_at_evaluated_levels`. `status` is `evaluated` (a deck verdict, at `finer_2`), `evaluated_below_reported_level` (`passed` is `null`) or `not_evaluated`. |
| `convergence` | One check per deck limit between `finer_1` and `finer_2`. |
| `verdict` | `blocking_criteria_passed` and `convergence_passed` (`true`, `false`, or `null` when something could not be evaluated) and the lists of failed, not-evaluated and below-reporting-level items. `criteria_not_evaluated` names every criterion without a verdict, so it includes the ones in `criteria_evaluated_below_reported_level`. In a sub-run of a multi-engine case the deck's criteria and convergence limits also cover the other engine's quantities; those items stay `not_evaluated` in the sub-run, so its `blocking_criteria_passed` and `convergence_passed` are `null` even when every check on its own quantities passed (recorded run: openEMS patch, both of its convergence checks pass, `convergence_passed` is `null`, `convergence_not_evaluated` names the two EMerge quantities). Read the per-check entries of a sub-run and the verdict of the case summary. |
| `notes`, `dropped_raw`, `details` | Facts needed to read the numbers; raw files not kept; case-specific data. |

Pass/fail is computed by code from the deck's `rule` text (`evaluate_pass_criteria`). A rule is `<expression> <op> <number>`; the expression may use measured quantity ids, reference ids, numbers, `+ - * /`, parentheses, and `|x|`. A criterion that needs a quantity this run did not measure (the other solver's value) is `not_evaluated` in the sub-run and is evaluated in the case summary. A relative convergence change is `|q(finer_2) - q(finer_1)| / |q(finer_2)|`.

The deck evaluates its criteria on `finer_2`. A criterion whose rule uses a quantity that was measured at a coarser level is not a deck verdict: its `status` is `evaluated_below_reported_level` and `passed` is `null`. `value` is still recorded, and `rule_holds_at_evaluated_levels` says whether the rule holds for the numbers at hand; that is information, never a pass. This applies to a unit that reports a coarser level and to the cross-engine criteria of a case summary when either engine is below `finer_2`.

`command_lines` shows files of the unit under their final path (`<repo>/fixtures/reference/<unit>/...`), not under the temporary staging directory, and files of the scratch work directory as `<external>/...`.

### Case summary (`<case_id>/run.json` of a multi-engine case)

Format `emengine.reference_case/1`. It is rebuilt from the sub-runs on disk after every run of one of them, and holds no number that is not in a sub-run or computed from them.

| Key | Content |
| --- | --- |
| `sub_runs.<engine>` | `run_record` (path), `solver_version`, `mesh_level`, `measured_quantities`, `mesh_levels_not_completed` (`{level: reason}`) of each sub-run on disk. |
| `measured_quantities` | Union of the sub-runs' quantities plus the deck's derived cross-solver quantities. |
| `pass_criteria`, `convergence`, `verdict` | The deck rules evaluated on that union; a rule that needs a missing engine is `not_evaluated`. |
| `comparison` | `deck_reported_level`, `reported_level_by_engine`, and `all_engines_at_deck_reported_level`. When that flag is `false`, the cross-solver criteria compare results of different, non-final mesh levels and are not the deck's benchmark verdict. |

### `manifest.json`

`{ files[], generator, provenance: "reference", schema_version, tier: "reference", units[] }`. Each `files` entry is `{ path, sha256, size_bytes, schema_version, case_id, generator, provenance: "reference" }`, sorted by `path`. It lists every file in every case directory; it does not list itself or `fixtures/reference/README.md`.

`units` has one entry per case module that `generate.py` discovers, whether its output exists or not: `{ case_id, deck_file, engine, unit, present }`. A present unit adds `solver_version`, `date`, `mesh_level`, `mesh_levels_run`, `mesh_levels_not_completed` (`{level: reason}`), `reported_level_is_deck_reported_level`, `blocking_criteria_passed`, and `convergence_passed`. An absent unit adds `reason`. So the manifest states which case is missing or incomplete, and why.

## Adding a case

Add one module to `tools/reference/cases/`. No shared file needs a change: `generate.py` finds modules by file name.

- `<case_id>.py` for a case solved by one engine.
- `<case_id>__<engine>.py` for one engine of a multi-engine case (`rf3d_patch_2g4__openems.py`, `rf3d_patch_2g4__emerge.py`). The two modules are independent, and each run replaces only `runs/<engine>/`.

The module defines:

```python
CASE_ID = "rf3d_wr90_waveguide"    # equals the file name part and deck["case_id"]
ENGINE = "emerge"                  # "nec2c" | "emerge" | "openems"
DECK_FILE = "02_wr90.json"         # file name in benchmarks/decks/
# DECK_RUN_ID = "..."              # only if the deck has several runs for ENGINE

def run_case(ctx) -> None:
    ...
```

`cases/wire_dipole_halfwave.py` is the worked example. `run_case(ctx)` does this, in order:

1. `run = ctx.deck_run()`; read geometry, materials, ports, sweep, and mesh settings from `ctx.deck`. If the deck lacks something the solver needs, use a clearly commented fallback constant, write it into `notes`, and report it.
2. `progress = ctx.progress(run["run_id"])`; emit `stage`, `metric`, and `artifact` events as the run proceeds.
3. For each entry of `ctx.select_levels(run, default_levels)`: write the solver input below `ctx.run_dir / "raw" / level`, launch the solver with `ctx.run_solver(cmd, cwd=..., timeout_s=..., log_path=...)`, parse the raw output, build the payloads, and compute the deck's `measured_quantities` as each `method` says.
4. Write the reported level with `ctx.lib.write_payload`, `ctx.lib.write_touchstone`, `ctx.lib.write_f32`, `ctx.lib.write_glb`.
5. `totals = ctx.lib.run_totals(levels, levels_not_completed)`; `progress.complete("completed", exit_code, totals["wall_time_s"], totals["peak_rss_mb"])`.
6. `ctx.write_run_record(...)`. It evaluates the criteria and convergence, and writes `run.json` and `progress.jsonl`.

### `ctx` (`CaseContext`)

| Member | Meaning |
| --- | --- |
| `ctx.case_id`, `ctx.engine` | Case and engine of the module. |
| `ctx.deck`, `ctx.deck_hash`, `ctx.deck_file` | Verified deck, its hash, its repository-relative path. |
| `ctx.run_dir` | Empty staging directory of the unit. Write all outputs below it. |
| `ctx.final_dir` | The directory the unit will have after the run. Only used to display paths. |
| `ctx.work_dir` | Scratch directory outside the fixture tree for large temporary solver files. |
| `ctx.mesh_level` | Deck level name from `--mesh-level`, or `None`. |
| `ctx.repo_root` | Repository root. |
| `ctx.deck_run()` | The deck `runs` entry of `ctx.engine`. |
| `ctx.select_levels(run, default)` | Deck `mesh_levels` entries to execute. |
| `ctx.progress(run_id)` | The `ProgressWriter`: `.stage(stage, status, message=, progress=)`, `.metric(name, value, unit=, step=)`, `.artifact(kind, rel_path, sha256=, size_bytes=)`, `.error(code, message, fatal=, details=)`, `.complete(status, exit_code, wall_time_s, peak_rss_mb)`. |
| `ctx.run_solver(cmd, cwd=, timeout_s=, env=, log_path=, check=)` | Launches a subprocess and returns `SubprocessResult(command_display, exit_code, wall_time_s, peak_rss_mb, peak_commit_mb, stdout, stderr, timed_out)`. Honours `--timeout-s`; kills the process tree on timeout; records the command line. |
| `ctx.rel(path)` | Path relative to `ctx.run_dir`, POSIX form. |
| `ctx.write_run_record(deck_run_id=, solver_version=, solver_version_source=, runtime=, levels=, reported_level=, outputs=, notes=, dropped_raw=, extra=, levels_not_completed=)` | Writes `run.json` and `progress.jsonl`. See its docstring for the `levels` entry keys. `levels_not_completed` maps a deck level to a mapping with a non-empty `reason`; it becomes `mesh_levels_not_completed`. |
| `ctx.lib` | Every helper of `generate.py`. |

Helpers reached through `ctx.lib`: `deck_named(deck, section, name)`, `sha256_file(path)`, `sha256_bytes(data)`, `display_path(path)`, `validate_payload(query, data)`, `write_payload(path, query, data)`, `write_touchstone(path, sparam, comments=)`, `write_f32(path, values)`, `write_glb(path, primitives, extras=)`, `write_canonical_json(path, value)`, `write_text_lf(path, text)`, `write_bytes(path, data)`, `evaluate_pass_criteria(deck, measured)`, `evaluate_convergence(deck, measured_by_level)`, `REPORTED_LEVEL`, `SOLVER_SCRIPTS_DIR`, and the schema modules `serialize`, `wire`, `run_contract`, `models`.

Peak memory on Windows: `peak_rss_mb` is the largest peak working set of any process in the launched tree, sampled every 0.5 s (a venv `python.exe` only launches the real interpreter as a child); `peak_commit_mb` is the exact peak committed memory of the largest process, taken from the job object. If Windows refuses to put the process into a job object, a warning is printed, `peak_rss_mb` covers the launched process only, and `peak_commit_mb` is `null`.

### Solver-side scripts

EMerge and openEMS have Python APIs, so their cases need a script that runs inside the solver runtime:

- Location: `tools/reference/solver_scripts/<case>_<engine>.py`.
- It uses only the runtime's packages and the standard library. It never imports `emengine`.
- Command line: `--deck <path> --mesh-level <base|finer_1|finer_2> --workdir <dir> --out <raw_result.json>`.
- It reads geometry, frequencies, materials, ports, and mesh settings from the deck file, runs the solver, and writes one plain JSON raw result (frequencies, complex S-parameters, pattern samples, mesh counts, the solver version it read from the package).
- The case module launches it with that runtime's interpreter, for example:

```python
result = ctx.run_solver(
    [ctx.repo_root / "runtimes/openems/venv/Scripts/python.exe",
     ctx.lib.SOLVER_SCRIPTS_DIR / "rf3d_patch_2g4_openems.py",
     "--deck", ctx.repo_root / ctx.deck_file, "--mesh-level", level,
     "--workdir", ctx.work_dir / level, "--out", raw_dir / "raw_result.json"],
    cwd=ctx.work_dir, timeout_s=21600.0, log_path=raw_dir / "solver.log",
)
```

Do not use `runtimes/` as `cwd` for EMerge: the folder `runtimes/emerge` shadows the package.

## Pinned runtimes

| Engine | Runtime | Checksum checked at run time |
| --- | --- | --- |
| `nec2c` 1.3.1 | `runtimes/nec2c/bin/nec2c.exe`, static MinGW-w64 build of the Debian upstream source `nec2c_1.3.1.orig.tar.bz2` (kept in `runtimes/_downloads/`, pinned SHA-256 `271bd2ea…0337`) | Binary SHA-256 `1693137806b25a17a2bf38e6d238a43d6feb2b36571633fede1ff30d13759858`; a different binary stops the run. The source archive is compared with its pinned SHA-256 when it is on disk (`runtime.source_tarball_check`); a different archive stops the run. |
| EMerge 3.0.10 | `runtimes/emerge/venv` (Python 3.12, PyPI wheels `emerge` 3.0.10, `gmsh` 4.15.2, `sparta-solver` 0.3.9) | The versions the packages report at run time must equal the pinned versions. The SHA-256 of each distribution's installed-files list (`RECORD`, which holds the expected hash of every installed file) is pinned in both EMerge case modules (`DIST_RECORD_SHA256`) and compared before the first launch; a mismatch stops the run and the result is in `runtime.distribution_record_sha256_matches_pinned`. That pin fixes the list of hashes, not the files on disk, so the modules also re-hash every file a `RECORD` lists with a hash (`check_record_files`, 615 files) and stop on a difference; this second check only stops a run and writes nothing into `run.json`; the EMerge fixtures on disk were generated with it in place. The SHA-256 of the interpreter and of the solver script are recorded without a pin. The patch unit also records the MKL version (`runtime.linear_solver`). |
| openEMS 0.37.0 | `runtimes/openems/openEMS` (Windows release binaries, CSXCAD 0.7.0) with the Python packages in `runtimes/openems/venv`; release zip kept as `runtimes/_downloads/openEMS_x64_v0.37.0_msvc.zip` | The SHA-256 of `openEMS.dll`, `CSXCAD.dll`, and `nf2ff.dll` are pinned in the case module (`OPENEMS_BINARY_SHA256`) and compared before the first launch; a mismatch stops the run. The release zip is compared with its pinned SHA-256 `e4f14fd6…cda5a` when it is on disk (`runtime.release_zip_check`). The version banner openEMS prints during the run is recorded; a run without a banner stops. The module does not compare the version text itself (the test below does). |

The pins are the checksums of the runtimes as installed on 2026-12-14. `runtime.*_verified_at_run_time` is `false` when an archive was not on disk; the run then relied on the binary or `RECORD` pins alone.

`tests/python/fixtures/test_reference.py` holds the pinned version of each solver and fails when a `run.json` names another one, and it checks that every run record carries the pinned checksums next to the computed ones.

## Case `wire_dipole_halfwave`

- Deck to NEC-2 cards: `GW` (the deck wire, radius, and segment count), `GE 0` (free space), `EX 0` (voltage source on the segment at the deck's port location), `FR` (the deck sweep), `RP` (far field, power gain, average gain), `EN`.
- Segment count per level: `max(min_segments_per_wire, ceil(segments_per_wavelength * L / lambda))`, made odd. It must equal the deck's `segment_count_<level>` parameter.
- Default levels: `base`, `finer_1`, `finer_2` (each run takes well under a second).
- `Z_in` is the feed-segment impedance nec2c prints (5 significant digits). `S11` is referenced to the port's `z0_target_ohm`.
- `gain_dbi` and `peak_gain_dbi` are NEC power gain (relative to the power accepted at the feed, no mismatch loss; the same definition as the IEEE gain of the patch units), computed from the printed far-field magnitudes and input power and cross-checked against nec2c's printed 2-decimal gain table. Deck 01 words `peak_gain_dbi` as "realized gain"; the peak realized gain (power gain times `1 - |S11|^2`) is recorded per level in `mesh_levels.<level>.far_field` and is not what the payload carries. Which definition the payload should carry is an open owner question (see the register).
- nec2c prints the marker `-999.99` dB where the linear gain is below `1e-20` (the wire axis). The marker is not a gain and is not stored. Such a sample carries `-200` dBi, the largest gain that rule allows (an upper bound). `pattern_null_depth_db` is therefore a lower bound of the null depth; `mesh_levels.<level>.measured_quantity_bounds` says so.
- The deck does not define the far-field angular grid. The module uses a commented fallback: theta 0…180° in 1° steps, phi 0…360° in 5° steps.
- nec2c computes the wavelength with its own constant `CVEL = 299.8` MHz·m, so the wire is 0.499987 wavelengths long in the solver. This is recorded in `notes`.

## Case `rf3d_wr90_waveguide`

- Set-up: the deck's vacuum box, PEC side walls, and two TE10 `RectangularWaveguide` ports of EMerge. That port is an analytic mode port (closed-form TE10 field, propagation constant, and wave impedance), not a numerical eigenmode solve. Second-order elements, one direct solve per sweep frequency, no adaptive refinement.
- Default levels: `finer_1`, `finer_2`. `base` is not run because the deck's convergence rule does not use it.
- S-parameters are the matrix EMerge reports, referred to the frequency-dependent TE10 wave impedance (about 627 ohm at 8.2 GHz). `z0_ohm` in the payload and `R 50` in the Touchstone option line are the ports' nominal `z0_target_ohm`, not the normalisation: the contract has one real `z0` per port and no field for a modal reference. A reader that renormalises with `z0_ohm` gets wrong results. `details.s_parameter_reference` and a Touchstone comment line record this; how the contract should express it is an open owner question (see the register).
- `te10_cutoff_hz` comes from the unwrapped phase of `S21` over the guide length, as the deck method says: `beta = -arg(S21) / L`, `fc = sqrt(f^2 - (beta * c0 / (2 * pi))^2)`, median over the sweep. So it measures the phase the FEM field accumulates, not the port's analytic mode.
- The field slice is `|E|` (peak amplitude, V/m) with port 1 excited at 1 W mode power. The deck defines no slice plane; the module uses a commented fallback (plane `y = 0`, 64 samples along x, 48 along z, at 10.3 GHz), named in `notes`.
- In the recorded run `finer_2` (298 676 unknowns) took 339 s with a peak working set of 5209 MB and a peak commit of 8388 MB; `finer_1` took 30 s.

## Case `rf3d_patch_2g4`, engine `openems`

- Set-up: substrate box with the deck `eps_r`; `tan_d` becomes a constant conductivity at the sweep centre frequency (FDTD has no constant-loss-tangent material). Ground plane and patch are zero-thickness PEC sheets built from the deck's boolean tree. The deck's lumped port is an openEMS lumped port (resistor `z0` in parallel with a soft E-field source between ground plane and feed line). The PML with the deck's layer count is appended outside `air_box`. Gaussian pulse over the deck sweep, run until the deck's `end_criteria_db`.
- `S11 = uf_ref / uf_inc` of the port, referenced to `z0_target_ohm`. `f0_openems_hz` is the discrete minimum of `20*log10|S11|` plus three-point parabolic interpolation in dB.
- `gain_dbi` is IEEE gain (`D * Prad / P_accepted`, no mismatch loss) from the NF2FF transform at `f0`. `efficiency` is `Prad / P_accepted`.
- Default levels: `finer_1`, `finer_2`. Each solver launch has a time limit of 21 600 s (`SOLVE_TIMEOUT_S`; `--timeout-s` replaces it). The limit guards against a run that has gone wrong. It is set well above the time `finer_2` needs on the recording host, so it does not decide which mesh level is reported. Before `finer_2` is solved, a `--setup-only` launch builds its mesh and timestep, and the module estimates the FDTD time from the speed measured on `finer_1`: `ceil(simulated time / timestep) * cells / (cell-timesteps per second)` (recorded in `mesh_levels.finer_2.estimate`). Only if the estimate is above the limit is the level not solved; the recorded reason then says that this is a time limit of the run, not a limit of the host.
- In the recorded run both levels completed. `finer_1` (1 428 162 cells) took 1048.7 s (31 500 timesteps). `finer_2` (3 098 446 cells) was estimated at 3388 s and took 2313.1 s (47 808 timesteps, 7 engine threads); the peak working set was 507 MB. `finer_2` gives `f0` = 2 389 949 227.2 Hz and peak gain = 7.755 dBi. Both convergence checks pass: `f0` changes by 0.083 % (limit 0.75 %) and the peak gain by 0.004 dB (limit 0.25 dB) from `finer_1` to `finer_2`. An earlier state of this module had a 2400 s limit per launch, under which `finer_2` was estimated too long and not solved; `tests/python/fixtures/test_reference.py` fails if the module's default limit is below a recorded solve time or estimate, or if a recorded level was not completed because of a time limit.
- FDTD results of repeated runs of the same deck differ in the last digits: openEMS tests its end criterion only at progress checkpoints whose spacing depends on the measured speed, so the number of timesteps differs. Three `finer_1` runs on 2026-12-14 spread over 317 Hz in `f0` and 0.018 dB in peak gain. The note in `run.json` quotes 0.012 dB, the spread of the first two.

## Case `rf3d_patch_2g4`, engine `emerge`

- Set-up: deck boxes and zero-thickness plates in OpenCASCADE; PEC sheets are PEC boundary conditions. The deck's lumped port is an EMerge `LumpedPort` on the port rectangle. **Deviation from the deck:** the deck asks for a PML (8 layers); the script applies EMerge's second-order absorbing boundary condition on the six outer faces of the air box instead. This is not a gap in the deck that a fallback fills, it replaces something the deck defines. It is recorded in `details.deck_deviations`, in `notes`, and in the case summary (`comparison.engines_with_deck_deviations`). No PML variant was run, so the effect on `f0` and gain is not measured, and the openEMS unit of the same case does use a PML. Adaptive (rational-fit) frequency sweep evaluated on the deck grid.
- `f0_emerge_hz`: same method as for openEMS. Far field: one extra solve at `f0`, Stratton-Chu transform on the deck's `nf2ff_box`; `gain = 4*pi*U / P_accepted` (IEEE gain).
- Default levels: `base`, `finer_1`, `finer_2`. Before a level above the first is solved, a `--mesh-only` launch builds its mesh and counts its unknowns (`raw/<level>/mesh_only_result.json`), and the module estimates the solver memory from the level before it: `memory of the solver process at that level * unknowns / unknowns of that level` (recorded in `memory_estimate`, with the measured basis). Proportional scaling is a low estimate for a sparse direct solver. If the estimate is above 80 % of the installed RAM, the level is not solved, and the reason says that this is an estimate and that the level's memory was not measured. During a solve the solver script stops itself with exit code 75 on either of two conditions: (a) its own memory (larger of working set and private bytes) passes 80 % of the installed RAM, or (b) the whole machine has less than 300 MB of available memory for four samples. Condition (b) depends on the other programs running, so a stop by it does not show that the level exceeds the machine; the recorded reason names the condition that fired and the measured memory. Levels above a stopped level are only meshed so that their size is on record.
- In the recorded run, `base` and `finer_1` completed and `finer_2` was not solved. `base` (191 682 unknowns) took 127.6 s; the solver process held 3067 MB of private bytes (2823 MB working set). `finer_1` (520 146 unknowns; estimate 8321 MB) took 930.6 s; the solver process held 9737 MB of private bytes (8318 MB working set), below its ceiling of 12 964 MB; during that solve the machine's available memory fell to 15 MB of the installed 16 205 MB. `finer_1` gives `f0` = 2 349 567 888.0 Hz and peak gain = 7.835 dBi (`base`: 2 328 779 760.1 Hz and 7.851 dBi). `finer_2` (1 717 172 unknowns) was estimated at 32 145 MB, above the installed RAM, and not solved; that figure is an estimate, not a measurement. Two earlier runs of the same day, whose records the later run replaced, ended differently with the same mesh and solver: in one, `finer_1` was stopped by condition (b) with the solver process at 8.4 GB; in the other, `finer_1` completed and a started `finer_2` solve was stopped by condition (b) after 26.7 s at 9.2 GB. `finer_1` was not run on the machine with nothing else running. The unit reports `finer_1`, so its criteria are not deck verdicts. At `finer_1`, `f0` lies outside the deck's ±1.5 % band (`pass_f0_emerge_vs_ref` has `value` 0.021102 against `bound` 0.015, `rule_holds_at_evaluated_levels`: `false`, `status`: `evaluated_below_reported_level`).
- Linear solver: MKL PARDISO, selected instead of EMerge's default because it needs less memory; the MKL version is in `runtime.linear_solver`.

## Mesh levels that were not completed

A level that was stopped (memory guard, time limit) or not solved (memory or time estimate above the limit) is not faked and the problem is not made smaller. The reason states what was measured and what was estimated; a stop caused by other programs on the machine, or an estimate, is not called a proven limit of the machine. The run record says so in five places:

1. `mesh_levels_not_completed.<level>.reason`, with the measured mesh size, memory, or time estimate.
2. `mesh_level` is the finest completed level and `reported_level_is_deck_reported_level` is `false`.
3. `convergence` checks that need the missing level are `not_evaluated`, and `verdict.convergence_passed` is `null`.
4. Every criterion computed at the coarser level has `status: evaluated_below_reported_level` and `passed: null`.
5. `manifest.json` repeats the reasons in `units`, and the case summary in `comparison`.

`tests/python/fixtures/test_reference.py` lists the units that are below the deck level in `KNOWN_INCOMPLETE_UNITS`, with the reason (in the recorded runs: the EMerge patch unit). A unit that is not listed there must report `finer_2`. The same file recomputes every recorded time and memory estimate from its recorded inputs and checks that a level was solved exactly when its estimate was under the limit. When a regeneration completes a level, the test fails until the table is updated.

## What may lie in the output tree

- A single-engine case replaces its whole case directory on regeneration. A per-engine module replaces only `runs/<engine>/`; before its solver starts, `generate.py` checks the rest of the case directory and refuses to run (`CaseTreeError`, nothing changed) when it holds anything except the case summary and `runs/<deck engine>/` directories whose `run.json` belongs to this case, engine and deck revision.
- `manifest.json` is written only when every file in a case directory is named by the run record of its unit (`outputs`, `raw_files` of completed and not-completed levels, `artifact` events) or is the case summary, and every named file exists (`tree_problems`). `--manifest-only` therefore cannot stamp a stale or hand-placed file; it prints `MANIFEST NOT WRITTEN` and exits with 1.
- If a sub-run was replaced and the case summary cannot be rebuilt, the old summary is deleted and the failure message says that the unit directory was replaced.
- `tests/python/fixtures/test_reference.py` rebuilds every `outputs/` file and every level's `measured_quantities` from the kept `raw/<level>/` files with the case modules' own functions and compares bytes, so an output cannot be changed without its raw file.

## Contract/reference parity (1R-09)

`tests/python/fixtures/test_parity.py` compares the synthetic contract fixtures (`fixtures/contract/`, written by `tools/fixtures/generate_contract.py`) with this reference tier for the three cases. It is the only link between the tiers: neither generator reads the other tier.

What it checks:

- Structure: the same payload types, the same keys and nesting, the same array ranks, the same number types, the same port count and `z0_ohm`, canonical JSON, the same Touchstone format (`# Hz S RI R 50`, same columns), and `progress.jsonl` (run contract schema validity, strictly increasing `seq`, identical key sets on shared event kinds, and explicit `progress:*` divergence rows).
- Conventions: ascending frequencies that cover the deck sweep, passive S-parameters, clockwise one-port S11 locus rotation with frequency on the broadband patch (which fails if `s_re` and `s_im` are swapped), theta from 0 to pi and phi from 0 to 2 pi, `gain_dbi[theta][phi]`, the same orientation of the pattern (dipole peak at theta = pi/2, patch peak near theta = 0), and the same slice plane for the WR-90 field slice. The WR-90 field-slice grid equality is by construction rather than solver evidence: deck 02 defines `probes: []`, and `tools/reference/solver_scripts/rf3d_wr90_waveguide_emerge.py` hard-codes a 64 x 48 fallback grid (`y = center_y`, band centre) chosen equal to the contract mock grid.
- Numbers: each deck benchmark quantity in `NUMERIC_CHECKS` is computed from the contract payloads with the function the case module uses on the solver payloads, and compared with the value in the reference `run.json`. The limit is half the deck tolerance, read from the deck.

Every accepted difference on compared artifacts is one entry of `EXCEPTIONS` in the test file. An entry that no longer applies fails the test. The table below mirrors it field for field.

| Id | Kind | Reference unit | Subject | Reason |
| --- | --- | --- | --- | --- |
| PX-01 | structure | `wire_dipole_halfwave` | `payload:field_slice` | No benchmark deck defines a 2D field slice plane (deck 01 has probes: []); the contract mock emits a field_slice payload and .f32 binary for every case, whereas the reference generator chose to emit a fallback slice only for WR-90 and omits field_slice for wire_dipole_halfwave (nec2c was run without near-field cards). |
| PX-02 | structure | `rf3d_patch_2g4/runs/openems` | `payload:field_slice` | No benchmark deck defines a 2D field slice plane (deck 03 defines only an NF2FF box probe); the contract mock emits a field_slice payload for every case, whereas the reference generator chose to emit a fallback slice only for WR-90 and omits field_slice for the openEMS patch run. |
| PX-03 | structure | `rf3d_patch_2g4/runs/emerge` | `payload:field_slice` | No benchmark deck defines a 2D field slice plane (deck 03 defines only an NF2FF box probe); the contract mock emits a field_slice payload for every case, whereas the reference generator chose to emit a fallback slice only for WR-90 and omits field_slice for the EMerge patch run. |
| PX-04 | structure | `rf3d_wr90_waveguide` | `field_slice.data_f32_path` | Same key and type, different path root: the contract fixture is a project, so its data_f32_path is relative to the project directory (runs/<run_id>/outputs/field_slice.f32); a reference unit has no project directory and no run id, so its path is relative to the unit directory (outputs/field_slice.f32). Both resolve to the .f32 file next to the JSON. |
| PX-10 | numeric | `wire_dipole_halfwave` | `zin_re_ohm` | The contract mock pins the deck's induced-EMF resistance of 73 ohm (infinitely thin wire with sinusoidal current), whereas nec2c's mesh-converged finite-radius MoM solution at mesh level finer_2 for the deck wire (radius 1e-6 m) yields 76.82 ohm, a +5.0% difference above the 1.5% half-tolerance (open decision CD-028 in plan/design/contract-decisions.md). |
| PX-11 | numeric | `wire_dipole_halfwave` | `zin_im_ohm` | The contract mock pins the deck's induced-EMF reactance of 42.5 ohm (infinitely thin wire with sinusoidal current), whereas nec2c's mesh-converged finite-radius MoM solution at mesh level finer_2 for the deck wire (radius 1e-6 m) yields 44.00 ohm, a +3.4% difference above the 1.5% half-tolerance (open decision CD-028 in plan/design/contract-decisions.md). |
| PX-12 | numeric | `wire_dipole_halfwave` | `pattern_null_depth_db` | The tiers differ in how an exact axial radiation null is stored: the contract mock floors gain_dbi at -40 dBi (null depth 42.15 dB), whereas the nec2c reference at mesh level finer_2 stores -200 dBi, an upper bound of the gain, at the samples nec2c prints at its floor marker (null depth 202.16 dB, a lower bound); both satisfy the deck rule (>= 30 dB), and the deck leaves exact-null storage unspecified. |
| PX-13 | numeric | `rf3d_patch_2g4/runs/openems` | `peak_gain_openems_dbi` | The contract mock sits at 7.0 dBi (near the deck's information-only Balanis directivity of 7.08 dBi), whereas openEMS at mesh level finer_2 reports 7.75 dBi IEEE gain (directivity 8.03 dBi and radiation efficiency 0.94 on the finite 100 mm ground plane), giving a 0.75 dB delta above the 0.25 dB half-tolerance; the deck's ref_peak_gain is still null pending human sign-off. |
| PX-14 | numeric | `rf3d_patch_2g4/runs/emerge` | `f0_emerge_hz` | The EMerge patch sub-run reports mesh level finer_1: finer_2 was not solved because its estimated solver memory (32145 MB, scaled from the 9737 MB measured at finer_1) is above the installed RAM (16205 MB); the level was not run, so its memory need is an estimate. Its finer_1 f0 of 2.3496 GHz is 2.1% below the analytical reference (outside the band of the deck's +/-1.5% criterion, which gives no verdict below finer_2), while the contract mock sits at 2.4 GHz (delta ~2.1%, above the 0.75% half-tolerance). |
| PX-15 | numeric | `rf3d_patch_2g4/runs/emerge` | `peak_gain_emerge_dbi` | As with openEMS (PX-13), the contract mock sits at 7.0 dBi (near the information-only Balanis directivity), whereas EMerge at mesh level finer_1 reports 7.83 dBi IEEE gain, giving a 0.83 dB delta above the 0.25 dB half-tolerance while ref_peak_gain remains null pending human sign-off. |
| PX-20 | sampling | `wire_dipole_halfwave` | `sparam.freqs_hz` | The contract mock sweeps 21 frequency points around the centre frequency to populate a Smith chart, whereas deck 01 defines a single-point run (f_points = 1) so the nec2c reference carries 1 frequency point. |
| PX-21 | sampling | `wire_dipole_halfwave` | `radiation.theta_rad` | Deck 01 specifies no far-field angular grid; the contract mock samples theta at 5 deg (37 points) whereas the nec2c reference generator uses a 1 deg fallback grid (181 points). |
| PX-22 | sampling | `rf3d_patch_2g4/runs/openems` | `radiation.theta_rad` | Deck 03 specifies no far-field angular grid; the contract mock samples theta at 5 deg (37 points) whereas the openEMS reference script uses a 2 deg fallback grid (91 points). |
| PX-23 | sampling | `rf3d_patch_2g4/runs/emerge` | `radiation.theta_rad` | Deck 03 specifies no far-field angular grid; the contract mock samples theta at 5 deg (37 points) whereas the EMerge reference script uses a 1 deg fallback grid (181 points). |
| PX-30 | mesh | `wire_dipole_halfwave` | `mesh.glb` | Contract expected/mesh.glb is the CAD cylindrical wire surface (triangle mode 4 with POSITION, NORMAL, and _FACE_ID), whereas the nec2c reference mesh.glb stores the 1D segmented wire centreline as GL_LINES (mode 1) with POSITION only, omitting NORMAL and _FACE_ID. |
| PX-31 | mesh | `rf3d_wr90_waveguide` | `mesh.glb` | Contract expected/mesh.glb is the CAD box surface carrying POSITION, NORMAL, and _FACE_ID, whereas the EMerge reference mesh.glb is the boundary triangulation of the solved tetrahedral mesh carrying POSITION and _FACE_ID (box-side face IDs) without NORMAL. |
| PX-32 | mesh | `rf3d_patch_2g4/runs/openems` | `mesh.glb` | Contract expected/mesh.glb contains the four CAD geometry nodes (air_box, substrate, ground_plane, patch_conductor) with POSITION, NORMAL, and _FACE_ID, whereas the openEMS reference mesh.glb renders the FDTD rectilinear grid cut-planes (fdtd_grid) plus the PEC sheets (ground_plane, patch_conductor) with POSITION only, omitting air_box, substrate, NORMAL, and _FACE_ID. |
| PX-33 | mesh | `rf3d_patch_2g4/runs/emerge` | `mesh.glb` | Contract expected/mesh.glb contains the four CAD geometry nodes with POSITION, NORMAL, and _FACE_ID, whereas the EMerge reference mesh.glb exports the FEM surface triangles of those four nodes plus the solver's feed_port and nf2ff_box surfaces with POSITION only, omitting NORMAL and _FACE_ID. |
| PX-34 | structure | `wire_dipole_halfwave` | `progress:run_id` | Contract progress.jsonl uses a UUID run_id matching the contract run directory name, whereas the wire_dipole_halfwave reference progress.jsonl uses the deck run_id 'nec2c_halfwave_dipole'. |
| PX-35 | structure | `rf3d_wr90_waveguide` | `progress:run_id` | Contract progress.jsonl uses a UUID run_id matching the contract run directory name, whereas the rf3d_wr90_waveguide reference progress.jsonl uses the deck run_id 'emerge_wr90'. |
| PX-36 | structure | `rf3d_patch_2g4/runs/openems` | `progress:run_id` | Contract progress.jsonl uses a UUID run_id matching the contract run directory name, whereas the openEMS patch reference progress.jsonl uses the deck run_id 'openems_patch_2g4'. |
| PX-37 | structure | `rf3d_patch_2g4/runs/emerge` | `progress:run_id` | Contract progress.jsonl uses a UUID run_id matching the contract run directory name, whereas the EMerge patch reference progress.jsonl uses the deck run_id 'emerge_patch_2g4'. |
| PX-38 | structure | `wire_dipole_halfwave` | `progress:event_kinds` | Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} (including a non-fatal warning error event), whereas the wire_dipole_halfwave reference emits {artifact, complete, metric, stage} without error events. |
| PX-39 | structure | `rf3d_wr90_waveguide` | `progress:event_kinds` | Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} (including a non-fatal warning error event), whereas the rf3d_wr90_waveguide reference emits {artifact, complete, metric, stage} without error events. |
| PX-40 | structure | `rf3d_patch_2g4/runs/openems` | `progress:event_kinds` | Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} (including a non-fatal warning error event), whereas the openEMS patch reference emits {artifact, complete, metric, stage} without error events. |
| PX-41 | structure | `rf3d_patch_2g4/runs/emerge` | `progress:event_kinds` | Contract progress.jsonl emits event kinds {artifact, complete, error, metric, stage} (including a non-fatal warning error event), whereas the EMerge patch reference emits {artifact, complete, metric, stage} without error events. |
| PX-42 | structure | `wire_dipole_halfwave` | `progress:stages` | Contract progress.jsonl uses a single mesh -> solve -> postprocess pass, whereas the nec2c reference repeats mesh -> solve for each of the three mesh levels (base, finer_1, finer_2) before postprocess (mesh -> solve -> mesh -> solve -> mesh -> solve -> postprocess). |
| PX-43 | structure | `rf3d_wr90_waveguide` | `progress:stages` | Contract progress.jsonl uses mesh -> solve -> postprocess (vocabulary {mesh, solve, postprocess}), whereas the EMerge WR-90 reference omits the mesh stage and runs solve -> solve -> postprocess for finer_1 and finer_2 (vocabulary {solve, postprocess}). |
| PX-44 | structure | `rf3d_patch_2g4/runs/openems` | `progress:stages` | Contract progress.jsonl uses a single mesh -> solve -> postprocess pass, whereas the openEMS patch reference runs solve for finer_1, then mesh -> solve (a set-up-only launch that sizes the level, then the FDTD solve) for finer_2, then postprocess (solve -> mesh -> solve -> postprocess). |
| PX-45 | structure | `rf3d_patch_2g4/runs/emerge` | `progress:stages` | Contract progress.jsonl uses a single mesh -> solve -> postprocess pass, whereas the EMerge patch reference runs solve for base, then mesh -> solve for finer_1 and for finer_2 (a mesh-only launch that sizes the level, then the solve; the finer_2 solve event only records that the level was not solved), then postprocess (solve -> mesh -> solve -> mesh -> solve -> postprocess). |
| PX-46 | structure | `wire_dipole_halfwave` | `progress:metrics` | Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the nec2c reference omits residual and emits {cell_count, ram_mb, wall_time_s, zin_im_ohm, zin_re_ohm}. |
| PX-47 | structure | `rf3d_wr90_waveguide` | `progress:metrics` | Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the EMerge WR-90 reference omits residual and emits {cell_count, ram_mb, s21_min_db, te10_cutoff_hz, wall_time_s}. |
| PX-48 | structure | `rf3d_patch_2g4/runs/openems` | `progress:metrics` | Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the openEMS patch reference omits residual and emits {cell_count, energy_decay_db, estimated_fdtd_wall_time_s, f0_openems_hz, peak_gain_openems_dbi, ram_mb, timesteps, wall_time_s}. |
| PX-49 | structure | `rf3d_patch_2g4/runs/emerge` | `progress:metrics` | Contract progress.jsonl emits metrics {cell_count, ram_mb, residual}, whereas the EMerge patch reference omits residual and emits {cell_count, estimated_memory_mb, f0_emerge_hz, peak_gain_emerge_dbi, ram_mb, wall_time_s}. |
| PX-50 | structure | `wire_dipole_halfwave` | `progress:metric_units` | Metric cell_count has unit 'cells' in the contract progress.jsonl, whereas the nec2c reference uses unit 'segments'. |
| PX-51 | structure | `rf3d_wr90_waveguide` | `progress:metric_units` | Metric cell_count has unit 'cells' in the contract progress.jsonl, whereas the EMerge WR-90 reference uses unit 'tets'. |
| PX-52 | structure | `rf3d_patch_2g4/runs/emerge` | `progress:metric_units` | Metric cell_count has unit 'cells' in the contract progress.jsonl, whereas the EMerge patch reference uses unit 'tetrahedra'. |
| PX-53 | structure | `wire_dipole_halfwave` | `progress:artifact_kinds` | Contract progress.jsonl emits artifact kinds {field_slice, radiation, sparam, touchstone}, whereas the nec2c reference omits field_slice and adds {log, mesh, other} ({log, mesh, other, radiation, sparam, touchstone}). |
| PX-54 | structure | `rf3d_wr90_waveguide` | `progress:artifact_kinds` | Contract progress.jsonl emits artifact kinds {field_slice, sparam, touchstone}, whereas the EMerge WR-90 reference adds {log, mesh, other} ({field_slice, log, mesh, other, sparam, touchstone}). |
| PX-55 | structure | `rf3d_patch_2g4/runs/openems` | `progress:artifact_kinds` | Contract progress.jsonl emits artifact kinds {field_slice, radiation, sparam, touchstone}, whereas the openEMS patch reference omits field_slice and adds {log, mesh, other} ({log, mesh, other, radiation, sparam, touchstone}). |
| PX-56 | structure | `rf3d_patch_2g4/runs/emerge` | `progress:artifact_kinds` | Contract progress.jsonl emits artifact kinds {field_slice, radiation, sparam, touchstone}, whereas the EMerge patch reference omits field_slice and adds {log, mesh, other} ({log, mesh, other, radiation, sparam, touchstone}). |

Per-node mesh differences pinned in `MESH_DIFF_DESCRIPTORS`:

- `wire_dipole_halfwave` (PX-30): `dipole_wire` drops `NORMAL` and `_FACE_ID` and changes primitive mode from 4 to 1.
- `rf3d_wr90_waveguide` (PX-31): `wr90_vacuum_core` drops `NORMAL`.
- `rf3d_patch_2g4/runs/openems` (PX-32): `air_box` and `substrate` only in contract, `fdtd_grid` only in reference, and `ground_plane` and `patch_conductor` drop `NORMAL` and `_FACE_ID`.
- `rf3d_patch_2g4/runs/emerge` (PX-33): `feed_port` and `nf2ff_box` only in reference, and `air_box`, `ground_plane`, `patch_conductor`, and `substrate` drop `NORMAL` and `_FACE_ID`.

Numeric comparison at the time of the recorded run (contract value computed from the mock payloads, reference value from `run.json`; `delta` is relative where the deck tolerance is relative):

| Reference unit (mesh level) | Quantity | Contract | Reference | Delta | Limit (half tolerance) | Result |
| --- | --- | --- | --- | --- | --- | --- |
| `wire_dipole_halfwave` (finer_2) | `zin_re_ohm` | 73 | 76.824 | 0.0497761 relative | 0.015 relative | exception PX-10 |
| `wire_dipole_halfwave` (finer_2) | `zin_im_ohm` | 42.5 | 43.998 | 0.034047 relative | 0.015 relative | exception PX-11 |
| `wire_dipole_halfwave` (finer_2) | `pattern_phi_variation_db` | 0 | 0 | 0 dB | 0.025 dB | within limit |
| `wire_dipole_halfwave` (finer_2) | `pattern_theta_asymmetry_db` | 0 | 0 | 0 dB | 0.025 dB | within limit |
| `wire_dipole_halfwave` (finer_2) | `pattern_null_depth_db` | 42.1509 | 202.161 | 160.01 dB | 15 dB | exception PX-12 |
| `wire_dipole_halfwave` (finer_2) | `pattern_peak_theta_offset_deg` | 1.175e-08 | 6.000e-12 | 1.175e-08 deg | 0.5 deg | within limit |
| `rf3d_wr90_waveguide` (finer_2) | `te10_cutoff_hz` | 6557140376.3 | 6557149626.4 | 1.411e-06 relative | 0.0025 relative | within limit |
| `rf3d_wr90_waveguide` (finer_2) | `s21_min_db` | -0.02 | -1.506e-06 | 0.0199985 dB | 0.05 dB | within limit |
| `rf3d_patch_2g4/runs/openems` (finer_2) | `f0_openems_hz` | 2400000797.4 | 2389949227.2 | 0.00420577 relative | 0.0075 relative | within limit |
| `rf3d_patch_2g4/runs/openems` (finer_2) | `peak_gain_openems_dbi` | 7 | 7.75479 | 0.754789 dB | 0.25 dB | exception PX-13 |
| `rf3d_patch_2g4/runs/emerge` (finer_1) | `f0_emerge_hz` | 2400000797.4 | 2349567888.0 | 0.0214648 relative | 0.0075 relative | exception PX-14 |
| `rf3d_patch_2g4/runs/emerge` (finer_1) | `peak_gain_emerge_dbi` | 7 | 7.83468 | 0.83468 dB | 0.25 dB | exception PX-15 |

How the limits and criterion mappings were handled:

- PX-10, PX-11, PX-13, and PX-15 could have been removed by moving the mock to the solver values. That was not done: `tests/python/fixtures/test_contract.py` pins the mock dipole impedance to `73 + j42.5 Ω` and the mock patch gain to 6.5 to 7.5 dBi, and `fixtures/contract/README.md` documents the former. The mock carries the analytical model of the deck (induced-EMF dipole, Balanis patch directivity); the solver carries the full-wave result. The difference for the dipole is open decision CD-028.
- PX-14 comes from the mesh level: the EMerge patch sub-run is at `finer_1`. Every numeric exception (PX-10 through PX-15) is pinned to both `reference_mesh_level` and `reference_value` (relative tolerance `1e-6`) in `EXCEPTIONS`. When a unit is regenerated at another level or with different measured values, the test fails until the entry is justified again or removed; when the delta falls within the limit, the test fails as "stale" until the entry is removed.
- Three criterion mappings in `NUMERIC_CHECKS` are explicitly allow-listed in `NUMERIC_CRITERION_MAPPING_EXCEPTIONS`: `pass_pattern_null_depth` (`pattern_null_depth_db >= 30.0`) and `pass_s21_min` (`s21_min_db > -0.1`) use half of the deck's one-sided threshold bound (`15 dB` and `0.05 dB`) as a half-tolerance proxy, and `pass_gain_parity` (deck `quantity_id` `peak_gain_parity_diff_db`, tolerance `0.5 dB`) is mapped to each engine's individual `peak_gain_openems_dbi` and `peak_gain_emerge_dbi` check (`0.25 dB` limit).
- Nothing in `tools/fixtures/generate_contract.py` was changed for 1R-09.

Not compared:

- The amplitude of the WR-90 field slice (reference: 1 W mode power, maximum 2909 V/m; mock: not normalised, maximum 5048 V/m; no benchmark quantity depends on it).
- The vertex and triangle counts of `mesh.glb` (CAD surface against solver mesh).
- The run-directory layout and run-record files (contract: `metadata.json`, `run_spec.json`, `input_snapshot`, `solver_raw.log` inside `runs/<run_id>/`; reference: `run.json`, `raw/` inside the unit directory), because the contract tier follows the Process 2 -> Process 3 run-contract directory layout while the reference tier stores multi-level provenance and raw solver files in `run.json` and `raw/<level>/`.
- Deck 03 criterion `pass_f0_parity` (`f0_parity_rel_diff`, listed in `NOT_COMPARED_CRITERIA`), because it is a cross-solver difference between openEMS and EMerge while the contract tier has one synthetic patch case and each solver's `f0` is already checked against it individually.

## Invariants

- No solver import in `generate.py` or in `cases/*.py`.
- Decks are read, verified, and never changed.
- Geometry, frequencies, materials, ports, and mesh settings come from the deck. A fallback constant is commented, named in `notes`, and reported.
- No tuning of mesh, deck, or post-processing to reach a criterion.

## Verification

- Trial run: `python\.venv\Scripts\python.exe tools\reference\generate.py --case wire_dipole_halfwave --out <scratch dir>`.
- Payloads are validated with `wire.validate_results_payload`, events with `run_contract.parse_event_line`, before they are written.
- `tests/python/fixtures/test_reference.py` (task `1R-08`) checks the generated tree: provenance and deck hash of every run record, pinned solver versions, manifest checksums and the `units` table, payload and event validation, Touchstone against the payload, binary sizes, tier isolation, and the dipole deck-to-NEC-card translation byte for byte against `raw/<level>/dipole.nec`. It launches no solver and passes without `runtimes/`.
- `tests/python/fixtures/test_parity.py` (task `1R-09`) compares the reference tier with the contract tier; see "Contract/reference parity (1R-09)".
