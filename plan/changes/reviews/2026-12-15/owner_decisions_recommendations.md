# Owner decisions needed before 1R-14: recommendations

- Date: 2026-12-15
- Contract version: 1.0.1 (unreleased; Stage 1R re-baseline still open)
- Purpose: list the open owner questions that must be answered before 1R-14 (Stage 1R close-out) can close, with one recommendation each. This sheet recommends. It decides nothing and changes no contract file.
- How it was made:
  1. Inventory of open questions from plan/progress-tracker.md, plan/design/contract-decisions.md, plan/design/benchmark-reference-register.md, plan/design/execution-plan.md, the master-plan extract and four review reports (2026-12-13 reopen, 2026-12-14 interim, 2026-12-14 1R-08/09, 2026-12-14 1R-13 fix review Q1-Q25). Duplicates were merged (see "Merges" below). 48 questions remain, in 9 themes.
  2. One Claude drafter per theme wrote options and a recommendation, checking facts against the files and running small scratch probes (scratch scripts only; no repository edits).
  3. GPT-6 (ChatGPT through `ask_chatgpt`, read-only, cwd the repository) answered the same questions independently. It was shown the questions only, not the drafts.
  4. A checker compared the two, checked deciding facts in the files, and kept or changed each recommendation. 18 of 48 GPT-6 answers disagreed. All 18 are listed in section 5 with the reason the draft was kept.
