# Consolidated EGM Review Report — Execution Plan

- **Target:** `plan/design/execution-plan.md` (revised after Stages 5–9)
- **Review stages:** 5 Initial Zoom Out, 6 Comprehension, 7 Critics, 8 Intermediate Zoom Out, 9 Implementation Readiness
- **Reviewers:** zoom_out, inventive_catalyst, comprehension, design_critic, structural, style, implementation_readiness, codebase_details
- **Isolation:** every reviewer ran in a fresh context with no conversation history
- **Date:** 2026-12-13

## Summary

| Stage | Raw findings | Blockers |
| --- | --- | --- |
| 5 — Zoom Out + Inventive Catalyst | 30 | 4 |
| 6 — Comprehension | 9 | 3 |
| 7 — Design/Structural/Style Critics | 47 | 6 |
| 8 — Intermediate Zoom Out | 26 distinct after dedup | 5 |
| 9 — Readiness + Codebase + Style | 41 (8 + 3 + 4 blockers) | 15 |

After deduplication, the review identified 41 distinct defects. The revised plan and context documents resolve all but three accepted items. Two Stage 6 blockers and three Stage 7/Style ratings were false positives or inflated; they are recorded as contested, not fixed.

## Traceability Matrix

| # | Finding cluster | Sources | Resolution | Status |
| --- | --- | --- | --- | --- |
| 1 | Fixtures demanded reference provenance before any generator existed; one "golden" tree mixed synthetic and generated data | S5 B1, S5 M3, S7 D-M12, S8 Z8-01/E-1, S9 CD-B2/IR-17 | Split `fixtures/contract/` and `fixtures/reference/`; delete `fixtures/golden/`; parity test 1R-09; reference spike 1R-08 | Fixed |
| 2 | No wire models for 14 RPC methods + 3 notifications | S5 B4, S8 Z8-02, S9 IR-06 | `schema/wire.py` in 1R-04; published client interface in F-001 | Fixed |
| 3 | Frozen contract defects (`hardware` default, integer keys, untyped params, plane-wave ports, no solver version) | S5 M13, S7 D-B2/D-B3, S8 Z8-03/E-2, S9 IR-02 | `contract-decisions.md` CD-001…012; `1.0.1`; validators; `RunMetadata` fields | Fixed |
| 4 | Platform matrix, references, and measurement protocol defined after their consumers | S5 B2, S7 S-B2/D-M6/Y-M2, S8 Z8-04, S9 IR-08 | Matrix and formulas in 1R-12; 1R-08 depends on it; Gate 1R blocks without it | Fixed |
| 5 | Distribution-license obligations absent; `nec2c` license unverified | S5 M6, S7 D-B6, S8 Z8-05, S9 CD-M12 | 4-08a NOTICE/source offer/SBOM/signing; Q9 verification at 1R-12 | Fixed / Q9 open |
| 6 | Module count said five but listed seven | S5 M1, S6 B1, S7 S-M3/Y-B1, S8 Z8-06 | "Seven module files across five directories" in all docs | Fixed |
| 7 | Gate criteria unmeasurable or contradictory | S6 B3, S7 S-M5/S-M7/Y-M11, S8 Z8-07, S9 SB-1/SB-4 | One observable condition per gate; Gate N is stage exit; installed-build artifact defined | Fixed |
| 8 | Dependency graph and parallelism contradictions | S5 M7/M17, S7 S-M8/S-M9/S-M16, S8 Z8-08, S9 IR-03/04/05/CD-M7 | Files column; corrected edges; 2-03/2-04 order; 3-17 slice; 3-01a restart | Fixed |
| 9 | Stage 1R invisible in the stage model and sibling docs | S5 M2, S7 Y-M5/S-M12, S8 Z8-09, S9 IR-02 | Tracker 1R row; project-overview 1R; AI rules updated | Fixed |
| 10 | `run_spec.json`, events, metadata had no schema/owner | S7 S-B4/D-B4, S8 Z8-10, S9 IR-05 | 1R-05 versioned schemas; 3-07 parser; per-shim tests | Fixed |
| 11 | Import audit one-directional and bypassable | S5 M8, S8 Z8-11 | 1R-10 audits both directions plus `ctypes`, `add_dll_directory`, wheel licenses | Fixed |
| 12 | Duplicate artifact ownership (Gmsh, mock, schema, CI) | S7 D-M12/S-M9/Y-M9, S8 Z8-12 | One Gmsh runner; mock owned by W1; schema by W4; CI split W4/W7 | Fixed |
| 13 | Mock/RPC parity untested; error payloads missing | S5 M15, S7 D-M5, S8 Z8-13 | 1R-07 transcript + error cases; 2-04 conformance; 3-16 differential | Fixed |
| 14 | Unowned invariants and surfaces | S5 M12, S7 D-M9/M10, S8 Z8-14/D-1/D-3, S9 IR-22/CD-M8 | Check Python Runtime 2-06; unit 2-11; JSON editor 2-10 + F-008; supervisor 3-01a; WCAG 2.2 AA | Fixed |
| 15 | Open questions blocked scheduled tasks | S5 M16, S7 D-M8/S-M12, S8 Z8-15, S9 IR-10 | Q1/Q2/Q3/Q4/Q6/Q7/Q8/Q10 closed; Q5/Q9 dated with owners | Fixed / 2 open |
| 16 | Package-index trust root undefined | S5 M10, S7 D-M15/Y-M8, S8 Z8-16/E-3 | 3-15 pinned key file, rotation, offline cache; hosting decided | Fixed |
| 17 | Task rows lacked files, owners, and test targets | S9 IR-01/09/19, CD-B3/M4/M6, SM-4/5/13 | Files, WS, owner columns; tests layout; repo map extended | Fixed |
| 18 | Version drift `1.0.0` vs `1.0.1` | S9 IR-02/CD-B1/SB-3 | All documents updated; baseline/current rule stated | Fixed |
| 19 | New surface without a spec | S9 CD-M8 | F-008 created; surface list now 14 | Fixed |
| 20 | Codegen defined three ways | S9 IR-07/CD-M5 | One pipeline, one input, one output, one drift check | Fixed |
| 21 | Benchmark acceptance not adjudicable | S9 IR-08/25, CD-N13 | Normative README, convergence thresholds, pair-level semantics | Fixed |
| 22 | Security boundary (paths, renderer, IPC, lock) undefined | S7 D-B5, S8 Z8-17 | §12 path allowlist, scheme, ACL, 30 s lock, trust root | Fixed |
| 23 | Open-question acceptance circular ("recorded (Qn)") | S9 SB-1 | Decisions stated in §14 | Fixed |
| 24 | Missing Problem/Architecture pointer | S7 S-M1/S-M2, S8 C | §2 product definition; §6 architecture pointer | Fixed |
| 25 | "No panel edits" weaker than "zero UI component edits" | S7 Y-M4 | Gate 3 and 3-16 use the stronger criterion plus allowlist check | Fixed |
| 26 | Terminology drift (DI, golden, stage names, RPC names) | S7 Y-M3/M6/M12, S8 D-4, S9 SM-2/3/6 | §0 glossary; consistent names and method form | Fixed |

