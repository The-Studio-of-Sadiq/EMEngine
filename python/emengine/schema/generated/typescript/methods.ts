/* eslint-disable */
/**
 * GENERATED FILE - DO NOT EDIT.
 * Source: python/emengine/schema/generated/json/*.schema.json (schema version 1.0.1)
 * Regenerate with: python -m emengine.schema.export && node scripts/codegen_ts.mjs
 */

import type {
  ExcitationBoundarySetup,
  GeometryDAG,
  MaterialLibrary,
  ParameterTable,
  PostProcessConfig,
  ProjectManifest,
  SolverConfig,
  StackupSpec,
} from "./models";
import type {
  ArtifactEvent,
  RunEvent,
  RunSpec,
} from "./run_contract";
import type {
  EdaImportParams,
  EdaImportResult,
  EmcPayload,
  FieldSlicePayload,
  GeometryBuildParams,
  GeometryBuildResult,
  GeometryUpdatedParams,
  HealthParams,
  HealthResult,
  MeshPreviewParams,
  MeshPreviewResult,
  ModuleSaveParams,
  ModuleSaveResult,
  PackagesInstallParams,
  PackagesInstallResult,
  PackagesListParams,
  PackagesListResult,
  ProjectCreateParams,
  ProjectCreateResult,
  ProjectDiagnosticsParams,
  ProjectLoadParams,
  ProjectLoadResult,
  ProjectValidateParams,
  ProjectValidateResult,
  RadiationPayload,
  ResultsLoadParams,
  ResultsPayload,
  RunsListParams,
  RunsListResult,
  SarPayload,
  SolveCancelParams,
  SolveCancelResult,
  SolveStartParams,
  SolveStartResult,
  SparamPayload,
} from "./wire";

/** Wire schema version these types were generated from. */
export const SCHEMA_VERSION = "1.0.1" as const;

/** JSON-RPC request methods: params and result type per method name. */
export interface EMEngineMethodMap {
  "emengine/eda/import": { params: EdaImportParams; result: EdaImportResult };
  "emengine/geometry/build": { params: GeometryBuildParams; result: GeometryBuildResult };
  "emengine/health": { params: HealthParams; result: HealthResult };
  "emengine/mesh/preview": { params: MeshPreviewParams; result: MeshPreviewResult };
  "emengine/module/save": { params: ModuleSaveParams; result: ModuleSaveResult };
  "emengine/packages/install": { params: PackagesInstallParams; result: PackagesInstallResult };
  "emengine/packages/list": { params: PackagesListParams; result: PackagesListResult };
  "emengine/project/create": { params: ProjectCreateParams; result: ProjectCreateResult };
  "emengine/project/load": { params: ProjectLoadParams; result: ProjectLoadResult };
  "emengine/project/validate": { params: ProjectValidateParams; result: ProjectValidateResult };
  "emengine/results/load": { params: ResultsLoadParams; result: ResultsPayload };
  "emengine/runs/list": { params: RunsListParams; result: RunsListResult };
  "emengine/solve/cancel": { params: SolveCancelParams; result: SolveCancelResult };
  "emengine/solve/start": { params: SolveStartParams; result: SolveStartResult };
}

export type EMEngineMethodName = keyof EMEngineMethodMap;

export const EMENGINE_METHOD_NAMES = [
  "emengine/eda/import",
  "emengine/geometry/build",
  "emengine/health",
  "emengine/mesh/preview",
  "emengine/module/save",
  "emengine/packages/install",
  "emengine/packages/list",
  "emengine/project/create",
  "emengine/project/load",
  "emengine/project/validate",
  "emengine/results/load",
  "emengine/runs/list",
  "emengine/solve/cancel",
  "emengine/solve/start",
] as const;

/** Server-to-client notifications: params type per notification name. */
export interface EMEngineNotificationMap {
  "emengine/geometry/updated": { params: GeometryUpdatedParams };
  "emengine/project/diagnostics": { params: ProjectDiagnosticsParams };
  "emengine/solve/event": { params: RunEvent };
}

export type EMEngineNotificationName = keyof EMEngineNotificationMap;

export const EMENGINE_NOTIFICATION_NAMES = [
  "emengine/geometry/updated",
  "emengine/project/diagnostics",
  "emengine/solve/event",
] as const;

