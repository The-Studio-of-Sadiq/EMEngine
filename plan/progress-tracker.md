# Progress Tracker — EMEngine

> **Status:** Active — updated as work lands
> **Owner:** Project lead
> **Sources:** `docs/EMEngine_Master_Plan.docx` §8, `docs/EMEngine.docx` §6, `plan/design/execution-plan.md`
> **Last updated:** 2026-12-14

## Stage Status

Gate N is the exit gate of Stage N.

| Stage | Goal | Status | Exit criteria |
| --- | --- | --- | --- |
| 1 — Frozen contract (baseline `1.0.0`) | Lock schemas, RPC, wire formats, subprocess protocols | Contract text frozen; artifacts absent | Documented baseline only; no code, fixtures, or CI |
| 1R — Contract re-baseline | Materialize the contract at `1.0.1` | In progress — 1R-01…1R-07, 1R-08a, 1R-10, 1R-11 built and tested; 1R-08 built with gaps (deck 3 EMerge below reporting mesh level; deck 1 fails its impedance criteria); 1R-09 built with 40+ listed exceptions, so "structural diffs zero" is not met; 1R-13 done (0 unresolved blockers, CD-047…CD-066 added); 1R-14 open; 1R-12 awaits register sign-off | Models + wire schemas round-trip; contract/reference fixtures validate; codegen drift and isolation audit pass; matrix and reference register declared; review recorded |
| 2 — UI/UX placeholder | Every normative surface against `IEMEngineClient` + `MockEMEngineClient` | Not started | Installed build with no Python on `PATH`: all surfaces reachable, zero child processes and zero sockets, conformance suite green |
| 3 — All-at-once wire-up | Kernel, five runners, CLI, MCP, index; DI swap | Not started | Vertical slice plus one end-to-end project per domain; all shims emit valid events; contract tests pass; DI swap changes no UI component file except registration |
| 4 — Test, Fix, Ship | Six-benchmark physics gate and release | Not started | Every declared solver/platform pair passes; installers verified on all three OSes; notices and source offer present; mock unavailable in release |

Stage 1R corrections are recorded in `plan/design/contract-decisions.md`. A wire-visible change after 1R requires a version bump and a fresh review.

## Benchmark Gate

| # | Benchmark | Solver | Status | Measured | Solver version | Platform | Date | Criteria |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Half-wave wire dipole | nec2c | Not run | — | — | — | — | `Z_in ≈ 73 + j42.5 Ω` ±3% per component, symmetric doughnut |
| 2 | WR-90 waveguide | emerge | Not run | — | — | — | — | TE10 cutoff 6.557 GHz ±0.5%, `\|S21\| > -0.1 dB` |
| 3 | 2.4 GHz inset-fed patch | openems vs emerge | Not run | — | — | — | — | f0 ±1.5%, gain ±0.5 dB |
| 4 | 50 Ω microstrip + coupled filter | openems, emerge | Not run | — | — | — | — | Clean 2.5D import, `\|S11\| < -15 dB`, passband ±2% |
| 5 | IEEE 1528 flat phantom SAR | openems | Not run | — | — | — | — | 1g/10g SAR ±10%, Material Compiler active |
| 6 | Slotted enclosure EMC | openems, emerge | Not run | — | — | — | — | Resonance dip ±2 dB, CISPR 32/FCC Part 15 margins |

## Workstreams

| ID | Workstream | Stage | Status |
| --- | --- | --- | --- |
| W1 | `vscode/` native contributions | 2 | Not started |
| W2 | Python kernel (`rpc`, `schema`, `cad`, `eda`) | 3 | Not started |
| W3 | Runner shims (5 packages) | 3 | Not started |
| W4 | Contracts, wire models, schema export, TypeScript codegen, isolation audit | 1R | Built; reopen review (1R-13) done 2026-12-14; its 20 new decision rows are not yet confirmed by the owner |
| W5 | CLI + MCP | 3 | Not started |
| W6 | Contract/reference fixtures + mock client | 1R/2 | Contract tier built (197 files); reference tier (1R-08) built from solver runs for decks 1–3, deck 3 EMerge incomplete; parity test (1R-09) built with listed exceptions |
| W7 | Packaging, CI, benchmark harness, platform matrix | 1R/4 | Decks, register and CI file written; CI has never run (no git host yet) |
| W8 | Package index client and trust root | 3 | Not started |

