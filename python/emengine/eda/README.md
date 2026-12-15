# emengine/eda — KiCad & GDSII 2.5D Import

## Overview

Imports PCB and RFIC layouts as 2.5D layered sheets: conductors become planar sheets, dielectrics become a `StackupSpec`, and candidate ports are proposed for user confirmation.

## Interface

- Request: `emengine/eda/import` with `file_path`, `format: "kicad" | "gdsii"`, optional `stackup_preset`.
- Response: `{ stackup_path, imported_layers, geometry_node_id, candidate_ports }`.
- Node type written: `ImportEdaNode` with `conductors_as_sheets` and optional `sheet_thickness_override_m`.
- Layer model: `StackupLayer` (`conductor`, `dielectric`, `via_drill`) with `z_bottom_m`, `thickness_m`, `material_id`, `source_layer_name`.

## Invariants

- Import never silently drops layers: every source layer is either mapped or reported as a warning diagnostic.
- Conductor sheets preserve the source coordinate origin; Z placement comes only from the stackup.
- Port candidates are proposals; nothing is added to `setup.json` without user confirmation.
- File paths are project-relative and validated before read.

## Side Effects

- Writes `stackup.json` (or a package-provided stackup) and a new `ImportEdaNode` in `geometry.json`.
- Reads `.kicad_pcb` and GDSII files.

## Verification

- Run: `pytest tests/eda`.
- Contract check: the KiCad microstrip fixture imports with the expected layer count and port candidates.
- Schema check: resulting `StackupSpec` validates against `1.0.1`.
