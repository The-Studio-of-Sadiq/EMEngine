# Stage 7 — Critic Review

- **Target:** `plan/design/execution-plan.md`
- **Scope:** feature range §1–§5; §6 consulted for consistency
- **Reviewers:** `design_critic`, `structural`, `style`
- **Standards:** `feature-spec-standard.md`
- **Date:** 2026-12-13
- **Isolation:** three fresh subagent contexts; read-only

## Design Critic

### Blockers

| ID | Finding | Fix |
| --- | --- | --- |
| D-B1 | Mandatory Alternatives section absent. Four consequential single paths: Stage 1R, Code - OSS fork, fixture-backed mock, all-at-once Stage 3. A supplied source (`EMEngine.txt` §4) recommends a VS Code extension + webview and Docker, contradicting the plan; no source-conflict rule. | Add `## Alternatives Considered` and a source-governance table. |
| D-B2 | Frozen model surface is under-typed: `PrimitiveNode.params` and `SolverConfig.mesh_settings` are freeform dicts, so a box with no size or `{"widht_m":1}` validates; `SCHEMA_INVALID` is unreachable for the most common authoring error. | Typed parameter models per `primitive_type`; typed mesh settings; unknown-key rejection. |
| D-B3 | 1R-02 cannot pass with the contract verbatim. `SolverConfig.hardware` default contains `None` outside `int \| str` and fails re-validation (verified under Pydantic 2.14.1). Plane-wave ports cannot express incidence/polarization. `RunMetadata` has no solver version. No change-control path exists. | Add `1R-00 Contract decision log`; fix or document each defect; bump version if wire-visible; schedule the reopen review the tracker requires. |
| D-B4 | `run_spec.json` and the `progress.jsonl` event records have no schema owner, although W3 and five runners depend on them. | Add `runspec.schema.json` + `event.schema.json` with version and per-shim contract tests. |
| D-B5 | No security boundary for path-based binary payloads or MCP mutation. Renderer opens paths from project JSON; no `..`/absolute rejection, scheme allowlist, pipe ACL, or stale-lock timeout. | Add path-allowlist, renderer scheme, IPC ACL, stale-lock tasks and security verification. |
| D-B6 | Distribution-license obligations absent. Installer redistributes GPL/Apache/AGPL binaries; no NOTICE, source offer, SBOM, or signing. `nec2c` "public domain" claim is unverified (widely distributed `nec2c` is GPL). | Add release license audit, NOTICE/source offer, and verify nec2c upstream license. |

### Majors

| ID | Finding | Fix |
| --- | --- | --- |
| D-M1 | Feature specs F-001…F-007 indexed but absent. | Create them or mark "Not started"; cite IDs. |
| D-M2 | Stage 2 "no Python runtime" conflates build host with runtime host; Code - OSS build itself needs Python/node-gyp. Fork bootstrap has no task split. | Separate build-host vs installed-runtime criteria; split fork bootstrap/toolchain/app skeleton. |
| D-M3 | CI is a Stage 4 deliverable but 1R/2/3 exit criteria require CI. | Create CI in 1R. |
| D-M4 | Packaged builds can run with the mock backend and present fixture physics as real. | Disable or fence mock in release; block export of fixture data; installer test. |
| D-M5 | No mock/RPC differential test; all integration risk at 3-16. Error-path payloads are not fixture-covered. | Add shadow-mode parity and error-code fixtures. |
| D-M6 | Benchmark criteria not testable: tolerance on complex `Z_in` undefined; baseline for f0/parity undefined; no mesh-convergence protocol; benchmark 5 omits Material Compiler; "accurate" is not a criterion. | Define deck, quantity formula, reference source, convergence protocol, solver version capture. |
| D-M7 | Three undefined RAM estimates feed an OOM guard. | One documented model, calibrated against benchmark traces; pre-run vs in-run agreement. |
| D-M8 | All open questions block scheduled tasks; none has owner/date/gate. | Promote to gate entry criteria. |
| D-M9 | Procedural editing surface and unit conversion have no tasks: no JSON module editor, no external-edit validate/debounced build, no SI↔display layer, no Check Python Runtime command. | Add Stage 2 tasks. |
| D-M10 | Kernel 3-restart supervision is a stated invariant with no task/test. | Add to 2-04 with a deliberate-crash test. |
| D-M11 | SSH path has no verifiable acceptance beyond unreachable host; reconnect, remote kill, host-key persistence, profile storage untested. | Add mock SSH harness and acceptance. |
| D-M12 | Preview mesh and solver mesh may differ with no agreement requirement; `3-04`/`3-12` duplicate the Gmsh shim. | State preview=solve or surface divergence; one owner. |
| D-M13 | Parallelism claim false (W4→W6 serial); no owners, sizes, durations, critical path. | Correct the claim; add sizing/ownership. |
| D-M14 | GPU risk row protects a capability no benchmark tests. | Add GPU-vs-CPU acceptance or move GPU to non-goals. |
| D-M15 | `emengine-index` trust root, key rotation, offline behavior undefined. | Resolve before 3-15; add key provisioning and offline acceptance. |

### Nits

Module count; unrelated `2-01` dependency on codegen; unverifiable "six fixtures"; Windows-only packaging; accessibility retrofit; import audit bypass via ctypes/subprocess; integer-key JSON hazard; Python-only serialization parity; docx citations will drift.

## Structural

