# 1R-13 Fix Review — Second Review of CD-047 … CD-066

> **Date:** 2026-12-15 (filed under the 2026-12-14 review folder)
> **Scope owner:** Architecture lead
> **Subject:** the 1R-13 reopen fix pass (`plan/changes/reviews/2026-12-13/1r_reopen_report.md`), which added rows CD-047 … CD-066 to `plan/design/contract-decisions.md`
> **Contract version:** 1.0.1, Stage 1R still open
> **Repository:** `C:\Users\rashe\Documents\EMS` (not a git repository; a file backup taken before this pass is at `C:\Users\rashe\AppData\Local\Temp\claude\s\713996696767\scratchpad\r14res\backup`)

## 1. Scope

Five fresh-context lenses reviewed the 1R-13 changes. A verify pass then re-ran every kept finding. This resolution pass did three things:

- It reproduced each finding a second time before acting.
- It fixed only what the existing rows already decide: an implementation that does not do what its row says, a contradiction between model, schema, TypeScript and fixture, row text that is wrong about the code, and missing tests.
- Every new rule, field or narrowing that no row states goes to the owner as a one-sentence question (section 7).

No solver was run. `benchmarks/decks/` and `fixtures/reference/` were not edited. The prescribed `tools/reference/generate.py --manifest-only` rewrote `fixtures/reference/manifest.json` with identical bytes: SHA-256 `4d1078ae…3fc7` both before and after a second run, and `tests/python/fixtures/test_reference.py` gives 102 passed.

The workflow ran this pass as one subagent step. No part of it was handed to another AI service.

## 2. Lenses

| Lens | Covered | Not covered |
| --- | --- | --- |
| rows-047-056 | Rows CD-047 … CD-056 in full, compared with `models.py`, `wire.py` and `export.py`, the generated JSON Schema and TypeScript, and all fixtures. Pydantic and schema probes per row: 22 stackup refs, 40 angles plus a 400 000-expression fuzz, 36 transform cases, 28 timestamps, 15 UUID forms, 10 patterns in Node. | Rows 057–066. `scripts/codegen_ts.mjs` read only through its output. The physics of CD-051 and of the rotate convention. |
| rows-057-066 | Rows CD-057 … CD-066 against the whole of `serialize.py`, `expression.py` and `run_contract.py`, the fixtures, `runners/README.md` and execution-plan rows 2-02 … 3-16. Probes: safe integers and surrogates, 60 000 literals × 9 suffixes against exact rational arithmetic, stream sequences, error records. | CD-065 gain minima were not recomputed. CD-066 was not checked against pygls. The test lists of CD-064 were not audited item by item. |
| wire-consistency | `jsonschema` validation of all 311 transcript records, independent of Pydantic. Load etags against disk, the etag life cycle, event sequences, `runs/list`, and the errors and protocol-error files. | Kernel and client behaviour (no code exists). `fixtures/reference` and the decks. |
| new-tests-and-generators | Byte-identical regeneration of the generated files. About 66 mutations of the code, schemas and generator, with fixtures regenerated each time; every cited test name exists. | Mutation of `codegen_ts.mjs`. The deck and parity tests. |
| gpt-6-cross-vendor | Two read-only ChatGPT calls. Their three claims were dropped as recorded decisions: CD-064 lists them as Pydantic-only, and CD-039/CD-062 cover the rest. Own review of all schema modules and nine own findings. | The generator beyond the etag lines, the fixture contents, the decks, and the ECMA-262 runs. |

## 3. Kept findings and disposition

The verdicts are those of this resolution pass:

- **fixed**: the finding is resolved in this pass.
- **owner**: needs a decision; the question number refers to section 7.
- **not fixed**: confirmed, but left for a stated reason.

