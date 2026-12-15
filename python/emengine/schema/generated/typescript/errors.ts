/* eslint-disable */
/**
 * GENERATED FILE - DO NOT EDIT.
 * Source: python/emengine/schema/generated/json/*.schema.json (schema version 1.0.1)
 * Regenerate with: python -m emengine.schema.export && node scripts/codegen_ts.mjs
 */

/**
 * Frozen structured validation or runtime diagnostic payload.
 *
 * A diagnostic always names a file of the project the request addressed
 * (CD-060). A failure that concerns no such file (a request without a
 * project, a protocol error, a missing host tool, a package whose signature
 * does not verify) is reported with an empty ``diagnostics`` list and the
 * text in the error ``message``. A failure of a run as a whole names the
 * module that configured it (``solver.json``) with pointer ``""``.
 */
export interface Diagnostic {
  code: ErrorCode;
  file_rel_path: string;
  json_pointer: string;
  message: string;
  node_id?: string | null;
  quick_fix?: QuickFix | null;
  severity: "error" | "warning" | "info";
}

/**
 * Frozen JSON-RPC error codes (-32001..-32016) for EMEngine.
 */
export type ErrorCode =
  | -32001
  | -32002
  | -32003
  | -32004
  | -32005
  | -32006
  | -32007
  | -32008
  | -32009
  | -32010
  | -32011
  | -32012
  | -32013
  | -32014
  | -32015
  | -32016;

/**
 * Machine-identifiable quick-fix action attached to a diagnostic.
 */
export interface QuickFix {
  id: string;
  title: string;
}

export const ERROR_CODES = {
  SCHEMA_INVALID: -32001,
  PARAM_SYNTAX: -32002,
  PARAM_CYCLE: -32003,
  TOPO_REF_UNRESOLVED: -32004,
  UNSUPPORTED_FEATURE: -32005,
  CAD_BUILD_FAILED: -32006,
  MESH_FAILED: -32007,
  OOM_RISK: -32008,
  PROCESS_KILLED_OOM: -32009,
  PROCESS_CRASHED: -32010,
  SOLVER_NOT_FOUND: -32011,
  SOLVER_DIVERGED: -32012,
  SOLVER_CANCELLED: -32013,
  SSH_CONNECTION_FAILED: -32014,
  PKG_SIGNATURE_INVALID: -32015,
  WRITE_CONFLICT: -32016,
} as const;

export type ErrorCodeName = keyof typeof ERROR_CODES;
