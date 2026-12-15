# Review Report: 1R-08 Reference Fixtures and 1R-09 Contract/Reference Parity

Date: 2026-12-14. Repository state: working tree (the folder is not a git repository, so there is no commit to cite).

## Scope

- 1R-08: `tools/reference/generate.py`, `tools/reference/cases/`, `tools/reference/solver_scripts/`, `tools/reference/README.md`, `fixtures/reference/`, `tests/python/fixtures/test_reference.py`, and section "1R-08 Measured" of `plan/design/benchmark-reference-register.md`.
- 1R-09: `tests/python/fixtures/test_parity.py` and the parity sections of `tools/reference/README.md`.
- Not in scope and not changed: `docs/`, `elephant-goldfish-model/`, `benchmarks/decks/` (deck hashes are unchanged), `runtimes/`, `fixtures/contract/`.

## Reviewers and Lenses

- The review produced 20 findings under three lenses: physics (findings 0 to 6), provenance (7 to 13), parity (14 to 19).
- Resolution: Claude (this worker), over several passes of the same task. Most code fixes for findings 3, 5, and 7 to 19 were made in earlier passes; this pass completed findings 0 and 1, reran the solvers, and brought tests and documents in line with the measured results.
- Delegated work in this pass: Antigravity (Gemini 4) wrote draft tests for the memory-estimate helpers and reported three defects in them (no finite-number check, a hard-coded 80 %, a reason text that did not check its precondition); all three were verified and fixed. ChatGPT (Codex) made two defects-only reviews, read-only, without running a solver or the tests. The first found two minor defects (a timeout reason that claimed more than was known, and a division by zero in the convergence check when the `finer_2` value is zero); both were fixed, the second with a test. The second, on the final documents, found four wordings that attributed low available memory to other programs more firmly than the records show; they were reworded.

## Findings

