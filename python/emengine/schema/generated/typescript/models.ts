/* eslint-disable */
/**
 * GENERATED FILE - DO NOT EDIT.
 * Source: python/emengine/schema/generated/json/*.schema.json (schema version 1.0.1)
 * Regenerate with: python -m emengine.schema.export && node scripts/codegen_ts.mjs
 */

/**
 * Boolean CSG operation combining target and tool geometry nodes.
 */
export interface BooleanNode {
  id: string;
  kind: "boolean";
  material_id?: string | null;
  name: string;
  operation: "union" | "cut" | "intersect";
  priority?: number;
  target_id: string;
  tool_ids: string[];
  visible?: boolean;
}

/**
 * Boundary condition specification assigned to topological faces.
 *
 * ``impedance`` and ``periodic`` carry no data in 1.0.1 (no surface impedance,
 * no paired faces or phase shift). They are deferred (CD-050): a boundary of
 * either kind with at least one assigned face is ``UNSUPPORTED_FEATURE`` in
 * ``project/validate``; one with no assigned face has no effect.
 */
export interface BoundarySpec {
  assigned_faces?: TopologicalRef[];
  id: string;
  kind: "pml" | "mur_abc" | "pec" | "pmc" | "impedance" | "periodic";
  name: string;
  pml_layers?: number;
}

/**
 * Axis-aligned 3D bounding box in SI metres (``min_m <= max_m`` on every axis).
 */
