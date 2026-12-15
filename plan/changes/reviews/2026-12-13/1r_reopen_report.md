# Stage 1R Reopen Review (Task 1R-13): Contract 1.0.1

> **Review date:** 2026-12-14 (the file sits in the `2026-12-13` folder because the execution plan names that path for task 1R-13)
> **Contract version reviewed:** 1.0.1 (unchanged by this review)
> **Result:** 51 findings kept after verification: 50 resolved, 1 needs an owner decision, 0 refuted at this step
> **Unresolved blockers: 0**

## 1. Scope

- Task 1R-13 of `plan/design/execution-plan.md`: a fresh-context review of the frozen contract 1.0.1 before Stage 1R closes. Exit criterion: zero unresolved Blockers.
- Reviewed: `python/emengine/schema/` (models, wire, run contract, errors, serializer, expression evaluator, schema export), `scripts/codegen_ts.mjs`, the 14 generated JSON Schema files and 6 generated TypeScript files, `tools/fixtures/generate_contract.py`, `fixtures/contract/`, the tests under `tests/python/`, and `plan/design/contract-decisions.md` (CD-001 to CD-046).
- The repository is not a git repository, so there is no commit to cite. The state before this review was copied to a scratch folder and every change below was compared against that copy.
- Severity scale: Blocker = the contract cannot be implemented against safely, or two parts contradict on the wire. Major = a real defect that costs rework in Stage 2 to 4. Minor = everything else.
- No lens found a Blocker. The 51 kept findings are 10 Major and 41 Minor.
- The contract stays at 1.0.1. Every wire-visible correction has a new row in `plan/design/contract-decisions.md` (CD-047 to CD-066). Generated schemas, TypeScript and contract fixtures were regenerated through the generators only. No test was loosened. No benchmark deck and no file under `fixtures/reference/` was changed (byte comparison with the pre-review copy: 0 differing files in `fixtures/reference/`, `benchmarks/`, `tools/reference/`, `tools/ci/`). No solver was run.
- Part of the source changes was written by an earlier, interrupted resolver pass on this same task. This pass read those changes, kept them, completed them, and added the tests and decision rows for them.

## 2. The six lenses

| Lens | Covered | Not covered |
| --- | --- | --- |
| models-vs-master-plan | `models.py` in full against master plan sections 4 to 6, field by field, for every section 5.2 model and the added roots; CD-001 to CD-046; 32 edge-case model probes; grep over fixtures, decks and generated schemas. | `wire.py`, `run_contract.py`, `errors.py`, `serialize.py`, `expression.py` internals, export and codegen, generated TypeScript text, `fixtures/reference/`, deck physics. Feature specs F-001 to F-008 were only grepped. |
| wire-rpc-errors | `wire.py`, `errors.py`, `run_contract.py` in full against master plan sections 3 and 6; the 14 methods, 3 notifications and 16 error codes; registry keys and required lists of the generated schemas; all transcript records parsed by script; the error paths of the installed pygls 3.0.0 read from source. | `models.py` beyond `RunMetadata`, serializer and expression internals, export and codegen logic, reference fixtures, decks, binary fixtures, test sources. No running server (no `emengine.rpc` exists yet). |
| determinism-and-sandbox | `serialize.py` and `expression.py`, attacked with scripts: non-finite floats, rounding, key order, duplicate keys, encodings, deep nesting, UUID forms, about 300 expression inputs (sandbox escapes, Unicode look-alikes, overflow), round-trip stability of 200000 random floats and of the repository's JSON and JSONL files. | The other schema modules except where the two files touch them; generated schema and TypeScript beyond three fields; no ECMAScript JSON Schema validator was run. |
| schema-codegen-fixtures | Agreement of Pydantic, JSON Schema and TypeScript: all 14 schemas against the Draft 2020-12 meta-schema; every schema-typed fixture file validated; canonical form of 755 documents and lines; 98,427 mutated documents compared between Pydantic and JSON Schema; string patterns in Node; 748 fixture payloads type-checked under `tsc --strict`. | `fixtures/*/manifest.json`, reference `run.json` and deck files have no schema and were checked for bytes and checksums only; binary files; no ECMAScript JSON Schema validator; expression and serializer rules; master plan field comparison. |
| decision-log-and-tests | Every row CD-001 to CD-046 compared with the code; rules and exit check of the decision log; a mutation run of 49 single-line changes to the schema package; a transposition test of the field-slice files; the parity exception table. | Bodies of `serialize.py`, `expression.py`, `export.py`, the codegen script, the isolation checker, several test files (exercised through the mutation run only), the reference generator, deck physics, the CI workflow file. |
| gpt-6-cross-vendor | Two read-only calls to an outside model over the seven schema source files, the wire against master plan section 6, the run contract against the contract fixtures, and export plus codegen against the generated files. Every claim it returned was re-verified locally. | The outside reviewer read `wire.py`, master plan section 6 and the fixtures only in part. Four of its six claims were dropped as false or as recorded decisions. This lens contributed no kept finding. |