| # | Lens | Severity | Finding | Verdict | Disposition |
| --- | --- | --- | --- | --- | --- |
| 0 | physics | major | openEMS patch skipped `finer_2` because of a 2400 s constant | confirmed, fixed | `SOLVE_TIMEOUT_S` is now 21 600 s and is worded as a guard, not a budget. openEMS was rerun with `finer_1` and `finer_2`; the unit reports `finer_2`; both convergence checks pass. The unit was removed from `KNOWN_INCOMPLETE_UNITS`. New test: `test_openems_default_time_limit_lets_the_recorded_levels_run`. |
| 1 | physics | major | EMerge patch was base-only and the stop was described as a host capacity limit | confirmed, fixed (EMerge `finer_2` stays open) | One attempt was made with no other solve running: `finer_1` completed (9737 MB private bytes, below the 12 964 MB ceiling). The unit reports `finer_1`. `KNOWN_INCOMPLETE_UNITS`, PX-14, the README, the register and the solver-script comment now state measured figures and call the `finer_2` figure an estimate. `finer_2` was not attempted (coordinator decision); the case module now sizes a level with a mesh-only launch and does not start a solve whose estimated memory is above 80 % of the installed RAM. |
| 2 | physics | major | EMerge uses an absorbing boundary condition where the deck asks for a PML | confirmed, needs owner decision | No longer silent: `details.deck_deviations` in the run record, `notes`, `comparison.engines_with_deck_deviations` in the case summary, README, register, and `test_emerge_patch_records_the_boundary_deviation`. No PML variant was run; the effect on `f0` and gain is not measured. |
| 3 | physics | minor | Cross-solver criteria evaluated as passed on non-reporting mesh levels | confirmed, fixed | A criterion computed below `finer_2` has `status: evaluated_below_reported_level` and `passed: null`. Test: `test_criteria_below_the_reporting_level_are_not_verdicts`. |
| 4 | physics | minor | WR-90 S-parameters labelled 50 ohm but normalised to the TE10 wave impedance | confirmed, needs owner decision | Recorded machine-readably in `details.s_parameter_reference` (`z0_ohm_is_the_normalisation: false`) and in a Touchstone comment; test `test_wr90_records_that_z0_is_not_the_normalisation`. The payload still carries `z0_ohm = 50` and the Touchstone line `R 50`, because the contract has no field for a modal reference. |
| 5 | physics | minor | Dipole null depth 1002 dB came from nec2c's print marker | confirmed, fixed | The marker is not stored. Floor samples carry -200 dBi as an upper bound; `pattern_null_depth_db` is 202.16 dB and flagged `lower_bound`. Tests: `test_dipole_gain_floor_is_a_bound_not_a_gain`, `test_dipole_gain_grid_floor_rule`. Dipole regenerated. |
| 6 | physics | minor | Dipole payload carries NEC power gain; deck 01 says realized gain | confirmed, needs owner decision | Both values are recorded per level (power gain 2.1606 dBi, realized gain 1.4682 dBi, mismatch loss 0.6923 dB); test `test_dipole_records_power_gain_and_realized_gain`. The payload keeps power gain, the same definition as the patch units. The deck wording was not changed (decks are frozen). |
| 7 | provenance | major | Stale files could survive in the multi-engine case directory and get stamped by the manifest | confirmed, fixed | `generate.py` refuses any file in a case tree that no run record names, before solving and when building the manifest (`case_tree_problems`, `tree_problems`, `CaseTreeError`). Tests: `test_every_fixture_file_is_named_by_a_run_record`, `test_manifest_refuses_a_file_no_run_record_names`, `test_manifest_refuses_a_missing_named_file`, `test_per_engine_regeneration_refuses_stale_files_before_solving`, `test_per_engine_regeneration_refuses_a_sibling_of_another_deck_revision`. |
| 8 | provenance | minor | Nothing tied outputs to raw solver output; `--manifest-only` stamped anything | confirmed, fixed | Every output of all four units is rebuilt from `raw/<level>/` and compared (`test_*_outputs_rebuild_from_raw`, `test_a_changed_output_no_longer_matches_its_raw_file`). `--manifest-only` refuses unaccounted files. |
| 9 | provenance | minor | `run.json` totals disagreed with the `complete` event | confirmed, fixed | One definition (`run_totals`: every launch, including sizing launches and launches that did not complete); `write_run_record` refuses a mismatch. Tests: `test_run_totals_count_every_launch`, `test_run_record_and_complete_event_carry_the_same_totals`, `test_write_run_record_rejects_a_complete_event_with_other_totals`. |
| 10 | provenance | minor | openEMS and EMerge runtime checksums were recorded but not pinned | confirmed, fixed | openEMS DLL hashes and EMerge `RECORD` hashes are pinned and compared before the first launch; every file a `RECORD` lists is re-hashed; archives are checked when on disk; the false comment was corrected. Tests: `test_pinned_checksum_helpers`, `test_record_file_check_rehashes_the_listed_files`, `test_emerge_case_modules_rehash_the_runtime_files_before_the_first_launch`, `test_run_records_compare_runtime_checksums_with_pins`, `test_case_module_comments_do_not_claim_the_archives_are_gone`. |
| 11 | provenance | minor | MKL version missing; two `solver_version` formats for one EMerge runtime | confirmed, fixed | `runtime.linear_solver` records MKL PARDISO and the MKL version (2026.2.2); both EMerge units report `EMerge 3.0.10 (gmsh 4.15.2, sparta-solver 0.3.9)`. Test: `test_emerge_units_report_the_runtime_the_same_way`. |
| 12 | provenance | minor | A summary failure after the swap was reported wrongly and left a stale summary | confirmed, fixed | `CaseSummaryError`: the old summary is removed and the message says what happened. Test: `test_summary_failure_after_the_swap_is_reported_truthfully`. |
| 13 | provenance | minor | README invariant named `benchmarks/README.md` as citing the fixtures | confirmed, fixed | `fixtures/reference/README.md` now names the register. Test: `test_register_cites_fixture_and_solver_version_of_every_unit`. |
| 14 | parity | major | Numeric exceptions were unbounded waivers | confirmed, fixed | Each numeric exception pins `reference_mesh_level` and `reference_value` (relative 1e-6); every figure in a reason is checked against the fixtures; the README numeric table is checked row by row. Tests: `test_numeric_parity`, `test_numeric_exception_reasons_match_fixtures`, `test_readme_numeric_table_matches_fixtures`. PX-13 and PX-14 were re-pinned to the new runs. |
| 15 | parity | major | `progress.jsonl` and the run record were not compared | confirmed, fixed | `test_progress_parity` compares event kinds, key sets, stage order, metric names and units, and artifact kinds; each difference is a PX entry (PX-34 to PX-56) with pinned facts. The run-record layout is listed under "Not compared" with the reason. |
| 16 | parity | minor | Swapping `s_re` and `s_im` of the patch S11 went unnoticed | confirmed, fixed | The S11 locus rotation is checked in both tiers. Test: `test_patch_s11_phase_check_rejects_swapped_re_im`. |
| 17 | parity | minor | WR-90 slice parity holds by construction; PX-01..03 gave the wrong cause | confirmed, fixed | PX-01..03 reasons reworded; the README states that the WR-90 slice grid is a reference-side fallback equal to the mock grid, so the equality is not solver evidence. |
| 18 | parity | minor | Coverage list not tied to the manifest or the deck criteria | confirmed, fixed | `test_exceptions_table_hygiene` asserts that the pairs equal the manifest's present units and that every deck criterion is checked or listed in `NOT_COMPARED_CRITERIA`; the README table is compared field by field in both directions. |
| 19 | parity | minor | Half of a threshold bound used as half tolerance; gain criterion mapped by hand | confirmed, fixed | The three mappings are in `NUMERIC_CRITERION_MAPPING_EXCEPTIONS` with reasons, asserted by the hygiene test, and described in the README. |

