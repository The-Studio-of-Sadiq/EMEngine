# F-008 — JSON Module Editor and External-Edit Flow

- **Status:** Draft
- **Owner:** UI lead
- **Stage:** 2
- **Sources:** `docs/EMEngine_Master_Plan.docx` §1, §7; `plan/architecture.md` §10; `plan/ui-context.md` §2–§3

## Problem

The product thesis says every GUI action mutates human-readable JSON and advanced users can inspect or edit it directly. Without a native module editor and an external-edit path, the only authoring surface is the inspector, and the AI/advanced-mode claim is not delivered.

## Goals / Non-goals

- Native editor for the seven module files with schema-aware diagnostics.
- External edits trigger validation and a debounced geometry rebuild.
- Non-goal: a general-purpose code editor or a second persistence path.

## Requirements

1. Module editor opens `parameters.json`, `geometry.json`, `stackup.json`, `materials.json`, `setup.json`, `solver.json`, and `post.json` in a native workbench editor.
2. Diagnostics use `Diagnostic` (`json_pointer` maps to an RFC 6901 path) and render inline.
3. Saving through the editor dispatches `emengine/module/save`; external edits dispatch `emengine/project/validate`, then debounced `emengine/geometry/build` after 500 ms.
4. Invalid JSON never reaches the kernel; the previous valid document remains on disk.
5. Mock mode emits `emengine/project/diagnostics` and `emengine/geometry/updated` from contract fixtures.
6. Edits respect `expected_etag`; a conflict shows `WRITE_CONFLICT` (`-32016`) and offers reload/diff.

## Contracts Touched

- `vscode/src/vs/workbench/contrib/emengine/browser/moduleEditor.ts`
- `vscode/src/vs/workbench/contrib/emengine/common/editCoordinator.ts`
- `fixtures/contract/rpc_transcript/`

## Acceptance Criteria

- Each of the seven modules opens, edits, saves, and validates in mock mode.
- A raw external edit produces a validation pass and exactly one debounced build.
- Invalid JSON and a stale etag both surface typed diagnostics without data loss.
- No editor writes project JSON directly; all writes go through `IEMEngineClient`.

## Open Questions

- Whether the debounce interval is user-configurable.
- Whether a side-by-side 3D preview is in scope for v1.0.