All six lenses ran the six project commands before the fixes and got the same baseline: 1580 tests passed, the three generator checks up to date (197 contract fixture files), isolation PASS.

## 3. Kept findings

Verdict "fixed" means the finding was reproduced and is resolved. The disposition column says how: by a code change with a test, by a recorded defer (owner, target version and risk in the decision row), by documentation that reaches the generated schema, or by an obligation recorded on a later task. Findings resolved by a defer leave the underlying capability missing in 1.0.1; they are listed again in section 6.

| # | Lens | Severity | Finding (short) | Verdict | Disposition | CD row |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | models-vs-master-plan | Major | `ImportEdaNode.stackup_ref` is a free string although CD-042 names it as a path | fixed | Code: field is `ProjectRelPath`; tests | CD-047 |
| 1 | models-vs-master-plan | Major | `rotation_angle_deg` accepts `90deg`, which the expression language reads as radians | fixed | Code: unit suffix rejected in the field; degrees rule documented; tests | CD-048 |
| 2 | models-vs-master-plan | Major | `TransformNode`: no mirror data, no pivot, no per-type required fields | fixed | Code: required-field table in model and JSON Schema, pivot and array rule documented; `mirror` deferred | CD-048, CD-049 |
| 3 | models-vs-master-plan | Major | `BoundarySpec` kinds `impedance` and `periodic` carry no data | fixed | Recorded defer; `project/validate` behaviour defined; fixture test | CD-050 |
| 4 | models-vs-master-plan | Minor | `sheet_impedance` has no sheet value; no frequency-table dispersion | fixed | Documentation in the schema; frequency table deferred | CD-051 |
| 5 | models-vs-master-plan | Minor | `RunMetadata` has no `schema_version` | fixed | Code: field added; fixtures regenerated; tests | CD-061 |
| 6 | models-vs-master-plan | Minor | Probe kind rules not enforced; plane-wave `target` undefined | fixed | Code: probe rules in model and JSON Schema; target meaning documented; tests | CD-052 |
| 7 | models-vs-master-plan | Minor | Transform fields accept blank expression strings | fixed | Code: `ExpressionText`; test | CD-049 |
| 8 | models-vs-master-plan | Minor | `ProjectManifest.name` and `ParameterEntry` names looser than the same values elsewhere | fixed | Code: `ProjectManifest.name` is `ProjectName`; `ParameterEntry` recorded as intentionally free; tests | CD-057 |
| 9 | models-vs-master-plan | Minor | Capability matrix exists only inside a test; `eigenmode` has no data | fixed | Code: `CAPABILITY_MATRIX` in the models, checked against the master plan table, exported; `eigenmode` deferred | CD-053 |
| 10 | wire-rpc-errors | Major | No response gives a client an etag before its first save | fixed | Code: `ProjectLoadResult.etags`; transcripts regenerated; tests | CD-054 |
| 11 | wire-rpc-errors | Minor | No wire version in `health`; mismatch not distinguishable from corrupt data | fixed | Code: `HealthResult.schema_version`; mismatch rule documented; tests | CD-054 |
| 12 | wire-rpc-errors | Minor | pygls sends error codes and data shapes the envelope rejects | fixed | Obligation recorded on task 3-01 (no kernel code exists yet); execution-plan row updated | CD-066 |
| 13 | wire-rpc-errors | Minor | A running run cannot be listed or rediscovered | fixed | Recorded defer; `runs/list` rule documented | CD-061 |
| 14 | wire-rpc-errors | Major | Not-found and wrong-state failures have no defined error path | fixed | Code: `PROTOCOL_ERROR_CONDITIONS` table, exported; fixture file with 8 records; tests | CD-060 |
| 15 | wire-rpc-errors | Minor | No valid response for a rejected save of an absent module; `expected_etag` null has two meanings | fixed | Code: `ABSENT_ETAG`; transcript case; tests | CD-054 |
| 16 | wire-rpc-errors | Minor | `complete` event and `metadata.json` disagree; no failure reason in metadata | fixed | Code: same bounds, nullable `peak_rss_mb`; failure-code rule documented; tests | CD-057, CD-061 |
| 17 | wire-rpc-errors | Minor | `progress.jsonl` line form and stream rules not defined | fixed | Documentation (docstrings, `runners/README.md`); test. The loss of small metric values is CD-030, already known | CD-061 |
| 18 | wire-rpc-errors | Minor | Mock replay rule ambiguous; error fixtures contradict case data | fixed | Generator: error records name the failed runs; README rule; tests | CD-060 |
| 19 | wire-rpc-errors | Minor | Errors with no file carry an invented diagnostic location | fixed | Rule documented; fixture for the package signature error carries no diagnostic; tests | CD-060 |
| 20 | wire-rpc-errors | Minor | Result or error shown only by example; `saved`/`valid` false with no reason | fixed | Code: false needs an error diagnostic; notification scope documented; tests | CD-060 |
| 21 | wire-rpc-errors | Minor | No Palace flag in `health`; no failed stage status; no failed-run fixture | fixed | Generator: three failed-run streams; stage rule documented; Palace flag deferred | CD-061 |
| 22 | determinism-and-sandbox | Minor | Event lines hold U+2028, U+2029, U+0085 literally | fixed | Code: `serialize.dumps_line`; tests | CD-058 |
| 23 | determinism-and-sandbox | Minor | `1.001GHz` stored as `1000999999.9999999` | fixed | Code: decimal-exact suffix scaling; tests | CD-059 |
| 24 | determinism-and-sandbox | Minor | Stored `evaluated_si` is not equal to the evaluated expression | fixed | Code: `stored_value`; comparison rule; tests | CD-059 |
| 25 | determinism-and-sandbox | Minor | Negative zero kept inside an expression, removed at a parameter boundary | fixed | Code: normalised everywhere; test | CD-059 |
| 26 | determinism-and-sandbox | Minor | Leading zeros handled three ways | fixed | Code: one rule, own message; tests | CD-059 |
| 27 | determinism-and-sandbox | Minor | A UUID field accepts five spellings of one id | fixed | Code: one text form, pattern in the schema; tests | CD-055 |
| 28 | determinism-and-sandbox | Minor | `loads` accepts what `canonical_bytes` cannot write | fixed | Code: surrogates rejected on read and write; tests | CD-058 |
| 29 | determinism-and-sandbox | Minor | Integers above 2^53 written exactly | fixed | Code: safe-integer bound in serializer, models and schema; tests | CD-058 |
| 30 | determinism-and-sandbox | Minor | `ParameterEntry.name` and `expression` carry none of the CD-026 limits | fixed | Recorded as intended (checked by the evaluator as `PARAM_SYNTAX`); test | CD-057, CD-064 |
| 31 | schema-codegen-fixtures | Major | Same defect as finding 0 | fixed | Same fix | CD-047 |
| 32 | schema-codegen-fixtures | Minor | Path and JSON Pointer rules missing from the JSON Schema for five fields | fixed | Code: patterns exported; schema-wide tests | CD-056 |
| 33 | schema-codegen-fixtures | Minor | Parameter and mesh key tables exist only in Python | fixed | Export and codegen: `x-emengine-constants`, TypeScript constants; tests | CD-062 |
| 34 | schema-codegen-fixtures | Minor | Five patterns accept a trailing newline in Python | fixed | Code: every pattern ends `$(?!\n)`; Python and Node agreement test | CD-056 |
| 35 | schema-codegen-fixtures | Minor | CD-043's Pydantic-only list is incomplete | fixed | Id, timestamp and path rules moved into the schema; list completed | CD-056, CD-064 |
| 36 | schema-codegen-fixtures | Minor | Notification registry names a type that is not in the file | fixed | Export: each entry names its schema file; test | CD-062 |
| 37 | schema-codegen-fixtures | Minor | Registries and named types missing from TypeScript | fixed | Codegen: module maps, constants, eight aliases; strict `tsc` test | CD-062 |
| 38 | schema-codegen-fixtures | Minor | Task 2-02a copies only TypeScript, which carries no value limits | needs owner | Not changed: this is a Stage 2 plan decision (see section 5). The key tables are now exported (CD-062), bounds and patterns are not | none |
| 39 | schema-codegen-fixtures | Minor | No fixture carries a protocol error code | fixed | Generator: `rpc_transcript/protocol_errors.jsonl`; tests | CD-060 |
| 40 | decision-log-and-tests | Major | CD-038 passed its own deadline with no decision | fixed | Decided: adopted | CD-054 |
| 41 | decision-log-and-tests | Minor | Timezone and UUIDv7 rules not enforced by the JSON Schema | fixed | Code: patterns on every `date-time` and `uuid7` node; tests | CD-056, CD-064 |
| 42 | decision-log-and-tests | Major | Same defect as finding 0 | fixed | Same fix | CD-047 |
| 43 | decision-log-and-tests | Major | Same defect as finding 15 | fixed | Same fix | CD-054 |
| 44 | decision-log-and-tests | Minor | No test can detect a transposed field slice | fixed | Tests: every sample compared with the analytic field at the header position | CD-064 |
| 45 | decision-log-and-tests | Minor | CD-034, CD-041, CD-031 name this review and have no decision | fixed | Decisions recorded; old rows amended | CD-064, CD-051 |
| 46 | decision-log-and-tests | Minor | A document without `schema_version` validates as 1.0.1 | fixed | Recorded as the contract, with the consequence for the next version; test | CD-063 |
| 47 | decision-log-and-tests | Minor | Fields tightened in one place and free in the twin place | fixed | Code: twins tightened; test | CD-057 |
| 48 | decision-log-and-tests | Minor | How an exact radiation null is stored is not defined | fixed | Rule documented (finite, floor not above -40 dBi); one fixed floor value deferred; fixtures unchanged; test | CD-065 |
| 49 | decision-log-and-tests | Minor | Two surviving mutants, two snapshot-only kills, one literal-only test | fixed | Tests added; the three named mutants were re-run in a scratch copy and are now killed | none (tests only) |
| 50 | decision-log-and-tests | Minor | `face_map` allows negative keys that no mesh can hold | fixed | Code: non-negative key pattern for `face_map`; test | CD-052 |

