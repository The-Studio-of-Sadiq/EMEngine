/* eslint-disable */
/**
 * GENERATED FILE - DO NOT EDIT.
 * Source: python/emengine/schema/generated/json/*.schema.json (schema version 1.0.1)
 * Regenerate with: python -m emengine.schema.export && node scripts/codegen_ts.mjs
 */

import type {
  ErrorCode,
} from "./errors";
import type {
  SolverConfig,
} from "./models";

/**
 * Artifact creation notification event with run-relative path and optional digest.
 */
export interface ArtifactEvent {
  artifact_kind:
    | "mesh"
    | "mesh_preview"
    | "touchstone"
    | "sparam"
    | "radiation"
    | "field_slice"
    | "sar"
    | "emc"
    | "log"
    | "other";
  kind: "artifact";
  rel_path: string;
  run_id: string;
  schema_version?: "1.0.1";
  seq: number;
  sha256?: string | null;
  size_bytes?: number | null;
  timestamp: string;
}

/**
 * Terminal run completion status and resource summary event.
 */
export interface CompleteEvent {
  exit_code: number;
  kind: "complete";
  peak_rss_mb?: number | null;
  run_id: string;
  schema_version?: "1.0.1";
  seq: number;
  status: "completed" | "failed" | "cancelled" | "oom_killed";
  timestamp: string;
  wall_time_s: number;
}

/**
 * Structured error event carrying a frozen EMEngine error code.
 */
export interface ErrorEvent {
  code: ErrorCode;
  details?: {
    [k: string]: string | number | boolean | null;
  };
  entity_ids?: string[];
  fatal?: boolean;
  kind: "error";
  message: string;
  run_id: string;
  schema_version?: "1.0.1";
  seq: number;
  timestamp: string;
}

/**
 * Artifact expected to be produced by a runner shim in ``outputs/``.
 */
export interface ExpectedArtifact {
  kind:
    | "mesh"
    | "mesh_preview"
    | "touchstone"
    | "sparam"
    | "radiation"
    | "field_slice"
    | "sar"
    | "emc"
    | "log"
    | "other";
  rel_path: string;
  required?: boolean;
}

/**
 * Scalar solver or mesher telemetry metric event.
 */
export interface MetricEvent {
  kind: "metric";
  name: string;
  run_id: string;
  schema_version?: "1.0.1";
  seq: number;
  step?: number | null;
  timestamp: string;
  unit?: string;
  value: number;
}

export type RunEvent = StageEvent | MetricEvent | ArtifactEvent | CompleteEvent | ErrorEvent;

/**
 * Run-directory-relative paths passed to a runner shim in ``run_spec.json``.
 */
export interface RunPaths {
  events_file?: string;
  input_snapshot_dir?: string;
  metadata_file?: string;
  output_dir?: string;
  raw_log_file?: string;
}

/**
 * Self-contained execution specification written to ``runs/<run_id>/run_spec.json``.
 */
export interface RunSpec {
  engine: "emerge" | "openems" | "nec2c" | "palace_local" | "palace_ssh";
  expected_artifacts?: ExpectedArtifact[];
  paths?: RunPaths;
  run_id: string;
  runner: "emerge" | "openems" | "nec2c" | "palace" | "gmsh";
  schema_version?: "1.0.1";
  solver: SolverConfig;
}

/**
 * Execution lifecycle stage transition event.
 *
 * A repeated ``started`` for the same ``stage`` is a progress update, not a
 * second start. There is no ``failed`` status: a stage that has no
 * ``completed`` event before the terminal ``complete`` event did not finish
 * (CD-061).
 */
export interface StageEvent {
  kind: "stage";
  message?: string;
  progress?: number | null;
  run_id: string;
  schema_version?: "1.0.1";
  seq: number;
  stage: string;
  status: "started" | "completed";
  timestamp: string;
}