| # | Lens | CD row | Sev. | Verdict | Disposition |
| --- | --- | --- | --- | --- | --- |
| 0 | 047-056 | CD-052 | major | fixed | The fixture plane-wave target was the box centre with the exit normal. The generator now takes the entry face (`air_box` `-z`, normal `[0,0,-1]`, centroid `[0,0,-0.1515]`) through the new `entry_face_tag`, and its docstring now states which ports point into the face map. New test `test_plane_wave_target_is_the_entry_face_of_its_node` fails on the old fixture (0 matching faces, dot product +1) and passes on the new one. |
| 1 | 047-056 | CD-049 | minor | owner (Q11) | Axis part fixed: the zero-axis check now uses the value rounded to 12 decimals (`models.py` `_validate_transform_fields`). An axis of `(1e-13,0,0)` is refused, and `(1e-12,0,0)` is written and reloads; test cases added and the CD-049 row amended. The `array_count` > 2^53 part is the general integer-bound question. |
| 2 | 047-056 | CD-053 | minor | owner (Q1) | Which materials the matrix is checked against is a new rule. |
| 3 | 047-056 | CD-051 | minor | owner (Q2) | `sigma_s_m <= 0` or a thickness of 0 needs a stated answer; the pcb fixture layers have `thickness_m 0.0`. |
| 4 | 047-056 | CD-047 | minor | owner (Q3) | The meaning of another path, and of null, in `stackup_ref` is a new rule. |
| 5 | 047-056 | CD-054 | minor | owner (Q4) | Part (3) fixed: the `saved:true`/`ABSENT_ETAG` rule is now in the CD-064 Pydantic-only list. Part (4) is a recorded limit: CD-064 lists the etags coverage rule as Pydantic-only. Parts (1)–(2), `ABSENT_ETAG` in load etags and a zero-byte file, go to the owner. |
| 6 | 047-056 | CD-056 | minor | fixed | The CD-056 row now lists every lax form found and the reverse calendar and range forms. New test `test_cd056_recorded_timestamp_differences_are_complete_and_exact` pins both lists. |
| 7 | 047-056 | CD-049 | minor | fixed | Row text corrected: `params` has its own validator, not `ExpressionText`; the empty string there is refused by Pydantic only and is added to the CD-064 list. The unclear Pydantic message is left as is. |
| 8 | 047-056 | CD-048 | minor | owner (Q5) | Exporting three more constants extends the CD-062 list. |
| 9 | 047-056 | CD-052 | minor | owner (Q6) | An upper bound on `face_map` keys is a new narrowing. |
| 10 | 047-056 | CD-056 | minor | fixed | The row now says the ECMA-262 check uses the `u` flag and that six patterns fail with `v` (the HTML `pattern` attribute). |
| 11 | 057-066 | CD-061 | minor | owner (Q7) | Handling of a truncated last line is a new stream rule. |
| 12 | 057-066 | CD-061 | major | owner (Q8) | Run directory and `seq` ownership when gmsh and a solver shim run for one run. |
| 13 | 057-066 | CD-061/060 | major | owner (Q9) | The consistency rule between the complete status and the fatal error events. |
| 14 | 057-066 | CD-059 | major | owner (Q10) | What `module/save` does with a stale `evaluated_si`. |
| 15 | 057-066 | CD-058 | minor | owner (Q11) | Bound every integer field. |
| 16 | 057-066 | CD-059 | minor | owner (Q12) | The row states one multiplication for `in`/`mil` as chosen behaviour; changing it changes evaluated values. |
| 17 | 057-066 | CD-057 | minor | owner (Q13) | Device names and a trailing dot in `ProjectName` would be a new narrowing. |
| 18 | 057-066 | CD-060/066 | minor | owner (Q14) | Whether `data` is required is a shape decision. |
| 19 | 057-066 | CD-058/061 | minor | owner (Q15) | Documentation fixed: `runners/README.md` and the `RunEventBase` docstring now say a reader ends a record at LF only. The fixture README sentence the verifier could not find does exist (`fixtures/contract/README.md`, transcript record format) and now says it covers kernel-forwarded fixture lines only. Duplicate keys in `parse_event_line` go to the owner. |
| 20 | 057-066 | CD-057/061 | minor | owner (Q16) | Making `exit_code` nullable is a field change. |
| 21 | wire | CD-054/060 | major | owner (Q17) | The order of the etag check and payload validation in `module/save`. |
| 22 | wire | CD-054 | major | owner (Q18) | Whether `eda/import` and `packages/install` write module files. |
| 23 | wire | CD-060 | major | owner (Q19) | Extending `PROTOCOL_ERROR_CONDITIONS`. |
| 24 | wire | CD-054 | minor | not fixed | `etags` is an open index type in TypeScript. CD-064 already records the coverage rule as Pydantic-only. Mirroring the six fixed keys into the schema would change generated artefacts, so it is left to the 2-02a validation question. |
| 25 | wire | CD-060 | minor | owner (Q20) | Whether the condition name travels on the wire. |
| 26 | wire | CD-060/061 | minor | owner (Q21) | Code name fixed in CD-061 (`SOLVER_NOT_FOUND`). The README and errors-0011 against CD-060(c) "missing host tool" is a choice between two documents written in the same pass. |
| 27 | wire | CD-060 | minor | owner (Q22) | The scope of `project/diagnostics`: the project on disk, or the last save attempt. |
| 28 | wire | CD-054 | minor | owner (Q23) | The life cycle after `project/create`. |
| 29 | wire | CD-037/054/063 | minor | owner (Q4) | Etag definition fixed: CD-037 is amended and execution-plan row 3-02 now says "bytes on disk", matching `wire.py:301`, the fixtures and the tests. Keeping `ABSENT_ETAG` out of load etags goes to the owner. |
| 30 | wire | CD-036/060/066 | minor | owner (Q14) | The protocol-code part is fixed (see #44). The four spellings of an empty `data` go to the owner. |
| 31 | wire | CD-054/060 | minor | owner (Q24) | Replay normalisation and the fixture coverage of etag changes. |
| 32 | tests | CD-054/037 | minor | fixed | Same fix as #29: CD-037 and row 3-02 now say "bytes on disk". No test can tell the two readings apart until a kernel exists. |
| 33 | tests | CD-056 | minor | fixed | Lower-case `z`, lower-case `t` and an offset without a colon are added to the bad list. Each of the three loosening mutations now fails 2 tests. |
| 34 | tests | CD-058 | minor | fixed | The test now asserts `GEN.compact` and `GEN.jsonl` from the generator itself. |
| 35 | tests | CD-059 | minor | fixed | Added `a` → +0.0 and `atan2(0, a)` → 0.0 with `a = -0.0`. The mutation that drops the names normalisation now fails the test. |
| 36 | tests | CD-061 | minor | fixed | The test checks eight rule phrases in the `RunEventBase` docstring and three in `runners/README.md`. `RunEventBase` does not reach `event.schema.json`, so the check is on the docstring, not in the export table. |
| 37 | tests | CD-054 | minor | fixed | New test `test_cd054_version_mismatch_is_schema_invalid_at_the_schema_version_pointer` covers `parameters` and `solver`. |
| 38 | tests | CD-048 | minor | fixed | `"90\tdeg"` added. The mutation that drops `\t` from the pattern now fails the test. |
| 39 | gpt | CD-058/061 | minor | owner (Q11) | Same question as #15. |
| 40 | gpt | CD-058/061/064 | minor | fixed | Documented: strict `seq` added to the CD-064 list, `runners/README.md` and the `RunEventBase` docstring. Making `step`/`size_bytes` strict, or `seq` lax, would be a wire change and was not done. |
| 41 | gpt | CD-058 | minor | fixed | Documented in CD-058: `loads` refuses a float written in plain digits above 2^53 − 1. |
| 42 | gpt | CD-057 | minor | owner (Q13) | Same question as #17. Only device names break `Diagnostic`; a trailing dot does not. |
| 43 | gpt | CD-057/025 | minor | owner (Q25) | The answer for a bad `threads` value in `solver.json`. |
| 44 | gpt | CD-060 | minor | fixed | `JsonRpcError` now rejects a protocol code that carries diagnostics, as CD-060(c) states. The rule is Pydantic-only and is listed in CD-064. New test `test_cd060_protocol_error_codes_carry_no_diagnostics` (5 codes); all 8 protocol-error fixture records still validate. |
| 45 | gpt | CD-052 | minor | owner (Q6) | Same question as #9. |
| 46 | gpt | CD-054/037 | minor | fixed | Same fix as #29 and #32. |
| 47 | gpt | CD-061 | minor | fixed | `SOLVER_NOT_INSTALLED` → `SOLVER_NOT_FOUND`. A grep now finds no occurrence of the old name in `*.md`, `*.py` or `*.ts`. |

Totals:

- 16 fixed.
- 1 not fixed.
- 31 owner (two of these were partly fixed: #1 and #5).
- Of the 7 majors, 1 is fixed (#0) and 6 wait for the owner (#12, #13, #14, #21, #22, #23). None is a blocker.

## 4. Refuted or already-known claims

| Source | Claim | Verdict | Reason |
| --- | --- | --- | --- |
| new-tests-and-generators | No test checks that the generated `metadata.json` holds `schema_version`. | refuted | `test_contract.py:441-443` compares every `metadata.json` byte for byte with `canonical_bytes(model)`, which includes the default member. A stripped file differs. |
| gpt-6 (ChatGPT D1) | `etags` coverage is not in the JSON Schema or TypeScript. | known | CD-064 lists the coverage rule as Pydantic-only. |
| gpt-6 (ChatGPT D2) | `seq`/`step`/`size_bytes` are plain `number` in TypeScript. | known | CD-039 and CD-062 say value limits exist in the JSON Schema only (open item 2-02a). |
| gpt-6 (ChatGPT D3) | The schema accepts `"90deg"` in `rotation_angle_deg`. | known | CD-064 lists the unit-suffix rule as Pydantic-only. |
| rows-057-066 (#19 evidence) | The quoted README sentence does not exist. | refuted (verifier) | It exists in `fixtures/contract/README.md` under the transcript record format. It is now reworded (#19). |
| several | Lax look-alikes (`"3"`, `true`, `1.0`) accepted by Pydantic. | known | CD-044 owner decision (strict mode). Not reported. |

## 5. Changes made in this pass

Code:

- `python/emengine/schema/models.py`: the zero-axis check uses the rounded value, and `FLOAT_DECIMALS` is imported.
- `python/emengine/schema/wire.py`: `JsonRpcError` gains a protocol-code/no-diagnostics validator and a docstring sentence.
- `python/emengine/schema/run_contract.py`: the `RunEventBase` docstring now covers the strict `seq` literal and LF-only reading.
- `tools/fixtures/generate_contract.py`: new `entry_face_tag`, the plane-wave branch in `build_setup`, and a corrected docstring.

Regenerated through the generators:

- `generated/json/wire.schema.json` and `generated/typescript/wire.ts`: the `JsonRpcError` description only.
- In `fixtures/contract/` (all through `generate_contract.py`):
  - `emc_slotted_enclosure/03_Boundaries_Ports/setup.json`
  - the same file in the run's `input_snapshot/`
  - `rpc_transcript/emc_slotted_enclosure.jsonl` (`project/load` setup content and its etag)
  - `manifest.json`

Tests:

- `tests/python/schema/test_models.py`: tab suffix, rounded axis, three timestamp forms, and the new CD-056 list test.
- `tests/python/schema/test_wire.py`: the CD-060 protocol-code test and the CD-054 pointer test.
- `tests/python/schema/test_expression.py`: two negative-zero assertions.
- `tests/python/schema/test_run_contract.py`: stream-rule phrases.
- `tests/python/fixtures/test_contract.py`: the generator writer assertion and the plane-wave entry-face test.
- No test was loosened.

Documents:

- `plan/design/contract-decisions.md`: dated amendments (2026-12-15) to CD-037, CD-049, CD-052, CD-054, CD-056, CD-058, CD-060, CD-061 and CD-064, plus the code-name fix in CD-061. No new row was added.
- `plan/design/execution-plan.md`: row 3-02, etag wording.
- `runners/README.md`: strict `seq` and LF-only reading.
- `fixtures/contract/README.md`: scope of the canonical-form sentence.

## 6. Final command results (repository root, after the last edit)

| Command | Result |
| --- | --- |
| `python\.venv\Scripts\python.exe -m pytest tests\python --import-mode=importlib -q` | `1763 passed in 56.23s` |
| `python\.venv\Scripts\python.exe -m emengine.schema.export --check` | `schema export: up to date` |
| `npm run codegen:check` | `typescript codegen: up to date` |
| `npm run codegen:typecheck` | no errors, exit 0 |
| `python\.venv\Scripts\python.exe tools\ci\check_isolation.py` | `RESULT: PASS` |
| `python\.venv\Scripts\python.exe tools\fixtures\generate_contract.py --check` | `contract fixtures are up to date (198 files)` |
| `python\.venv\Scripts\python.exe tools\reference\generate.py --manifest-only` | `manifest: C:\Users\rashe\Documents\EMS\fixtures\reference\manifest.json` (bytes unchanged, SHA-256 `4d1078ae…3fc7`) |

## 7. Owner questions

1. Is the CD-053 capability matrix checked against every material in the library, or only against materials a node, stackup layer or tissue map uses? (`pcb_microstrip_50ohm` holds an unused `sheet_impedance` material under openems.)
2. What does `project/validate` answer for a `sheet_impedance` material with `sigma_s_m <= 0`, or with a resolved thickness of 0 (the pcb fixture conductor layers have `thickness_m 0.0`)?
3. In 1.0.1, is `01_Geometry/stackup.json` the only value `stackup_ref` may resolve to, and what does null mean (no stackup, or the project stackup)?
4. Should `ProjectLoadResult.etags` reject `ABSENT_ETAG`, and does a zero-byte module file count as present (a create-only save gets `WRITE_CONFLICT`) or as absent?
5. Should `UNIT_SUFFIXES`, `PROBE_POINT_KINDS` and `PROBE_BOX_KINDS` join `WIRE_CONSTANTS` (CD-062), so that clients do not retype them?
6. Should `face_map` keys be capped at 4294967295, the glTF UNSIGNED_INT limit CD-052 cites?
7. When a runner leaves an unterminated last line in `progress.jsonl`, must the kernel end it with LF before appending its terminal events, and must readers skip that fragment?
8. When gmsh and a solver shim both run for one solve, does each get its own run directory and stream, or does the kernel own `seq` in one stream where only the last shim writes `complete`?
9. Must a stream whose `complete` status is not `completed` hold a fatal `error` event (and a `completed` stream none), with the kernel inserting `PROCESS_CRASHED` when a runner breaks this?
10. On `module/save` of `parameters`, does the kernel recompute and store `evaluated_si`, refuse a stale value, or store it as sent?
11. Should every integer field (and the integer branches of `details`, `hardware` and `mesh_settings`) carry the ±(2^53 − 1) bound that CD-058 gave only to `seq`, `step` and `size_bytes`?
12. Should `in` and `mil` also be scaled from the decimal text (as CD-059(a) does for the power-of-ten suffixes), and should overflow be judged after scaling?
13. Should `ProjectName` reject Windows device-name stems and a trailing dot, as CD-042 does for path segments?
14. Should `JsonRpcError.data` and `data.diagnostics` be required (as CD-043 did for `jsonrpc`), or should readers treat absent, null and `{}` as an empty list?
15. Should `parse_event_line` refuse duplicate keys and unsafe integers by reading through `serialize.loads`?
16. Should `exit_code` be nullable in the `complete` event and `RunMetadata`, or should fixed values be recorded for cancel, kill and a lost session?
17. In `module/save`, does the etag check run before payload validation, so that a stale `expected_etag` always answers `WRITE_CONFLICT`?
18. Do `eda/import` and `packages/install` (with `target_project_dir`) write module files, and if so must the client call `project/load` afterwards?
19. Should `PROTOCOL_ERROR_CONDITIONS` gain conditions for an existing create target, a missing `target_dir` or `file_path`, an unknown `template_id`, a held project lock, and field-slice options the run did not store?
20. Should the condition name travel on the wire (a frozen message prefix, or a deferred `data` member for 1.1.0)?
21. Does `SOLVER_NOT_FOUND` count as a "missing host tool" with an empty diagnostics list (CD-060(c)), or does it name `04_Mesh_Solver/solver.json` at `/engine` as errors-0011 and the fixture README do?
22. Does `project/diagnostics` report the project on disk, or the diagnostics of the last save attempt as the transcripts show?
23. Which module files does `project/create` write, and must the client call `project/load` before its first save?
24. Must the mock fill defaults before matching params, and should the transcripts add a save that changes the etag and a successful create-only save?
25. What does `project/validate` or `solve/start` answer for `hardware.threads` of `-1`, `"auto"` or null in `solver.json`, which `run_spec.json` refuses?

## 8. Not verified

- Kernel, mock and client behaviour: none exists yet. Every life-cycle statement is about the models, documents and fixtures.
- CD-066 against an installed pygls, and the Node `readline` behaviour named in CD-058. Neither was run in this pass.
- That no consumer outside this repository depends on the old plane-wave target values. Inside the repository, only the contract tier holds them, and all tests pass.
- The physics of CD-051 and of the rotate and linear_array conventions.
- Mutation checks in this pass were run for findings #33, #35 and #38 only. The other new tests were checked by reasoning (#34, #44, #1) or against the old fixture (#0).

## 9. Result

Unresolved blockers: 0

Wire-visible changes made in this pass: 3
1. `JsonRpcError` with a protocol code (−32700, −32600, −32601, −32602, −32603) and a non-empty `data.diagnostics` is now rejected in Pydantic (CD-060(c), amended; Pydantic-only, listed in CD-064).
2. `TransformNode` `rotate` with a `rotation_axis` whose three components all round to 0 at 12 decimals is now rejected in Pydantic (CD-049, amended; Pydantic-only, listed in CD-064).
3. Contract fixture payload: the `emc_slotted_enclosure` plane-wave `target` is now the `air_box` `-z` entry face. This changes `setup.json`, its snapshot, the `project/load` record and etag in the transcript, and the manifest (CD-052, amended). No schema rule changed.

Generated description text of `JsonRpcError` (`wire.schema.json`, `wire.ts`) also changed. It is documentation, not a payload rule.