## 4. Refuted and already-known claims

These three claims were dropped by the verification step before this resolver pass.

| Lens | Claim | Verdict | Reason |
| --- | --- | --- | --- |
| schema-codegen-fixtures | Result types are generated from validation-mode schemas, so fields the kernel always sends are optional in TypeScript | already known | CD-039 records exactly this decision. |
| decision-log-and-tests | CD-030 (12-decimal rounding) has no target version and understates its reach | already known | The defect is CD-030. The two new points (target version, two more affected fields) were added to CD-030 and CD-064. |
| gpt-6-cross-vendor | Rounding writes a valid `PoleSpec.tau_s` below 5e-13 s as 0.0 | already known | Same subject as CD-030, which has an owner, a risk and a test. |

## 5. Owner questions

New question from this review:

- Finding 38: should task 2-02a also copy `python/emengine/schema/generated/json/` into the fork and name a JSON Schema validator for client-side validation, or should the codegen emit bounds and patterns as TypeScript constants?

Open owner questions that were excluded from this review because they were already known:

- CD-028: dipole reference value.
- CD-044: strict or lax validation for every model.
- CD-046: point probe for deck 6.
- `HostPath` and UNC or device paths.
- Sign-off of the benchmark reference register.
- nec2c licence.
- EMerge ABC or PML in deck 3.
- WR-90 `z0` label.
- Dipole gain definition.
- CI has never run.
- Deck 3 EMerge `finer_2` is not solved.

