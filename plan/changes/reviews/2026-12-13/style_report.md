# Stage 9 — Style Review

- **Target:** `plan/design/execution-plan.md`, DetailedRange §9–end
- **Reviewer:** `style` (fresh context, read-only)
- **Standard:** `implementation-readiness-standard.md`
- **Date:** 2026-12-13
- **Verdict at review time:** Not ready — 4 Blockers, 16 Majors, 8 Nits

## Blockers

| ID | Finding | Disposition |
| --- | --- | --- |
| SB-1 | Acceptance cells said "recorded (Qn)" instead of deciding | Fixed: Q1/Q2/Q6/Q7 answered in §14; acceptance references concrete values |
| SB-2 | Fixture directory had two names in the reader's sources | Fixed: `fixtures/golden` retired; contract/reference named everywhere |
| SB-3 | `1.0.1` vs `1.0.0` across context documents | Fixed: all documents updated; baseline/current rule stated |
| SB-4 | Benchmark release condition stated three incompatible ways | Fixed: pair-level failure semantics; release requires every declared pair; human exclusion recorded |

## Majors

| ID | Finding | Disposition |
| --- | --- | --- |
| SM-1 | "Gate N" used as both entry and exit | Fixed: "Gate N is the exit gate of Stage N"; ordering sentence reworded |
| SM-2 | Stage 4 has four names; review-stage numbering undefined | Fixed: Stage 4 = "Test, Fix, Ship"; §0 maps Stage 5–9 to review stages |
| SM-3 | Terms used without definition | Fixed: §0 adds transcript, installed build, vertical slice, contract/reference; 14-surface list referenced |
| SM-4 | Action column did not bind action to target | Fixed: Files column uses C/M/D per path; 1R-00 targets enumerated |
| SM-5 | Targets mix paths, bare filenames, and non-files | Fixed: repo-relative paths throughout; new trees declared |
| SM-6 | RPC method names in three forms | Fixed: `emengine/<resource>/<verb>` used; `results/load` `query` enum written as a field |
| SM-7 | Task-ID scheme inconsistent; lettered subtasks outside ranges | Fixed: 3-01a/1R-02a declared in tables; dependency lists name 4-08a/4-08b explicitly |
| SM-8 | Depends edges could not supply stated input | Fixed: 2-17→1R-11; 3-17→3-01/02/07/08; 3-06→3-11; 4-05→3-05/1R-12; 4-06/07→1R-12 |
| SM-9 | Unresolved either/or inside acceptance | Fixed: preview=solve mesh; release flag mechanism; pinned solvers; named inspector/profile; fixed parity rule; Q10 referenced |
| SM-10 | Acceptance phrases that cannot fail | Fixed: values and checks named (conversion factors, build time, diagnostics, lock 30 s, quality 0.2) |
| SM-11 | Constants not given | Fixed: lock 30 s, debounce 500 ms, quality ≥ 0.2, convergence thresholds |
| SM-12 | §10 "mirrors" overstated | Fixed: "restates and adds"; 1R-12 updates README; qualifiers restored |
| SM-13 | Workstream ownership/order contradicted tasks | Fixed: WS column; `.github/workflows/` owned by W4/W7 split; ordering rewritten |
| SM-14 | Cross-document paths use three roots; two § refs unqualified | Fixed: repo-relative paths; all § refs qualified |
| SM-15 | Sources line omitted four documents | Fixed: ai-workflow-rules, progress-tracker, feature specs, benchmarks README added |
| SM-16 | `[⏳ ACK]` had no scheduled test | Fixed: names 1R-09 parity run |

## Nits

| ID | Finding | Disposition |
| --- | --- | --- |
| SN-1 | Numeric vs symbolic error codes | Fixed: paired where cited |
| SN-2 | "clean" means two things | Fixed: "fresh-VM install" and "zero-diagnostic import" |
| SN-3 | "before 40 tasks" wrong | Fixed: "before the 61 planned tasks finish" |
| SN-4 | Subjective adjectives in §2 | Fixed: replaced with measured statements |
| SN-5 | Two status vocabularies in Q table | Fixed: one Status column with tags |
| SN-6 | Reopen report filename breaks convention | Fixed: `1r_reopen_report.md` |
| SN-7 | Risk table lacked owner | Fixed: Owner column added |
| SN-8 | Sizing legend/label drift | Fixed: S/M/L legend; W4 name consistent |
