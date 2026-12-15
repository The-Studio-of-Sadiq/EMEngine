# fixtures/contract — Synthetic Contract Fixtures

## Overview

Frozen, synthetic payloads that define what `MockEMEngineClient` returns. They exist so Stage 2 can build every screen before a solver or kernel exists. They are not physics evidence: no solver, mesher, or CAD kernel produced any file here (tier `contract`, CD-012).

Everything in this directory except this README is written by `tools/fixtures/generate_contract.py`. Do not edit generated files by hand; change the generator and rerun it.

## Interface

Six case directories. Each is a complete project in the master plan §5.1 layout, plus expected RPC results and one finished run:

| Case | Domain | Engine | Benchmark deck | Covers |
| --- | --- | --- | --- | --- |
| `rf3d_wr90_waveguide/` | `rf_3d` | `emerge` | `02_wr90.json` | Two waveports, driven-frequency sweep, 2-port S-parameters |
| `rf3d_patch_2g4/` | `rf_3d` | `openems` | `03_patch.json` | Boolean geometry, lumped port, NF2FF probe, radiation pattern |
| `wire_dipole_halfwave/` | `rf_3d` | `nec2c` | `01_dipole.json` | Wire segment, voltage-gap port, impedance, doughnut pattern |
| `pcb_microstrip_50ohm/` | `pcb_rfic` | `openems` | `04_microstrip.json` (50 Ω line part) | Stackup, KiCad import node, two lumped ports |
| `bio_sar_flat_phantom/` | `bio_sar` | `openems` | `05_sar.json` | Cole-Cole liquid, rotated/translated cylinders, SAR probes, SAR volume |
| `emc_slotted_enclosure/` | `emc_emi` | `openems` | `06_slotted_enclosure.json` | Plane-wave port (CD-006), boolean cut, EMC payload with a CISPR 32 mask |

Geometry dimensions, materials, port locations, sweeps, and limit tables are read from `benchmarks/decks/*.json`, so the contract and reference tiers describe the same six cases. Deck entities are linked by name; here they are linked by UUIDv7 id.

### Case directory layout

```text
<case>/
  <case>.emengine                      ProjectManifest (name == directory name)
  01_Geometry/parameters.json          ParameterTable
  01_Geometry/geometry.json            GeometryDAG
  01_Geometry/stackup.json             StackupSpec (pcb_microstrip_50ohm only)
  01_Geometry/imports/microstrip_50ohm.kicad_pcb   synthetic KiCad board (pcb case only)
  02_Materials/materials.json          MaterialLibrary
  03_Boundaries_Ports/setup.json       ExcitationBoundarySetup
  04_Mesh_Solver/solver.json           SolverConfig
  05_PostProcessing/post.json          PostProcessConfig
  expected/geometry_build.json         result of emengine/geometry/build (face_map, bbox_si)
  expected/mesh_preview.json           result of emengine/mesh/preview
  expected/validate.json               result of emengine/project/validate
  expected/mesh.glb                    binary glTF 2.0 named by mesh_binary_path
  expected/preview.glb                 binary glTF 2.0 named by preview_mesh_path (COLOR_0 = quality)
  runs/<run_id>/run_spec.json          RunSpec (CD-024)
  runs/<run_id>/metadata.json          RunMetadata (status completed)
  runs/<run_id>/progress.jsonl         RunEvent lines: stage, metric, artifact, error (non-fatal), complete
  runs/<run_id>/solver_raw.log         fixed text
  runs/<run_id>/input_snapshot/**      byte copies of the manifest, module files, and KiCad file
  runs/<run_id>/outputs/sparam.json    SparamPayload (every case)
  runs/<run_id>/outputs/sparam.s<N>p   Touchstone v1, "# Hz S RI R 50", 2-port order S11 S21 S12 S22
  runs/<run_id>/outputs/field_slice.json + field_slice.f32   FieldSlicePayload + raw data (every case)
  runs/<run_id>/outputs/radiation.json RadiationPayload (patch, dipole)
  runs/<run_id>/outputs/sar.json + sar_volume.f32   SarPayload + raw data (SAR case)
  runs/<run_id>/outputs/emc.json       EmcPayload (EMC case)
```

`expected/` and the files under `outputs/` are fixture conventions for the mock; the kernel chooses its own locations in Stage 3 and reports them through the same path fields.