## 6. Decisions made in this review that the owner should confirm

The task rules allow a wire-visible correction inside 1.0.1 when it has a decision row. These rows change or fix behaviour that Stage 2 and Stage 3 will build on, so they are listed for explicit confirmation.

- CD-054: `project/load` returns `etags` (new required response field); `emengine/health` returns `schema_version` (new required response field); the reserved etag value `ABSENT_ETAG` means "the file does not exist". This is the candidate fix CD-038 named.
- CD-060: the protocol code -32602 answers "project not found", "run not found", "result not available", "package not found" and "a run is already active". No new error code was added.
- CD-057: `ProjectManifest.name`, `RunMetadata.solver_engine` and `hardware.threads` accept fewer values than before; `RunMetadata.peak_rss_mb` may be null.
- CD-055 and CD-056: ids have one text form; timestamps in the JSON Schema must use `T` and an offset written `Z` or `+hh:mm`.
- Defers with target version 1.1.0, all owned by the Architecture lead: mirror transform data (CD-049), value fields for `impedance` and `periodic` boundaries (CD-050), frequency-table dispersion (CD-051), eigenmode mode count and results (CD-053), a `running` state in `runs/list` and a Palace flag in `health` (CD-061), other field-slice component names than `e_mag` (CD-064), one fixed radiation null floor (CD-065). The target version 1.1.0 for CD-030 was also set here. The owner may choose another target.