## Risks

| Risk | Severity | Mitigation | Owner | Status |
| --- | --- | --- | --- | --- |
| Contract defects block 1R | High | `contract-decisions.md`; `1.0.1`; reopen review | Architecture lead | Mitigated by design |
| Fixture provenance/divergence | High | Contract vs reference tiers; parity test; checksums | Test lead | Designed |
| Distribution-license obligations (GPL/AGPL/Apache) | High | NOTICE, written source offer, SBOM, signing, release audit | Release lead | Designed |
| Path traversal / untrusted project data | High | Path allowlist; renderer scheme; IPC ACL; schema validation | Kernel lead | Designed |
| Code - OSS fork drift/build cost | High | Pin one release; measure clean build; Stage 2 CI job | UI lead | Open |
| License contamination in Process 2 | High | Runner shims; two-direction isolation audit | Architecture lead | Designed |
| Windows DLL collisions | High | Isolated runtimes + `os.add_dll_directory()` | Release lead | Designed |
| Geometry fragility / non-watertight imports | High | B-rep healing; watertightness check before meshing | Kernel lead | Designed |
| Cross-solver semantics mismatch | High | Capability matrix validated before launch | Kernel lead | Designed |
| Local RAM/OOM on FEM | High | 80% ceiling; calibrated estimator; switch to openEMS/SSH | Runners lead | Designed |
| Mock data presented as real | High | Release fencing; fixture export disabled; installer test | UI lead | Designed |
| Scope creep across IDE, CAD, cloud, hub | High | Four-stage plan; CRDT/cloud/custom solver out of v1.0 | Project lead | Controlled |
| Solver stdout corrupting telemetry | Medium | `--events-file` + `os.dup2` redirect | Runners lead | Designed |
| Orphaned solver processes | Medium | Job Objects / process groups / remote kill | Runners lead | Designed |
| GPU claims untested | Medium | CPU-only minimum; GPU acceptance or explicit non-goal | Release lead | Open |

## Decisions

| Date | Decision | Rationale |
| --- | --- | --- |
| 2026-12-13 | Q5 closed: analytical references for f0/passband/shielding, published or commercial anchor for patch gain, CISPR/FCC limits | Reference method is independent of the solvers under test |
| 2026-12-13 | Adopt `1.0.1` for Stage 1R corrections; `1.0.0` remains the documented baseline | Materialization exposed defects that cannot round-trip |
| 2026-12-13 | Split fixtures into `contract/` (synthetic) and `reference/` (generated) | Honest provenance; Stage 2 needs data before solvers exist |
| 2026-12 | Wrap existing solvers; do not write a Maxwell kernel | Multi-year CEM effort; validated engines already exist |
| 2026-12 | Native Code - OSS fork instead of webview extension | Viewport performance and first-class UX |
| 2026-12 | No mandatory Docker/WSL | Windows laptop friction; relocatable native runtimes |
| 2026-12 | EMerge + SPARTA for local Windows FEM; Palace via Linux/SSH | Avoid Windows C++ FEM maintenance trap |
| 2026-12 | Defer live CRDT to post-v1.0 | Keep Stage 3 focused; schema already compatible |
| 2026-12 | Single JSON model across four domains | Avoid quadrupling UI/schema complexity |

## Stage 1R Evidence (2026-12-14)

Commands run from the repository root on Windows 11, Python 3.12.10:

