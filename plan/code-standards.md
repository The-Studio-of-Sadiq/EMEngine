# Code Standards — EMEngine

> **Status:** Draft — pending EGM Goldfish review
> **Owner:** Engineering lead
> **Sources:** `docs/EMEngine_Master_Plan.docx` §3–§7, `docs/EMEngine.docx` §4
> **Last updated:** 2026-12-13

## 1. Languages and Runtimes

| Layer | Language | Runtime |
| --- | --- | --- |
| Workbench | TypeScript | Code - OSS / Electron |
| Kernel, CLI, MCP, runners | Python | Relocatable `python-build-standalone` or micromamba runtime |
| Viewport | TypeScript + Three.js (WebGL) | Workbench renderer |
| Schemas | Python Pydantic v2 | Same kernel runtime |

Python language version is not fixed in the source docs. Pick one version, pin it in CI and packaging, and record it here. `[⚠️ UNVERIFIED]`

## 2. Frozen Contracts

- `schema_version` stays `"1.0.1"` for v1.0 (baseline `"1.0.0"` plus the Stage 1R corrections in `../plan/design/contract-decisions.md`). Renaming a field, changing a discriminator, adding an enum variant, or changing an RPC method signature is a breaking change: bump the version and run a new EGM review.
- Pydantic models are the only schema source. TypeScript types are generated; never hand-edit generated files.
- Error codes `-32001`…`-32016` are a closed set. Do not invent ad-hoc codes.
- File names and directory layout in §5.1 and §7 of the master plan are part of the contract.

## 3. Units, IDs, and Serialization

- Persist SI only: m, Hz, S/m, W, kg/m^3, rad. Display-unit conversion happens at the UI edge.
- Every entity gets a UUIDv7 `id`; IDs are never reused.
- JSON: `sort_keys=True`, 2-space indent, `round(value, 12)`, `-0.0` normalized to `0.0`.
- Unit-bearing names carry the unit: `translation_m`, `f_start_hz`, `sigma_s_m`, `density_kg_m3`.
- Writes are atomic: temp file + `os.replace`. Never write project JSON in place.

## 4. Parametric Expressions

- Evaluation is a sandboxed AST visitor, never `eval` or `exec`.
- Allowed: `+ - * / **`, `sin cos tan asin acos atan2 sqrt exp log10`, constants `pi c0 eps0 mu0`, numeric literals with optional unit suffix, and previously defined parameter names.
- Cycles return `PARAM_CYCLE` (`-32003`); syntax errors return `PARAM_SYNTAX` (`-32002`).
- Conversion factors live in one module: mm `1e-3`, um `1e-6`, cm `1e-2`, in `0.0254`, mil `2.54e-5`, kHz `1e3`, MHz `1e6`, GHz `1e9`, deg `pi/180`.

## 5. Process and License Hygiene

- Process 2 must not import `emerge`, `gmsh`, `openems`, `nec2c`, or `palace` in-process. Add a CI import audit that fails on violation.
- Runner packages are MIT, standalone, and must not import `emengine.*`.
- GPL/Apache/public-domain binaries and libraries live only in `runtimes/<engine>/`.
- Never embed credentials or SSH hostnames in project JSON; store profiles user-locally.

## 6. Error Handling

- Raise typed errors that map to a frozen `ErrorCode`; never surface raw tracebacks to the UI.
- Validation returns `Diagnostic` objects with `code`, `severity`, `file_rel_path`, `json_pointer`, optional `node_id`, `message`, and optional `quick_fix`.
- Fail closed: a failed signature, missing runtime, or unresolved topological reference stops the operation.
- Clean up child processes on every exit path (success, cancel, crash, OOM).

## 7. Naming and Layout

- Python: `snake_case` modules/functions, `PascalCase` Pydantic models, `SCREAMING_SNAKE_CASE` constants.
- TypeScript: `camelCase` functions/variables, `PascalCase` classes/interfaces, `IEMEngineClient` for the DI interface.
- RPC methods: `emengine/<resource>/<verb>`.
- Runner packages: `emengine-runner-<engine>`.
- One responsibility per subpackage; dependency direction is `schema → cad/eda → rpc/cli/mcp`.

## 8. Testing and Verification

- Python: `pytest`, one suite per subpackage under `tests/python/<package>/`; TypeScript tests under `tests/client/`. Contract fixtures are read-only; reference fixtures are regenerated only by a recorded run with a checksum.
- TypeScript: workbench unit tests plus a Stage 2 smoke run with `emengine.useMockBackend=true` and no Python installed.
- Contract tests: every RPC method validates its documented request/response shape.
- Physics: the six-benchmark gate is the release criterion, not an optional suite.
- A bug fix gets a regression test at the lowest layer that reproduces it.

## 9. Documentation Style

- Plain English. No promotional adjectives (`seamless`, `robust`, `blazingly fast`) or decorative adverbs.
- Every claim about current behavior cites a file/section. Proposed work is marked `Create`/`Modify`/`Delete`.
- Design documents follow the EGM workflow in `ai-workflow-rules.md`.
- Keep `progress-tracker.md` current whenever a stage, benchmark, or risk changes.

## 10. Security

- No arbitrary code execution from project files or packages. Package content is read-only until imported and validated.
- Validate every path: reject absolute paths and `..` escapes in project-relative references.
- Network access is limited to the package index (HTTPS) and explicit user SSH targets.
- Do not log secrets; redact SSH targets in diagnostics and telemetry.

## Open Questions

- Python version and minimum OS versions.
- Formatter/linter choices are not specified (no `pyproject.toml` or ESLint config exists yet).
- Whether runner packages share a build tool or are independently versioned.
- CI provider and signing identity for installers.