No finding was refuted.

### Defects Found During Resolution (Not in the Review)

- `evaluate_convergence` divided by the `finer_2` value; a zero value raised an error. Fixed; test `test_convergence_with_a_zero_reported_value_does_not_divide_by_zero`.
- The openEMS timeout reason said the solver "did not finish" where only the launch time limit was known. Reworded.
- `test_unit_mesh_levels_are_complete_or_explained` required `verdict.convergence_passed` to be non-null for any unit at `finer_2`. No patch unit had reached `finer_2` before, so the assertion had never run for a sub-run of a two-engine case. There the generator's verdict is `null` by its documented rule, because the deck's convergence limits also cover the other engine's quantities. The assertion was replaced by checks per quantity: every limit on a quantity the unit measures must be evaluated with a pass or fail and must quote the two levels' measured values; the not-evaluated list must hold only the other engine's quantities; a single-engine unit must still have a non-null verdict. This narrows one assertion for sub-runs and adds stricter ones; it is reported here because tests must not be loosened. Consequence for readers: the openEMS unit and the manifest show `convergence_passed: null` although both openEMS convergence checks pass. The README now says so. Changing the record would need both patch solvers to run again.
- The note in the openEMS `run.json` quotes a run-to-run spread of 0.012 dB in peak gain. Three `finer_1` runs today spread over 0.018 dB. The README and the register state the measured spread; the note in the fixture was not changed, because that needs a 56-minute rerun.
- Both patch case modules emit a `solve` / `completed` progress event, without a `started` event, for a level that was sized and not solved. The message says "not solved". The run contract allows it. Not changed.

## Solver Runs of This Pass

All through `generate.py`, from the repository root, one at a time, each with exit code 0:

| Command | Start to end (UTC) | Wall time of all launches | Result |
| --- | --- | --- | --- |
| `python\.venv\Scripts\python.exe tools\reference\generate.py --case wire_dipole_halfwave` | 10:15:56 | 0.18 s | `finer_2` |
| `python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_wr90_waveguide` | 10:16:04 to 10:22:14 | 368.9 s | `finer_2` |
| `python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_patch_2g4 --engine openems --timeout-s 21600` | 10:25:18 to 11:21:30 | 3371.2 s | `finer_1` 1048.7 s, `finer_2` 2313.1 s; reports `finer_2` |
| `python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_patch_2g4 --engine emerge` | 11:22:12 to 11:40:07 | 1074.1 s | `base` 127.6 s, `finer_1` 930.6 s; `finer_2` meshed, not solved; reports `finer_1` |

- Two earlier launches of the openEMS command in this pass were stopped by this worker before they produced a result and left nothing in the tree: one because it had been started in a way that might have been ended after ten minutes, one because openEMS had settled on one thread while other commands were using the processor. The run above is the third launch.
- EMerge memory, measured by the solver script: `base` 3067 MB private bytes; `finer_1` 9737 MB private bytes (working set 8318 MB), ceiling 12 964 MB, installed RAM 16 205 MB, lowest available memory of the machine during the solve 15 MB. Other programs were running on the host throughout; it was not run on an idle machine.
- EMerge `finer_2` (1 717 172 unknowns): estimated 32 145 MB, which is 9737 MB scaled by the ratio of unknowns. It is an estimate; the level was not run.
- `python\.venv\Scripts\python.exe tools\reference\generate.py --manifest-only` after the last run left `manifest.json` byte-identical (same SHA-256 before and after).

