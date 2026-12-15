/* eslint-disable */
/**
 * GENERATED FILE - DO NOT EDIT.
 * Source: python/emengine/schema/generated/json/*.schema.json (schema version 1.0.1)
 * Regenerate with: python -m emengine.schema.export && node scripts/codegen_ts.mjs
 */

import type {
  Diagnostic,
  ErrorCode,
} from "./errors";
import type {
  BoundingBoxSI,
  ExcitationBoundarySetup,
  GeometryDAG,
  MaterialLibrary,
  PackageManifest,
  ParameterTable,
  PortSpec,
  PostProcessConfig,
  ProjectManifest,
  RunMetadata,
  SolverConfig,
  StackupSpec,
  TopologicalRef,
} from "./models";

/**
 * Parameters for ``emengine/eda/import``.
 */
export interface EdaImportParams {
  file_path: string;
  format: "kicad_pcb" | "gdsii";
  project_dir: string;
  stackup_preset?: string | null;
}

/**
 * Response payload for ``emengine/eda/import``.
 */
export interface EdaImportResult {
  candidate_ports: PortSpec[];
  geometry_node_id: string;
  imported_layers: string[];
  stackup_path: string;
}

/**
 * EMC radiated emission spectrum payload returned for ``query='emc'``.
 */
export interface EmcPayload {
  e_field_dbuv_m: number[];
  /**
   * @minItems 1
   */
  freqs_hz: [number, ...number[]];
  limit_dbuv_m: number[];
  limit_mask_id: string;
  min_margin_db: number;
  worst_freq_hz: number;
}

/**
 * 2D field slice descriptor returned for ``query='field_slice'``.
 *
 * ``u_axis_m`` and ``v_axis_m`` are per-sample step vectors in metres:
 * sample ``(i, j)`` sits at ``origin_m + i*u_axis_m + j*v_axis_m`` and is
 * stored at index ``i + nx*j`` of the little-endian float32 file (CD-041).
 */
