# Stage 1R Interim Review — Resolver Record

> **Date:** 2026-12-14
> **Stage:** 1R (contract re-baseline), interim review before 1R-08 and 1R-09
> **Result:** 34 findings fixed, 6 need an owner decision, 0 refuted
> **Gate 1R:** not closed by this review (1R-08, 1R-09 and the reopen review are still to come)

## Scope

Tasks reviewed: 1R-01 to 1R-07 (including 1R-02a and 1R-02b), 1R-10, 1R-11, 1R-12 and 1R-08a.
Tasks not reviewed because they are not done: 1R-08 (reference fixtures) and 1R-09 (parity tests).

Documents used as the standard: `plan/design/execution-plan.md` section 4 and the Stage 1R table, `plan/design/contract-decisions.md`, `plan/changes/source-extracts/EMEngine_Master_Plan.txt` sections 5 and 6, `plan/code-standards.md`.

`docs/` and `elephant-goldfish-model/` were not edited. The workspace is not a git repository and no git command was run.

## Reviewers and Lenses

| Lens | Reviewer | Findings | What it looked at |
| --- | --- | --- | --- |
| contract | independent reviewer agent | 0–6 | Agreement of Pydantic models, generated JSON Schema, generated TypeScript and the CD log |
| tests | independent reviewer agent | 7–14 | Whether each task's acceptance text is asserted by a test that can fail |
| security | independent reviewer agent | 15–28 | Isolation audit, path handling, expression and serializer limits, write safety |
| physics | independent reviewer agent | 29–37 | Benchmark decks, reference register, fixture physics |
| gpt-6 | second-model reviewer | 38–39 | Independent read of the isolation audit |

The resolver (this record) reproduced each finding against the files before acting. The resolver did the fixes directly; no part was delegated to another AI service.

## Findings

Verdicts: **fixed** = confirmed and fixed with a test; **needs human** = confirmed, and the remaining part needs a decision only the owner can make.