/** Result payload of emengine/results/load, selected by the request's query. */
export interface ResultsPayloadByQuery {
  "emc": EmcPayload;
  "field_slice": FieldSlicePayload;
  "radiation": RadiationPayload;
  "sar": SarPayload;
  "sparam": SparamPayload;
}

export type ResultsQueryName = keyof ResultsPayloadByQuery;

/** Root type of each module file, selected by the module name of emengine/module/save. */
export interface ModulePayloadByName {
  "geometry": GeometryDAG;
  "materials": MaterialLibrary;
  "parameters": ParameterTable;
  "post": PostProcessConfig;
  "setup": ExcitationBoundarySetup;
  "solver": SolverConfig;
  "stackup": StackupSpec;
}

/** Project-relative path of each module file. */
export const MODULE_FILES = {
  "geometry": "01_Geometry/geometry.json",
  "materials": "02_Materials/materials.json",
  "parameters": "01_Geometry/parameters.json",
  "post": "05_PostProcessing/post.json",
  "setup": "03_Boundaries_Ports/setup.json",
  "solver": "04_Mesh_Solver/solver.json",
  "stackup": "01_Geometry/stackup.json",
} as const;

/** Names for unions and enums the schemas define inline (indexed access, never retyped). */
export type ModuleName = keyof ModulePayloadByName;
export type ArtifactKind = NonNullable<ArtifactEvent["artifact_kind"]>;
export type DomainProfile = NonNullable<ProjectManifest["domain_profile"]>;
export type FaceMap = NonNullable<GeometryBuildResult["face_map"]>;
export type GeometryNode = NonNullable<GeometryDAG["nodes"]>[number];
export type RunnerName = NonNullable<RunSpec["runner"]>;
export type SlicePlane = NonNullable<ResultsLoadParams["plane"]>;
export type SolverEngine = NonNullable<SolverConfig["engine"]>;

export const ABSENT_ETAG = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" as const;

export const CAPABILITY_MATRIX = {
  "emerge": {
    "analysis_types": [
      "driven_frequency",
      "eigenmode"
    ],
    "geometry_kinds": [
      "primitive",
      "boolean",
      "transform",
      "import_cad",
      "import_eda"
    ],
    "material_kinds": [
      "pec",
      "pmc",
      "isotropic",
      "sheet_impedance"
    ],
    "port_kinds": [
      "waveport",
      "lumped_port",
      "plane_wave"
    ],
    "primitive_types": [
      "box",
      "cylinder",
      "cone",
      "sphere",
      "wire_segment",
      "polygon_extrude"
    ]
  },
  "nec2c": {
    "analysis_types": [
      "driven_frequency"
    ],
    "geometry_kinds": [
      "primitive"
    ],
    "material_kinds": [
      "pec"
    ],
    "port_kinds": [
      "voltage_gap_wire",
      "plane_wave"
    ],
    "primitive_types": [
      "wire_segment"
    ]
  },
  "openems": {
    "analysis_types": [
      "time_domain_broadband"
    ],
    "geometry_kinds": [
      "primitive",
      "boolean",
      "transform",
      "import_cad",
      "import_eda",
      "voxel_phantom"
    ],
    "material_kinds": [
      "pec",
      "pmc",
      "isotropic",
      "dispersive_debye",
      "dispersive_cole_cole"
    ],
    "port_kinds": [
      "lumped_port",
      "waveport",
      "plane_wave"
    ],
    "primitive_types": [
      "box",
      "cylinder",
      "cone",
      "sphere",
      "wire_segment",
      "polygon_extrude"
    ]
  },
  "palace_local": {
    "analysis_types": [
      "driven_frequency",
      "time_domain_broadband",
      "eigenmode"
    ],
    "geometry_kinds": [
      "primitive",
      "boolean",
      "transform",
      "import_cad",
      "import_eda"
    ],
    "material_kinds": [
      "pec",
      "pmc",
      "isotropic",
      "sheet_impedance"
    ],
    "port_kinds": [
      "waveport",
      "lumped_port",
      "plane_wave"
    ],
    "primitive_types": [
      "box",
      "cylinder",
      "cone",
      "sphere",
      "wire_segment",
      "polygon_extrude"
    ]
  },
  "palace_ssh": {
    "analysis_types": [
      "driven_frequency",
      "time_domain_broadband",
      "eigenmode"
    ],
    "geometry_kinds": [
      "primitive",
      "boolean",
      "transform",
      "import_cad",
      "import_eda"
    ],
    "material_kinds": [
      "pec",
      "pmc",
      "isotropic",
      "sheet_impedance"
    ],
    "port_kinds": [
      "waveport",
      "lumped_port",
      "plane_wave"
    ],
    "primitive_types": [
      "box",
      "cylinder",
      "cone",
      "sphere",
      "wire_segment",
      "polygon_extrude"
    ]
  }
} as const;