### Top-level files

- `health.json` — the `emengine/health` result: `schema_version` (the wire version the kernel speaks, CD-054), `python_version`, and the six runtime booleans `kernel`, `emerge`, `openems`, `nec2c`, `gmsh`, `build123d` under `runtimes`. There is no Palace flag; a client must not gate `palace_local`/`palace_ssh` on this response (CD-061).
- `rpc_transcript/global.jsonl` — `health`, `project/create` for all four domain profiles, `packages/list` (full and filtered), `packages/install`.
- `rpc_transcript/<case>.jsonl` — one session per case, in order: `project/load` (the seven typed modules plus `etags`, one SHA-256 per module file that exists, CD-054), `project/validate`, `geometry/build` (full, then with `changed_node_ids`), `mesh/preview`, a successful `module/save` followed by the `project/diagnostics` and `geometry/updated` notifications, a rejected `module/save` (`saved: false`, one `PARAM_SYNTAX` diagnostic) followed by `project/diagnostics`, `eda/import` (PCB case), `solve/start`, one `solve/event` notification per line of `progress.jsonl`, `runs/list`, and `results/load` for every payload the case has.
- `rpc_transcript/rf3d_patch_2g4.jsonl` also holds, after the two `parameters` saves, a rejected create-only save of `stackup` (a module file this case does not have): `expected_etag` is `ABSENT_ETAG` (SHA-256 of zero bytes, "write only if the file does not exist"), the result is `saved: false` with `etag: ABSENT_ETAG` and one `SCHEMA_INVALID` diagnostic, followed by `project/diagnostics` (CD-054).
- `rpc_transcript/emc_slotted_enclosure.jsonl` also holds a second run that is started, cancelled with `solve/cancel`, and ends with a fatal `SOLVER_CANCELLED` event and a `cancelled` complete event, then a second `runs/list` with both runs. That run exists only in the transcript; it has no directory.
- Three more transcripts hold a second run that fails (CD-061): `bio_sar_flat_phantom` (`PROCESS_KILLED_OOM`, complete status `oom_killed`, exit code 137), `rf3d_patch_2g4` (`PROCESS_CRASHED`, status `failed`, exit code 139, `peak_rss_mb: null` because a crashed process leaves no memory figure), `pcb_microstrip_50ohm` (`SOLVER_DIVERGED`, status `failed`). Each is `solve/start`, a few stage and metric events, one fatal `error` event and the `complete` event (both written by the kernel, continuing `seq`), then a second `runs/list` with both runs. The stage that was running has a `started` event and no `completed` event; there is no `failed` stage status. These runs exist only in the transcript; they have no directory.
- `rpc_transcript/errors.jsonl` — one error response per frozen error code, in order −32001 … −32016. The `results/load` records for −32009, −32010, −32012 and −32013 ask for the failed or cancelled second run of their case, so no error record contradicts a run that `runs/list` reports as completed. An error names exactly one file of its case in `data.diagnostics`; a failure of a run as a whole names `04_Mesh_Solver/solver.json` with pointer `""`; a failure that concerns no project file (−32015, a bad package signature) carries an empty `diagnostics` list and the text in `message` (CD-060).
- `error_cases/<code>_<name>.json` — the same 16 records, one per file, pretty-printed (for example `32016_write_conflict.json`).
- `rpc_transcript/protocol_errors.jsonl` — one record per condition of `wire.PROTOCOL_ERROR_CONDITIONS` that a request object can show (CD-060): an unknown method (−32601), params that fail the method's model, a missing project, an unknown `run_id`, a query the run did not produce, an unknown package, a `solve/start` refused because a run is active (all −32602), and an internal kernel error (−32603). Each record has the extra key `condition` and an empty `diagnostics` list. Its `params` are sent as written: the `method_not_found` and `params_invalid` records are invalid on purpose. `parse_error` (−32700) and `invalid_request` (−32600) happen below the method layer (the bytes are not a request object) and have no record.
- `manifest.json` — `{ schema_version, tier: "contract", provenance: "synthetic", generator, files[] }`; each entry is `{ path, sha256, size_bytes, case_id, schema_version, provenance }`, sorted by path. It lists every file here except itself and this README.

### Transcript record format