export interface FieldSlicePayload {
  data_f32_path: string;
  freq_hz: number;
  max_val: number;
  min_val: number;
  nx: number;
  ny: number;
  /**
   * @minItems 3
   * @maxItems 3
   */
  origin_m: [number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  u_axis_m: [number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  v_axis_m: [number, number, number];
}

/**
 * Parameters for ``emengine/geometry/build``.
 */
export interface GeometryBuildParams {
  changed_node_ids?: string[] | null;
  project_dir: string;
}

/**
 * Response payload for ``emengine/geometry/build``.
 */
export interface GeometryBuildResult {
  bbox_si: BoundingBoxSI;
  build_ms: number;
  face_map: {
    [k: string]: TopologicalRef;
  };
  mesh_binary_path: string;
}

/**
 * Parameters for ``emengine/geometry/updated`` notification.
 */
export interface GeometryUpdatedParams {
  bbox_si: BoundingBoxSI;
  face_map: {
    [k: string]: TopologicalRef;
  };
  mesh_binary_path: string;
  project_dir: string;
}

/**
 * Parameters for ``emengine/health`` (empty object).
 */
export interface HealthParams {}

/**
 * Response payload for ``emengine/health``.
 *
 * ``schema_version`` is the wire version the kernel speaks (CD-054); the
 * client compares it with its own generated ``SCHEMA_VERSION`` in the startup
 * handshake. It is required: a kernel must state its version. There is no
 * negotiation in 1.0.1: a document or payload that states another
 * ``schema_version`` is refused as ``SCHEMA_INVALID`` at the pointer of that
 * member, so a client tells a version mismatch from corrupt data by the
 * pointer ``/schema_version``. ``runtimes``
 * has no Palace flag; a client must not gate ``palace_local``/``palace_ssh``
 * on this response (CD-061).
 */
export interface HealthResult {
  python_version: string;
  runtimes: HealthRuntimes;
  schema_version: "1.0.1";
}

/**
 * Availability flags for the isolated kernel and solver runtimes.
 */
export interface HealthRuntimes {
  build123d: boolean;
  emerge: boolean;
  gmsh: boolean;
  kernel: boolean;
  nec2c: boolean;
  openems: boolean;
}

/**
 * Frozen JSON-RPC 2.0 error object constrained to the 21 allowed codes.
 *
 * Which protocol code answers which condition is ``PROTOCOL_ERROR_CONDITIONS``
 * (CD-060). No other code and no other ``data`` shape leaves the kernel. A
 * protocol code concerns no project file, so its ``data.diagnostics`` is empty
 * (CD-060 (c); enforced in Pydantic only).
 */
export interface JsonRpcError {
  code: ErrorCode | ProtocolErrorCode;
  data?: JsonRpcErrorData | null;
  message: string;
}

/**
 * Optional structured error data carrying EMEngine diagnostics.
 */
export interface JsonRpcErrorData {
  diagnostics?: Diagnostic[];
}

/**
 * JSON-RPC 2.0 error response envelope.
 *
 * ``jsonrpc`` has no default: JSON-RPC 2.0 requires the member, so it is
 * required in Pydantic, the JSON Schema and TypeScript (CD-043).
 */
export interface JsonRpcErrorResponse {
  error: JsonRpcError;
  id: number | string | null;
  jsonrpc: "2.0";
}

/**
 * Parameters for ``emengine/mesh/preview``.
 */
export interface MeshPreviewParams {
  project_dir: string;
  solver_engine: "emerge" | "openems" | "nec2c" | "palace_local" | "palace_ssh";
}

/**
 * Response payload for ``emengine/mesh/preview``.
 */
export interface MeshPreviewResult {
  cell_count: number;
  est_ram_mb: number;
  min_quality: number;
  preview_mesh_path: string;
}

/**
 * Parameters for ``emengine/module/save``.
 *
 * ``expected_etag`` null means "do not check". ``ABSENT_ETAG`` means "write
 * only if the module file does not exist yet" (CD-054). A mismatch answers
 * the error ``WRITE_CONFLICT``; the error carries no etag, so the client
 * calls ``project/load`` again to read the current ones.
 */
export interface ModuleSaveParams {
  expected_etag?: string | null;
  module: "parameters" | "geometry" | "stackup" | "materials" | "setup" | "solver" | "post";
  payload: {
    [k: string]: unknown;
  };
  project_dir: string;
}

/**
 * Response payload for ``emengine/module/save``.
 *
 * ``etag`` is the etag of the module file after the call: the new file when
 * ``saved`` is true, the unchanged file on disk when it is false, and
 * ``ABSENT_ETAG`` when it is false and no file exists (CD-037, CD-054).
 * ``saved`` false carries at least one diagnostic of severity ``error``
 * saying why (CD-060).
 */
export interface ModuleSaveResult {
  diagnostics: Diagnostic[];
  etag: string;
  saved: boolean;
}

/**
 * Parameters for ``emengine/packages/install``.
 */
export interface PackagesInstallParams {
  package_id: string;
  target_project_dir?: string | null;
  version: string;
}

/**
 * Response payload for ``emengine/packages/install``.
 */
export interface PackagesInstallResult {
  installed_path: string;
  verified_ed25519: boolean;
  verified_sha256: boolean;
}

/**
 * Parameters for ``emengine/packages/list``.
 */
export interface PackagesListParams {
  domain?: ("rf_3d" | "pcb_rfic" | "bio_sar" | "emc_emi") | null;
  filter?: string | null;
}

/**
 * Response payload for ``emengine/packages/list``.
 */
export interface PackagesListResult {
  packages: PackageManifest[];
}

/**
 * Parameters for ``emengine/project/create``.
 */
export interface ProjectCreateParams {
  domain_profile: "rf_3d" | "pcb_rfic" | "bio_sar" | "emc_emi";
  name: string;
  target_dir: string;
  template_id?: string | null;
}

/**
 * Response payload for ``emengine/project/create``.
 */
export interface ProjectCreateResult {
  manifest: ProjectManifest;
  project_file: string;
}

/**
 * Parameters for ``emengine/project/diagnostics`` notification.
 *
 * ``diagnostics`` is the complete current set for the project: it replaces
 * every diagnostic the client holds for ``project_dir``, and an empty list
 * clears them (CD-060).
 */
export interface ProjectDiagnosticsParams {
  diagnostics: Diagnostic[];
  project_dir: string;
}

/**
 * Parameters for ``emengine/project/load``.
 */
export interface ProjectLoadParams {
  project_dir: string;
}

/**
 * Response payload for ``emengine/project/load``.
 *
 * ``etags`` holds the etag (SHA-256 of the file bytes on disk) of every module
 * file that was loaded: one entry per module that is present, so ``stackup``
 * has an entry exactly when ``stackup`` is not null (CD-054). A client sends
 * the value back as ``module/save.expected_etag`` to guard its first save.
 */
export interface ProjectLoadResult {
  etags: {
    [k: string]: string;
  };
  geometry: GeometryDAG;
  manifest: ProjectManifest;
  materials: MaterialLibrary;
  parameters: ParameterTable;
  post: PostProcessConfig;
  setup: ExcitationBoundarySetup;
  solver: SolverConfig;
  stackup?: StackupSpec | null;
}

/**
 * Parameters for ``emengine/project/validate``.
 */
export interface ProjectValidateParams {
  project_dir: string;
}

/**
 * Response payload for ``emengine/project/validate``.
 *
 * A problem in the content of the project is a result, not a JSON-RPC
 * error: ``valid`` false carries at least one diagnostic of severity
 * ``error``, and ``valid`` true carries none of that severity (CD-037,
 * CD-060).
 */
export interface ProjectValidateResult {
  diagnostics: Diagnostic[];
  estimated_ram_mb: number;
  valid: boolean;
  warnings: string[];
}

/**
 * Standard JSON-RPC 2.0 protocol error codes.
 */
export type ProtocolErrorCode = -32700 | -32600 | -32601 | -32602 | -32603;

/**
 * 3D far-field radiation pattern payload returned for ``query='radiation'``.
 *
 * Every ``gain_dbi`` sample is finite. A direction whose gain is zero or
 * below what the producer resolves is stored at the producer's floor, a
 * value not above ``-40`` dBi. The floor value itself is not fixed in 1.0.1,
 * so a null depth read from stored samples is a lower bound whenever the
 * minimum is ``-40`` dBi or less, and a client clamps its own colour scale
 * (CD-065).
 */
export interface RadiationPayload {
  efficiency: number;
  freq_hz: number;
  gain_dbi: number[][];
  peak_gain_dbi: number;
  /**
   * @minItems 1
   */
  phi_rad: [number, ...number[]];
  /**
   * @minItems 1
   */
  theta_rad: [number, ...number[]];
}

/**
 * Parameters for ``emengine/results/load``.
 *
 * ``component`` is a free non-empty string in 1.0.1. The one name with a
 * defined meaning is ``e_mag``: the magnitude of the electric field in V/m.
 * Mock, panels and kernel support it; other names are deferred (CD-064).
 */
export interface ResultsLoadParams {
  component?: string | null;
  freq_hz?: number | null;
  offset_si?: number | null;
  plane?: ("xy" | "yz" | "xz") | null;
  project_dir: string;
  query: "sparam" | "radiation" | "field_slice" | "sar" | "emc";
  run_id: string;
}

export type ResultsPayload =
  SparamPayload | RadiationPayload | FieldSlicePayload | SarPayload | EmcPayload;

/**
 * Parameters for ``emengine/runs/list``.
 */
export interface RunsListParams {
  project_dir: string;
}

/**
 * Response payload for ``emengine/runs/list``.
 *
 * Lists finished runs only: a run appears once its ``metadata.json`` exists.
 * A run that is still active, or whose directory has no ``metadata.json``,
 * is omitted (CD-061).
 */
export interface RunsListResult {
  runs: RunMetadata[];
}

/**
 * Spatial-average SAR volume payload returned for ``query='sar'``.
 */
export interface SarPayload {
  bbox_si: BoundingBoxSI;
  /**
   * @minItems 3
   * @maxItems 3
   */
  dims: [number, number, number];
  mass_g: 1 | 10;
  /**
   * @minItems 3
   * @maxItems 3
   */
  peak_location_m: [number, number, number];
  peak_w_kg: number;
  volume_f32_path: string;
}

/**
 * Parameters for ``emengine/solve/cancel``.
 */
export interface SolveCancelParams {
  run_id: string;
}

/**
 * Response payload for ``emengine/solve/cancel``.
 *
 * ``cancelled`` true: a running run was signalled; its stream ends with a
 * fatal ``SOLVER_CANCELLED`` error event and a ``complete`` event of status
 * ``cancelled``. False: nothing was running under that ``run_id`` (unknown
 * id, or the run had already ended); this is not an error (CD-060).
 */
export interface SolveCancelResult {
  cancelled: boolean;
}

/**
 * Parameters for ``emengine/solve/start``.
 */
export interface SolveStartParams {
  override_solver?: ("emerge" | "openems" | "nec2c" | "palace_local" | "palace_ssh") | null;
  project_dir: string;
}

/**
 * Response payload for ``emengine/solve/start``.
 */
export interface SolveStartResult {
  log_path: string;
  pid: number;
  run_id: string;
  snapshot_dir: string;
}

/**
 * S-parameter frequency sweep payload returned for ``query='sparam'``.
 */
export interface SparamPayload {
  /**
   * @minItems 1
   */
  freqs_hz: [number, ...number[]];
  n_ports: number;
  s_im: number[][][];
  s_re: number[][][];
  z0_ohm: number[];
}

export const PROTOCOL_ERROR_CODES = {
  INVALID_REQUEST: -32600,
  METHOD_NOT_FOUND: -32601,
  INVALID_PARAMS: -32602,
  INTERNAL_ERROR: -32603,
  PARSE_ERROR: -32700,
} as const;

export type ProtocolErrorCodeName = keyof typeof PROTOCOL_ERROR_CODES;
