# Stage 8 — Intermediate Zoom Out Review

- **Target:** `plan/design/execution-plan.md`
- **Scope:** full document; feature range §1–§5; detailed range §6–end
- **Reviewer:** `zoom_out` (fresh context, read-only)
- **Standards:** `zoom-out-standard.md`
- **Prior reports audited:** `zoom_out_report.md`, `comprehension_report.md`, `critic_report.md`
- **Date:** 2026-12-13

## Verdict

Not ready for Stage 9 until ten edits land. Five blockers survive; three are in Stage 1R. 47 raw findings deduplicate to 26 distinct defects. Two prior blockers are false positives and three ratings are inflated.

**Confirmed blockers:**

- **Z8-01** — Stage 1R requires reference-grade fixtures whose generators run in Stage 4. The fixture contract requires a generating solver/version. Fix: two tiers (`fixtures/contract/` synthetic, `fixtures/reference/` generated) plus a reference-generation spike and parity test. This is a project-wide rename touching nine paths.
- **Z8-02** — No request/response models for 14 RPC methods + 3 notifications, yet `2-02` requires generated wire types. Add `schema/wire.py` in 1R.
- **Z8-03** — `1R-02` cannot pass against the frozen §5.2 code: `SolverConfig.hardware` default fails re-validation; integer-keyed `face_map`/`tissue_material_map` cannot round-trip; `PrimitiveNode.params` and `mesh_settings` are untyped; `PortSpec` cannot express plane-wave incidence; `RunMetadata` has no solver version. No task owns the decision.
- **Z8-04** — Stage 4 inputs (platform matrix, reference values, measurement protocol) are created after their consumers (`4-09` after `4-02…4-08`).
- **Z8-05** — No release task for distribution-license obligations (NOTICE, source offer, SBOM, signing). `nec2c` license claim is unverified.

**Confirmed majors:** module count (5 vs 7, four files); gate criteria unmeasurable/inconsistent; dependency graph and parallelism contradict §6/tracker; Stage 1R invisible in the stage model; `run_spec.json`/`progress.jsonl` schema unowned; one-directional/ bypassable import audit; duplicate artifact ownership; mock/RPC parity untested; unowned invariants; open questions block Stage 1R/2; package-index trust root undefined.

**False positives:** "Process 2 undefined" (defined in supplied context); "`1.0.0` undefined" (defined in code standards/README); docs count 28 is accurate (28 documents + README). Downgraded: "contract only a pointer", "identifiers undefined", "W2 parallel violates gate" (nit), "missing Problem/Architecture" (pointer suffices), "GPU risk" (needs coordinated edit, not deletion).

**New cross-section contradictions:**

- **E-1** — Fixture-tier rename has nine-path fan-out; must be a single drift record.
- **E-2** — Adding `RunMetadata` solver/platform in Stage 4 reopens frozen Stage 1 mid-release. Settle in 1R.
- **E-3** — Deferring the package index contradicts Gate 3 text, the frozen `-32015` code, and Stage 2 Packages Browser; record an explicit scope decision.
- **E-4** — "CI in 1R" must be split: 1R CI covers Python/schema/codegen/fixtures/import; Stage 2 adds fork compile.
- **E-5** — `.docx` and Pydantic both claim normative authority; state precedence (docx intent, Pydantic wire, divergences in `1R-00`).
- **E-6** — Removing GPU from scope requires edits in `architecture.md`, `packaging/README.md`, and the risk table together.
- **E-7** — Several Stage 6 "undefined inventory" blockers are ordering defects, not missing inventories.

**New missing items:** `Check Python Runtime` command has no Stage 2 task; `face_map` has no model/serialization/owner; accessibility acceptance drops theming and focus-trap; §7 drops benchmark 4 EDA-import and benchmark 5 Material Compiler criteria; plan-only `scripts/`/`tools/ci/` paths; sibling contradictions outside the change targets; tracker benchmark table lacks version/platform/date columns.

## Minimum Change Set (must land before Stage 9)

1. Add `1R-00` contract decision log with a precedence rule.
2. Add wire models (14 requests, 14 responses, 3 notifications, error envelope).
3. Re-tier fixtures and record the rename as one drift record.
4. Materialize `runspec.schema.json` and `event.schema.json` in 1R.
5. Move platform matrix, reference register, measurement protocol, solver-version capture to Gate 1R exit.
6. Add missing Stage 2 rows: Check Python Runtime, unit conversion, raw-JSON edit flow, TS strictness, kernel restart supervision, accessibility gate.
7. Rewrite gates and dependency graph once; one observable condition per gate; fix edges and ownership.
8. Reset the stage model before 1R: add a 1R row, change Stage 1 status, fix delivery model.
9. Fix module count in all four files.
10. Close release/compliance rows: distribution license, mock fencing, path allowlist, IPC ACL, SSH acceptance, two-direction import audit, normative benchmark list, tracker columns.

## Not to Re-litigate

Three-process split and license wall; SI/UUIDv7/deterministic JSON; 16-code error set; glTF Z-up `_FACE_ID`; Float32 payloads; routing precedence; no Docker/WSL/admin; five MIT shims; no in-process GPL imports. No in-repo implementation exists to reuse.
