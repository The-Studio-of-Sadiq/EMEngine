# Stage 9 — Implementation Readiness Report

- **Target:** `plan/design/execution-plan.md`, DetailedRange §9–end
- **Reviewer:** `implementation_readiness` (fresh context, read-only)
- **Standard:** `implementation-readiness-standard.md`
- **Date:** 2026-12-13
- **Verdict at review time:** Not ready — 8 Blockers, 21 Majors, 12 Nits (single-Blocker rule)

## Blockers

| ID | Finding | Disposition after revision |
| --- | --- | --- |
| IR-01 | 46/61 task rows had no repository-relative file boundary; mixed path bases; no Delete row for `fixtures/golden/` | Fixed: every task row now has a Files column with repo-relative C/M/D paths; 2-01 fork import exemption stated |
| IR-02 | `schema_version` `1.0.1` conflicted with six documents pinning `1.0.0` | Fixed: README, python, schema, mcp, eda, fixtures, architecture, code-standards, tracker updated; baseline/current rule stated |
| IR-03 | 2-03 conformance suite depended on a mock that depended on the suite | Fixed: 2-03 creates the mock; 2-04 runs the conformance suite |
| IR-04 | 3-00 vertical slice predated its own dependencies; critical path contradicted Depends | Fixed: slice moved to 3-17 with 3-01/3-02/3-07/3-08 dependencies; critical path rewritten |
| IR-05 | 2-05 crash test contradicted Gate 2 zero-child-process audit | Fixed: restart supervision tested in 3-01a; mock mode spawns nothing |
| IR-06 | `IEMEngineClient` interface never specified | Fixed: published code block in F-001 (14 methods + 3 subscriptions + error type) |
| IR-07 | Three TypeScript codegen producers/paths | Fixed: one pipeline, `scripts/codegen_ts.mjs`, JSON Schema under `generated/json/`, TS under `generated/typescript/` |
| IR-08 | Benchmark acceptance cited two normative files and had no convergence threshold | Fixed: `benchmarks/README.md` normative; plan adds convergence rule; 1R-12 updates README; tolerance values stated |

## Majors and Nits

| ID group | Finding | Disposition |
| --- | --- | --- |
| IR-09 | No task-level owner/workstream | Fixed: WS and Owner columns |
| IR-10, IR-30 | Open questions resolved inside consuming tasks; `ai-workflow-rules.md` marked Create though it exists | Fixed: Q1/Q2/Q3/Q4/Q6/Q7/Q8/Q10 closed with decisions; action corrected to Modify |
| IR-11 | 1R-01 `pytest` collects no tests; dependencies unpinned | Fixed: Python 3.12 and dependency set pinned; import smoke test created |
| IR-12 | No deterministic serializer file | Fixed: 1R-02a creates `schema/serialize.py` and tests |
| IR-13 | `json_pointer` derivation undefined | Fixed: 1R-03 acceptance requires `loc` → RFC 6901 mapping test |
| IR-14 | Unowned algorithms: etag, stale lock, RAM estimate, fill-in projection, SSH trust persistence | Fixed: etag = SHA-256 of canonical bytes; lock 30 s; estimator calibrated in 3-08; SSH trust in 3-11 |
| IR-15 | Library choices left open | Fixed: pygls, build123d, FastMCP, scikit-rf, cryptography, pygltflib, kiutils, gdstk, json-schema-to-typescript named |
| IR-16 | `fixtures/contract` vs `fixtures/golden` conflict | Fixed: `fixtures/golden/` deleted; contract/reference READMEs created; all references updated |
| IR-17 | Fixture inventory missed preview quality colors, field slices, SAR volumes | Fixed: contract README enumerates `preview.glb`, `field_slice.f32`, `sar_volume.f32` per case |
| IR-18 | Transcript format undefined | Fixed: JSONL record format defined in `fixtures/contract/README.md` and F-001 |
| IR-19 | Test files missing for most packages | Fixed: tests under `tests/python/<pkg>/` and `tests/client/`; per-task files added |
| IR-20 | 3-04/3-06 acceptance depended on later tasks | Fixed: 3-04 requires same mesh as solve; 3-06 depends on 3-11 |
| IR-21 | Gate 2 "installed build" had no producer | Fixed: `vscode/scripts/package-stage2.ps1` in 2-16 |
| IR-22 | Accessibility undefined and absent from Gate 2 | Fixed: WCAG 2.2 AA; per-panel checklist; Gate 2 exit includes it |
| IR-23 | JSON-RPC protocol codes conflict with closed set | Fixed: standard `-32700/-32601` for protocol faults; domain set unchanged |
| IR-24, IR-25 | Benchmark dependencies and pass semantics inconsistent | Fixed: 4-05→3-05; 4-06/4-07→1R-12; 4-09/4-10 include 4-08a/b; pair-level semantics stated |
| IR-26 | Wizard templates unowned/unpathed | Fixed: `.../common/templates/*.json`, four templates mapped to six cases |
| IR-27 | Runner shared harness conflict | Fixed: `runners/emengine-runner-harness/` MIT package, vendored into each shim |
| IR-28, IR-31 | Reference generation conditional and before references; new top-level trees absent from map | Fixed: 1R-08 depends 1R-12 and pins nec2c/openEMS/EMerge; `tests/`, `tools/`, `scripts/`, `.github/` added to repo map |
| IR-29 | Parity acceptance not measurable | Fixed: structural diffs zero; numeric delta ≤ half tolerance |
| IR-32…IR-41 | Test layout, action binding, debounce, "clean", notification ownership, CLI benchmark stage, verification commands, mock-fencing mechanism, ownerless Q9 | Fixed or assigned: debounce 500 ms; zero-diagnostic import; notifications in 3-02/3-03; benchmark CLI in 4-01; commands named; release flag mechanism in 4-08b |

## Residual Accepted Items

- Q5 (references for benchmarks 3/4/6) remains `[⚠️ UNVERIFIED]` until 1R-12; 1R cannot exit without it.
- Q9 (`nec2c` upstream license) remains `[⚠️ UNVERIFIED]` until 1R-12.
- Exact Code - OSS tag is recorded at 2-01; the plan fixes the pinning procedure, not the tag.
- The fork import is exempt from the write allowlist by design.