- Blocking rule used throughout: plan/progress-tracker.md:20 says "A wire-visible change after 1R requires a version bump and a fresh review." So every question whose "yes" narrows or reshapes the wire is marked "blocks 1R-14 if adopted in 1.0.1". Hard plan dependencies: 1R-14 depends on 1R-12 (register sign-off) and 1R-11 (CI) (execution-plan.md:126-130); 2-01, and so all of Stage 2, depends on 1R-11.
- Merges: CD-028 questions (interim Q6, 1R-08/09 Q6, register Open list, Next Action 1) are I4. nec2c licence (1R-08/09 Next Actions, execution-plan section 14 Q9, CD-011, register Q9) is R5. CD-044 strict/lax plus the CD-056 lax timestamp forms (fix review section 4 #5, reopen section 9) is I1. Fix-review duplicates: #9/#45 = Q6, #17/#42 = Q13, #18/#30 = Q14, #15/#39 and the array_count part of #1 = Q11, #5 parts 1-2 and #29 = Q4. Fix-review #24 (etags open index type) is folded into T5. Reopen section 6 and tracker line 40 are split into T1 (CD-054), T2 (CD-060), T3 (other 1R-13 rows) and T4 (all 1.1.0 defers). Register sign-off, the patch-gain anchor, the UNVERIFIED standards values and the benchmarks/README.md:66 tolerance rationales are one item, I5.

Reading the blocks: "Wire-visible" means the generated JSON Schema, TypeScript or the accepted/returned value set changes. "GPT-6" says whether its independent answer matched; when it did not, its alternative is given.

---

## 2. Decide first

These eight block 1R-14 or Stage 3 kernel work. Answer them first; most other questions build on them.

| # | Id | Question | Recommendation |
|---|----|----------|----------------|
| 1 | T1 | Confirm CD-054 (required etags, fixed schema_version, ABSENT_ETAG, WRITE_CONFLICT without etag)? | Confirm, plus the Q4 rule and a 2-02 note to read schema_version before strict validation. |
| 2 | T2 | Confirm CD-060 (-32602 for not-found/wrong-state, result/error split, empty diagnostics)? | Confirm unchanged; fix the shared -32602 through Q20, not new codes. |
| 3 | T4 | Which recorded defers stay at 1.1.0? | Pull three small items into 1.0.1 (CD-034 enum, Palace health flag, tau_s rule); rest stay at 1.1.0. |
| 4 | I9 | Fold all Stage 1R wire changes into unreleased 1.0.1? | Yes, with a written freeze point at the 1R-14 close and one focused review of the 2026-12-15 amendments. |
| 5 | I6 | Put the workspace under git and run CI for 1R-11? | Yes: private GitHub repo, `.gitignore` excluding runtimes/ first, two green legs. |
| 6 | I5 | Sign the benchmark reference register (1R-12)? | Sign with conditions after I4, R1, R4, I7 and R5 are decided; parity is the patch-gain check. |
| 7 | C1 | Accept 1R-08/1R-09 although "structural diffs zero" is not met? | Accept only with an amended 1R-09 acceptance text and named Stage 4 carry-forwards. |
| 8 | Q8 | One stream per run when gmsh and a solver both run? | Kernel is the only writer of progress.jsonl; runners write per-step files; kernel renumbers seq. |

Before 1R-14 the owner also needs a yes or no on every other wire-visible item, because the wire freezes at 1R-14 (I9): R2, I1, I2, Q3, Q13, Q25, Q4, Q14, Q20, Q16, Q6, Q11, T3.

---

## 3. Questions by theme

### Theme A. Benchmarks and references

**I3. Point-probe results query, or field_slice calls for deck 6 shielding effectiveness?**
- Facts: results/load has no point-probe query (sparam/radiation/field_slice/sar/emc). Deck 6 SE quantities name result_query "field_slice" with no plane, offset or component (benchmarks/decks/06_slotted_enclosure.json:203). The only defined field_slice component is e_mag (wire.py:544-548; CD-034/CD-064), but the deck method needs |Ey|. The CD-029 dip window (690-716 MHz at 10 kHz) is 2,601 frequencies, so 2,601 field_slice calls per solver per run.
- Options: (a) add a "probe" query in 1.0.1; (b) keep field_slice with one call per frequency; (c) set result_query null on the five SE quantities and read them from runner probe output (CD-046 mechanism), recording a probe query as a 1.1.0 defer; (d) (c) plus the query now.
- **Recommendation: (c).**
- Why: (b) cannot return |Ey| at 1.0.1. No Stage 2 task needs a probe panel (2-12 panels: execution-plan.md:149). The null-plus-source mechanism already exists and is tested (test_decks.py:63-70, 388-397). The product gap (a user ProbeSpec point probe has no query) stays open and must be written down as a defer.
- If accepted: deck 6 hash 974208e2... changes; test_decks NON_QUERY entries; CD-046 closed with a 1.1.0 defer row (Architecture lead). 4-07 must define how it reads the runner's probe file. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**I4. Deck 1 (CD-028): keep 73.079 + j42.515 ohm at ±3 % and fail, replace the reference, or widen the tolerance?**
- Facts: nec2c 1.3.1 at 81 segments gives 76.824 + j43.998 ohm, R +5.12 % and X +3.49 % against a ±3 % window (R 70.89-75.27). It converged within 0.09 % (R) and 0.21 % (X) from 41 to 81 segments. Independent Hallén estimate at the deck radius: 76.8 + j43.4 (X not mesh-converged; register line 86). The CD-028 decision point "when nec2c first runs deck 1 (1R-08)" has passed (contract-decisions.md:47).
- Options: (a) keep and accept a permanent recorded failure; (b) replace with a converged value for radius 1e-6 lambda from a committed, reproducible non-nec2c solver, keep ±3 %; (c) widen to at least +5.2 %; (d) change geometry.
- **Recommendation: (b).** Criterion becomes "within ±3 % of the converged thin-wire value for this radius"; 73 + j42.5 ohm stays as information.
- Why: (a) blocks 4-02 for good. (c) changes a frozen number (benchmarks/README.md:24 forbids a deck loosening it) and weakens the test. (b) keeps the master-plan tolerance (master plan line 424) and fixes only what the reference means. Risks: the Hallén X needs extrapolation; an in-house solver counts as independent only if the owner accepts it. No published table at this radius was found (inference, not checked).
- If accepted: deck 01 hash a20999c2... changes (combine with R3 in one re-hash); new tools/reference script and convergence test; register, benchmarks/README.md row 1, CD-028 updated; wire_dipole_halfwave unit regenerated. Contract fixture keeps 73 + j42.5 (PX-10/PX-11 reworded). Human sign-off required. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes (it also warned not to use the unconverged Hallén X directly).

**I5. Sign the benchmark reference register?**
- Facts: both sign-off rows are blank, and line 304 says Gate 1R does not exit without the signature. No patch-gain anchor exists; the one candidate (IEEE Xplore 9768753) was read from its abstract only. Measured gain: openEMS 7.755 dBi, EMerge 7.835 dBi. IEEE 1528, CISPR 32:2015 and FCC §15.35 values are UNVERIFIED; the register requires them resolved "before Gate 4" (register line 294), not before signing.
- Options: (a) sign as written; (b) sign with conditions after I4, R1, R4, I7 (and R5 for 1R-12's Q8/Q9 part), each UNVERIFIED item with an owner and due task, CD-029 deferral recorded; (c) withhold until an anchor exists; (d) change deck 3 to a published patch.
- **Recommendation: (b).**
- Why: the master-plan deck 3 criterion is cross-solver parity only (master plan line 426), so parity as the gain check matches it. (c) has no date. FCC §15.35 is free in the eCFR and can be checked before signing; IEEE 1528-2013 and CISPR 32 need purchased copies, due before 4-06 and 4-07. The signature should also confirm or mark the tolerance rationales at benchmarks/README.md:66.
- If accepted: register sign-off table filled, Open list reduced to owned items, 1R-12 marked done. No deck, fixture or test change. Signature is a human act. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: do not sign until an independent anchor and primary standards sources exist.

**I7. Confirm one emission run per solver and mask in deck 6, and CISPR 32:2015 as the only named edition?**
- Facts: deck 6 has four emission runs via post_overrides.emc_limit_mask (06_slotted_enclosure.json:1307-1374). EmcPayload holds one limit_mask_id per run (wire.py:740). Master plan line 429 names "CISPR 32 / FCC Part 15". Whether CISPR 32 A1:2019 changes the tables was not checked.
- Options: (a) confirm both, add "check A1:2019" as UNVERIFIED due before 4-07; (b) one mask only; (c) mask parameter on results/load (wire); (d) (a) plus kernel reuse of a solve that differs only in post keys.
- **Recommendation: (a), with (d) recorded as a Stage 3 implementation note.**
- Why: (b) drops a frozen FCC criterion; (c) is a wire change Stage 2 does not need. Solve reuse removes the extra Gate 4 cost.
- If accepted: register note and new UNVERIFIED item; no deck change. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**R1. EMerge patch run: model an undefined PML, or let deck 03 allow EMerge's ABC?**
- Facts: deck 03 asks for an 8-layer PML; the EMerge run used a second-order ABC (recorded in details.deck_deviations). No PML variant was run. EMerge finer_1 f0 is 2.11 % low (limit 1.5 %) against 0.43 % for openEMS at finer_2. Whether EMerge 3.0.10 has a PML at all is not verified.
- Options: (a) keep deck, resolver picks PML parameters; (b) allow ABC for EMerge in the deck; (c) add PML thickness/grading to the deck and later to BoundarySpec; (d) first run one EMerge PML variant at finer_1, then pick.
- **Recommendation: (d), then (b) if the ABC-vs-PML f0 effect is well below 1.5 %, otherwise (a) with the PML parameters written into the deck. If EMerge has no PML, go to (b). In all cases 3-08 must emit a warning naming any boundary substitution.**
- Why: the boundary is an unmeasured candidate cause of the 2.11 % miss; allowing the ABC blind could freeze part of the error into the deck. Cost of measuring: one EMerge finer_1 run (931 s on the recording host, near its 16 GB limit).
- If accepted under (b): deck 03 hash 04d5f3cf... changes and both rf3d_patch_2g4 units regenerate (openEMS about 3,371 s). Wire-visible: no.
- Confidence: low. GPT-6 agreed: no. Its alternative: allow the ABC now and record it as a deck deviation.

**R2. WR-90 S-parameters: add a field for modal normalisation, or renormalise to 50 ohm?**
- Facts: EMerge reports S referred to the TE10 wave impedance (about 627 ohm at 8.2 GHz), but the payload carries z0_ohm 50 and Touchstone "R 50". The WR-90 contract fixture carries z0_ohm [50, 50] (fixtures/contract/rf3d_wr90_waveguide/runs/.../outputs/sparam.json:912-915). SparamPayload.z0_ohm is a plain list[float] (wire.py:633-642). Drafter computed (scratch): renormalising a matched guide to 50 ohm puts |S21| as low as -16.0 dB, against the frozen "> -0.1 dB" (master plan line 425).
- Options: (a) required per-port normalisation-kind field ("fixed" | "modal") in 1.0.1; (b) renormalise to 50 ohm; (c) nullable z0_ohm entries; (d) defer to 1.1.0 and document.
- **Recommendation: (a), required, no default, in 1.0.1. (c) is the fallback if the owner wants the smallest wire change.**
- Why: (b) breaks the deck 2 criterion. Under (d) Stage 2 builds Smith and S-parameter panels (2-12) against a fixture that labels modal data "50 ohm".
- If accepted: wire.py SparamPayload field and validator; JSON Schema and TS regenerated; all five sparam.json fixtures and transcripts regenerated; new CD row; must land before 1R-14. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: add the modal representation in a later version and document the difference in 1.0.1.

**R3. Dipole payload: realized gain as deck 01 words it, or power gain?**
- Facts: at finer_2, power gain 2.1606 dBi, realized 1.4682 dBi, mismatch 0.6923 dB. Patch units already carry IEEE (power) gain. Deck 1 gain is information only (01_dipole.json:106). The RadiationPayload docstring does not define gain.
- Options: (a) pin gain_dbi as IEEE gain in the docstring and a CD row, change deck 01 wording; (b) realized gain for every engine; (c) add realized gain in 1.1.0; (d) leave undefined.
- **Recommendation: (a) now, (c) as a 1.1.0 defer.**
- Why: matches what is already produced. Realized gain needs a per-port reference impedance, the same question as R2. (d) lets 3-10 and 2-12 choose differently.
- If accepted: docstring and schema description; new CD row; deck 01 re-hash combined with I4. Wire-visible: no (meaning pinned, shape unchanged; the owner may list it as a 1.0.1 semantic decision).
- Confidence: medium. GPT-6 agreed: yes.

**R4. Deck 3 on EMerge: bigger host for finer_2, resize mesh levels, or another solver set-up?**
- Facts: finer_2 is 1,717,172 unknowns; memory extrapolated linearly to 32,145 MB (a low estimate for a direct solver). Host: 16,205 MB, 80 % ceiling 12,964 MB. At finer_1, f0 is 2.11 % off and moved 0.9 % from base, so convergence is not shown (register line 275). The 3-08 80 % RAM guard refuses finer_2 on any 16 GB host.
- Options: (a) run finer_2 once on a larger host, measure peak, declare a RAM floor for the 4-04 Windows/EMerge pair; (b) resize levels (hash change); (c) another EMerge solver set-up; (d) report at finer_1.
- **Recommendation: decide R1 first, then (a). If no larger host exists, (c), validated at finer_1 first.**
- Why: keeps the deck and its convergence rule; replaces an extrapolated figure with a measured one. (d) has no basis. 4-09's matrix names OS and CPU but no RAM (execution-plan.md:254).
- If accepted: one borrowed or cloud run (cost not established); EMerge unit regenerated; benchmarks/README.md RAM floor; 3-02a RAM model calibrated. Wire-visible: no.
- Confidence: low (real memory and the f0 outcome are unknown). GPT-6 agreed: yes.

**R6. Two-engine case: keep convergence_passed: null in a sub-run whose own checks pass?**
- Facts: the openEMS patch unit passes both its checks yet shows null, because deck limits also cover EMerge quantities. The rule is already documented (tools/reference/README.md:109, :112).
- Options: (a) keep null; (b) add a per-sub-run verdict now (about 3,371 s + 1,074 s of re-runs); (c) add it when R1/R4 force regeneration anyway.
- **Recommendation: (c).**
- Why: nothing depends on the field; R1 and R4 already force regeneration of both patch units. Not verified: whether generate.py can derive the verdict without re-solving (if it can, timing matters less).
- If accepted: generate.py verdict key, manifest schema, test_reference.py. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: keep null permanently and rely on per-quantity checks.

**D1. Deck 6 (CD-029): keep ±2 dB at the SE minimum, or compare off-resonance SE and dip frequency?**
- Facts: lossless model dip -36.21 dB at 703.149 MHz, within 2 dB of the minimum over only about 230 kHz; with Q = 100 loss the dip is -8.77 dB. Wall thickness t = 1.5 mm is UNVERIFIED. CD-029 defers the choice to after the first deck 6 runs (4-07). Master plan line 429 freezes "dip within ±2 dB".
- Options: (a) keep ±2 dB at minimum now; (b) switch now; (c) defer to 4-07 but pre-register the alternative criterion, thresholds and selection rule now.
- **Recommendation: (c).**
- Why: (a) invites a Gate 4 failure for a modelling reason; (b) changes a frozen criterion before data exist; deferring without pre-registration invites choosing after seeing results. The I5 signer records the deferral.
- If accepted: CD-029 row and register updated; no deck change now. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: replace the criterion now with off-resonance SE plus dip frequency.

### Theme B. Licence and toolchain

**I6. Put the workspace under git, push to a host and run both CI legs for 1R-11?**
- Facts: not a git repository; .github/workflows/ci.yml has never run; ci.yml:29 declares ubuntu-22.04 and windows-latest. 1R-11 acceptance is "run in CI" (execution-plan.md:126); 2-01 and 2-17 depend on it (:136, :154). No `.gitignore` exists; the root holds runtimes/ (about 1.8 GB incl. venvs and nec2c.exe), node_modules, caches and two unexplained folders (elephant-goldfish-model/, .commandcode/). No root LICENSE. A test file was lost without history (I10).
- Options: (a) private GitHub repo, run the existing workflow; (b) local git and manual runs with a waiver; (c) another host and port ci.yml; (d) defer (blocks Stage 2).
- **Recommendation: (a). Before the first commit: write `.gitignore` excluding runtimes/ (keep runtimes/nec2c/win_compat/, the MIT shim), node_modules, caches and the unexplained folders; run `git add --renormalize .` and recheck checksums; keep the repo private until a LICENSE exists and R5 is decided. Close 1R-11 on two green legs. Record that macOS 14 and the 27-pair matrix belong to 4-09/4-10.**
- Why: only (a) meets the acceptance text without re-planning. Q4 already assumes GitHub Releases (execution-plan.md:255). A naive first commit would push a solver binary of undecided licence. Do not mark the licence classifier continue-on-error.
- If accepted: new `.gitignore`, repo and remote; tracker records run URL and SHA. Follow-up fixes possible if the Ubuntu leg fails. Not verified: whether the suite passes from a clean checkout or on Linux. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**R5. nec2c licence: accept "Public Domain" from the README, or treat as GPL-3?**
- Facts: the 1.3.1 tarball has README "nec2c is Public Domain" (README:210), COPYING = GPL-3 text (SHA-256 8ceb4b9e...b903), README:17 "respecting the GPL license where applicable", and README:211-212 allowing "an open license like GPL or BSD". Master plan §4 (line 55) says Public Domain. CD-011: if GPL, ship under GPL terms; the MIT shim is unaffected.
- Options: (a) accept Public Domain; (b) distribute under GPL-3 terms and also quote the README; (c) ask the author, (b) meanwhile; (d) legal review before 4-08.
- **Recommendation: (b), with (c) optional. Build only from the upstream tarball plus the MIT win_compat shim. Close Q9 and CD-011 as "licence ambiguous at source; distributed under GPL-3 terms". Add an erratum to master plan §4 line 55.**
- Why: (a) puts a claim in the notices the source does not clearly support. GPL-3 compliance costs almost nothing extra, because execution-plan Q10 (:261) already plans notices and a source offer for the other GPL solvers. Not a legal opinion.
- If accepted: CD-011, execution-plan Q9 (:260), register (:47-59, :293) edited; 4-08a notices and source offer list nec2c. Counts toward 1R-12. Not verified: author's own-site tarball, MinGW runtime notice obligations. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

### Theme C. Validation, paths and names

**I1. Pydantic strict mode for every model, or lax coercion as accepted kernel behaviour?**
- Facts: lax Pydantic accepts "1e9" as a number, True and 1.0 as int, and about ten timestamp spellings (space separator, lower-case t/z, +0000, no seconds, bare epoch) that the generated JSON Schema rejects (CD-056, contract-decisions.md:76). CD-064 records this as the only place Pydantic is looser than the schema. Probe: model-level strict=True rejects an ISO datetime string and a list-for-tuple in model_validate on a parsed dict, which is what pygls passes.
- Options: (a) global strict=True; (b) targeted StrictInt/StrictBool/StrictFloat/StrictStr plus a Timestamp before-validator matching RFC3339_JSON_PATTERN; (c) validate inbound against the JSON Schema first; (d) keep lax, defer.
- **Recommendation: (b), inside 1.0.1. Do not set strict=True on the base model.**
- Why: the kernel must never accept a value the client or runners refuse. (a) breaks datetime, enum and tuple input from pygls. (d) leaves the gap while 3-02 writes the validation code. Writers emit only canonical forms, so no correct client is affected.
- If accepted: new CD row; CD-044, CD-056, CD-064 amended; models.py, wire.py, run_contract.py field types; generated schema and TS should regenerate byte-identical (diff to check); property test "Pydantic-accepted implies schema-valid". Covers the Timestamp part of T3. Wire-visible: yes (kernel acceptance narrows; blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: keep lax in 1.0.1 and tighten individual fields only when needed.

**I2. Should HostPath reject UNC, \\?\ and \\.\ device paths and URL schemes?**
- Facts: validate_host_path (wire.py:113-125) checks only empty, NUL, edge whitespace and "..". Probe: "\\server\share\p", "\\?\C:\x", "\\.\COM1", "file:///c:/x" and "http://x/y" are all accepted. test_wire.py:1298 pins UNC as accepted. os.replace and .emengine.lock (master plan line 413) are untested on SMB. No fixture holds a UNC path (grep).
- Options: (a) status quo; (b) reject device namespace and URLs, keep UNC; (c) reject UNC, device namespace and URLs, defer network shares to 1.1.0; (d) runtime allowlist in 3-02 only.
- **Recommendation: (c), in both validate_host_path and HOST_PATH_JSON_PATTERN. (b) is the fallback if network shares are needed in 1.0.1, and then 3-02 needs an SMB test.**
- Why: fails closed; widening later is compatible, narrowing later is not. (d) leaves 2-07 dialogs unable to refuse before dispatch. A mapped drive letter to a share still passes; no string rule can catch it. Decide at the same time whether HostPath should accept relative paths ("relative/dir" is in HOST_GOOD today).
- If accepted: CD row; wire.py; regenerated schemas; test_wire cases incl. Python/ECMA pattern agreement; no fixture change. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: (b), keep UNC.

**T5. 2-02a: copy the JSON Schemas into the fork and name a validator, or emit bounds as TypeScript constants?**
- Facts: 2-02a copies only generated/typescript (execution-plan.md:138). Value limits exist only in the 14 generated JSON Schema files (CD-062); etags is an open index type in TS. 2-09 requires "edits validate before dispatch" (:146). Six of ten exported patterns fail under the HTML pattern "v" flag (CD-056).
- Options: (a) copy the schemas, name Ajv2020; (b) emit TS constants (reopens 1R-06); (c) no client validation, round-trip to project/validate; (d) (a) plus (c).
- **Recommendation: (d): Ajv2020 for field feedback, kernel project/validate as the gate at save and solve. Do not change the codegen.**
- Why: reuses artifacts already tested for ECMA u-flag agreement; no wire or codegen change, so 1R-14 is not blocked. Not verified: whether Ajv is acceptable in the Code-OSS dependency tree (fork not imported yet).
- If accepted: 2-02a row (copy schemas, add ajv, acceptance "every fixture gets the same verdict under Ajv2020 as under Python jsonschema"); CD-062 amended; 2-09/2-10 never bind patterns to the HTML attribute. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**Q3. Is 01_Geometry/stackup.json the only valid stackup_ref, and does null mean "no stackup" or "the project stackup"?**
- Facts: stackup_ref is Optional[ProjectRelPath] (models.py:863; CD-047). The master-plan layout has one optional stackup file (line 78). Every fixture value is that literal.
- Options: (a) narrow to Literal or null, null = no stackup referenced; (b) keep the path type, kernel refuses other values; (c) null = use stackup.json if present; (d) defer.
- **Recommendation: (a).**
- Why: closed set, no fixture change. Under (c) adding or deleting stackup.json silently changes an existing import's geometry. (b) adds another Pydantic-only rule. Open: whether a KiCad import with null is valid (3-05).
- If accepted: CD-047 amended; models.py; geometry/wire schemas and TS regenerated; two CD-047 tests changed. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: null means "use the project stackup".

**Q13. Should ProjectName reject Windows device-name stems and a trailing dot?**
- Facts: probe: "CON", "COM1", "nul.txt" and "proj." are accepted today (models.py:244-258). The name is a path segment (<name>/<name>.emengine). Win32 strips a trailing dot, so "proj." and "proj" collide. CD-042 already rejects both forms for project-relative segments.
- Options: (a) reject both; (b) device stems only; (c) runtime refusal only; (d) defer.
- **Recommendation: (a), reusing the CD-042 device alternation, with a Python/ECMA agreement test.**
- Why: fails closed, reuses an existing tested rule; fixture names are plain snake_case.
- If accepted: CD row; models.py; manifest/wire schemas and TS regenerated; tests. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: high. GPT-6 agreed: yes.

**Q25. What do project/validate and solve/start answer for hardware.threads -1, "auto" or null in solver.json?**
- Facts: SolverConfig.hardware is dict[str, int|str|None], booleans rejected (models.py:1182-1200); run_spec requires a non-negative integer (run_contract.py:182-187; CD-057). No error code is stated. Fixtures and decks use threads 0 only.
- Options: (a) put the run_spec threads rule on solver.json in 1.0.1; (b) keep lax, SCHEMA_INVALID diagnostic; (c) map "auto"/null to 0; (d) UNSUPPORTED_FEATURE.
- **Recommendation: (a): SCHEMA_INVALID (-32001) at load, one shared rule function. Whether to also bring the CD-025b key allowlist to solver.json needs owner input (only if no engine needs extra keys there).**
- Why: one rule in both files lets the 2-09 inspector refuse before dispatch (via T5). (c) invents semantics; (d) is for unsupported combinations (master plan line 66).
- If accepted: CD-057 amended; models.py; solver/wire schemas and TS regenerated; tests. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: keep solver.json lax and answer SCHEMA_INVALID from project/validate and solve/start.

### Theme D. Project files, save and etags

**T1. Confirm CD-054?**
- Facts: ProjectLoadResult.etags is required with a coverage validator (wire.py:298-327); HealthResult.schema_version is Literal["1.0.1"] (wire.py:271); ABSENT_ETAG is SHA-256 of zero bytes (wire.py:108). Without etags on load, the first save after load is unguarded (master plan 285-286 has none). 3-02 acceptance already names etags (execution-plan.md:162).
- Options: (a) confirm as written; (b) confirm plus the Q4 rule and a 2-02 handshake note; (c) overturn; (d) version negotiation.
- **Recommendation: (b).**
- Why: a client that validates HealthResult strictly first sees a 1.0.2 kernel as invalid data, not a version mismatch, which CD-054(b) wants to tell apart. Reading schema_version from the raw object first fixes that with no wire change.
- If accepted: CD-054 confirmed and amended; 2-02 row note; Q4 test. Wire-visible: yes (two required response fields already in 1.0.1; confirming keeps them).
- Confidence: high. GPT-6 agreed: no. Its alternative: confirm exactly as written.

**Q4. Should ProjectLoadResult.etags reject ABSENT_ETAG, and is a zero-byte module file present or absent?**
- Facts: an empty file hashes to ABSENT_ETAG; the validator today accepts ABSENT_ETAG as a loaded module etag. wire.py:104-107 says a real module file is never empty.
- Options: (a) empty file is present and invalid (SCHEMA_INVALID on load), reject ABSENT_ETAG in load etags, create-only save tests existence under the lock; (b) empty counts as absent; (c) change ABSENT_ETAG's value; (d) leave to 3-02.
- **Recommendation: (a).**
- Why: (b) lets a create-only save overwrite a file another writer just created. (c) changes a value already in fixtures for no gain.
- If accepted: wire.py validator (Pydantic-only unless a pattern is used; then add to CD-064); CD-054(c) text; test; 3-02 test. No fixture change. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: yes.

**Q10. On parameters save: recompute evaluated_si, refuse a stale value, or store as sent?**
- Facts: the client can send an evaluated_si that disagrees with its expression. CD-059(b) says evaluate_parameter_table stores the value. Stage 2 has no evaluator task (2-11 covers only unit factors, execution-plan.md:148).
- Options: (a) kernel recomputes and ignores the sent value; (b) refuse a mismatch; (c) store as sent; (d) (a) plus an info diagnostic.
- **Recommendation: (a). The client reloads to display new values.**
- Why: one evaluator. (b) forces the TS client to reimplement the evaluator bit-exactly. (c) leaves two disagreeing values in the file. Open in the same row: what load does with a hand-edited stale evaluated_si (CD-063).
- If accepted: CD-059 amendment; ParameterEntry docstring; 3-02 test; 2-10 note. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**Q17. Does the etag check run before payload validation in module/save?**
- Facts: today a stale etag with an invalid payload can get either saved:false or -32016 WRITE_CONFLICT. The one create-only record (rf3d_patch_2g4.jsonl line 11) sends ABSENT_ETAG for an absent file with an invalid payload and gets saved:false, which fits etag-first.
- Options: (a) fixed order: params, project exists, take lock, etag, payload, atomic write, release; (b) payload first; (c) unspecified.
- **Recommendation: (a), with compare and write under one lock hold.**
- Why: one answer per state; checking outside the lock allows a lost update. No fixture change.
- If accepted: CD-054(d)/CD-060(a) amendment; ModuleSaveParams docstring; 3-02 tests. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**Q18. Do eda/import and packages/install write module files, and must the client reload?**
- Facts: EdaImportResult returns stackup_path and geometry_node_id (wire.py:450-456), and the node is in the pcb fixture geometry.json. packages/install (global.jsonl line 8) installs under <project>/packages/, outside the module files.
- Options: (a) import writes geometry.json and stackup.json, install writes only packages/; client reloads after import; editor saves never send expected_etag null; (b) import only proposes; (c) etags in the results (1.1.0).
- **Recommendation: (a) for 1.0.1, (c) as a 1.1.0 candidate. State in the same row whether re-import replaces the node with the same id.**
- Why: the result shape only makes sense if import writes. A null expected_etag silently overwrites an import, so the never-null client rule is what keeps this fail-closed.
- If accepted: new CD row; docstrings; optional notification records in the pcb transcript (1R-07); 3-05 and 2-10 tests. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: treat both calls as possibly writing modules and reload after either.

**Q23. Which files does project/create write, and must the client load before the first save?**
- Facts: ProjectCreateResult has only project_file and manifest (wire.py:285-289). ProjectLoadResult requires six modules; only stackup is optional (wire.py:304-312).
- Options: (a) create writes the manifest and six required modules (stackup if the template has one); client loads before first save; (b) also return etags; (c) manifest only.
- **Recommendation: (a).**
- Why: (c) produces a project that cannot be loaded. (b) adds a field nothing needs. Not verified: that a valid minimal module set exists for every domain profile with template_id null.
- If accepted: CD row; docstrings; 3-02 create-then-load test for four profiles; 2-07 flow create then load. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: create writes only the metadata it names (contradicts wire.py:304-312).

**Q24. Must the mock fill defaults before matching, and should transcripts add an etag-changing save and a successful create-only save?**
- Facts: transcripts carry explicit defaults (fixtures README line 81); a client omitting expected_etag:null produces a different match key. In all six case transcripts the successful save returns the same etag the load gave; the only create-only save is rejected.
- Options: (a) normalise against schema defaults and add a change-then-restore pair plus one successful create-only save; (b) client must send every member; (c) normalisation only; (d) defer to 3-16.
- **Recommendation: (a), regenerated once after Q4, Q17 and Q23 are decided.**
- Why: otherwise 2-04 reports mock gaps as client bugs and never exercises etag replacement.
- If accepted: fixtures README replay rule; 1R-07 regeneration of case transcripts and manifest.json; test_contract assertions; 2-03 test. Must land before 1R-14 (fixture regeneration). Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

### Theme E. Errors and diagnostics

**T2. Confirm CD-060?**
- Facts: PROTOCOL_ERROR_CONDITIONS has 10 entries, six on -32602 (wire.py:819-848). The protocol-code-without-diagnostics rule is Pydantic-only (wire.py:883-894). The master plan freezes 16 domain codes (lines 308-324).
- Options: (a) confirm; (b) new domain codes; (c) codes in -32000..-32099 (collides with pygls, CD-066); (d) confirm and fix the ambiguity through Q20.
- **Recommendation: (d). Remove the "owner may overturn before 2-03" clause. Settle rule (c)'s "missing host tool" wording with Q21, and tie the failed-run results/load code to Q9.**
- Why: only (a)/(d) keep the frozen enum. A client that must parse messages to branch can drift silently from the kernel.
- If accepted: CD-060 row and tracker line 117 edited. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**Q14. Require JsonRpcError.data and data.diagnostics?**
- Facts: absent data, null, {} and {"diagnostics": []} all validate today. TS has `data?:` and `diagnostics?:`. All 24 fixture error records use the full form; error_from_exception always fills data.
- Options: (a) require both; (b) reader rule only; (c) require data, default diagnostics; (d) defer.
- **Recommendation: (a), in 1.0.1.**
- Why: one spelling; no fixture change; CD-066 already makes 3-01 override every transport error path.
- If accepted: new CD row; wire.py fields and docstrings; schema and TS regenerated; new test. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: high. GPT-6 agreed: yes.

**Q19. Add protocol conditions for an existing create target, missing target_dir/file_path, unknown template_id, held project lock, and unstored field-slice options?**
- Facts: none of the five has a defined code. Adding entries changes the exported constant (CD-062), not the code set.
- Options: (a) five new conditions; (b) four new (create_target_exists, path_not_found, template_not_found, project_locked) and widen result_not_available for the slice case; (c) map lock to WRITE_CONFLICT; (d) defer.
- **Recommendation: (b), all -32602. Do not use WRITE_CONFLICT for a held lock.**
- Why: otherwise mock and kernel each pick a code. A held lock means retry later; WRITE_CONFLICT means reload.
- If accepted: CD-060(b) amended; wire.py table; schema and methods.ts regenerated; protocol_errors.jsonl regenerated with 12 records (project_locked injection-only); README and manifest. Wire-visible: no on its own (exported constant only); yes if Q20 (c) is adopted, because the names become wire values.
- Confidence: medium. GPT-6 agreed: yes.

**Q20. Should the condition name travel on the wire?**
- Facts: the six -32602 conditions differ only in message text; the fixture's "condition" key is outside the error object (test_contract.py:1369).
- Options: (a) nothing; (b) frozen message prefix; (c) data.condition enum in 1.0.1; (d) data.condition in 1.1.0.
- **Recommendation: (c). (d) is acceptable only if the owner confirms no Stage 2 screen branches on condition; (b) is the weakest fallback.**
- Why: the UI actions differ (drop from recents, show active run, refresh runs list). Q14 already forces a regeneration of the same object. Not verified: which Stage 2 screens branch; the plan does not list them.
- If accepted: new CD row; wire.py field plus code/condition validator; schema and TS regenerated; protocol_errors.jsonl regenerated. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: (d), defer to 1.1.0.

**Q21. SOLVER_NOT_FOUND: empty diagnostics or a diagnostic at solver.json /engine?**
- Facts: errors-0011 names 04_Mesh_Solver/solver.json /engine with quick_fix check_runtime; CD-060(c) lists "missing host tool" as an empty-list case. QuickFix exists only on Diagnostic (errors.py:77).
- Options: (a) follow CD-060(c), regenerate the fixture; (b) keep the fixture, amend CD-060(c): /engine when solver.json chose the engine, empty for override_solver or gmsh; (c) always /engine.
- **Recommendation: (b).**
- Why: (a) removes the only route to the "Check Python Runtime" quick fix (master plan line 31). (c) points at an unused value in the override case.
- If accepted: CD-060(c) and errors.py docstring; fixtures README line 65; test. No fixture regeneration. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**Q22. Does project/diagnostics report the project on disk or the last save attempt?**
- Facts: transcripts show the last-attempt reading. They are also inconsistent: bio_sar_flat_phantom-0002 project/validate reports an OOM_RISK warning, but -0007 project/diagnostics says the full set is [], and README line 87 says the disk project has none. This needs fixing under either reading.
- Options: (a) disk state, still sent after a rejected save; (b) last attempt; (c) union; (d) only on disk change.
- **Recommendation: (a). Regenerate the six case transcripts.**
- Why: CD-060(d) "complete current set for the project" reads as disk. Rejected diagnostics are already in the save result. Under (b) another writer's rejected save pushes errors for content that never reached disk. Not verified: kernel cost of full recomputation per save.
- If accepted: CD-060(d); docstring; generate_contract.py; six transcripts and manifest regenerated (before 1R-14); README line 87; test. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: (b), last attempt, relying on README line 87, which the bio_sar fixture contradicts.

### Theme F. Runs, streams and metadata

**Q8. gmsh plus a solver shim in one solve: separate runs, or one stream?**
- Facts: RunSpec has one runner field (run_contract.py:158). CD-061: seq from 0 rising by 1, one complete event last, one events file. Two writers break all three. Fixture transcripts show one run_id with mesh and solve stages (e.g. pcb_microstrip_50ohm.jsonl:42-47). 3-04 uses the same gmsh runner for preview and solve.
- Options: (a) one run per runner; (b) shared file with a --seq-start flag; (c) kernel is the only writer of progress.jsonl; runners write per-step files; kernel renumbers and writes the single complete; (d) forbid multi-runner runs.
- **Recommendation: (c), for every run.**
- Why: keeps the RPC wire and the client-visible file as the fixtures show; every line passes kernel validation first. (a) changes runs/list and solve/start; (b) leaves runner bugs in the client's file; (d) blocks Palace (3-11). Departs from master plan line 42 wording ("Every runner receives --events-file runs/<run_id>/progress.jsonl"). Not verified: how a step finds its run_spec.json.
- If accepted: CD-061 amendment or new row; run_contract docstring; runners/README.md:9, :18-20; gmsh README; 3-06/3-07/3-12 acceptance text; doc-sentence test updated. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**Q7. Unterminated last line in progress.jsonl: kernel ends it with LF, readers skip it?**
- Facts: a record ends at LF only (CD-058). runners/README.md:18 says partial lines are invalid; :19 has the kernel append to the same file. Probe: a fragment joined to the kernel's error event is refused, so the kernel's own fatal error is lost.
- Options: (a) LF then append, readers skip invalid lines; (b) truncate to last LF, copy the fragment to solver_raw.log; (c) under Q8 (c) the kernel never appends to a runner file and drops the fragment.
- **Recommendation: (c) if Q8 (c) is accepted, otherwise (b). Reader rule: an unterminated final segment is not a record; an LF-terminated invalid line is a stream error, never skipped silently.**
- Why: (a) hides mid-stream corruption. Still open: whether an invalid mid-run line aborts the run (PROCESS_CRASHED) or is dropped with a warning.
- If accepted: CD-058/CD-061 text; docstrings; READMEs; Stage 3 and 2-13 tests. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**Q9. Must a non-completed stream hold a fatal error event, with the kernel inserting one when missing?**
- Facts: CD-060(b)/CD-061 take a failed run's code from its last fatal error, undefined if none. Fixtures: the four non-completed streams each hold one status-matched fatal error; completed streams hold only non-fatal ones.
- Options: (a) rule plus kernel insertion with a status-matched code (cancelled -32013, oom_killed -32009, failed -32010); (b) always PROCESS_CRASHED; (c) reader fallback only; (d) error_code field (1.1.0).
- **Recommendation: (a), with a shared pure stream checker in run_contract.py run over every fixture stream.**
- Why: (b) labels a cancel as a crash; runners/README.md:22 supports status-matched codes. No fixture change. Full enforcement of "completed with a fatal error" needs Q8 (c).
- If accepted: CD-061 and CD-060(b) amendments; checker function and fixture test. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**Q15. Should parse_event_line read through serialize.loads?**
- Facts: probe: today it accepts duplicate keys (last wins; can change event kind or seq) and unsafe integers that dump_event_line then refuses (run_contract.py:310-314 uses validate_json). The loads-based reader gives identical results on all 155 fixture stream lines.
- Options: (a) validate_python(serialize.loads(line)); (b) duplicate-key check only; (c) document lax.
- **Recommendation: (a).**
- Why: fails at validation, not at forwarding; client sees no change.
- If accepted: one-line change, CD-058/CD-061 and runners/README.md:19 text, tests. Wire-visible: no (runner-to-kernel contract only).
- Confidence: high. GPT-6 agreed: yes.

**Q16. exit_code nullable, or fixed values for cancel, kill and lost session?**
- Facts: exit_code is int, required, unbounded (run_contract.py:268, models.py:1262). The runner shim is a local process the kernel always observes (runners/README.md:21; Palace README: a dropped connection never ends the run, cancel sends a remote kill). Fixtures use 1 (cancelled), 137, 139 (128+N); Python Popen gives -9/-11.
- Options: (a) nullable; (b) keep int, define it as the local runner exit status, POSIX 128+N, fixed Windows cancel code, bounds 0..4294967295; (c) sentinels; (d) undefined.
- **Recommendation: (b). (a) if the owner wants a 1.0.1 case with no runner process (kernel restart mid-run, or a run record before spawn).**
- Why: the real no-status case (kernel restart) is already deferred by CD-061. (b) fixes the undefined meaning without a field change. (c) collides with real codes.
- If accepted: CD row; Field bounds on both models; event/metadata schemas and TS regenerated; tests. Fixtures stay valid. Wire-visible: yes (bound narrows; blocks 1R-14 if adopted in 1.0.1).
- Confidence: low (no shim exists; Windows Job Object semantics not checked). GPT-6 agreed: no. Its alternative: (a), nullable.

### Theme G. Geometry, materials and capabilities

**Q1. Check the CD-053 capability matrix against the whole material library or only used materials?**
- Facts: pcb_microstrip_50ohm is the only fixture whose library holds a kind its engine does not support (copper_sheet, sheet_impedance, under openems), and it is unused; the recorded validate answer is valid:true. A "material_library" package kind exists (models.py:1272).
- Options: (a) used materials only; (b) plus warnings for unused; (c) whole library.
- **Recommendation: (a). "Used" = node material_id, layers of a stackup an import_eda node resolves, tissue_material_map values.**
- Why: (c) makes valid projects fail when a vendor library is installed; (b) changes fixtures for advice the client can compute from the exported matrix.
- If accepted: one sentence in CD-053 and the CAPABILITY_MATRIX comment; positive fixture test. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**Q2. project/validate answer for a sheet_impedance with sigma_s_m <= 0 or resolved thickness 0?**
- Facts: premise correction: the pcb stackup layers with thickness_m 0.0 (stackup.json:9, :27) use a pec material, not sheet_impedance, so there is no division by zero in the fixture. sigma_s_m defaults to 0.0 (models.py:936). CD-051 covers only missing thickness.
- Options: (a) kernel rule: UNSUPPORTED_FEATURE error for sigma_s_m <= 0 or resolved thickness <= 0 on a used sheet material; (b) schema rule; (c) all conductor layers > 0; (d) defer.
- **Recommendation: (a).**
- Why: thickness resolves across files, so it belongs in the kernel; same code as CD-051. (b) would refuse saving a half-edited material. (c) breaks the PEC sheet case. UNSUPPORTED_FEATURE is an imperfect fit; no better frozen code exists.
- If accepted: CD-051 and MaterialSpec docstring; schema descriptions; 3-02/3-05 tests. No fixture change. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**Q6. Cap face_map keys at 4294967295?**
- Facts: FACE_ID_JSON_PATTERN (models.py:95) has no upper bound; normalize_face_id_keys refuses only negatives. _FACE_ID is UNSIGNED_INT (master plan line 331); all 12 fixture GLBs use componentType 5125 (drafter parse).
- Options: (a) cap in pattern and normalizer; (b) document only; (c) rely on Q11's 2^53 bound.
- **Recommendation: (a), as a CD-052 amendment.**
- Why: a key above 2^32-1 is unpickable without any error. No fixture change. Not verified: the exact uint32 regex under ECMA-262 with the u flag.
- If accepted: models.py; schemas and TS regenerated; boundary tests. Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: high. GPT-6 agreed: yes.

### Theme H. Numbers, expressions and codegen

**I8. Keep the 256-term flat-chain limit?**
- Facts: probe: 256 terms evaluate, 257 get a separate PARAM_SYNTAX message; a 512-term chain fits in 1024 characters. A 400-term rejection test exists (test_expression.py:441). CD-026's Wire column says "No", although widening later is wire-visible.
- Options: (a) keep 256, fix the CD-026 wording; (b) remove the chain charge; (c) raise to 512; (d) decide at 1.1.0.
- **Recommendation: (a). The client shows the kernel's message and does not re-implement the limit.**
- Why: fails closed; nothing needs longer chains.
- If accepted: CD-026 Wire column text only. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**Q5. Export UNIT_SUFFIXES, PROBE_POINT_KINDS and PROBE_BOX_KINDS in WIRE_CONSTANTS?**
- Facts: WIRE_CONSTANTS has 9 tables (wire.py:1150-1195). The probe kind split decides position_si vs bbox_si (models.py:1051-1052). Canonical serialisation rounds pi/180 to 0.01745329252, so float unit factors must not be exported that way.
- Options: (a) add the three tuples; (b) also export exact factors; (c) retype in the client; (d) defer.
- **Recommendation: (a), in the same regeneration as Q11, before 2-02a. Do not export float factors.**
- Why: retyping is the divergence CD-062 exists to stop.
- If accepted: wire.py; wire.schema.json and methods.ts regenerated; tests; CD-062 lists 12 tables. Wire-visible: no (generated artefacts change, payloads do not).
- Confidence: high. GPT-6 agreed: yes.

**Q11. Bound every integer field to ±(2^53-1)?**
- Facts: only seq, step and size_bytes carry the bound; array_count, priority, exit_code, dims, hardware and details integer branches and others do not. The serializer refuses unsafe integers anywhere (serialize.py:108).
- Options: (a) shared SafeInt everywhere plus a schema-walk test; (b) client-writable fields only; (c) serializer as the only gate; (d) defer.
- **Recommendation: (a), at 1.0.1, regenerated with Q5.**
- Why: removes a schema-valid but unserialisable class. Side point for a separate row: several integer fields also have no lower bound.
- If accepted: CD-058 amendment or new row; models/run_contract/wire types; all schemas regenerated; tests. Fixture payloads unchanged (expected). Wire-visible: yes (blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: yes.

**Q12. Scale "in" and "mil" decimal-exactly and judge overflow after scaling?**
- Facts: probe: about 30 % of ordinary in/mil literals differ by one ulp from the correctly rounded result; after 12-decimal storage rounding none of 5,000 small inputs differ. "1e309in" is refused because the literal is not finite (expression.py:307-313). The in and mil factors are below 1, so scaling cannot cause overflow.
- Options: (a) keep one float multiplication, document the overflow rule, give 2-11 Python-generated test cases; (b) exact decimal scaling; (c) post-scaling overflow only; (d) defer.
- **Recommendation: (a).**
- Why: TypeScript `Number(text) * 0.0254` matches Python bit for bit; (b) forces BigInt or string arithmetic in the client. Master plan line 278 gives the factors as multipliers.
- If accepted: CD-059 sentence; tests pinning "1e309in" refused and "1e310mm" accepted; optional test-case file for 2-11. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: no. Its alternative: (b), exact scaling with post-scaling overflow; its overflow argument does not hold for factors below 1.

### Theme I. Process and defers

**I9. Fold all Stage 1R wire-visible corrections into unreleased 1.0.1?**
- Facts: 1.0.1 has never been released. The tracker rule applies to changes after 1R. EMEngineModel uses extra="forbid" (models.py:378) and a schema_version mismatch is refused (wire.py:264), so every post-freeze change breaks 1.0.1 readers. The 2026-12-15 amended rows were not re-reviewed.
- Options: (a) fold, freeze at 1R-14 close, focused review; (b) bump to 1.0.2; (c) bump to 1.1.0 with all defers.
- **Recommendation: (a), with a freeze-point sentence in the Version Decision and one focused review of CD-037, CD-049, CD-052, CD-054, CD-056, CD-058, CD-060, CD-061, CD-064 and anything T4 pulls in. The owner states that no 1.0.1 artefact has left the workspace (not checked).**
- Why: (b) churns every stamped file for no safety gain; (c) forces wire changes nothing needs.
- If accepted: contract-decisions.md Version Decision; tracker; one review report. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**I10. Compare the rebuilt test_contract.py with a backup?**
- Facts: the file was emptied and rebuilt (1,170 lines: 636 matched to later reads, 534 from one recorded write). The pre-review copy is at C:\Users\rashe\AppData\Local\Temp\claude\s\713996696767\scratchpad\res\orig\test_contract.before_review.py, a temp folder. The drafter found no pre-incident copy in any Claude scratchpad.
- Options: (a) diff against an owner backup; (b) record "no backup" and preserve the copy; (c) (b) plus mutation checks.
- **Recommendation: (a) if any backup exists (diff against the before_review copy, not the live 1,714-line file); otherwise (c) scaled down: record "no backup", move the copy to a durable place now, run 3-5 mutation checks on the 534 unread lines. Record the result with the 1R-14 evidence.**
- Why: a missing assertion in the unread lines would not show as a failure; the temp copy can be cleaned at any time. Git (I6) prevents a repeat.
- If accepted: copy moved (repository write needs owner go-ahead); tracker evidence note. Wire-visible: no.
- Confidence: high. GPT-6 agreed: yes.

**C1. Accept 1R-08 and 1R-09 as complete?**
- Facts: 41 parity exceptions (27 structure, 6 numeric, 4 mesh, 4 sampling; tools/reference/README.md:290-330), each pinned by a test (`pytest tests/python/fixtures`: 269 passed, drafter run). 1R-09 acceptance says "Structural diffs zero" (execution-plan.md:124). Deck 1 fails (I4); deck 3 EMerge is at finer_1 (R4). Most structural items are progress-stream content (run_id spelling, event kinds, repeated stages, unit labels).
- Options: (a) accept unchanged; (b) accept with an amended 1R-09 text and named carry-forwards; (c) change the mock to cut structural exceptions; (d) keep 1R-08 open until EMerge finer_2.
- **Recommendation: (b). New 1R-09 text: each structural diff is zero or listed with category, reason and pinning test, and none is a wire type or shape conflict. Carry deck 1 into 4-02 and deck 3 EMerge into 4-04. Add a Stage 2 conformance condition: the client tolerates missing metrics, repeated stages, unknown unit labels and non-UUID run_ids.**
- Why: (a) marks done against unmet criteria. (d) blocks Stage 2 on a Stage 4 hardware question. Not verified: each of the 27 items against the generated TS types.
- If accepted: execution-plan rows 1R-09, 4-02, 4-04 and a 2-xx row; tracker. Wire-visible: no.
- Confidence: medium. GPT-6 agreed: yes.

**T3. Confirm the other 1R-13 narrowings and rows CD-047...CD-066?**
- Facts: 13 of 20 rows change the wire. CD-055: UuidV7 accepts only the lowercase hyphenated form (probe). CD-056: Pydantic Timestamp (models.py:233) still accepts forms the pattern refuses (the I1 gap). CD-057 threads leaves Q25 open.
- Options: (a) confirm as written; (b) confirm and close the CD-056 Timestamp gap now; (c) confirm except CD-055.
- **Recommendation: (b). Confirm CD-054 and CD-060 first. Make confirmation of the 2026-12-15 amended rows depend on the I9 focused review. If I1 (b) is adopted, its Timestamp validator is this fix.**
- Why: narrowing is fail-closed; writers already emit only the accepted forms.
- If accepted: CD-056 amended; Timestamp validator and test; fixtures unchanged (expected). Wire-visible: yes (kernel acceptance narrows; blocks 1R-14 if adopted in 1.0.1).
- Confidence: medium. GPT-6 agreed: no. Its alternative: confirm the rows but hold amended ones for review, without closing the Timestamp gap.

**T4. Targets of the recorded defers?**
- Facts: CD-030 is worse than recorded: canonical rounding writes eps0 8.8541878128e-12 as 9e-12 (one significant digit, not four), tau 1.7e-12 as 2e-12, 4e-13 as 0.0; PoleSpec.tau_s (models.py:902) has no check. ResultsLoadParams.component is a free string (wire.py:559). HealthRuntimes has no Palace flag (wire.py:246-254). No deck or fixture uses mirror, impedance/periodic boundaries, eigenmode or frequency tables. CD-051 departs from master plan line 63 ("dispersive via frequency table" for EMerge).
- Options: (a) all at 1.1.0; (b) pull three small fail-closed items into 1.0.1; (c) pull all; (d) by stage need.
- **Recommendation: (b). Into 1.0.1: component Literal["e_mag"] (null allowed); a Palace flag in HealthRuntimes; a tau_s rule (12 significant figures preferred, reject values that round to 0 as fallback). Keep CD-049, CD-050, CD-051, CD-053, CD-061 running-run listing and CD-065 at 1.1.0, with 2-09 "unavailable", 3-02 UNSUPPORTED_FEATURE and 3-11 recording the remote job id. Owner accepts the CD-051 departure explicitly. Correct the eps0 wording in CD-030.**
- Why: with extra="forbid" and no negotiation, adding a health field after the freeze breaks every 1.0.1 reader; silent tau_s alteration changes user materials on save. An orphaned remote palace_ssh job costs money, so the re-attach risk needs a row.
- If accepted: CD-030, CD-034, CD-061 amended; wire.py and models.py; export, codegen and contract fixtures regenerated (global.jsonl health result changes); tests; execution-plan notes. Wire-visible: yes (blocks 1R-14).
- Confidence: medium. GPT-6 agreed: no. Its alternative: keep every defer at 1.1.0 (it also misread CD-064 as already restricting component).

---

## 4. Accept all

Answer "accept all except Qx, Qy" against this table. Order follows section 3.

| Id | Recommendation (short) | Wire-visible | Confidence |
|----|------------------------|--------------|------------|
| I3 | Deck 6 SE from runner probe output; probe query deferred to 1.1.0 | no | medium |
| I4 | Converged radius-specific reference, keep ±3 % | no | medium |
| I5 | Sign with conditions after I4, R1, R4, I7, R5 | no | medium |
| I7 | Confirm four emission runs and CISPR 32:2015; reuse solves | no | high |
| R1 | Measure one EMerge PML run, then decide ABC vs PML | no | low |
| R2 | Required per-port fixed/modal normalisation field in 1.0.1 | yes | medium |
| R3 | gain_dbi pinned as IEEE gain; realized gain in 1.1.0 | no | medium |
| R4 | After R1, run finer_2 on larger host; declare RAM floor | no | low |
| R6 | Add sub-run verdict at next forced regeneration | no | medium |
| D1 | Defer to 4-07 with pre-registered alternative criterion | no | medium |
| I6 | Private GitHub repo, .gitignore first, two green CI legs | no | high |
| R5 | Distribute nec2c under GPL-3 terms, quote README | no | medium |
| I1 | Targeted strict types and Timestamp pattern check in kernel | yes | medium |
| I2 | HostPath rejects UNC, device namespace, URLs | yes | medium |
| T5 | 2-02a ships JSON Schemas with Ajv2020; kernel gates save | no | medium |
| Q3 | stackup_ref is the literal path or null (no stackup) | yes | medium |
| Q13 | ProjectName rejects device stems and trailing dot | yes | high |
| Q25 | solver.json threads: non-negative integer, SCHEMA_INVALID otherwise | yes | medium |
| T1 | Confirm CD-054 plus Q4 rule and raw schema_version read | yes | high |
| Q4 | Empty file is present and invalid; load etags exclude ABSENT_ETAG | yes | medium |
| Q10 | Kernel recomputes evaluated_si on save | no | high |
| Q17 | Etag check before payload, under one lock hold | no | high |
| Q18 | eda/import writes modules, client reloads; never-null etag | no | medium |
| Q23 | create writes six modules; client loads before first save | no | medium |
| Q24 | Mock fills defaults; add etag-change and create-only records | no | medium |
| T2 | Confirm CD-060; disambiguate via Q20 | no | high |
| Q14 | data and data.diagnostics required | yes | high |
| Q19 | Four new -32602 conditions; widen result_not_available | no (yes with Q20) | medium |
| Q20 | data.condition enum in 1.0.1 | yes | medium |
| Q21 | SOLVER_NOT_FOUND at /engine when solver.json chose engine | no | medium |
| Q22 | project/diagnostics reports disk state; regenerate transcripts | no | medium |
| Q8 | Kernel sole writer of progress.jsonl; per-step runner files | no | medium |
| Q7 | Drop unterminated tail; never skip invalid complete lines | no | medium |
| Q9 | Non-completed stream needs fatal error; kernel inserts status-matched code | no | high |
| Q15 | parse_event_line reads through serialize.loads | no | high |
| Q16 | exit_code stays int, defined and bounded 0..4294967295 | yes | low |
| Q1 | Capability matrix checked against used materials only | no | high |
| Q2 | Used sheet with sigma or thickness <= 0 is UNSUPPORTED_FEATURE | no | medium |
| Q6 | face_map keys capped at 4294967295 | yes | high |
| I8 | Keep 256-term limit; fix CD-026 wire wording | no | high |
| Q5 | Export three tables in WIRE_CONSTANTS, no float factors | no | high |
| Q11 | Every integer bounded to ±(2^53-1) | yes | medium |
| Q12 | Keep float multiplication for in/mil/deg; document overflow | no | medium |
| I9 | Fold into 1.0.1; freeze at 1R-14; focused review | no | high |
| I10 | Diff against owner backup, else preserve copy and mutation-check | no | high |
| C1 | Accept with amended 1R-09 text and Stage 4 carry-forwards | no | medium |
| T3 | Confirm rows; close CD-056 Timestamp gap now | yes | medium |
| T4 | Pull e_mag enum, Palace flag, tau_s rule into 1.0.1 | yes | medium |

---

## 5. Disagreements, low-confidence items and what was not verified

### GPT-6 disagreements (18) and why the draft was kept

| Id | GPT-6 alternative | Reason kept |
|----|-------------------|-------------|
| I5 | Do not sign until an anchor and primary standards sources exist | No date for an anchor; master plan line 426 makes deck 3 parity-only; register line 294 puts UNVERIFIED items before Gate 4, not before signing. |
| R1 | Allow ABC now as a deck deviation | Boundary is an unmeasured candidate cause of a 2.11 % miss; GPT-6's answer is the draft's second step after one measurement. |
| R2 | Modal field later; document in 1.0.1 | Stage 2 (2-12) builds against the WR-90 fixture labelled 50 ohm now. |
| R6 | Keep null permanently | Regeneration forced by R1/R4 makes the verdict free. |
| D1 | Switch criterion now | Changes a frozen master-plan criterion before data; pre-registration gives the same protection. |
| I1 | Keep lax in 1.0.1 | The rejected spellings are ones the client and runners already refuse; lax leaves the gap while 3-02 is written. |
| I2 | Keep UNC | A test pinning UNC is current behaviour, not evidence that SMB works; widening later is compatible. |
| Q3 | null = use the project stackup | Meaning would change when stackup.json is added or deleted. |
| Q25 | Keep solver.json lax, SCHEMA_INVALID at validate | Rule outside the schema cannot be enforced by the 2-09 inspector. |
| T1 | Confirm exactly as written | Misses the Literal schema_version handshake gap (wire.py:271). GPT-6 could not read files in this theme. |
| Q18 | Reload after install too | Install writes only under packages/ (global.jsonl line 8). |
| Q23 | create writes metadata only | Contradicts required modules in ProjectLoadResult (wire.py:304-312). |
| Q20 | data.condition in 1.1.0 | Stage 2 would branch on message text; Q14 already regenerates the same object. Defer acceptable only if no Stage 2 screen branches. |
| Q22 | Last save attempt | Relies on README line 87, which the bio_sar fixture contradicts. |
| Q16 | exit_code nullable | A lost palace_ssh session still leaves the local shim's exit status; the real no-status case is already deferred. Nullable is the stated fallback. |
| Q12 | Exact decimal scaling | Overflow-after-scaling argument cannot apply to factors below 1; exact scaling forces client big-number code. |
| T3 | Hold amended rows, no Timestamp fix | Hold is already covered by I9; GPT-6 names the Timestamp gap but does not close it. |
| T4 | All defers at 1.1.0 | extra="forbid" plus no negotiation makes post-freeze field additions breaking; tau_s silently altered today. GPT-6 misread CD-064. |

Note on independence: for theme D, GPT-6 stated it could not open the cited files, so its theme D answers rest on the question text only and are weaker evidence. In other themes it read files but ran no probes.

### Low-confidence items
- R1 (EMerge PML support unknown; effect of ABC unmeasured).
- R4 (real finer_2 memory unknown; may still fail f0).
- Q16 (no runner shim exists; Windows Job Object exit semantics not checked).

Medium-confidence items with the largest open point: I3 (runner probe output format not fixed), I4 (whether an in-house solver counts as independent), Q20 (which Stage 2 screens branch on condition), T5 (Ajv in the fork), Q3 (KiCad import with null stackup), Q25 (engine-specific hardware keys).

### Cross-question order
1. T1, T2, T4, I9 (what 1.0.1 contains and when it freezes).
2. Theme C narrowings, Q4, Q14/Q20/Q19 (one regeneration of JsonRpcErrorData), Q5/Q11 (one regeneration), R2, Q6, Q16, T3.
3. Q17, Q23, Q18, then Q24 and Q22 (one fixture regeneration, 1R-07, after the behaviour is decided).
4. Q8 before Q7, Q9, Q16.
5. R1 before R4 and R6; R2 before R3; I4 and R3 share one deck 01 re-hash; I3 and any deck 6 edit share one re-hash.
6. R5 and I6 together (no runtimes/ or nec2c.exe pushed before R5; repo private until a LICENSE exists).
7. I5 last: it cites I4, R1, R4, I7, R5 and records the I3 source change and the D1 deferral.

### Issues found that are not owner questions
- Fixture inconsistency: bio_sar_flat_phantom-0002 project/validate reports OOM_RISK, -0007 project/diagnostics reports []; fixtures README line 87 is false for that case (Q22).
- CD-030 row says eps0 keeps four digits; it keeps one (T4).
- No `.gitignore` and no root LICENSE (I6).
- HostPath accepts relative paths (I2, decide together).
- Several integer fields have no lower bound (Q11 side note).
- Unassigned: whether an LF-terminated invalid runner line mid-run aborts the run or is dropped (Q7).
- New CD row numbers (CD-067 onward) are proposed by several items; assign at drafting time to avoid collisions.

### Citation corrections made during checking
- Deck 01 "information only" wording is on 01_dipole.json:106, not 107.
- The create-only stackup save is rf3d_patch_2g4.jsonl line 11; packages/install is global.jsonl line 8; the fixtures README defaults sentence is line 81. (Spot-checked while compiling this sheet.)
- stackup_ref is at models.py:863 (spot-checked; the checker's "862" was wrong).
- R1: 1,074 s is the full EMerge patch unit wall time; a single finer_1 run took 931 s.
- R6: tools/reference/README.md:109 and :112 already document the null rule.

### Not verified
- No test suite, solver run or schema regeneration was re-run for this sheet. Probe results come from the theme drafters' scratch scripts, not repeated here.
- Hallén estimates, IEEE 1528 and CISPR 32 values come from the documents. The 2,601-call figure in I3 comes from CD-029 (690-716 MHz at 10 kHz), not from a deck file.
- Whether EMerge 3.0.10 supports a PML; EMerge finer_2 real memory; whether CISPR 32 A1:2019 changes the limits; whether a published thin-wire table covers radius 1e-6 lambda.
- Whether run_contract fixes a runner probe-output format; whether generate.py can compute a sub-run verdict without re-solving.
- Whether the suite passes from a clean checkout or on Linux; folder sizes under runtimes/.
- nec2c: the author's own-site tarball, the GitHub mirror licence, MinGW runtime notice obligations; no legal reading.
- The uint32 regex under ECMA-262 with the u flag; whether Ajv is acceptable in the Code-OSS fork.
- Whether any 1.0.1 artefact has left the workspace; any owner backup of test_contract.py.
- The 2026-12-13 stage reports other than the consolidated reopen report. The master-plan extract has no open-question text.