| # | Severity | Lens | Verdict | Disposition |
| --- | --- | --- | --- | --- |
| 0 | major | contract | fixed | `kind` is now required on all six geometry nodes in the JSON Schema and TypeScript, as in Pydantic. Schemas and TypeScript regenerated through the pipeline. CD-043. |
| 1 | minor | contract | fixed | The plane-wave rule (CD-006), the `semantic_tag` rule (CD-008) and the `results/load` option rules (CD-035) are now mirrored in the JSON Schema with `if`/`then`. CD-043 lists the rules that stay Pydantic-only (CD-004/005 key tables, CD-035 shapes, CD-037 consistency), so a JSON-Schema-valid payload is necessary but not sufficient. |
| 2 | minor | contract | fixed | `RunMetadata.run_id` is now `RunId` (one safe path segment). Not changed: other loose `RunMetadata` fields such as a free-text `solver_engine`; the finding did not ask for them. CD-043. |
| 3 | minor | contract | fixed | The undocumented value limits are recorded as CD-045 and each one is pinned by a test in both Pydantic and the JSON Schema. No limit was removed. |
| 4 | minor | contract | needs human | Partly fixed: `ProbeSpec.sar_mass_g` accepts only the exact integers 1 and 10, and `SolverConfig.hardware` rejects booleans (CD-044). Whether all models should run in strict mode is an owner decision; see question 1. |
| 5 | minor | contract | fixed | `JsonRpcErrorResponse.jsonrpc` has no default and is required in all three artefacts. CD-043, CD-036 amended. |
| 6 | minor | contract | fixed | Existing tests pin that the generated artefacts name the type `RunEvent` and contain no `SolveEventParams`. The row was wrong, not the code: CD-036 and CD-039 now say `SolveEventParams` is a Python-only alias. |
| 7 | major | tests | needs human | Confirmed against the register: no patch-gain anchor, parity fallback unsigned, IEEE 1528 and CISPR 32 values marked unverified, sign-off open. 1R-12 cannot be marked done by the resolver; see question 2. |
| 8 | major | tests | fixed | Added literal tables, written from master plan 5.2/6.2 and CD-024, for the fields, required set, defaults and enum members of every exported model, the run-contract models and `Diagnostic`. A changed default or enum member now fails a test. |
| 9 | major | tests | fixed | Added literal copies of the CD-017 and CD-018 vocabularies and tests that the code tables equal them and that every key is accepted and typed. |
| 10 | major | tests | fixed | `tools/ci/check_isolation.py` now fails closed. An import by name whose target cannot be resolved, loader machinery, `exec`/`eval`/`compile`, `_ctypes`, `cffi`, and any use of the `ctypes` or import-machinery module objects other than as an attribute base are violations in the kernel tree; the import rules also apply to runners. A name bound once to a string literal is resolved, so the old "allowed" sample (`variable = 'json'`) still passes because it resolves to `json`; a name that cannot be resolved fails. |
| 11 | minor | tests | fixed | The licence gate fails when the root distribution is not installed, when a closure member has no recognised licence, and when an unconditional requirement is not installed. A missing runners directory is a violation; zero runner files prints a warning. |
| 12 | minor | tests | fixed | The fixture test now requires the diagnostic pointer to equal the single path that differs between the good and the bad payload, and the value there to be the broken expression. |
| 13 | minor | tests | needs human | Confirmed: the workspace is not a git repository and the workflow has never run. See question 3. |
| 14 | minor | tests | fixed | Rows CD-001 to CD-012 now name their tests or owning task. A script over the table resolves all 139 test references. |
| 15 | major | security | fixed | Inside the kernel and runner trees only `__pycache__` and directories that cannot be a package (leading `.`, `.egg-info`, `.dist-info`) are skipped. `build`, `dist`, `venv` and `node_modules` are scanned. `.py`, `.pyw` and `.pyi` are scanned. |
| 16 | major | security | fixed | A relative literal target is resolved against the literal `package` argument (positional or keyword) before the check, in both directions. |
| 17 | major | security | fixed | Same change as finding 10. Every probe listed in the finding is a failing test case. A reviewed line can carry `# isolation-audit: allow <rule>` for the three "cannot resolve" rules only; a resolved forbidden import or a native load cannot be allowed that way. |
| 18 | major | security | fixed | A lower-case "or" is no longer read as a choice of licence, so "GPLv2 or (at your option) any later version" is GPL. "GNU Affero" is GPL-family. `UNKNOWN`, empty and unrecognised licence text fail the gate. The licence is read from the shipped licence file when the metadata is silent (this is how `ocpsvg` resolves to Apache-2.0); a reviewed table `REVIEWED_LICENSES` exists and is empty. |
| 19 | major | security | fixed | Project-relative paths reject `:` anywhere, control characters, Windows device names and segments ending in `.` or a space. CD-042. |
| 20 | minor | security | fixed | Same change as finding 19 (trailing dot, trailing space and `::$DATA` are rejected). |
| 21 | minor | security | fixed | One pattern string is used for project and run-contract paths. Tests compare the pattern with the validator over an exhaustive small alphabet and run the pattern in Node to confirm the same verdicts in ECMA-262. |
| 22 | minor | security | needs human | Confirmed that `HostPath` accepts UNC and device-namespace paths; an existing test pins a UNC path as accepted. A probe showed `.. ` segments do not escape on Windows 11. No code change; see question 4. |
| 23 | minor | security | fixed | Spaces and tabs at either end of an expression are ignored; other edge white space is still rejected, without the Python parser message. CD-026 amended. |
| 24 | minor | security | fixed | An existing test requires a 400-term chain to be rejected, so the limit stays. It is now a documented limit (256 terms, `MAX_FLAT_CHAIN_TERMS`) with its own message, separate from the bracket-depth message. CD-026 amended. |
| 25 | minor | security | fixed | An integer too large to print raises `SerializationError`. CD-022 amended. |
| 26 | minor | security | fixed | Mapping keys are written with `str.__str__`, the same as values; two keys that become the same text raise `SerializationError`. CD-022 amended. |
| 27 | minor | security | fixed | Added `.gitattributes` (`* text=auto eol=lf`, binary suffixes, `-text` for generated, fixture and deck trees) and a test for it. |
| 28 | minor | security | fixed | The fixture generator writes each file to a temp file and `os.replace`s it, replaces `manifest.json` last, and removes stale files only after every write succeeded. |
| 29 | major | physics | fixed | The four deck cylinders (decks 5 and 6) now use the CD-017 base-face convention. The divergent sentence is removed from `benchmark-decks.md`, the generator no longer converts, and the fixture bytes for those nodes are unchanged. CD-046. |
| 30 | major | physics | fixed | Deck 5 has a second run `openems_sar_900mhz_10g` with `post_overrides.sar_averaging = ieee_1528_10g`; the 10 g quantity names it. CD-046. |
| 31 | major | physics | fixed | Deck 6 has one emission run per solver and mask (four runs added, using `post_overrides.emc_limit_mask`). The alternative, restricting the criterion to one mask, would drop the FCC check that the frozen criterion names. Cost: four more emission solves at Gate 4. CD-046. |
| 32 | minor | physics | needs human | Fixed for decks 4 and 5: quantities that do not come from `results/load` have `result_query: null` and a `source`. Not fixed for deck 6: shielding effectiveness comes from a point probe and the contract has no point-probe query; the deck and CD-046 record this as open. See question 5. |
| 33 | major | physics | needs human | CD-028 is still open. The register now states that the reactance of the Hallén estimate drifts with cell count (reviewer's numbers, not rerun by the resolver). See question 6. |
| 34 | minor | physics | fixed | The fixture `eps_eff` is the deck's Hammerstad-Jensen value; the generator fails if the two differ. Microstrip fixtures regenerated. |
| 35 | minor | physics | fixed | README, deck and register name CISPR 32:2015. The README says Amendment 1:2019 was not checked and keeps the unverified mark. Deck table numbers match the register (Class A: A.2–A.3, Class B: A.4–A.5). |
| 36 | minor | physics | fixed | The "calculator defaults" claim and the `t = 1.5 mm` provenance are marked `[⚠️ UNVERIFIED]` in the register. The resolver did not fetch the page. |
| 37 | minor | physics | fixed | The description lists the nine frequencies; a test compares it with the reference row. |
| 38 | major | gpt-6 | fixed | Same change as findings 10 and 17 (rule `dynamic-import-unresolved`, both directions). |
| 39 | minor | gpt-6 | fixed | Same change as finding 11: exit code 1 with rule `license-root-missing` unless `--no-license-check` is given. |

## New and Amended Contract Decisions

| Row | Subject | Wire-visible |
| --- | --- | --- |
| CD-042 (new) | Project-relative paths on Windows | Yes → 1.0.1 (accepted value set narrowed) |
| CD-043 (new) | Pydantic, JSON Schema and TypeScript agreement | Yes → 1.0.1 (generated artefacts; `run_id` narrowed) |
| CD-044 (new) | Exact integers for `sar_mass_g`, no booleans in `hardware` | No |
| CD-045 (new) | Value limits that were in the models but in no document | No |
| CD-046 (new) | Deck format additions (`post_overrides`, null `result_query` with `source`, base-face cylinders) | No |
| CD-001 to CD-012 | Test or task reference added | — |
| CD-022, CD-026, CD-036, CD-039 | Amended as described above | — |

CD-042 and CD-043 are folded into the unreleased `1.0.1`, following the Version Decision in the CD log. They must be covered by the Stage 1 reopen review.

Deck hashes changed for decks 4, 5 and 6; the hash tables in `plan/design/benchmark-decks.md` and the reference register were updated.

## Test Expectations That Changed

No test was deleted. These existing assertions were changed on purpose:

1. `tests/python/schema/test_run_contract.py::test_json_schema_path_pattern_agrees_with_pydantic_validator`: the sample `a.b/..c/d..` moved from accepted to rejected (CD-042: Windows drops the trailing dots).
2. `tests/python/tools/test_isolation.py::test_missing_kernel_dir_and_missing_runners_dir`: a missing runners directory is now a violation (it was exit code 0).
3. `tests/python/benchmarks/test_decks.py::test_deck_vocabulary_matches_contract`: `result_query` may be null for three named quantities, which must then carry a `source`; every other quantity must still name a frozen query.
4. `tests/python/benchmarks/test_decks.py::_cylinder_axis_endpoints` (helper): reads the base-face convention.
5. `tests/python/fixtures/test_contract.py` (rejected `module/save`): the pointer check was replaced by a stricter one.

## Incident During the Review

A resolver script failed while rewriting `tests/python/fixtures/test_contract.py` and left the file empty. There is no version control in this workspace.

The file was rebuilt from the session transcripts: the last full write of the file by the 1R-07 agent (1163 lines) plus the four replacements that agent applied afterwards (its `patch1.py` and `patch2.py`). Checks made on the rebuilt file:

- It has 1170 lines, the count recorded before the loss.
- 636 lines were compared with later line-range reads of the file in the transcripts and match exactly. The other 534 lines come from the recorded write; no later recorded command touched them.
- Before any review change was applied to it, 78 of its 79 tests passed. The one failure was the expected fixture drift from the generator change in progress at that moment.

A copy of the rebuilt pre-review file is at `C:\Users\rashe\AppData\Local\Temp\claude\s\713996696767\scratchpad\res\orig\test_contract.before_review.py` (a temporary folder). The owner should compare it with any backup they hold.

## Final Command Results

Run from the repository root after the last change.

| Command | Exit | Summary line |
| --- | --- | --- |
| `python\.venv\Scripts\python.exe -m pytest tests\python --import-mode=importlib -q` | 0 | `1419 passed in 39.93s` |
| `python\.venv\Scripts\python.exe -m emengine.schema.export --check` | 0 | `schema export: up to date` |
| `npm run codegen:check` | 0 | `typescript codegen: up to date` |
| `npm run codegen:typecheck` | 0 | `tsc --noEmit --strict -p tsconfig.codegen.json` (no errors) |
| `python\.venv\Scripts\python.exe tools\ci\check_isolation.py` | 0 | `RESULT: PASS` (9 kernel files, 0 runner files; warning that the runners rule checked nothing) |
| `python\.venv\Scripts\python.exe tools\fixtures\generate_contract.py --check` | 0 | `contract fixtures are up to date (197 files)` (also with `PYTHONHASHSEED` 0, 1 and 12345) |

The suite had 1067 tests before the review and has 1419 after it.

## Not Verified

- The CI workflow has not run. The licence classifier and the new audit rules were run only on Windows 11 with Python 3.12; another platform can install distributions whose licence text the classifier does not recognise, which would fail the gate until reviewed.
- The isolation audit is static. It now refuses what it cannot resolve, but it does not prove that no other route to a loader exists.
- The reviewer's Hallén numbers (finding 33) and the York script content (finding 36) were not reproduced by the resolver.
- The zero-runner-files state means the runners → kernel rule has checked nothing real yet.

## Open Questions for the Owner

1. (Finding 4) Should every contract model validate in Pydantic strict mode, rejecting `"1e9"` for a number and `true` for an integer, or is lax coercion the accepted kernel behaviour?
2. (Finding 7) Will the owner sign the reference register, accepting the cross-solver parity fallback for patch gain and the unverified IEEE 1528 and CISPR 32 values, or supply the missing sources, so that 1R-12 can be marked done?
3. (Finding 13) Will the owner push the repository to a Git host and run both CI matrix legs, since the workflow has never run?
4. (Finding 22) Should `HostPath` reject UNC, Win32 device-namespace and URL-scheme paths, or are network-share project directories supported?
5. (Finding 32) Should the contract gain a point-probe results query, or should deck 6 read shielding effectiveness through `field_slice` calls with a stated plane, offset, component and one call per frequency?
6. (Finding 33) For deck 1 (CD-028), should the induced-EMF reference be replaced by a radius-specific converged value from an independent source, or should the ±3 % resistance tolerance be signed off as it is?

Resolver choices the owner may want to reverse: one emission run per mask in deck 6 (finding 31), CISPR 32:2015 as the single named edition (finding 35), keeping the 256-term chain limit (finding 24), and folding CD-042/CD-043 into `1.0.1` without a further version bump.