## 7. Final command results

Run on 2026-12-14 from the repository root, after all changes.

| # | Command | Result |
| --- | --- | --- |
| 1 | `python\.venv\Scripts\python.exe -m pytest tests\python --import-mode=importlib -q` | `1748 passed in 53.98s` (exit 0) |
| 2 | `python\.venv\Scripts\python.exe -m emengine.schema.export --check` | `schema export: up to date` (exit 0) |
| 3 | `npm run codegen:check` | `typescript codegen: up to date` (exit 0) |
| 4 | `python\.venv\Scripts\python.exe tools\ci\check_isolation.py` | `RESULT: PASS` (exit 0) |
| 5 | `python\.venv\Scripts\python.exe tools\fixtures\generate_contract.py --check` | `contract fixtures are up to date (198 files)` (exit 0) |
| 6 | `python\.venv\Scripts\python.exe tools\reference\generate.py --manifest-only` | `manifest: C:\Users\rashe\Documents\EMS\fixtures\reference\manifest.json` (exit 0; the file is byte-identical to the pre-review copy) |

Test count before the review: 1580. After: 1748. The contract fixture count rose from 197 to 198 (`rpc_transcript/protocol_errors.jsonl`).

## 8. Files changed

- Source: `python/emengine/schema/models.py`, `wire.py`, `run_contract.py`, `errors.py`, `serialize.py`, `expression.py`, `export.py`; `scripts/codegen_ts.mjs`; `tools/fixtures/generate_contract.py`.
- Generated through the generators: 12 of the 14 files in `python/emengine/schema/generated/json/`, 5 of the 6 files in `python/emengine/schema/generated/typescript/`, and 22 files in `fixtures/contract/` (`health.json`, `manifest.json`, the six `metadata.json` files, eight transcripts, the new `protocol_errors.jsonl`, four error cases, and `README.md`, which is hand-written documentation).
- Tests: `tests/python/schema/test_models.py`, `test_wire.py`, `test_run_contract.py`, `test_serialize.py`, `test_expression.py`, `test_export.py`; `tests/python/fixtures/test_contract.py`; `tests/python/benchmarks/test_decks.py`.
- Documents: `plan/design/contract-decisions.md` (rows CD-047 to CD-066 added; CD-030, CD-031, CD-034, CD-038, CD-041, CD-043 amended), `plan/design/execution-plan.md` (exit criteria of tasks 2-03, 3-01, 3-02 and 3-06 extended with the new obligations), `runners/README.md`, `fixtures/contract/README.md`, this report.

## 9. What was not verified

- No solver was run. `fixtures/reference/` and `benchmarks/decks/` were not changed, so no reference value was re-derived.
- The CI workflow has never run; the six commands were run locally on Windows only.
- No ECMAScript JSON Schema validator was run against the schemas. Agreement between Python and ECMA-262 was checked for the string patterns only, with Node `RegExp`.
- No Stage 2 client exists. "A client can use the generated types" rests on the strict `tsc` consumer test in `tests/python/schema/test_export.py`.
- No kernel RPC server exists. The pygls behaviour behind CD-066 was read from the installed source by the reviewers, not exercised. The `UNSUPPORTED_FEATURE` answers for the deferred kinds (CD-049, CD-050, CD-051, CD-053) and the `runs/list` rule (CD-061) are obligations on tasks 3-02 and 3-06 with no code yet.
- The full 49-mutant run of the decision-log lens was not repeated. Only the three mutants it named as surviving or snapshot-only were re-run; all three now fail a behavioural test.
- Counts quoted by the lenses in their own text (for example "47 of 49 mutants", "89 of 295 properties") were not re-derived.
- Pydantic lax mode still accepts some timestamp spellings that the new JSON Schema pattern rejects (CD-056). This is part of the open CD-044 question and was left as recorded.
- The master plan was read through the text extract in `plan/changes/source-extracts/`, not the `.docx`.
- `plan/progress-tracker.md` still says "197 files" for the contract tier. That file belongs to task 1R-14 and was not edited.

## 10. Blocker statement

Unresolved blockers: 0
