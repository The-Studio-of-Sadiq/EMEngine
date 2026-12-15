# Stage 6 — Comprehension Test

- **Target:** `plan/design/execution-plan.md`
- **Scope:** feature range §1–§5 only
- **Reviewer:** `comprehension` (fresh context, no Goldfish context, no standard)
- **Date:** 2026-12-13
- **Note:** report returned inline per read-only instruction; no files written by reviewer.

## Paraphrase A — naive new team member

Nothing is built. The repo has documents and a README-only skeleton: `docs/` with 28 research and architecture documents, `plan/` with this plan and context, `elephant-goldfish-model/` with review tooling, and six folders (`vscode/`, `python/`, `runners/`, `fixtures/`, `benchmarks/`, `packaging/`) that describe intended contents but contain no code. The master plan calls Stage 1 finished and frozen, but only the wording is frozen — there are no schema files, RPC server, fixtures, generated code, or CI. So the author inserts Stage 1R — Contract Re-baseline before Stage 2, because building the UI against invented mock data would bake in guesses the Python side later contradicts.

Five goals: materialize the frozen `1.0.0` contract as Python models, fixtures, and generated TypeScript; build the full Stage 2 UI against a mock client with no Python installed; build all Process 2 modules and five runner shims, then switch the UI to the RPC client without touching panels; pass six physics benchmarks on a platform matrix declared somewhere; ship native installers without Docker or WSL. Out of scope: live CRDT, cloud hosting, a custom Maxwell solver, MEEP/Elmer/other backends, mobile/browser-only, multi-user server.

Fixed rules: JSON modules — the text says "five" and names seven (`parameters`, `geometry`, `stackup`, `materials`, `setup`, `solver`, `post`) — plus the manifest layout in master plan §5.1. SI units; UUIDv7; sorted-key, 2-space, `round(12)` JSON; `-0.0` normalized. RPC methods, notifications, and error codes `-32001`–`-32016` frozen at `1.0.0`. glTF 2.0 `.glb`, Z-up, `_FACE_ID`; raw little-endian Float32 for field/SAR. Process 2 never imports GPL solvers/meshers; runners are MIT and never import `emengine.*`. Solver choice resolves `override_solver ?? solver.json.engine ?? manifest.active_solver`. No Docker, WSL, or admin install.

Seven workstreams: W1 workbench UI; W2 Python kernel; W3 five MIT runners; W4 contracts/codegen; W5 CLI/MCP; W6 fixtures/mocks; W7 packaging/CI/benchmarks. W4 and W6 gate everything; W1/W2 run in parallel after them; W3 waits on W4 for `run_spec.json`; W7 waits on W3.

Four gates: 1R closes when models, error taxonomy, JSON Schema, TS codegen, golden fixtures, and the import audit exist and pass. 2 closes when every panel works against `MockEMEngineClient` with no Python and zero RPC calls. 3 closes when kernel, five runners, CLI, MCP, and package index pass contract tests and DI is flipped with no panel edits. 4 closes when six benchmarks pass on the declared matrix and installers are verified.

## Paraphrase B — implementer

Starting from a docs-only repo with six README-only folders. First work is Stage 1R, not UI or kernel: turn the frozen `1.0.0` contract into Python models, error taxonomy, exported JSON Schema, generated TypeScript, golden fixtures, and a license-import audit that fails if `emengine/` imports gmsh/emerge/openems/nec2c/palace. Reason: mock UI first would hard-code assumptions the kernel later breaks.

Hold invariant: JSON modules + manifest, SI storage, UUIDv7, sorted-key/2-space/`round(12)`/`-0.0`, RPC + notifications + error codes `-32001`–`-32016` at `1.0.0`, glTF 2.0 Z-up `_FACE_ID`, raw Float32. License boundary: solver code outside Process 2, reached only through MIT runners that never import `emengine.*`. Routing precedence. No Docker/WSL/admin install.