export interface BoundingBoxSI {
  /**
   * @minItems 3
   * @maxItems 3
   */
  max_m: [number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  min_m: [number, number, number];
}

/**
 * Root container for ``03_Boundaries_Ports/setup.json``.
 */
export interface ExcitationBoundarySetup {
  boundaries?: BoundarySpec[];
  ports?: PortSpec[];
  probes?: ProbeSpec[];
  schema_version?: "1.0.1";
}

/**
 * Root container for ``01_Geometry/geometry.json``.
 */
export interface GeometryDAG {
  nodes?: (
    PrimitiveNode | BooleanNode | TransformNode | ImportCadNode | ImportEdaNode | VoxelPhantomNode
  )[];
  schema_version?: "1.0.1";
}

/**
 * External 3D CAD file import node (STEP, IGES, STL).
 */
export interface ImportCadNode {
  file_rel_path: string;
  format: "step" | "iges" | "stl";
  id: string;
  kind: "import_cad";
  material_id?: string | null;
  name: string;
  priority?: number;
  scale_to_m?: number;
  visible?: boolean;
}

/**
 * 2.5D layered EDA board or layout import node (KiCad, GDSII).
 */
export interface ImportEdaNode {
  conductors_as_sheets?: boolean;
  file_rel_path: string;
  format: "kicad_pcb" | "gdsii";
  id: string;
  kind: "import_eda";
  material_id?: string | null;
  name: string;
  priority?: number;
  sheet_thickness_override_m?: number | null;
  stackup_ref?: string | null;
  visible?: boolean;
}

/**
 * Root container for ``02_Materials/materials.json``.
 */
export interface MaterialLibrary {
  materials?: MaterialSpec[];
  schema_version?: "1.0.1";
}

/**
 * Electromagnetic and thermal material definition in SI units.
 *
 * Meaning of the shared fields per ``kind`` (CD-031, CD-051):
 * - ``dispersive_debye`` / ``dispersive_cole_cole``: ``eps_r`` is the
 *   high-frequency limit (eps_infinity) and ``sigma_s_m`` the static ionic
 *   conductivity; ``eps(w) = eps_r + sum(delta_eps / (1 + (j w tau_s)^(1 - alpha)))
 *   - j sigma_s_m / (w eps0)``.
 * - ``sheet_impedance``: ``sigma_s_m`` is the bulk conductivity of the sheet
 *   metal; the sheet resistance is ``1 / (sigma_s_m * t)`` with the thickness
 *   ``t`` taken from ``ImportEdaNode.sheet_thickness_override_m`` or, when
 *   that is null, from the stackup conductor layer the sheet belongs to; a
 *   sheet with no thickness from either source is ``UNSUPPORTED_FEATURE``
 *   in ``project/validate``.
 * - A frequency table for dispersion (master plan 4.1, emerge) has no field
 *   in 1.0.1; it is deferred (CD-051).
 */
export interface MaterialSpec {
  density_kg_m3?: number | null;
  dispersive_poles?: PoleSpec[];
  eps_r?: number;
  id: string;
  kind:
    "pec" | "pmc" | "isotropic" | "dispersive_debye" | "dispersive_cole_cole" | "sheet_impedance";
  mu_r?: number;
  name: string;
  sigma_s_m?: number;
  tan_d?: number;
}

/**
 * Signed package metadata for the EMEngine package index.
 */
export interface PackageManifest {
  author: string;
  description: string;
  ed25519_sig: string;
  kind: "parametric_model" | "material_library" | "pdk_stackup" | "benchmark_case";
  name: string;
  package_id: string;
  sha256: string;
  version: string;
}

/**
 * Single parametric variable definition and its evaluated SI value.
 *
 * ``name`` and ``expression`` are free strings in the schema on purpose: the
 * CD-026 name and length rules are checked by the expression evaluator and
 * reported as ``PARAM_SYNTAX`` diagnostics, not as ``SCHEMA_INVALID`` (CD-057).
 * ``evaluated_si`` is the value of ``expression`` rounded to 12 decimals
 * (CD-059). ``display_unit`` is a display label; ``""`` means dimensionless.
 */
export interface ParameterEntry {
  description?: string;
  display_unit: string;
  evaluated_si: number;
  expression: string;
  id: string;
  name: string;
}

/**
 * Root container for ``01_Geometry/parameters.json``.
 */
export interface ParameterTable {
  parameters?: ParameterEntry[];
  schema_version?: "1.0.1";
}

/**
 * Single Debye or Cole-Cole dispersive relaxation pole.
 */
export interface PoleSpec {
  alpha?: number;
  delta_eps: number;
  tau_s: number;
}

/**
 * Electromagnetic excitation port or plane-wave source.
 *
 * A ``plane_wave`` is described by ``incidence_direction_si`` (direction of
 * travel) and ``polarization_si`` (direction of the electric field), both
 * required for that kind (CD-006). Its ``target`` is still required by the
 * frozen model and names a face of the outer domain node (the air box); no
 * other data is taken from it, and ``z0_target_ohm`` and ``mode_count`` are
 * not used (CD-052).
 */
export interface PortSpec {
  id: string;
  incidence_direction_si?: [number, number, number] | null;
  kind: "waveport" | "lumped_port" | "voltage_gap_wire" | "plane_wave";
  mode_count?: number;
  name: string;
  phase_deg?: number;
  polarization_si?: [number, number, number] | null;
  target: TopologicalRef;
  voltage_v?: number;
  z0_target_ohm?: number;
}

/**
 * Root container for ``05_PostProcessing/post.json``.
 */
export interface PostProcessConfig {
  emc_limit_mask?: ("cispr32_class_a" | "cispr32_class_b" | "fcc_part15_class_b") | null;
  measurement_distance_m?: number;
  nf2ff_3d_pattern?: boolean;
  sar_averaging?: ("ieee_1528_1g" | "ieee_1528_10g") | null;
  schema_version?: "1.0.1";
  smith_chart?: boolean;
  touchstone_export?: boolean;
}

/**
 * Parametric 3D geometry primitive in SI metres.
 *
 * Coordinate conventions:
 * - ``box`` is centred on ``center_*`` (omitted ``center_*`` means ``0.0``).
 * - ``cylinder`` and ``cone`` have their axis along ``+Z`` with ``center_*``
 *   at the centre of the base face (omitted ``center_*`` means ``0.0``).
 * - ``sphere`` is centred on ``center_*`` (omitted ``center_*`` means ``0.0``).
 * - ``polygon_extrude`` defines vertices ``x<i>_m``, ``y<i>_m`` in the XY
 *   plane at ``z_base_m`` (default ``0.0``), extruded along ``+Z`` by ``height_m``.
 */
export interface PrimitiveNode {
  id: string;
  kind: "primitive";
  material_id?: string | null;
  name: string;
  params: {
    [k: string]: number | string;
  };
  primitive_type: "box" | "cylinder" | "cone" | "sphere" | "wire_segment" | "polygon_extrude";
  priority?: number;
  visible?: boolean;
}

/**
 * Field, radiation, or SAR probe specification.
 *
 * A point kind (``e_field_point``, ``h_field_point``) needs ``position_si``;
 * a box kind (``field_box_3d``, ``nf2ff_box``, ``sar_box``) needs ``bbox_si``
 * (CD-052). ``sar_mass_g`` null on a ``sar_box`` means the averaging mass of
 * ``post.sar_averaging`` applies.
 */
export interface ProbeSpec {
  bbox_si?: BoundingBoxSI | null;
  id: string;
  kind: "e_field_point" | "h_field_point" | "field_box_3d" | "nf2ff_box" | "sar_box";
  name: string;
  position_si?: [number, number, number] | null;
  sar_mass_g?: (1 | 10) | null;
}

/**
 * Root manifest stored in ``<project_name>.emengine``.
 */
export interface ProjectManifest {
  active_solver: "emerge" | "openems" | "nec2c" | "palace_local" | "palace_ssh";
  created_at: string;
  domain_profile: "rf_3d" | "pcb_rfic" | "bio_sar" | "emc_emi";
  name: string;
  project_id: string;
  schema_version?: "1.0.1";
  units_display?: UnitsDisplayConfig;
}

/**
 * Provenance and execution summary stored in ``runs/<run_id>/metadata.json``.
 *
 * Written once, when the run ends, so only finished runs have one (CD-061).
 * ``solver_engine`` is the resolved engine of the run, the same value as
 * ``RunSpec.engine``. ``wall_time_s`` and ``peak_rss_mb`` have the bounds of
 * the terminal ``complete`` event; ``peak_rss_mb`` is required and is ``null``
 * when the kernel could not measure it (CD-057). The file carries no error
 * code: the code of a failed run is the code of its last fatal ``error``
 * event in ``progress.jsonl`` (CD-061).
 */
export interface RunMetadata {
  exit_code: number;
  mesh_settings_hash?: string | null;
  peak_rss_mb: number | null;
  platform: string;
  run_id: string;
  schema_version?: "1.0.1";
  solver_engine: "emerge" | "openems" | "nec2c" | "palace_local" | "palace_ssh";
  solver_version: string;
  status: "completed" | "failed" | "cancelled" | "oom_killed";
  timestamp: string;
  wall_time_s: number;
}

/**
 * Root container for ``04_Mesh_Solver/solver.json``.
 *
 * Which ``analysis_type`` an ``engine`` supports is ``CAPABILITY_MATRIX``
 * (CD-053). ``eigenmode`` has no mode-count setting and no ``results/load``
 * payload in 1.0.1; both are deferred (CD-053).
 */
export interface SolverConfig {
  adaptive_sweep?: boolean;
  analysis_type: "driven_frequency" | "eigenmode" | "time_domain_broadband";
  engine: "emerge" | "openems" | "nec2c" | "palace_local" | "palace_ssh";
  f_points: number;
  f_start_hz: number;
  f_stop_hz: number;
  hardware?: {
    [k: string]: number | string | null;
  };
  mesh_settings?: {
    [k: string]: number | string | boolean;
  };
  schema_version?: "1.0.1";
}

/**
 * Single physical layer in a multilayer PCB/RFIC stackup.
 */
export interface StackupLayer {
  id: string;
  kind: "conductor" | "dielectric" | "via_drill";
  material_id: string;
  name: string;
  source_layer_name?: string | null;
  thickness_m: number;
  z_bottom_m: number;
}

/**
 * Root container for ``01_Geometry/stackup.json``.
 */
export interface StackupSpec {
  layers: StackupLayer[];
  schema_version?: "1.0.1";
}

/**
 * Persistent reference to a topological entity on a geometry node.
 */
export interface TopologicalRef {
  area_si: number;
  /**
   * @minItems 3
   * @maxItems 3
   */
  centroid_si: [number, number, number];
  node_id: string;
  /**
   * @minItems 3
   * @maxItems 3
   */
  normal_si: [number, number, number];
  selector_kind: "semantic_tag" | "geometric_signature";
  semantic_tag?: string | null;
}

/**
 * Geometric transformation or linear array applied to a target node.
 *
 * Conventions (CD-048, CD-049):
 * - ``translate`` moves the target by ``translation_m``.
 * - ``rotate`` turns the target about the line through the world origin
 *   ``(0, 0, 0)`` along ``rotation_axis`` (any non-zero length), by the
 *   right-hand rule. ``rotation_angle_deg`` is in degrees whether it is a
 *   number or an expression: the number an expression evaluates to is taken
 *   as degrees with no conversion, so a unit suffix is rejected in it (the
 *   language turns ``90deg`` into radians) and a referenced parameter that
 *   holds radians must be written ``theta*180/pi``.
 * - ``linear_array`` is the union of ``array_count`` instances; instance
 *   ``k`` (``0 .. array_count-1``) is the target moved by ``k * array_spacing_m``.
 * - ``mirror`` has no plane data in 1.0.1; ``project/validate`` answers
 *   ``UNSUPPORTED_FEATURE`` for it until the plane is defined.
 */
export interface TransformNode {
  array_count?: number | null;
  array_spacing_m?: [number | string, number | string, number | string] | null;
  id: string;
  kind: "transform";
  material_id?: string | null;
  name: string;
  priority?: number;
  rotation_angle_deg?: number | string | null;
  rotation_axis?: [number, number, number] | null;
  target_id: string;
  transform_type: "translate" | "rotate" | "mirror" | "linear_array";
  translation_m?: [number | string, number | string, number | string] | null;
  visible?: boolean;
}

/**
 * Display unit preferences for UI presentation only.
 */
export interface UnitsDisplayConfig {
  angle?: "rad" | "deg";
  frequency?: "Hz" | "kHz" | "MHz" | "GHz";
  length?: "m" | "cm" | "mm" | "um" | "mil" | "in";
}

/**
 * 3D voxelized bio-electromagnetic phantom import node.
 */
export interface VoxelPhantomNode {
  file_rel_path: string;
  format: "nifti" | "hdf5" | "raw";
  id: string;
  kind: "voxel_phantom";
  material_id?: string | null;
  name: string;
  priority?: number;
  tissue_material_map: {
    [k: string]: string;
  };
  visible?: boolean;
  /**
   * @minItems 3
   * @maxItems 3
   */
  voxel_pitch_m: [number, number, number];
}