One JSON object per line (JSONL), in compact canonical form (`serialize.dumps_line`: sorted keys, separators `,` and `:`, floats rounded to 12 decimals, UTF-8). A record ends at LF and at nothing else: U+0085, U+2028 and U+2029 inside a string are written as `\uXXXX` escapes, so `str.splitlines()` and Node `readline` see one record per line (CD-058). The fixture `progress.jsonl` files use the same form because they hold the lines the kernel forwards; a line a runner writes itself may differ in key order and number text (CD-061), and a reader still ends a record at LF only.

```text
request:      { "id", "kind": "request", "method", "params", "case_id", "result" | "error" }
notification: { "id", "kind": "notification", "method", "params", "case_id" }
```

- `id` is `<file stem>-<4-digit sequence>`, unique across all files. It is a fixture record id, not a JSON-RPC id.
- A request has exactly one of `result` or `error`. `error` is the JSON-RPC error object of CD-036: `{ code, message, data: { diagnostics: Diagnostic[] } }`.
- `case_id` names the case directory the record belongs to, or is `null`.
- `params`, `result`, `error`, and notification params are the JSON-mode dump of the validated `wire.py` model, so defaults are explicit. `results/load` results are validated with the request's `query`.
- `project_dir` is always the symbolic host path `/emengine-fixtures/<case>`; the mock maps the last segment to the case directory. Project-relative path fields (`mesh_binary_path`, `data_f32_path`, `log_path`, …) are relative to that directory and point at files that exist in it.
- Replay rule for the mock: match a request by `method`, `case_id`, and params in the `global` and `<case>` transcripts; emit the notifications that follow a request, in file order, until the next request. When two records of one transcript have the same key (a case with a second run repeats `runs/list`, and the three cases with a failed run repeat `solve/start`), they are answered in file order.
- `errors.jsonl` and `error_cases/` are injection-only: the mock returns one of these records only when a test asks for that error code, never by matching params (most of them share `method`, `case_id` and params with a successful record). Six of the `protocol_errors.jsonl` records are matched by `method` and params (each differs from every successful record); `internal_error` shares its key with a successful `project/validate` record and `run_already_active` depends on kernel state, so those two are injected like the domain errors.
- Result or error (CD-060): a problem in the content of a `module/save` payload or found by `project/validate` is a result (`saved: false` / `valid: false`, each with at least one diagnostic of severity `error`); every other failure is a JSON-RPC error. `solve/cancel` for a run that is not running answers `cancelled: false`, not an error.
- A `project/diagnostics` notification carries the complete current set for the project and replaces everything the client holds for it; an empty list clears it. In these transcripts the set is the diagnostics of the save attempt just answered (the project on disk has none).

### Binary payload conventions

- `.glb`: Z-up, no node transforms. "Rendered nodes" are the `GeometryNode`s that no other node uses as `target_id` or `tool_ids`. Each rendered node has one glTF node, one mesh, and one primitive, in `geometry.json` order, with `extras = { node_id, material_id, kind }`. Vertices are duplicated per face. `_FACE_ID` is an `UNSIGNED_INT` scalar vertex attribute; its values are the decimal-string keys `"0"…"N-1"` of `face_map`.
- `face_map` values: `semantic_tag` is `+x`, `-z`, `sheet`, `side`, `top`, `bottom`, `start`, or `end`; on a boolean, transform, or import node it is prefixed with the source name (`cavity_inner:-x`, `F.Cu:line_strip`). For a curved `side` face, `normal_si` is the axis direction and `centroid_si` is the axis midpoint.
- `field_slice.f32`: little-endian float32, `nx*ny` values. Sample `(i, j)` is at `origin_m + i*u_axis_m + j*v_axis_m` (the axis vectors are per-sample steps in metres); data index is `i + nx*j`.
- `sar_volume.f32`: little-endian float32, `dims[0]*dims[1]*dims[2]` values. Voxel centres fill `bbox_si` uniformly; data index is `ix + nx*(iy + ny*iz)`. `peak_w_kg` is the maximum of the volume and `peak_location_m` is the centre of that voxel.

## Invariants