export const ENGINE_RUNNER = {
  "emerge": "emerge",
  "nec2c": "nec2c",
  "openems": "openems",
  "palace_local": "palace",
  "palace_ssh": "palace"
} as const;

export const MESH_SETTINGS = {
  "emerge": {
    "amr_delta_s": "float",
    "amr_max_passes": "int",
    "curvature_refinement": "bool",
    "element_order": "int",
    "elements_per_wavelength": "float",
    "max_element_size_m": "float",
    "min_element_size_m": "float"
  },
  "nec2c": {
    "min_segments_per_wire": "int",
    "segments_per_wavelength": "float"
  },
  "openems": {
    "cells_per_wavelength": "float",
    "coordinate_system": "str",
    "end_criteria_db": "float",
    "grading_ratio": "float",
    "max_cell_size_m": "float",
    "max_timesteps": "int",
    "min_cell_size_m": "float",
    "thirds_rule": "bool"
  },
  "palace_local": {
    "amr_max_passes": "int",
    "amr_tolerance": "float",
    "element_order": "int",
    "elements_per_wavelength": "float",
    "max_element_size_m": "float",
    "min_element_size_m": "float"
  },
  "palace_ssh": {
    "amr_max_passes": "int",
    "amr_tolerance": "float",
    "element_order": "int",
    "elements_per_wavelength": "float",
    "max_element_size_m": "float",
    "min_element_size_m": "float"
  }
} as const;

export const MESH_SETTING_STRING_VALUES = {
  "coordinate_system": [
    "cartesian",
    "cylindrical"
  ]
} as const;

export const PATH_FIELD_KINDS = {
  "data_f32_path": "project",
  "file_path": "project",
  "installed_path": "host",
  "log_path": "project",
  "mesh_binary_path": "project",
  "preview_mesh_path": "project",
  "project_dir": "host",
  "project_file": "host",
  "snapshot_dir": "project",
  "stackup_path": "project",
  "target_dir": "host",
  "target_project_dir": "host",
  "volume_f32_path": "project"
} as const;

export const PRIMITIVE_PARAMS = {
  "box": {
    "optional": [
      "center_x_m",
      "center_y_m",
      "center_z_m"
    ],
    "required": [
      "size_x_m",
      "size_y_m",
      "size_z_m"
    ]
  },
  "cone": {
    "optional": [
      "center_x_m",
      "center_y_m",
      "center_z_m"
    ],
    "required": [
      "height_m",
      "radius_bottom_m",
      "radius_top_m"
    ]
  },
  "cylinder": {
    "optional": [
      "center_x_m",
      "center_y_m",
      "center_z_m"
    ],
    "required": [
      "height_m",
      "radius_m"
    ]
  },
  "polygon_extrude": {
    "optional": [
      "z_base_m"
    ],
    "required": [
      "height_m"
    ]
  },
  "sphere": {
    "optional": [
      "center_x_m",
      "center_y_m",
      "center_z_m"
    ],
    "required": [
      "radius_m"
    ]
  },
  "wire_segment": {
    "optional": [],
    "required": [
      "end_x_m",
      "end_y_m",
      "end_z_m",
      "radius_m",
      "start_x_m",
      "start_y_m",
      "start_z_m"
    ]
  }
} as const;

export const PROTOCOL_ERROR_CONDITIONS = {
  "internal_error": -32603,
  "invalid_request": -32600,
  "method_not_found": -32601,
  "package_not_found": -32602,
  "params_invalid": -32602,
  "parse_error": -32700,
  "project_not_found": -32602,
  "result_not_available": -32602,
  "run_already_active": -32602,
  "run_not_found": -32602
} as const;

export const TRANSFORM_REQUIRED_FIELDS = {
  "linear_array": [
    "array_count",
    "array_spacing_m"
  ],
  "mirror": [],
  "rotate": [
    "rotation_axis",
    "rotation_angle_deg"
  ],
  "translate": [
    "translation_m"
  ]
} as const;
