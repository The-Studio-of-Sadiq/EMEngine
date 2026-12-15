# Stage 9 — Codebase Details Audit

- **Target:** `plan/design/execution-plan.md`, DetailedRange §9–end
- **Reviewer:** `codebase_details` (fresh context, read-only)
- **Standard:** `implementation-readiness-standard.md`
- **Date:** 2026-12-13
- **Verdict at review time:** Not implementation-ready — 3 Blockers, 9 Majors, 4 Nits

## Blockers

| ID | Finding | Disposition |
| --- | --- | --- |
| CD-B1 | `1.0.1` mandated while nine documents declared `1.0.0` frozen; no task updated them | Fixed: all nine updated; `1R-00` and `1R-14` targets include the version rule; baseline/current wording added |
| CD-B2 | `fixtures/golden/` still the declared root in seven documents; tier split unreconciled | Fixed: golden directory deleted; contract/reference trees created; architecture, ui-context, vscode, cli, cad, feature specs, tracker, README updated |
| CD-B3 | 44/61 rows had no repo-relative path; write allowlist impossible | Fixed: Files column on every task; repo-relative paths; fork import exemption |

## Majors

| ID | Finding | Disposition |
| --- | --- | --- |
| CD-M4 | New trees (`scripts/`, `tools/`, `tests/`) outside the repository map | Fixed: added to `README.md` and `architecture.md` §9 |
| CD-M5 | Codegen defined three ways; duplicates `json-schema-to-typescript` | Fixed: one pipeline and one output tree; tool named |
| CD-M6 | Test plan had two paths against ~15 package suites | Fixed: `tests/python/<pkg>/` and `tests/client/`; per-task test files |
| CD-M7 | 2-05 restart test cannot run in Stage 2 | Fixed: moved to 3-01a |
| CD-M8 | 2-10 adds a 14th surface with no spec and contradicts "13 surfaces" | Fixed: F-008 created; ui-context lists 14; plan uses 14 |
| CD-M9 | Nine decisions left to implementer | Fixed: stale lock 30 s, mesh quality ≥ 0.2, WebGL2, ACL per-user, scheme allowlist, harness package, manifest paths, dependency set, Q dispositions |
| CD-M10 | Reference fixtures cover benchmarks 1–3 but 4–6 depend on them | Fixed: 4-05/4-06/4-07 depend on 1R-12 as well; references for 4–6 cited there |
| CD-M11 | 1R-08 depends on solvers "as available" with no provisioning | Fixed: pinned nec2c/openEMS/EMerge binaries and versions; 1R-08 depends 1R-12 |
| CD-M12 | Q9/Q10 acceptance checks absent from assigned task | Fixed: 1R-12 acceptance includes Q9 disposition; 4-08 acceptance includes Q10 |

## Nits

| ID | Finding | Disposition |
| --- | --- | --- |
| CD-N13 | §10 claimed to mirror README but deviated | Fixed: normative pointer; qualifiers restored; 1R-12 updates README |
| CD-N14 | 1R-02 covers only CD-001…008 | Clarified: 1R-02 covers 001–008; 1R-04/07/12 cover 009–012 |
| CD-N15 | Reopen report filename breaks convention | Fixed: `1r_reopen_report.md` |
| CD-N16 | Critical path skips dependencies | Fixed: rewritten with 1R-01, 3-01/3-02/3-07/3-08, 3-14 |

## Verified Accurate

- `docs/` count (28 documents + README), empty scaffold, absence of code/CI.
- Error codes, RPC method counts, `results/load` payload kinds, 14 surfaces, five runner names.
- All `Modify` targets exist; benchmark values and model names match the source extracts.