| Check | Command | Result |
| --- | --- | --- |
| Full suite | `python\.venv\Scripts\python.exe -m pytest tests\python --import-mode=importlib -q` | 1763 passed (rerun after the second review, 2026-12-15) |
| Schema export drift | `python\.venv\Scripts\python.exe -m emengine.schema.export --check` | up to date |
| TypeScript codegen drift | `npm run codegen:check` | up to date |
| Isolation audit | `python\.venv\Scripts\python.exe tools\ci\check_isolation.py` | PASS (the runner rule checked zero files: no runner code exists yet) |
| Fixture determinism | `python\.venv\Scripts\python.exe tools\fixtures\generate_contract.py --check` | up to date (198 files) |
| Reference manifest | `python\.venv\Scripts\python.exe tools\reference\generate.py --manifest-only` | exit 0, `manifest.json` unchanged (SHA-256 `4d1078ae…f23fc7`) |

- Interim review: `plan/changes/reviews/2026-12-14/1r_interim_review_report.md` — 40 findings, 34 fixed, 6 need an owner decision.
- Contract decisions CD-013…CD-046 were added during materialization; the 1R-13 reopen review must cover them.
- Not verified: CI has never run; Ubuntu and macOS legs untested; `tests/python/fixtures/test_contract.py` was rebuilt from session records after a resolver script emptied it (no version control).

## 1R-08 / 1R-09 Evidence (2026-12-14)

Reference fixtures in `fixtures/reference/`, generated by `tools/reference/generate.py` from solver runs on one host (Windows 11, 8 logical CPUs, 15.8 GB RAM). Full table: `plan/design/benchmark-reference-register.md`, section "1R-08 Measured".

| Deck | Solver, version | Mesh level | Measured | Reference / limit | Result |
| --- | --- | --- | --- | --- | --- |
| 1 dipole | nec2c 1.3.1 | finer_2 (81 segments) | Zin 76.824 + j43.998 Ω | 73.079 + j42.515 Ω, 3 % | **FAIL** (R +5.12 %, X +3.49 %); convergence and 4 pattern criteria pass |
| 2 WR-90 | EMerge 3.0.10 | finer_2 | TE10 cutoff 6557149626 Hz; min S21 −1.5e-6 dB | 6557140376 Hz, 0.5 %; > −0.1 dB | pass; convergence pass |
| 3 patch | openEMS 0.37.0 | finer_2 | f0 2389949227 Hz; gain 7.755 dBi | 2400216600 Hz, 1.5 % | pass (0.43 %); convergence pass |
| 3 patch | EMerge 3.0.10 | finer_1 only | f0 2349567888 Hz; gain 7.835 dBi | same, 1.5 % | no verdict (2.11 % at finer_1; finer_2 not solved, memory estimate 32 GB) |
| 3 patch | cross-solver | openEMS finer_2 vs EMerge finer_1 | f0 difference 1.70 %; gain difference 0.08 dB | 1.5 %; 0.5 dB | no verdict (unlike mesh levels) |

- Review: `plan/changes/reviews/2026-12-14/1r_08_09_review_report.md` — 20 findings, 17 fixed, 3 need an owner decision.
- Not verified: one host only; openEMS finer_2 run once; EMerge uses an absorbing boundary where deck 3 asks for a PML, effect not measured; `generate.py --all` not run as one command with the final modules.

## 1R-13 Evidence (2026-12-14)

- Report: `plan/changes/reviews/2026-12-13/1r_reopen_report.md` (path named by the plan; review held 2026-12-14). Six fresh-context lenses, one refuter per lens.
- 51 findings kept (0 blocker, 10 major, 41 minor; several duplicates across lenses), 3 refuted or already known. 50 resolved, 1 needs the owner (whether task 2-02a also copies the generated JSON Schemas into the fork).
- Contract stays `1.0.1`. CD-047…CD-066 added; 13 of them change what the wire accepts or returns. Seven findings are resolved by a recorded defer to `1.1.0` (mirror transform data, impedance/periodic boundary data, frequency-table dispersion, eigenmode results, listing a running run, Palace health flag, one fixed radiation-null floor).
- Not verified: the fixes themselves were not put through a second fresh review; CD-054 (new required `etags` and `schema_version` response fields), CD-060 (`-32602` for not-found and wrong-state) and every `1.1.0` defer await owner confirmation.

## Second Review of CD-047…CD-066 (2026-12-15)