- Every file validates at schema `1.0.1`; JSON files are the canonical bytes of the validated model (CD-022).
- IDs are UUIDv7 with a fixed timestamp (2026-12-14T00:00:00Z) and a tail derived from a label hash, so they are stable across regeneration. Timestamps are fixed offsets from the same instant.
- A rerun of the generator is byte-identical. Values that come from `sin`, `cos`, `exp`, or `log10` are quantized before storage so the bytes do not depend on the platform's math library.
- `evaluated_si` in `parameters.json` is the output of `emengine.schema.expression.evaluate_parameter_table`, never a hand-typed number. It is the expression's value rounded to 12 decimals (`stored_value`, CD-059); derived geometry in the generator uses the unrounded values.
- No file is generated by a solver; provenance is `synthetic`. No hostnames, usernames, or machine paths.
- Payload shapes match `python/emengine/schema/wire.py`; changing a shape requires a version bump.

## Synthetic Approximations

These are deliberate and must not be read as solver behaviour:

- Meshes are flat-shaded boxes, sheets, and prisms (16-gon for cylinders, 4-gon for wire segments at the true radius). A boolean cut is drawn as the target faces plus the reversed tool faces; a cut on a sheet keeps the blank outline; a union lists both face sets.
- Result payloads are closed-form: TE10 phase for WR-90, a single-resonance impedance for the patch, `73 + j42.5 Ω` at the dipole centre frequency, a mismatched lossy line for the microstrip, an exponential SAR decay normalized to 10.8 W/kg per watt, and an emission curve with one resonance near 703 MHz against the deck's CISPR 32 Class B 3 m limits (the lower limit applies at a band edge).
- The dipole deck is single-frequency; the fixture sweeps 21 points over ±10 % around it so the Smith chart has a curve.
- Deck cylinders and fixture cylinders both give `center_*` at the base-face centre (CD-017); the generator copies the deck values unchanged.
- The PCB case replaces the deck's `line_ground_plane` and `line_strip` primitives by one `import_eda` node whose KiCad file holds the same two rectangles.
- Entries added only so every enum value reaches the inspectors, all inert: materials `pmc_symmetry`, `copper_sheet`, `muscle_debye_900`; boundaries with no assigned faces `h_plane_symmetry_unassigned`, `array_lattice_unassigned`, `ground_finite_conductivity_unassigned`, `mur_fallback_unassigned`; probes `e_center`, `core_field_box`, `h_under_patch`, `e_broadside_3m`.
- `ed25519_sig` values in `packages/list` are placeholders, not real signatures.
- The SAR case defines both the 1 g and the 10 g `sar_box` probes of the deck, but holds one `sar` payload (1 g), the one selected by `post.sar_averaging`. `results/load` has no mass parameter, so a 10 g payload needs a second run with `ieee_1528_10g`; the fixtures do not include one.
- Each completed run carries one non-fatal `error` event: an `OOM_RISK` memory warning whose numbers agree with `expected/validate.json`, or, for the dipole, an `UNSUPPORTED_FEATURE` note about the GPU setting.

## Side Effects

- Read-only at runtime. Tests must not write into this tree.
- Regenerate: `python\.venv\Scripts\python.exe tools/fixtures/generate_contract.py` from the repository root. It rewrites the six case directories, `rpc_transcript/`, `error_cases/`, `health.json`, and `manifest.json`, removes stale files it owns, and never touches this README.

## Verification

- Run: `python\.venv\Scripts\python.exe -m pytest tests\python\fixtures\test_contract.py --import-mode=importlib -q`.
- Drift check: `python\.venv\Scripts\python.exe tools/fixtures/generate_contract.py --check` exits 1 and prints `stale:`, `missing:`, or `unexpected:` lines.
- Coverage check: every normative UI surface in `plan/ui-context.md` §2 maps to fixture files or transcript methods (`SURFACE_COVERAGE` in the test).
- Transcript check: all 14 methods and 3 notifications appear; every request has a result or a typed error; all 16 error codes appear; the protocol codes −32601, −32602 and −32603 appear in `protocol_errors.jsonl` and nowhere else; every status of the `complete` event (`completed`, `failed`, `cancelled`, `oom_killed`) appears.
- Sample-order check: the field slice of every case is compared with its analytic field at positions taken from the header (`origin_m + i*u + j*v` ↔ index `i + nx*j`), and the WR-90 slice is checked as a half sine along `u` (CD-041).