## Final Measured Values

Deck criteria, from `fixtures/reference/**/run.json` (the same rows as in the register, which a test compares with the fixtures). "Tolerance" shows the value the deck rule compares, the operator, and the bound.

| Case | Engine | Mesh level | Quantity | Measured | Reference | Tolerance (rule value, operator, bound) | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_null_depth_db` | >= 202.160555 | - | 202.160555 >= 30 (dB) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_peak_theta_offset_deg` | 6e-12 | - | 6e-12 <= 1 (deg) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_phi_variation_db` | 0 | - | 0 <= 0.05 (dB) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_theta_asymmetry_db` | 0 | - | 0 <= 0.05 (dB) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `peak_gain_dbi` | 2.160555042 | - | - | information only |
| `wire_dipole_halfwave` | nec2c | finer_2 | `zin_im_ohm` | 43.998 | 42.51511468 | 0.03487901501 <= 0.03 (relative) | FAIL |
| `wire_dipole_halfwave` | nec2c | finer_2 | `zin_re_ohm` | 76.824 | 73.07901024 | 0.05124576471 <= 0.03 (relative) | FAIL |
| `rf3d_wr90_waveguide` | emerge | finer_2 | `s21_min_db` | -1.505796e-06 | - | -1.505796e-06 > -0.1 (dB) | pass |
| `rf3d_wr90_waveguide` | emerge | finer_2 | `te10_cutoff_hz` | 6557149626 | 6557140376 | 1.4107e-06 <= 0.005 (relative) | pass |
| `rf3d_patch_2g4` | openems | finer_2 | `f0_openems_hz` | 2389949227 | 2400216600 | 0.004277686063 <= 0.015 (relative) | pass |
| `rf3d_patch_2g4` | openems | finer_2 | `peak_gain_openems_dbi` | 7.754789453 | - | - | information only |
| `rf3d_patch_2g4` | emerge | finer_1 | `f0_emerge_hz` | 2349567888 | 2400216600 | 0.02110172567 <= 0.015 (relative) | no verdict: below finer_2 (rule does not hold at this level) |
| `rf3d_patch_2g4` | emerge | finer_1 | `peak_gain_emerge_dbi` | 7.834680027 | - | - | information only |
| `rf3d_patch_2g4` | openems vs emerge | emerge finer_1, openems finer_2 | `f0_parity_rel_diff` | 0.01704027569 | - | 0.01704027569 <= 0.015 (relative) | no verdict: below finer_2 (rule does not hold at this level) |
| `rf3d_patch_2g4` | openems vs emerge | emerge finer_1, openems finer_2 | `peak_gain_parity_diff_db` | 0.07989057496 | - | 0.07989057496 <= 0.5 (dB) | no verdict: below finer_2 (rule holds at this level) |

Mesh convergence (`finer_1` against `finer_2`, limit = half the tolerance):

| Case | Engine | Quantity | finer_1 | finer_2 | Change | Limit | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `wire_dipole_halfwave` | nec2c | `zin_re_ohm` | 76.755 | 76.824 | 0.000898156825 | 0.015 (relative) | pass |
| `wire_dipole_halfwave` | nec2c | `zin_im_ohm` | 43.907 | 43.998 | 0.002068275829 | 0.015 (relative) | pass |
| `rf3d_wr90_waveguide` | emerge | `te10_cutoff_hz` | 6557184713 | 6557149626 | 5.350902e-06 | 0.0025 (relative) | pass |
| `rf3d_wr90_waveguide` | emerge | `s21_min_db` | -7.325266e-06 | -1.505796e-06 | 5.81947e-06 | 0.05 (dB) | pass |
| `rf3d_patch_2g4` | openems | `f0_openems_hz` | 2387965612 | 2389949227 | 0.000829982275 | 0.0075 (relative) | pass |
| `rf3d_patch_2g4` | openems | `peak_gain_openems_dbi` | 7.750696596 | 7.754789453 | 0.004092856125 | 0.25 (dB) | pass |
| `rf3d_patch_2g4` | emerge | `f0_emerge_hz` | - | - | - | 0.0075 (relative) | not evaluated |
| `rf3d_patch_2g4` | emerge | `peak_gain_emerge_dbi` | - | - | - | 0.25 (dB) | not evaluated |