- Report: `plan/changes/reviews/2026-12-14/1r_13_fix_review_report.md`. Five fresh lenses with refuters; the fix pass was limited to making code match the written rows.
- 48 findings kept (7 major, 41 minor), 1 refuted. 0 unresolved blockers. 20 fixed or documented; 1 left as is (generated `etags` type is an open map); 27 need the owner, grouped as 25 questions (Q1–Q25 in the report).
- 3 wire-visible changes in this pass: a protocol error with diagnostics is rejected (CD-060); a rotation axis that rounds to zero is rejected (CD-049); the deck 6 plane-wave fixture target is now the real entry face of the air box (CD-052; it was the box centre with the exit normal).
- The 7 majors still open are owner questions: two runners writing one progress stream (Q8), failed runs without a fatal error event (Q9), stale `evaluated_si` on save (Q10), etag check vs validation order in `module/save` (Q17), whether `eda/import` and `packages/install` write module files (Q18), missing error conditions (Q19); the seventh, the plane-wave target, is fixed.
- Not verified: no kernel, mock or client exists, so life-cycle statements are on paper; the 2026-12-15 row amendments were not re-reviewed.

## Next Actions

Owner decisions 2026-12-15: "Accept all" to the 48 recommendations; recorded as CD-067…CD-095 and amendments in `plan/design/contract-decisions.md`. Implementation not started (owner: decisions only for now). Repository published: https://github.com/The-Studio-of-Sadiq/EMEngine (public, first commit b5b1c7f); first CI run 49592040382 green on both legs (ubuntu-22.04 and windows-latest: 1763 passed, schema export and TypeScript codegen up to date, contract fixtures up to date (198 files), isolation audit PASS), https://github.com/The-Studio-of-Sadiq/EMEngine/actions/runs/49592040382. This is the 1R-11 CI evidence for commit b5b1c7f. Open: the actions still target Node.js 20 (deprecation warning).

Recommendations for all 48 open owner questions, with a decide-first list and an accept-all table: `plan/changes/reviews/2026-12-15/owner_decisions_recommendations.md` (recommendations only; nothing decided).

1. Owner decisions from the interim review: strict vs lax validation (CD-044), `HostPath` and UNC paths, deck 6 point-probe query (CD-046), deck 1 dipole reference (CD-028; nec2c now measures 76.8 + j44.0 Ω against it), register sign-off (patch-gain parity fallback, IEEE 1528 and CISPR 32 values `[⚠️ UNVERIFIED]`).
2. Owner decisions from 1R-08/09: deck 3 on EMerge (larger-memory host, or mesh levels sized for 16 GB; PML parameters or accept the absorbing boundary); WR-90 S-parameter reference impedance (payload says 50 Ω, data are normalised to the TE10 wave impedance); dipole gain definition (power gain stored, deck says realized gain); nec2c licence (tarball has a "Public Domain" README and a GPL-3 `COPYING`, Q9/CD-011).
3. Put the workspace under git and run CI on a host (1R-11 evidence).
4. Owner confirmation of CD-047…CD-066 (CD-054 and CD-060 first), the 2-02a question, and the 25 questions of the second review (Q8, Q9, Q10, Q17, Q18, Q19 first; they block Stage 3 kernel work), then 1R-14 close-out.

## Review Status

- `plan/design/execution-plan.md`: EGM Stages 5–9 complete; final re-audit blockers and majors resolved; ready for execution.
- Stage reports: `plan/changes/reviews/2026-12-13/{zoom_out,comprehension,critic,intermediate_zoom_out}_report.md`.
- Stage 9 reports: `implementation_readiness_report.md`, `codebase_details_report.md`, `style_report.md`.
- Consolidated report: `plan/changes/reviews/2026-12-13/consolidated_review_report.md`.
- Residual gated item: Q9 `nec2c` license, resolved at 1R-12. Q5 is closed by policy in `plan/design/benchmark-reference-register.md`.

## Update Rules

- A stage changes status only when its exit criteria are demonstrated, not when work starts.
- A benchmark row records measured value, solver version, platform, and date.
- New risks get a severity, mitigation, owner, and status.
- Superseded decisions stay in the log with a replacement reference.