## Contested (Not Fixed)

- **"Process 2 undefined"** (S6) — defined in `README.md`, `architecture.md` §1, and the master plan. Rejected.
- **"`1.0.0` undefined"** (S6) — defined in `code-standards.md` §2 and `README.md`. Rejected; the real issue was version drift, now fixed.
- **Docs count** (S7/S9 nit) — 28 source documents plus `docs/README.md` is accurate. Rejected.
- **"W2 parallel violates Gate 2"** (S7 Y-B2) — writing kernel code in parallel with UI does not violate a mock-only UI gate. Contested; the tracker stage assignment was fixed.
- **"Missing Problem Statement / Proposed Architecture"** (S7) — both exist in declared sources; pointers added rather than duplicating content.
- **"Contract is only a pointer to a `.docx`"** (S6) — the text extract and scaffold contracts are in-repo; precedence is now explicit.

## Accepted Residual Risks

| Item | Risk | Owner | Gate |
| --- | --- | --- | --- |
| Q9 `nec2c` license | Packaging treatment may change to GPL terms | Release lead | 1R-12 |
| Benchmark 3 gain anchor | Exact published/commercial source selected at 1R-12; parity fallback needs sign-off | Physics lead | 1R-12 |
| Exact Code - OSS tag | Recorded at 2-01, not fixed in the plan | UI lead | 2-01 |
| GPU acceleration | CPU-only minimum; GPU optional and untested unless enabled | Release lead | 1R-12 |
| Fork import allowlist exemption | 2-01 imports upstream tree outside the write allowlist | UI lead | 2-01 |

## Final Re-audit Addendum

A fresh-context implementation-readiness re-audit of the revised plan found two remaining Blockers and nine Majors. All were resolved:

| ID | Finding | Resolution |
| --- | --- | --- |
| B1 | Generated TypeScript had two homes and no emit step | `1R-06` produces `schema/generated/typescript/`; `2-02a` syncs it into `common/generated/`; `2-17` drifts both; `2-02` no longer authors generated files |
| B2 | Benchmark decks undefined; `1R-08` hashed decks that did not exist; cases 4–6 had no producer | `1R-08a` creates six decks and `benchmark-decks.md`; `1R-08` depends on it; `4-01` generates reference data for cases 4–6; `4-02…4-07` depend on `1R-08a` |
| M1 | Parametric evaluator unowned | `1R-02b` creates `schema/expression.py` with tests; `3-03` depends on it |
| M2 | Module/console entry points missing | `rpc/__main__.py` in 3-01; `cli/__main__.py` in 3-13; `mcp/__main__.py` in 3-14; scripts declared in 1R-01 |
| M3 | `estimated_ram_mb` unowned | `3-02a` creates `project/estimate.py`; `3-04`/`3-08` depend on it; 25% agreement test |
| M4 | Renderer project scheme unowned | `2-08` creates `browser/projectProtocol.ts` and its acceptance uses it |
| M5 | Gate 2 tests not runnable | `2-04a` adds Vitest config and `npm test`; `2-16` adds `process-audit.ps1` |
| M6 | Directory globs hid file ownership | Key tasks now name files: harness modules, runner modules, inspectors, post-processors, benchmark decks |
| M7 | Q5 simultaneously gated and deferrable | `1R-12` acceptance says a missing reference blocks Gate 1R |
| M8 | "Five modules" survived in two siblings | `architecture.md` §2 and `rpc/README.md` now say seven module files |
| M9 | Transcript created twice | `1R-07` creates it; `2-04` consumes it |
| M10 | Forward references in Depends | §9 states IDs are labels, not execution order; critical path re-derived |
| M11 | 3-17 vertical slice lacked 3-06 (`solve`/`results`) and 3-12 (Gmsh) dependencies | Both added to 3-17 Depends |
| M12 | 3-02a acceptance depended on 3-08, which depends on 3-02a | 25% agreement check moved to 3-08; 3-02a accepts on model + unit tests |

After these edits, no known Blocker remains in the plan text. Q5 is closed by policy; its numeric values are recorded at 1R-12. Q9 remains `[⚠️ UNVERIFIED]` and is deliberately gated at 1R-12.

## Sign-off

Plan revised and ready for execution. Q5 is closed by policy in the benchmark reference register; Q9 remains deliberately gated at 1R-12. No unresolved Blocker remains in the plan text.