Contract tier against reference tier (1R-09; limit = half the deck tolerance):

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

Reading of the tables:

- Benchmark 1: both impedance criteria fail against the induced-EMF reference (5.12 % and 3.49 % against 3 %). This is CD-028 and was already known; nothing was changed to make it pass.
- Benchmark 2: all criteria and convergence checks pass.
- Benchmark 3, openEMS: `f0` criterion passes at `finer_2`; both convergence checks pass.
- Benchmark 3, EMerge: `finer_1` only, so no verdict. At `finer_1`, `f0` is 2.11 % below the reference, outside the 1.5 % band, and 1.70 % from openEMS, outside the 1.5 % parity band. `f0` rose by 0.9 % from `base` to `finer_1`. The EMerge run also uses another outer boundary than the deck asks for.

## Final Command Results

Run after the last edit, from the repository root:

| Command | Result |
| --- | --- |
| `python\.venv\Scripts\python.exe -m pytest tests\python --import-mode=importlib -q` | `1580 passed in 53.65s` (exit 0) |
| `python\.venv\Scripts\python.exe -m pytest tests\python\fixtures -q -p no:cacheprovider` | `246 passed in 14.71s` (exit 0) |
| `python\.venv\Scripts\python.exe -m emengine.schema.export --check` | `schema export: up to date` (exit 0) |
| `npm run codegen:check` | `typescript codegen: up to date` (exit 0) |
| `npm run codegen:typecheck` | `tsc --noEmit --strict -p tsconfig.codegen.json`, no output (exit 0) |
| `python\.venv\Scripts\python.exe tools\ci\check_isolation.py` | `RESULT: PASS` (exit 0) |
| `python\.venv\Scripts\python.exe tools\fixtures\generate_contract.py --check` | `contract fixtures are up to date (197 files)` (exit 0) |

## Not Verified

- EMerge patch at `finer_2`: not solved. Its `f0` criterion, its convergence check, and both cross-solver criteria have no deck-level verdict. Its memory need is an estimate.
- EMerge patch `finer_1` on a machine with nothing else running: not done. In three runs today it completed twice and was stopped once by the machine-wide memory condition.
- The effect of the absorbing boundary condition against a PML in EMerge: no PML variant was run.
- openEMS `finer_2` was run once; its run-to-run spread is not measured. The `finer_1` spread is from three runs.
- Figures quoted from earlier runs of the day (the `finer_1` stop at 8.4 GB, the `finer_2` stop after 26.7 s at 9.2 GB, the two earlier openEMS `finer_1` results) come from run records that later runs replaced. They are not in the repository.
- `generate.py --all` was not run as one command with the final modules; the four units were generated one at a time. The dipole and WR-90 units were written before the division-by-zero guard was added to `evaluate_convergence`, a code path they do not reach.
- The fixes for findings 7 to 19 were verified in this pass by the tests named in the table and by the full suite, not by repeating the reviewers' mutation experiments by hand.
- Only Windows 11 on one host. Ubuntu 22.04 and macOS 14 were not run.
- ChatGPT's reviews were read-only; it ran no test and no solver.

## Open Owner Questions

1. Finding 2: should the EMerge patch run model the deck's PML with a thickness and grading the deck does not define, or should deck 03 allow EMerge's absorbing boundary condition (which changes the deck hash)?
2. Finding 4: should the contract get a field (or Touchstone a per-frequency reference) for S-parameters normalised to a modal wave impedance, or should WR-90 results be renormalised to 50 ohm before they are stored?
3. Finding 6: should the dipole payload carry realized gain as deck 01 words it, or should the deck wording change to power gain (which changes the deck hash)?
4. EMerge patch `finer_2`: run it on a host with more memory (the estimate is above 32 GB), or accept another EMerge solver set-up for this benchmark? Until then benchmark 3 has no deck-level EMerge result and no parity verdict.
5. Unit verdicts of a two-engine case: keep `convergence_passed: null` in a sub-run whose own checks all pass (current rule), or add a verdict over the sub-run's own quantities? The second needs both patch runs again.
6. CD-028 (already open): the dipole impedance criteria fail against the induced-EMF reference.