### Blockers

| ID | Finding | Fix |
| --- | --- | --- |
| S-B1 | No Alternatives section (same as D-B1). | Add it. |
| S-B2 | Gate 4 circular: platform matrix created by `4-09` after the benchmarks it governs. | Declare matrix before Stage 4. |
| S-B3 | Stage 1R output written into `vscode/` before the fork exists (`1R-05` vs `2-01`). | Generate into a neutral schema path; fork consumes later. |
| S-B4 | Frozen subprocess contract (`run_spec.json`, `metadata.json`, event kinds) has no 1R materialization task. | Add to 1R. |

### Majors

| ID | Finding | Fix |
| --- | --- | --- |
| S-M1 | Missing Problem Statement; §1 is only a filesystem inventory. | Add product/problem paragraph. |
| S-M2 | Missing Proposed Architecture section; Process 1→2→3 flow and DI seam unspecified in the plan. | Add a short architecture section pointing to `architecture.md`. |
| S-M3 | Module miscount (five vs seven). | Fix across docs. |
| S-M4 | External `§5.2`/`§6.2`/`§6.3` references collide with the plan's own numbering. | Qualify every external reference. |
| S-M5 | Gate criteria untestable/inconsistent: "approved", "zero RPC calls" vs "zero RPC spawns" vs "no kernel call"; "works". | Name approver/evidence and one observable condition. |
| S-M6 | Gate 3 requires contract tests no task creates. | Add a contract-test suite task. |
| S-M7 | Gate 3 exit and §6 exit test disagree (CLI/MCP/index untested). | One executable exit definition. |
| S-M8 | §4 parallelism contradicts §6 dependency graph in three clauses. | Rewrite after fixing edges. |
| S-M9 | No traceability between W1–W7 and task IDs; overlapping ownership (mock in W1 vs W6; Gmsh in 3-04 vs 3-12). | Add workstream column; one owner per artifact. |
| S-M10 | Accessibility ordered after the smoke test and absent from Gate 2. | Per-panel acceptance and gate clause. |
| S-M11 | §3 omits global invariants later tested: atomic writes, path validation, no arbitrary code execution, no credentials in JSON, generated files not hand-edited. | Add to frozen constraints. |
| S-M12 | Unresolved inputs precede dependent tasks; fork-drift "pin one release" is itself an open question. | Resolve at gate; tag. |
| S-M13 | §1 current-state claims uncited; docs count is 29 files, not 28. | Cite and correct. |
| S-M14 | Two exclusion lists plus a lossy third copy of the benchmark table. | One normative list; point to benchmark README. |
| S-M15 | Fixture inventory unmapped to profiles/panels; "every payload" unmeasurable. | Name the fixture matrix. |
| S-M16 | Stage 2 tasks target a tree that only `2-01` creates; they do not depend on it. | Add the edge. |

### Nits

Inconsistent stage heading numbering; Stage 4 has three names; metadata block differs; path abbreviations/ellipsis; dependency ranges unparseable; 1R-09 modifies a nonexistent tracker row.

## Style

### Blockers

| ID | Finding | Fix |
| --- | --- | --- |
| Y-B1 | Module count contradicts enumeration ("five" → seven names). Same in `architecture.md` §2. | Restate as seven module files across five directories. |
| Y-B2 | Parallelism claim contradicts the gate model: W2 (kernel) starts after 1R while Gate 2 requires no RPC and Gate 3 entry is Gate 2 exit. | Rewrite: W2 implementation may start only after Gate 2, or define a permitted non-integrated spike with a hard gate. |

### Majors

| ID | Finding | Fix |
| --- | --- | --- |
| Y-M1 | The core justification for Stage 1R is an untagged prediction. | Tag `[⏳ ACK]` or cite a concrete drift risk. |
| Y-M2 | "Declared platform matrix" undefined and scheduled after its dependents. | Define before Stage 4. |
| Y-M3 | "DI" undefined. | Write out `IEMEngineClient` swap. |
| Y-M4 | "No panel edits" is weaker than the project's "zero UI component edits". | Use the stronger criterion and define its check. |
| Y-M5 | Stage 1R not reflected in the four-stage model/tracker. | Update all stage docs. |
| Y-M6 | Stage 4 has three names. | One name. |
| Y-M7 | Import rule (§3) is narrower than the audit (1R-08): nec2c is not GPL and palace is Apache. | State process/dependency isolation, not just GPL. |
| Y-M8 | The index/package client is named five ways and owned by no workstream. | One name + owner. |
| Y-M9 | Overlapping primary paths (schema, CI) and a nonexistent "CI" path. | One owner per path; add real CI directory. |
| Y-M10 | Scope defined twice with different wording. | One normative list; cross-reference. |
| Y-M11 | Gate criteria unevaluable: "approved", "scaffold", "works". | Cite concrete tasks/evidence. |
| Y-M12 | "Golden" used with two provenances; key terms undefined on first use. | Define fixture tiers and glossary terms. |
| Y-M13 | No evidence tags on claims depending on open questions; §1 inventory uncited. | Tag and cite. |

### Nits

docs count 29 vs 28; missing `changes/`/`design/` from inventory; `round(12)` notation; `??` unexplained; `_FACE_ID`/Z-up undefined; filler "real/full/materialize"; four names for the mock; "physics gate" vs "Benchmark Gate"; W7 restates Stage 4.