Build order: W4 and W6 block everything, so do them first. Then W1 and W2 concurrently. W3 starts once W4 fixes `run_spec.json` shapes. W5 has no stated upstream dependency. W7 waits on W3.

Done: 1R when models, error taxonomy, schema export, TS codegen, fixtures, and import audit exist. 2 when all panels are mock-driven with no Python and no RPC. 3 when kernel/runners/CLI/MCP/index pass contract tests and DI is flipped with zero panel edits; one end-to-end project per domain. 4 when six benchmarks pass on the declared matrix and installers are verified.

What I cannot extract from §1–§5: which six benchmarks, what the platform matrix is, which panels exist, field shapes for modules/manifest, the error-code list, and what `_FACE_ID`, `GeometryNode`, `run_spec.json`, `MockEMEngineClient`, and the RPC client are. I would have to reach outside §1–§5 or ask.

## Findings

### 🔴 Blocker — Module count contradicts enumeration

**Scope:** §3 "Five JSON modules (`parameters`, `geometry`, `stackup`, `materials`, `setup`, `solver`, `post`)".
Five is stated; seven are named. This is a frozen constraint feeding W4 and the 1R exit, so it is not a later typo. Every artifact enumerates modules; guessing wrong reopens 1R.

### 🔴 Blocker — "Process 2" is undefined

**Scope:** §2 goal 3, §3 license constraint, §5 gate 3.
The license wall depends on what Process 2 is, but §1–§5 never define it, list its modules, or mention Process 1. An implementer cannot place a component on either side of the wall, and the import audit has no target set.

### 🔴 Blocker — Gate criteria rely on undefined inventories

**Scope:** §2 goals 2–4; §5 gates 2–4.
"Every panel", "six benchmarks", "declared platform matrix", and "contract tests" are never listed or cross-referenced. Gate 2 and gate 4 cannot be evaluated as written. §4 says W1 can start once W4/W6 land, so W1 must be sized from §1–§5 — where its deliverable is three words.

### 🔴 Blocker — The frozen contract is only a pointer to a `.docx`

**Scope:** header `Sources`; §1; §3; §5 gate 1R.
The contract's content (manifest layout, models, error taxonomy) is not in the document or machine-readable in the repo. `1.0.0` is never defined (schema version? RPC version? both?). No source is marked binding vs background. A fresh reader cannot start 1R, and the "frozen" claim is unverifiable.

### 🟡 Major — Identifiers used without definition

`_FACE_ID` type/attachment/value space; `MockEMEngineClient` named only in an exit criterion; "RPC client" named in a goal but never identified; `run_spec.json` contents; "telemetry" ambiguity. Each is a build target with an external contract the reader cannot reconstruct.

### 🟡 Major — `round(12)` is ambiguous

Not specified: decimal places vs significant figures, which floats are rounded, interaction with sorted keys, and the purpose beyond byte equality. Golden fixtures and codegen drift are byte-comparison tests, so Python/TypeScript disagreement makes 1R flaky.

### 🟡 Major — §4 dependency graph is incomplete

W5 has no upstream dependency; W6's dependency on W4 is unstated; no workstream maps to a gate; no owner/duration. No topological order is derivable for W5, W6 vs W4, or W1 vs W2 vs W3. W4's TS output location is omitted from its path column.

### 🟡 Major — "Stage" means two different things

The header says "5-stage Goldfish review"; the project has four build stages plus 1R. §5 has no Stage 1 row, so Stage 1 is simultaneously "complete/frozen", not a gate, and unassigned. "Stage 2 UI" and "gate 2" are load-bearing and ambiguous.

### 🟢 Nit — Non-goals name products without a baseline backend set

MEEP/Elmer are excluded, but the canonical solver set appears only in a license-audit example and routing text; "additional backends" has nothing to be additional to.

### 🟢 Nit — Gate rows have no owner or evidence artifact

One owner for the whole plan; no sign-off artifact per gate; the review process cannot consume the table without an external convention.
