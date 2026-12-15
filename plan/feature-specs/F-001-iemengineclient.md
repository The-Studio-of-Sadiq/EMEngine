# F-001 — `IEMEngineClient` Boundary and Client Implementations

- **Status:** Draft
- **Owner:** UI lead
- **Stage:** 1R / 2 / 3
- **Sources:** `docs/EMEngine_Master_Plan.docx` §3, §8; `plan/architecture.md` §11; `plan/ui-context.md` §4

## Problem

The workbench must be buildable before the Python kernel exists, then switch to the real kernel without rewriting panels. Without a single client interface and a behavioral contract shared by both implementations, Stage 2 and Stage 3 cannot be independent.

## Goals / Non-goals

- One TypeScript interface used by every UI surface.
- A mock implementation backed by fixtures and an RPC implementation over JSON-RPC.
- Both pass the same conformance suite.
- Non-goal: defining physics behavior; the client only transports and validates.

## Published Interface

```ts
export interface IEMEngineClient {
  health(): Promise<HealthResult>;
  createProject(req: ProjectCreateRequest): Promise<ProjectCreateResult>;
  loadProject(req: { project_dir: string }): Promise<ProjectLoadResult>;
  saveModule(req: ModuleSaveRequest): Promise<ModuleSaveResult>;
  validateProject(req: { project_dir: string }): Promise<ValidationResult>;
  buildGeometry(req: { project_dir: string; changed_node_ids?: string[] }): Promise<GeometryBuildResult>;
  previewMesh(req: { project_dir: string; solver_engine: SolverEngine }): Promise<MeshPreviewResult>;
  importEda(req: EdaImportRequest): Promise<EdaImportResult>;
  startSolve(req: { project_dir: string; override_solver?: SolverEngine }): Promise<SolveStartResult>;
  cancelSolve(req: { run_id: string }): Promise<{ cancelled: boolean }>;
  listRuns(req: { project_dir: string }): Promise<{ runs: RunMetadata[] }>;
  loadResults(req: ResultsQuery): Promise<ResultsPayload>;
  listPackages(req?: { filter?: string; domain?: string }): Promise<{ packages: PackageManifest[] }>;
  installPackage(req: { package_id: string; version: string; target_project_dir?: string }): Promise<PackageInstallResult>;
  onSolveEvent(listener: (event: SolveEvent) => void): Disposable;
  onDiagnostics(listener: (event: { project_dir: string; diagnostics: Diagnostic[] }) => void): Disposable;
  onGeometryUpdated(listener: (event: GeometryUpdatedEvent) => void): Disposable;
}

export interface EmEngineError { code: ErrorCode; diagnostic: Diagnostic; }
```

Requests, results, `Diagnostic`, `ErrorCode`, and payloads come from generated wire types. The mock and RPC clients must satisfy this exact signature; method names are not re-invented at implementation time.

## Requirements

1. `IEMEngineClient` covers all 14 RPC methods and 3 notifications from `docs/EMEngine_Master_Plan.docx` §6.1–§6.2.
2. Requests and responses use generated wire types derived from `schema/wire.py`.
3. `MockEMEngineClient` resolves requests from `fixtures/contract/rpc_transcript/`; no child process, socket, or network.
4. `RpcEMEngineClient` speaks LSP-framed JSON-RPC over stdio.
5. DI registration selects the implementation. The Stage 3 swap changes registration only.
6. Error payloads use the frozen `Diagnostic` and error-code shapes.
7. A conformance suite runs both implementations against the same transcript corpus and diffs payloads structurally.

## Contracts Touched

- `vscode/src/vs/workbench/contrib/emengine/common/emengineClient.ts`
- Generated wire types under `.../common/generated/`
- `fixtures/contract/rpc_transcript/`
- Stage 1R wire models (`schema/wire.py`)

## Acceptance Criteria

- UI compiles with `emengine.useMockBackend=true` and no Python runtime.
- Zero calls spawn a process or open a socket in mock mode.
- Conformance suite passes for both clients with zero structural diffs on the transcript corpus.
- Stage 3 flip produces zero changes under `contrib/emengine/` except DI registration; enforced by a file-allowlist check.
- Every error code the UI renders has a fixture and a test.

## Open Questions

- Whether the mock supports latency/error injection beyond transcript replay.
- Whether the conformance suite lives in TypeScript only or mirrors Python shapes.
