"""Contract-tier fixture tests (task 1R-07, F-004).

Every test reads the files on disk under ``fixtures/contract/`` and checks them
against the frozen 1.0.1 contract: module models, the run contract, the wire
registry, the binary payload conventions, the manifest and the generator.
The tree is read-only here; the generator is exercised only into ``tmp_path``.
"""

from __future__ import annotations

import functools
import hashlib
import importlib.util
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from pygltflib import GLTF2

from emengine.schema import models, run_contract, serialize, wire
from emengine.schema.errors import ErrorCode, diagnostics_from_validation_error
from emengine.schema.expression import (
    CONSTANTS,
    evaluate_expression,
    evaluate_parameter_table,
    evaluate_table,
    stored_value,
)

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "fixtures" / "contract"
GENERATOR_PATH = ROOT / "tools" / "fixtures" / "generate_contract.py"
DECK_06 = ROOT / "benchmarks" / "decks" / "06_slotted_enclosure.json"
UI_CONTEXT = ROOT / "plan" / "ui-context.md"

_SPEC = importlib.util.spec_from_file_location("emengine_contract_fixture_generator", GENERATOR_PATH)
assert _SPEC is not None and _SPEC.loader is not None
GEN = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = GEN
_SPEC.loader.exec_module(GEN)

CASE_IDS: tuple[str, ...] = (
    "rf3d_wr90_waveguide",
    "rf3d_patch_2g4",
    "wire_dipole_halfwave",
    "pcb_microstrip_50ohm",
    "bio_sar_flat_phantom",
    "emc_slotted_enclosure",
)
PCB_CASE = "pcb_microstrip_50ohm"
KICAD_FILE = "01_Geometry/imports/microstrip_50ohm.kicad_pcb"
TEXT_SUFFIXES = {".json", ".jsonl", ".emengine", ".log", ".kicad_pcb", ".s1p", ".s2p"}
BINARY_SUFFIXES = {".glb", ".f32"}
REQUEST_KEYS = {"id", "kind", "method", "params", "case_id"}
C0 = CONSTANTS["c0"]


# --------------------------------------------------------------------------- helpers


def read_json(path: Path) -> Any:
    """Parse a JSON file with the strict loader (duplicate keys and NaN are rejected)."""
    return serialize.loads(path.read_bytes())


def compact(value: Any) -> str:
    """The documented one-line canonical JSON form of a transcript or event record.

    Written out here on purpose, not delegated to ``serialize.dumps_line``: sorted keys,
    separators ``,`` and ``:``, UTF-8, and U+0085, U+2028, U+2029 as escapes (CD-058).
    """
    text = json.dumps(serialize.to_canonical_data(value), sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    for char in ("\u0085", "\u2028", "\u2029"):
        text = text.replace(char, f"\\u{ord(char):04x}")
    return text


def canon(value: Any) -> Any:
    return serialize.to_canonical_data(value)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def case_dir(case_id: str) -> Path:
    path = CONTRACT / case_id
    assert path.is_dir(), f"missing case directory {case_id}"
    return path


def run_dir(case_id: str) -> Path:
    """The single on-disk run directory of a case."""
    runs = sorted(p for p in (case_dir(case_id) / "runs").iterdir())
    assert len(runs) == 1 and runs[0].is_dir()
    return runs[0]


@functools.lru_cache(maxsize=None)
def load_modules(case_id: str) -> dict[str, Any]:
    """Validate the manifest and every module file of a case against its model."""
    root = case_dir(case_id)
    loaded: dict[str, Any] = {
        "manifest": models.ProjectManifest.model_validate(read_json(root / f"{case_id}.emengine"))}
    for name, rel in wire.MODULE_FILES.items():
        path = root / rel
        if name == "stackup" and case_id != PCB_CASE:
            assert not path.exists(), "stackup.json belongs to the PCB case only"
            continue
        assert path.is_file(), f"{case_id}: missing {rel}"
        loaded[name] = wire.MODULE_MODELS[name].model_validate(read_json(path))
    return loaded


def parameter_values(case_id: str) -> dict[str, float]:
    table = evaluate_parameter_table(load_modules(case_id)["parameters"])
    return {entry.name: entry.evaluated_si for entry in table.parameters}


def rendered_nodes(dag: models.GeometryDAG) -> list[Any]:
    """Nodes that no other node consumes as a boolean/transform operand."""
    consumed: set[str] = set()
    for node in dag.nodes:
        if isinstance(node, (models.BooleanNode, models.TransformNode)):
            consumed.add(str(node.target_id))
        if isinstance(node, models.BooleanNode):
            consumed.update(str(tool) for tool in node.tool_ids)
    return [node for node in dag.nodes if str(node.id) not in consumed]


# CD-060: the protocol-code records. Two of them carry params that are not valid for
# their method on purpose, so they are checked by their own tests (section 8b) and are
# not part of the method-level transcripts below.
PROTOCOL_STEM = "protocol_errors"


def transcript_paths() -> list[Path]:
    """The method-level transcripts: every file of ``rpc_transcript/`` except ``PROTOCOL_STEM``."""
    paths = sorted((CONTRACT / "rpc_transcript").glob("*.jsonl"))
    assert [p.stem for p in paths] == sorted(["global", "errors", PROTOCOL_STEM, *CASE_IDS])
    return [p for p in paths if p.stem != PROTOCOL_STEM]


# Second runs that exist only in a transcript (no run directory): the cancelled run of
# the EMC case and one failed run per run-level failure code (README, CD-061).
TRANSCRIPT_ONLY_RUNS: dict[str, tuple[str, int, int, bool]] = {
    # case: (complete status, error code, exit code, peak_rss_mb is known)
    "emc_slotted_enclosure": ("cancelled", -32013, 1, True),
    "bio_sar_flat_phantom": ("oom_killed", -32009, 137, True),
    "rf3d_patch_2g4": ("failed", -32010, 139, False),
    "pcb_microstrip_50ohm": ("failed", -32012, 1, True),
}
ABSENT_MODULE_SAVE_CASE = "rf3d_patch_2g4"


@functools.lru_cache(maxsize=None)
def transcript(stem: str) -> tuple[dict[str, Any], ...]:
    text = (CONTRACT / "rpc_transcript" / f"{stem}.jsonl").read_text(encoding="utf-8")
    return tuple(serialize.loads(line) for line in text.splitlines())


def all_records() -> list[dict[str, Any]]:
    return [record for path in transcript_paths() for record in transcript(path.stem)]


def requests(stem: str, method: str) -> list[dict[str, Any]]:
    return [r for r in transcript(stem) if r["kind"] == "request" and r["method"] == method]


def payload(case_id: str, query: str) -> Any:
    path = run_dir(case_id) / "outputs" / f"{query}.json"
    assert path.is_file(), f"{case_id}: missing {query}.json"
    return wire.validate_results_payload(query, read_json(path))


def read_f32(path: Path) -> tuple[float, ...]:
    data = path.read_bytes()
    assert len(data) % 4 == 0
    return struct.unpack(f"<{len(data) // 4}f", data)


class Glb:
    """Minimal independent GLB reader (header, JSON chunk, BIN chunk)."""

    def __init__(self, path: Path) -> None:
        data = path.read_bytes()
        magic, version, total = struct.unpack_from("<4sII", data, 0)
        assert magic == b"glTF" and version == 2 and total == len(data)
        json_len, json_tag = struct.unpack_from("<I4s", data, 12)
        assert json_tag == b"JSON"
        self.doc: dict[str, Any] = json.loads(data[20:20 + json_len])
        bin_len, bin_tag = struct.unpack_from("<I4s", data, 20 + json_len)
        assert bin_tag == b"BIN\x00"
        self.bin = data[28 + json_len:28 + json_len + bin_len]
        assert 28 + json_len + bin_len == len(data) and len(data) % 4 == 0
        assert self.doc["buffers"][0]["byteLength"] == bin_len
        # The library the workbench tooling uses must also accept the file.
        assert len(GLTF2.load_from_bytes(data).meshes) == len(self.doc["meshes"])

    def accessor(self, index: int) -> tuple[dict[str, Any], list[tuple[Any, ...]]]:
        acc = self.doc["accessors"][index]
        view = self.doc["bufferViews"][acc["bufferView"]]
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        code = {5125: "I", 5126: "f"}[acc["componentType"]]
        start = view["byteOffset"] + acc.get("byteOffset", 0)
        size = acc["count"] * width * 4
        assert start + size <= len(self.bin) and size <= view["byteLength"]
        return acc, list(struct.iter_unpack(f"<{width}{code}", self.bin[start:start + size]))


def walk(value: Any) -> Iterator[tuple[str, Any]]:
    """Yield every (key, value) pair of nested JSON objects."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key, item
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


# --------------------------------------------------------------------------- 1. modules


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_module_files_validate_and_are_canonical(case_id: str) -> None:
    root = case_dir(case_id)
    loaded = load_modules(case_id)
    assert loaded["manifest"].name == case_id
    assert ("stackup" in loaded) == (case_id == PCB_CASE)
    files = {"manifest": f"{case_id}.emengine", **wire.MODULE_FILES}
    for name, model in loaded.items():
        raw = (root / files[name]).read_bytes()
        assert model.schema_version == "1.0.1"
        assert read_json(root / files[name])["schema_version"] == "1.0.1"
        assert raw == serialize.canonical_bytes(model), f"{case_id}/{files[name]} is not canonical"
    assert loaded["manifest"].active_solver == loaded["solver"].engine


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_ids_are_uuid7_unique_and_references_resolve(case_id: str) -> None:
    root = case_dir(case_id)
    m = load_modules(case_id)
    setup, dag, library = m["setup"], m["geometry"], m["materials"]
    ids = [m["manifest"].project_id]
    ids += [p.id for p in m["parameters"].parameters]
    ids += [n.id for n in dag.nodes] + [x.id for x in library.materials]
    ids += [x.id for x in setup.ports] + [x.id for x in setup.boundaries] + [x.id for x in setup.probes]
    if "stackup" in m:
        ids += [layer.id for layer in m["stackup"].layers]
    assert all(isinstance(i, uuid.UUID) and i.version == 7 and i.variant == uuid.RFC_4122 for i in ids)
    assert len(set(ids)) == len(ids)
    for group in (m["parameters"].parameters, dag.nodes, library.materials, setup.ports,
                  setup.boundaries, setup.probes):
        names = [item.name for item in group]
        assert len(set(names)) == len(names)

    material_ids = {x.id for x in library.materials}
    node_ids = {n.id for n in dag.nodes}
    for node in dag.nodes:
        assert node.material_id is None or node.material_id in material_ids
        if isinstance(node, (models.BooleanNode, models.TransformNode)):
            assert node.target_id in node_ids and node.target_id != node.id
        if isinstance(node, models.BooleanNode):
            assert node.tool_ids and set(node.tool_ids) <= node_ids
        if isinstance(node, models.ImportEdaNode):
            assert (root / node.file_rel_path).is_file()
            assert node.stackup_ref is not None and (root / node.stackup_ref).is_file()
        if isinstance(node, models.VoxelPhantomNode):
            assert set(node.tissue_material_map.values()) <= material_ids
    refs = [port.target for port in setup.ports]
    refs += [face for boundary in setup.boundaries for face in boundary.assigned_faces]
    assert refs and all(ref.node_id in node_ids for ref in refs)
    if "stackup" in m:
        assert {layer.material_id for layer in m["stackup"].layers} <= material_ids


# --------------------------------------------------------------------------- 2. parameters


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_stored_evaluated_si_equals_the_evaluator(case_id: str) -> None:
    m = load_modules(case_id)
    table = m["parameters"]
    assert 6 <= len(table.parameters) <= 15
    evaluated = evaluate_parameter_table(table)
    # CD-059: the stored value is the evaluator's value rounded to 12 decimals, and the
    # table evaluator returns that stored form, so a re-evaluated table equals the file.
    exact = evaluate_table({entry.name: entry.expression for entry in table.parameters})
    for stored, computed in zip(table.parameters, evaluated.parameters, strict=True):
        assert stored.name == computed.name
        assert stored.evaluated_si == computed.evaluated_si, stored.name
        assert stored.evaluated_si == stored_value(exact[stored.name]) == round(exact[stored.name], 12)
    assert evaluated == table, "re-evaluating a stored table changes nothing"
    values = {entry.name: entry.evaluated_si for entry in evaluated.parameters}
    expressions: list[str] = []
    for node in m["geometry"].nodes:
        candidates: list[Any] = []
        if isinstance(node, models.PrimitiveNode):
            candidates += list(node.params.values())
        if isinstance(node, models.TransformNode):
            candidates += list(node.translation_m or ()) + list(node.array_spacing_m or ())
            candidates.append(node.rotation_angle_deg)
        expressions += [c for c in candidates if isinstance(c, str)]
    assert expressions, "each case exercises expression-valued geometry parameters"
    for expression in expressions:
        assert math.isfinite(evaluate_expression(expression, values))
    # At least one entry depends on another entry and one uses a unit suffix.
    names = set(values)
    assert any(names & set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", p.expression)) for p in table.parameters)
    assert any(re.search(r"\d\s*(mm|um|cm|mil|in|kHz|MHz|GHz|deg)\b", p.expression) for p in table.parameters)


# --------------------------------------------------------------------------- 3. coverage


def _literal(model: Any, field: str) -> set[Any]:
    return set(get_args(model.model_fields[field].annotation))


def test_domain_vocabulary_coverage_across_cases() -> None:
    kinds: dict[str, set[Any]] = {key: set() for key in (
        "material", "port", "probe", "boundary", "node", "primitive", "domain", "engine", "selector")}
    for case_id in CASE_IDS:
        m = load_modules(case_id)
        kinds["material"] |= {x.kind for x in m["materials"].materials}
        kinds["port"] |= {x.kind for x in m["setup"].ports}
        kinds["probe"] |= {x.kind for x in m["setup"].probes}
        kinds["boundary"] |= {x.kind for x in m["setup"].boundaries}
        kinds["node"] |= {n.kind for n in m["geometry"].nodes}
        kinds["primitive"] |= {n.primitive_type for n in m["geometry"].nodes
                               if isinstance(n, models.PrimitiveNode)}
        kinds["domain"].add(m["manifest"].domain_profile)
        kinds["engine"].add(m["solver"].engine)
        kinds["selector"] |= {p.target.selector_kind for p in m["setup"].ports}
        kinds["selector"] |= {f.selector_kind for b in m["setup"].boundaries for f in b.assigned_faces}
    assert kinds["material"] == _literal(models.MaterialSpec, "kind") and len(kinds["material"]) == 6
    assert kinds["port"] == _literal(models.PortSpec, "kind") and len(kinds["port"]) == 4
    assert kinds["probe"] == _literal(models.ProbeSpec, "kind") and len(kinds["probe"]) == 5
    assert kinds["boundary"] == _literal(models.BoundarySpec, "kind") and len(kinds["boundary"]) == 6
    assert kinds["domain"] == _literal(models.ProjectManifest, "domain_profile")
    assert kinds["selector"] == _literal(models.TopologicalRef, "selector_kind")
    assert kinds["node"] >= {"primitive", "boolean", "transform", "import_eda"}
    assert kinds["primitive"] >= {"box", "cylinder", "wire_segment"}
    assert kinds["engine"] >= {"emerge", "openems", "nec2c"}


def test_deferred_kinds_are_inert_in_the_fixtures() -> None:
    """CD-049, CD-050: kinds with no data in 1.0.1 appear only where they have no effect."""
    seen = {"impedance": 0, "periodic": 0}
    for case_id in CASE_IDS:
        m = load_modules(case_id)
        for boundary in m["setup"].boundaries:
            if boundary.kind in seen:
                assert boundary.assigned_faces == [], (case_id, boundary.name)
                seen[boundary.kind] += 1
        for node in m["geometry"].nodes:
            if isinstance(node, models.TransformNode):
                assert node.transform_type != "mirror", (case_id, node.name)
                # CD-048: an angle expression carries no unit suffix; numbers are degrees.
                assert not isinstance(node.rotation_angle_deg, str) or not re.search(
                    r"\d\s*(mm|um|cm|mil|in|kHz|MHz|GHz|deg)\b", node.rotation_angle_deg)
        validate = wire.ProjectValidateResult.model_validate(read_json(case_dir(case_id) / "expected" / "validate.json"))
        assert validate.valid is True, "a fixture project holds nothing project/validate must refuse"
    assert all(count >= 1 for count in seen.values()), "both deferred boundary kinds reach the inspectors"


def test_radiation_null_floor_rule_holds_in_both_tiers() -> None:
    """CD-065: every sample is finite; an exact null is stored at a floor not above -40 dBi."""
    reference = ROOT / "fixtures" / "reference" / "wire_dipole_halfwave" / "outputs" / "radiation.json"
    contract = run_dir("wire_dipole_halfwave") / "outputs" / "radiation.json"
    floors = []
    for path in (contract, reference):
        pattern = wire.validate_results_payload("radiation", read_json(path))
        flat = [value for row in pattern.gain_dbi for value in row]
        assert all(math.isfinite(value) for value in flat)
        # The dipole has an exact null on its axis (theta = 0 and theta = pi).
        on_axis = pattern.gain_dbi[0] + pattern.gain_dbi[-1]
        assert pattern.theta_rad[0] == 0.0 and pattern.theta_rad[-1] == pytest.approx(math.pi)
        assert len(set(on_axis)) == 1 and on_axis[0] == min(flat) <= -40.0
        floors.append(on_axis[0])
    # The floor value is producer-defined in 1.0.1 (deferred): the two tiers differ on purpose.
    assert floors == [-40.0, -200.0]


def test_each_case_exercises_its_domain() -> None:
    def setup(case_id: str) -> Any:
        return load_modules(case_id)["setup"]

    wr90 = load_modules("rf3d_wr90_waveguide")
    assert [p.kind for p in wr90["setup"].ports] == ["waveport", "waveport"]
    assert (wr90["solver"].engine, wr90["solver"].analysis_type) == ("emerge", "driven_frequency")

    patch = load_modules("rf3d_patch_2g4")
    assert "nf2ff_box" in {p.kind for p in patch["setup"].probes} and patch["post"].nf2ff_3d_pattern

    dipole = load_modules("wire_dipole_halfwave")
    assert [p.kind for p in dipole["setup"].ports] == ["voltage_gap_wire"]
    assert dipole["solver"].engine == "nec2c"
    assert [n.primitive_type for n in dipole["geometry"].nodes] == ["wire_segment"]

    pcb = load_modules(PCB_CASE)
    assert any(isinstance(n, models.ImportEdaNode) for n in pcb["geometry"].nodes)
    assert {layer.kind for layer in pcb["stackup"].layers} >= {"conductor", "dielectric"}
    assert [p.kind for p in pcb["setup"].ports] == ["lumped_port", "lumped_port"]

    sar = load_modules("bio_sar_flat_phantom")
    liquid = next(x for x in sar["materials"].materials if x.kind == "dispersive_cole_cole")
    assert liquid.dispersive_poles and liquid.density_kg_m3 == 1000.0
    assert liquid.id in {n.material_id for n in sar["geometry"].nodes}
    assert {p.sar_mass_g for p in setup("bio_sar_flat_phantom").probes if p.kind == "sar_box"} == {1, 10}
    assert sar["post"].sar_averaging == "ieee_1528_1g"

    emc = load_modules("emc_slotted_enclosure")
    wave = next(p for p in emc["setup"].ports if p.kind == "plane_wave")
    assert wave.incidence_direction_si == (0.0, 0.0, 1.0) and wave.polarization_si == (0.0, 1.0, 0.0)
    assert emc["post"].emc_limit_mask == "cispr32_class_b"


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_plane_wave_target_is_the_entry_face_of_its_node(case_id: str) -> None:
    """CD-052: a plane-wave ``target`` names the face of the outer domain node the wave enters through."""
    waves = [p for p in load_modules(case_id)["setup"].ports if p.kind == "plane_wave"]
    if case_id == "emc_slotted_enclosure":
        assert len(waves) == 1
    face_map = wire.GeometryBuildResult.model_validate(
        read_json(case_dir(case_id) / "expected" / "geometry_build.json")).face_map
    for wave in waves:
        assert wave.incidence_direction_si is not None
        same = [ref for ref in face_map.values()
                if ref.node_id == wave.target.node_id and ref.centroid_si == wave.target.centroid_si
                and ref.normal_si == wave.target.normal_si and ref.area_si == wave.target.area_si]
        assert len(same) == 1, wave.name
        # The outward normal of the entry face points against the direction of travel.
        dot = sum(a * b for a, b in zip(wave.target.normal_si, wave.incidence_direction_si))
        assert dot < 0.0, (wave.name, wave.target.normal_si, wave.incidence_direction_si)


# --------------------------------------------------------------------------- 4. runs


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_run_directory_matches_the_run_contract(case_id: str) -> None:
    root, run = case_dir(case_id), run_dir(case_id)
    m = load_modules(case_id)
    assert run.name == GEN.fixed_uuid7(f"{case_id}/run/1")
    assert uuid.UUID(run.name).version == 7

    spec = run_contract.RunSpec.model_validate(read_json(run / "run_spec.json"))
    metadata = models.RunMetadata.model_validate(read_json(run / "metadata.json"))
    assert (run / "run_spec.json").read_bytes() == serialize.canonical_bytes(spec)
    assert (run / "metadata.json").read_bytes() == serialize.canonical_bytes(metadata)
    assert spec.run_id == metadata.run_id == run.name
    assert spec.schema_version == "1.0.1" and spec.solver == m["solver"]
    assert spec.engine == metadata.solver_engine == m["solver"].engine
    assert metadata.status == "completed" and metadata.exit_code == 0
    assert metadata.solver_version and metadata.platform == "synthetic"

    raw = (run / spec.paths.events_file).read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    lines = raw.decode("utf-8").splitlines()
    events = [run_contract.parse_event_line(line) for line in lines]
    assert [run_contract.dump_event_line(event) for event in events] == lines
    assert [event.seq for event in events] == list(range(len(events)))
    assert all(event.run_id == run.name and event.schema_version == "1.0.1" for event in events)
    stamps = [event.timestamp for event in events]
    assert stamps == sorted(stamps)
    assert {event.kind for event in events} == set(run_contract.EVENT_KINDS)
    assert len(run_contract.EVENT_KINDS) == 5

    complete = events[-1]
    assert isinstance(complete, run_contract.CompleteEvent)
    assert sum(isinstance(e, run_contract.CompleteEvent) for e in events) == 1
    assert (complete.status, complete.exit_code, complete.wall_time_s, complete.peak_rss_mb) == (
        metadata.status, metadata.exit_code, metadata.wall_time_s, metadata.peak_rss_mb)
    errors = [e for e in events if isinstance(e, run_contract.ErrorEvent)]
    assert errors and all(not e.fatal for e in errors), "a completed run carries only non-fatal errors"
    validate = wire.ProjectValidateResult.model_validate(read_json(root / "expected" / "validate.json"))
    for event in errors:
        if event.code is ErrorCode.OOM_RISK:
            # The warning must be true for the numbers the fixture itself reports.
            estimate, budget = event.details["estimated_ram_mb"], event.details["budget_mb"]
            assert estimate == validate.estimated_ram_mb
            assert 0.8 * budget < estimate <= budget and metadata.peak_rss_mb <= budget
            assert f"{estimate:.0f} MB" in event.message and f"{budget:.0f} MB" in event.message

    artifacts = [e for e in events if isinstance(e, run_contract.ArtifactEvent)]
    for event in artifacts:
        path = run / event.rel_path
        assert path.is_file()
        assert event.sha256 == sha256(path) and event.size_bytes == path.stat().st_size
    outputs = {p.relative_to(run).as_posix() for p in (run / spec.paths.output_dir).rglob("*") if p.is_file()}
    assert {e.rel_path for e in artifacts} == outputs == {a.rel_path for a in spec.expected_artifacts}
    assert len(artifacts) == len(outputs)
    assert (run / spec.paths.raw_log_file).read_bytes().endswith(b"\n")

    snapshot = run / spec.paths.input_snapshot_dir
    expected = {f"{case_id}.emengine"} | {
        rel for name, rel in wire.MODULE_FILES.items() if name in m}
    if case_id == PCB_CASE:
        expected.add(KICAD_FILE)
    assert {p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file()} == expected
    for rel in expected:
        assert (snapshot / rel).read_bytes() == (root / rel).read_bytes()


# --------------------------------------------------------------------------- 5. payloads


EXPECTED_PAYLOADS: dict[str, set[str]] = {
    "rf3d_wr90_waveguide": {"sparam", "field_slice"},
    "rf3d_patch_2g4": {"sparam", "field_slice", "radiation"},
    "wire_dipole_halfwave": {"sparam", "field_slice", "radiation"},
    "pcb_microstrip_50ohm": {"sparam", "field_slice"},
    "bio_sar_flat_phantom": {"sparam", "field_slice", "sar"},
    "emc_slotted_enclosure": {"sparam", "field_slice", "emc"},
}


def _s(sparam: Any, index: int, out_port: int, in_port: int) -> complex:
    return complex(sparam.s_re[index][out_port][in_port], sparam.s_im[index][out_port][in_port])


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_result_payload_files_validate(case_id: str) -> None:
    outputs = run_dir(case_id) / "outputs"
    stems = {p.stem for p in outputs.glob("*.json")}
    assert stems == EXPECTED_PAYLOADS[case_id]
    assert stems <= set(wire.RESULTS_QUERIES)
    for query in stems:
        model = payload(case_id, query)
        assert (outputs / f"{query}.json").read_bytes() == serialize.canonical_bytes(model)
    binaries = {p.name for p in outputs.iterdir()} - {f"{q}.json" for q in stems}
    n_ports = payload(case_id, "sparam").n_ports
    wanted = {"field_slice.f32", f"sparam.s{n_ports}p"}
    if "sar" in stems:
        wanted.add("sar_volume.f32")
    assert binaries == wanted


def test_all_five_result_queries_have_a_payload() -> None:
    assert set().union(*EXPECTED_PAYLOADS.values()) == set(wire.RESULTS_QUERIES)


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_field_slice_float32_matches_header(case_id: str) -> None:
    run = run_dir(case_id)
    header = payload(case_id, "field_slice")
    assert header.data_f32_path == f"runs/{run.name}/outputs/field_slice.f32"
    data_path = case_dir(case_id) / header.data_f32_path
    assert data_path.stat().st_size == header.nx * header.ny * 4
    data = read_f32(data_path)
    assert all(math.isfinite(v) for v in data)
    assert min(data) == pytest.approx(header.min_val, rel=1e-6, abs=1e-12)
    assert max(data) == pytest.approx(header.max_val, rel=1e-6, abs=1e-12)
    assert header.min_val < header.max_val
    # Step vectors: non-zero, mutually orthogonal, and the slice is centred inside the model.
    u, v = header.u_axis_m, header.v_axis_m
    assert any(u) and any(v) and sum(a * b for a, b in zip(u, v)) == pytest.approx(0.0, abs=1e-15)
    bbox = wire.GeometryBuildResult.model_validate(
        read_json(case_dir(case_id) / "expected" / "geometry_build.json")).bbox_si
    centre = [header.origin_m[k] + (header.nx - 1) * u[k] / 2 + (header.ny - 1) * v[k] / 2 for k in range(3)]
    assert all(bbox.min_m[k] - 1e-9 <= centre[k] <= bbox.max_m[k] + 1e-9 for k in range(3))
    solver = load_modules(case_id)["solver"]
    assert solver.f_start_hz <= header.freq_hz <= solver.f_stop_hz


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_field_slice_sample_order_is_i_plus_nx_j(case_id: str) -> None:
    """CD-041: sample (i, j) sits at ``origin + i*u + j*v`` and is stored at index ``i + nx*j``.

    The analytic field of the case is evaluated at positions taken from the header, so a
    file written in the other order (``j + ny*i``) fails here and not only by checksum.
    """
    header = payload(case_id, "field_slice")
    data = read_f32(case_dir(case_id) / header.data_f32_path)
    nx, ny = header.nx, header.ny
    assert nx != ny, "a square grid could hide a transposed array"
    spec = next(item for item in GEN.CASES if item.case_id == case_id)
    values = evaluate_table({e.name: e.expression for e in load_modules(case_id)["parameters"].parameters})
    field = GEN.slice_definition(spec, values)[3]

    def expected(i: int, j: int) -> float:
        point = [header.origin_m[k] + i * header.u_axis_m[k] + j * header.v_axis_m[k] for k in range(3)]
        return field(*point)

    samples = [(i, j) for i in range(0, nx, 7) for j in range(0, ny, 5)] + [(nx - 1, 0), (0, ny - 1), (nx - 1, ny - 1)]
    span = header.max_val - header.min_val
    tolerance = 2e-3 * span
    for i, j in samples:
        assert data[i + nx * j] == pytest.approx(expected(i, j), abs=tolerance), (i, j)
    # The check can tell the two orders apart: read the other way, samples disagree.
    transposed = [abs(data[j + ny * i] - expected(i, j)) > 10 * tolerance for i, j in samples]
    assert sum(transposed) >= len(samples) // 4


def test_wr90_field_slice_is_a_half_sine_along_u() -> None:
    """CD-041, without the generator: TE10 |E| is a half sine across the broad wall (u), flat-ish along v."""
    header = payload("rf3d_wr90_waveguide", "field_slice")
    data = read_f32(case_dir("rf3d_wr90_waveguide") / header.data_f32_path)
    nx, ny = header.nx, header.ny
    assert header.u_axis_m[0] > 0.0 and header.u_axis_m[1] == header.u_axis_m[2] == 0.0
    assert header.v_axis_m[2] > 0.0 and header.v_axis_m[0] == header.v_axis_m[1] == 0.0
    assert (nx - 1) * header.u_axis_m[0] == pytest.approx(0.02286, rel=1e-6), "u spans the WR-90 broad wall"
    for j in (0, ny // 2, ny - 1):
        row = [data[i + nx * j] for i in range(nx)]
        peak = max(row)
        assert row[0] == pytest.approx(0.0, abs=1e-3 * peak) and row[-1] == pytest.approx(0.0, abs=1e-3 * peak)
        for i in range(nx):
            assert row[i] / peak == pytest.approx(math.sin(math.pi * i / (nx - 1)), abs=0.03), (i, j)
    for i in (nx // 4, nx // 2):
        column = [data[i + nx * j] for j in range(ny)]
        assert min(column) > 0.95 * max(column), "along the guide the magnitude only ripples"


def test_sar_volume_float32_matches_header() -> None:
    case_id = "bio_sar_flat_phantom"
    sar = payload(case_id, "sar")
    nx, ny, nz = sar.dims
    path = case_dir(case_id) / sar.volume_f32_path
    assert path.stat().st_size == nx * ny * nz * 4
    volume = read_f32(path)
    assert all(v >= 0.0 and math.isfinite(v) for v in volume)
    peak_index = max(range(len(volume)), key=volume.__getitem__)
    assert volume[peak_index] == pytest.approx(sar.peak_w_kg, rel=1e-6)
    iz, rest = divmod(peak_index, nx * ny)
    iy, ix = divmod(rest, nx)
    lo, hi = sar.bbox_si.min_m, sar.bbox_si.max_m
    centre = [lo[k] + ((ix, iy, iz)[k] + 0.5) * (hi[k] - lo[k]) / (nx, ny, nz)[k] for k in range(3)]
    assert list(sar.peak_location_m) == pytest.approx(centre, abs=1e-9)
    assert all(lo[k] <= sar.peak_location_m[k] <= hi[k] for k in range(3))
    assert iz == 0, "the peak of a flat-phantom exposure sits in the first liquid layer"
    m = load_modules(case_id)
    assert m["post"].sar_averaging == f"ieee_1528_{sar.mass_g}g"
    probe = next(p for p in m["setup"].probes if p.kind == "sar_box" and p.sar_mass_g == sar.mass_g)
    assert probe.bbox_si == sar.bbox_si


def test_emc_payload_margin_and_limit_mask() -> None:
    case_id = "emc_slotted_enclosure"
    emc = payload(case_id, "emc")
    post = load_modules(case_id)["post"]
    assert emc.limit_mask_id == post.emc_limit_mask == "cispr32_class_b"
    assert post.measurement_distance_m == 3.0 and GEN.EMC_MASK_TABLE == "3m_quasi_peak"
    assert len(emc.freqs_hz) == len(emc.e_field_dbuv_m) == len(emc.limit_dbuv_m) > 1
    margins = [limit - field for limit, field in zip(emc.limit_dbuv_m, emc.e_field_dbuv_m)]
    worst = min(range(len(margins)), key=margins.__getitem__)
    assert emc.min_margin_db == pytest.approx(margins[worst], abs=1e-9)
    assert emc.worst_freq_hz == emc.freqs_hz[worst]
    bands = read_json(DECK_06)["limit_tables"][emc.limit_mask_id][GEN.EMC_MASK_TABLE]
    for freq, limit in zip(emc.freqs_hz, emc.limit_dbuv_m):
        matching = [b["limit_dbuv_m"] for b in bands if b["f_min_hz"] <= freq <= b["f_max_hz"]]
        assert matching and limit == min(matching)
    assert set(emc.limit_dbuv_m) == {40.0, 47.0}
    sparam = payload(case_id, "sparam")
    assert emc.freqs_hz == sparam.freqs_hz
    assert 6.9e8 <= emc.worst_freq_hz <= 7.16e8, "worst margin sits on the cavity/slot resonance"


@pytest.mark.parametrize("case_id", ["rf3d_patch_2g4", "wire_dipole_halfwave"])
def test_radiation_payload(case_id: str) -> None:
    rad = payload(case_id, "radiation")
    assert rad.peak_gain_dbi == max(max(row) for row in rad.gain_dbi)
    assert rad.theta_rad[0] == 0.0 and rad.theta_rad[-1] == pytest.approx(math.pi, abs=1e-9)
    assert rad.phi_rad[0] == 0.0 and rad.phi_rad[-1] == pytest.approx(2 * math.pi, abs=1e-9)
    assert rad.theta_rad == sorted(rad.theta_rad) and rad.phi_rad == sorted(rad.phi_rad)
    assert 0.0 < rad.efficiency <= 1.0
    assert rad.gain_dbi[0] == [rad.gain_dbi[0][0]] * len(rad.phi_rad), "the pole is a single direction"
    if case_id == "wire_dipole_halfwave":
        assert all(row == [row[0]] * len(row) for row in rad.gain_dbi), "doughnut is phi-independent"
        peak_row = max(range(len(rad.gain_dbi)), key=lambda i: rad.gain_dbi[i][0])
        assert rad.theta_rad[peak_row] == pytest.approx(math.pi / 2, abs=1e-9)
        assert 2.0 <= rad.peak_gain_dbi <= 2.3
        mirrored = [row[0] for row in reversed(rad.gain_dbi)]
        assert [row[0] for row in rad.gain_dbi] == pytest.approx(mirrored, abs=1e-6)
    else:
        assert rad.gain_dbi[0][0] == rad.peak_gain_dbi and 6.5 <= rad.peak_gain_dbi <= 7.5
        assert rad.freq_hz == pytest.approx(2.4e9)


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_sparam_payload_and_touchstone(case_id: str) -> None:
    m = load_modules(case_id)
    sparam = payload(case_id, "sparam")
    n = sparam.n_ports
    assert n == sum(1 for port in m["setup"].ports if port.kind != "plane_wave")
    solver = m["solver"]
    assert len(sparam.freqs_hz) == solver.f_points
    assert sparam.freqs_hz[0] == pytest.approx(solver.f_start_hz, rel=1e-12)
    assert sparam.freqs_hz[-1] == pytest.approx(solver.f_stop_hz, rel=1e-12)
    assert all(a < b for a, b in zip(sparam.freqs_hz, sparam.freqs_hz[1:]))
    assert sparam.z0_ohm == [50.0] * n
    for index in range(len(sparam.freqs_hz)):
        for in_port in range(n):
            column = [_s(sparam, index, out_port, in_port) for out_port in range(n)]
            assert all(abs(entry) <= 1.0 for entry in column)
            assert sum(abs(entry) ** 2 for entry in column) <= 1.0 + 1e-9
        if n == 2:
            assert _s(sparam, index, 1, 0) == _s(sparam, index, 0, 1)

    touchstone = run_dir(case_id) / "outputs" / f"sparam.s{n}p"
    assert m["post"].touchstone_export and touchstone.is_file()
    lines = touchstone.read_text(encoding="ascii").splitlines()
    options = [line for line in lines if line.startswith("#")]
    assert options == ["# Hz S RI R 50"]
    rows = [[float(tok) for tok in line.split()] for line in lines
            if line and not line.startswith(("!", "#"))]
    assert len(rows) == len(sparam.freqs_hz)
    order = [(0, 0)] if n == 1 else [(0, 0), (1, 0), (0, 1), (1, 1)]
    for index, row in enumerate(rows):
        expected = [sparam.freqs_hz[index]]
        for out_port, in_port in order:
            entry = _s(sparam, index, out_port, in_port)
            expected += [entry.real, entry.imag]
        assert len(row) == len(expected)
        assert row[0] == pytest.approx(expected[0], abs=1e-6)
        assert row[1:] == pytest.approx(expected[1:], abs=1e-9)


def test_sparam_physics_spot_checks() -> None:
    values = parameter_values("rf3d_wr90_waveguide")
    wr90 = payload("rf3d_wr90_waveguide", "sparam")
    cutoff = C0 / (2.0 * values["wg_width_a"])
    assert cutoff == pytest.approx(6.557e9, rel=5e-4)
    for index, freq in enumerate(wr90.freqs_hz):
        beta = 2.0 * math.pi * freq / C0 * math.sqrt(1.0 - (cutoff / freq) ** 2)
        s21 = _s(wr90, index, 1, 0)
        assert math.remainder(math.atan2(s21.imag, s21.real) + beta * values["wg_length"],
                              2.0 * math.pi) == pytest.approx(0.0, abs=1e-6)
        assert 20.0 * math.log10(abs(s21)) > -0.1
        assert 20.0 * math.log10(abs(_s(wr90, index, 0, 0))) < -30.0

    dipole = payload("wire_dipole_halfwave", "sparam")
    centre = len(dipole.freqs_hz) // 2
    assert len(dipole.freqs_hz) % 2 == 1
    assert dipole.freqs_hz[centre] == pytest.approx(parameter_values("wire_dipole_halfwave")["freq"], rel=1e-12)
    gamma = _s(dipole, centre, 0, 0)
    z_in = 50.0 * (1.0 + gamma) / (1.0 - gamma)
    assert z_in.real == pytest.approx(73.0, abs=1e-6) and z_in.imag == pytest.approx(42.5, abs=1e-6)

    patch = payload("rf3d_patch_2g4", "sparam")
    mags = [abs(_s(patch, i, 0, 0)) for i in range(len(patch.freqs_hz))]
    best = mags.index(min(mags))
    assert abs(patch.freqs_hz[best] - 2.4e9) / 2.4e9 < 0.015
    assert 20.0 * math.log10(mags[best]) < -15.0 and 20.0 * math.log10(max(mags)) > -3.0

    line = payload(PCB_CASE, "sparam")
    for index in range(len(line.freqs_hz)):
        assert 20.0 * math.log10(abs(_s(line, index, 0, 0))) < -15.0
        assert 20.0 * math.log10(abs(_s(line, index, 1, 0))) > -1.0


# --------------------------------------------------------------------------- 6. glb


def _read_mesh(glb: Glb, expect_color: bool) -> tuple[dict[int, str], list[tuple[float, float, float]]]:
    """Check every primitive and return (face id -> owning node_id, all positions)."""
    owner: dict[int, str] = {}
    positions: list[tuple[float, float, float]] = []
    doc = glb.doc
    assert doc["asset"]["version"] == "2.0"
    assert doc["scenes"][doc["scene"]]["nodes"] == list(range(len(doc["nodes"])))
    for node in doc["nodes"]:
        assert "rotation" not in node and "matrix" not in node, "Z-up data must not be rotated"
        mesh = doc["meshes"][node["mesh"]]
        assert len(mesh["primitives"]) == 1
        primitive = mesh["primitives"][0]
        attributes = primitive["attributes"]
        assert primitive.get("mode", 4) == 4
        assert set(attributes) == {"POSITION", "NORMAL", "_FACE_ID"} | ({"COLOR_0"} if expect_color else set())
        pos_acc, points = glb.accessor(attributes["POSITION"])
        nrm_acc, normals = glb.accessor(attributes["NORMAL"])
        face_acc, face_rows = glb.accessor(attributes["_FACE_ID"])
        idx_acc, index_rows = glb.accessor(primitive["indices"])
        assert (pos_acc["componentType"], pos_acc["type"]) == (5126, "VEC3")
        assert (face_acc["componentType"], face_acc["type"]) == (5125, "SCALAR")
        assert (idx_acc["componentType"], idx_acc["type"]) == (5125, "SCALAR")
        assert face_acc["count"] == pos_acc["count"] == nrm_acc["count"] == len(points)
        assert pos_acc["min"] == pytest.approx([min(p[k] for p in points) for k in range(3)], abs=0)
        assert pos_acc["max"] == pytest.approx([max(p[k] for p in points) for k in range(3)], abs=0)
        assert all(math.sqrt(sum(c * c for c in n)) == pytest.approx(1.0, abs=1e-6) for n in normals)
        face_ids = [row[0] for row in face_rows]
        indices = [row[0] for row in index_rows]
        assert len(indices) % 3 == 0 and indices and max(indices) < len(points)
        for tri in range(0, len(indices), 3):
            a, b, c = indices[tri:tri + 3]
            assert face_ids[a] == face_ids[b] == face_ids[c], "a triangle belongs to one face"
        if expect_color:
            col_acc, colors = glb.accessor(attributes["COLOR_0"])
            assert (col_acc["componentType"], col_acc["type"], col_acc["count"]) == (5126, "VEC4", len(points))
            assert all(0.0 <= component <= 1.0 for color in colors for component in color)
        for face_id in set(face_ids):
            assert face_id not in owner, "face ids are unique across the file"
            owner[face_id] = node["extras"]["node_id"]
        positions += points
    return owner, positions


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_glb_files_and_face_map(case_id: str) -> None:
    root = case_dir(case_id)
    m = load_modules(case_id)
    build_path = root / "expected" / "geometry_build.json"
    build = wire.GeometryBuildResult.model_validate(read_json(build_path))
    assert build_path.read_bytes() == serialize.canonical_bytes(build)
    preview_info = wire.MeshPreviewResult.model_validate(read_json(root / "expected" / "mesh_preview.json"))
    assert build.mesh_binary_path == "expected/mesh.glb"
    assert preview_info.preview_mesh_path == "expected/preview.glb"
    assert 0.0 < preview_info.min_quality <= 1.0 and preview_info.cell_count > 0

    raw_map = read_json(build_path)["face_map"]
    assert all(isinstance(key, str) for key in raw_map)
    assert set(raw_map) == {str(i) for i in range(len(raw_map))} and raw_map
    assert set(build.face_map) == set(range(len(raw_map)))

    rendered = rendered_nodes(m["geometry"])
    expected_extras = [{"node_id": str(n.id),
                        "material_id": None if n.material_id is None else str(n.material_id),
                        "kind": n.kind} for n in rendered]
    all_positions: list[tuple[float, float, float]] = []
    for filename, expect_color in (("mesh.glb", False), ("preview.glb", True)):
        glb = Glb(root / "expected" / filename)
        nodes = glb.doc["nodes"]
        assert len(nodes) == len(glb.doc["meshes"]) == len(rendered)
        assert [node["extras"] for node in nodes] == expected_extras
        assert all(set(node["extras"]) == {"node_id", "material_id", "kind"} for node in nodes)
        assert [node["name"] for node in nodes] == [n.name for n in rendered]
        owner, positions = _read_mesh(glb, expect_color)
        assert set(owner) == {int(key) for key in raw_map}
        for key, ref in raw_map.items():
            assert owner[int(key)] == ref["node_id"]
        all_positions = positions

    lo = [min(p[k] for p in all_positions) for k in range(3)]
    hi = [max(p[k] for p in all_positions) for k in range(3)]
    assert list(build.bbox_si.min_m) == pytest.approx(lo, abs=1e-6)
    assert list(build.bbox_si.max_m) == pytest.approx(hi, abs=1e-6)
    tags_per_node: dict[str, list[str]] = {}
    for ref in build.face_map.values():
        assert ref.selector_kind == "semantic_tag" and ref.semantic_tag
        assert math.sqrt(sum(c * c for c in ref.normal_si)) == pytest.approx(1.0, abs=1e-9)
        assert ref.area_si > 0.0
        assert all(build.bbox_si.min_m[k] - 1e-9 <= ref.centroid_si[k] <= build.bbox_si.max_m[k] + 1e-9
                   for k in range(3))
        tags_per_node.setdefault(str(ref.node_id), []).append(ref.semantic_tag)
    assert all(len(tags) == len(set(tags)) for tags in tags_per_node.values())
    assert set(tags_per_node) == {str(n.id) for n in rendered}

    # Semantic face references in setup.json point at real entries of the face map.
    entries = [ref.model_dump(mode="json") for ref in build.face_map.values()]
    semantic = [p.target for p in m["setup"].ports if p.target.selector_kind == "semantic_tag"]
    semantic += [f for b in m["setup"].boundaries for f in b.assigned_faces]
    for ref in semantic:
        assert ref.model_dump(mode="json") in entries


def test_glb_is_z_up_with_deck_dimensions() -> None:
    def extents(case_id: str) -> tuple[list[float], list[float]]:
        _, pts = _read_mesh(Glb(case_dir(case_id) / "expected" / "mesh.glb"), False)
        return ([min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)])

    lo, hi = extents("wire_dipole_halfwave")
    assert (lo[2], hi[2]) == (-0.25, 0.25)
    assert [hi[k] - lo[k] for k in (0, 1)] == pytest.approx([2e-6, 2e-6], rel=1e-5)
    lo, hi = extents("rf3d_wr90_waveguide")
    assert lo == pytest.approx([-0.01143, -0.00508, 0.0], abs=1e-7)
    assert hi == pytest.approx([0.01143, 0.00508, 0.05], abs=1e-7)
    lo, hi = extents("bio_sar_flat_phantom")
    assert hi[2] == pytest.approx(0.2, abs=1e-6), "liquid depth is along +Z"


# --------------------------------------------------------------------------- 7. transcripts


def test_transcript_records_are_canonical_and_validate() -> None:
    seen_ids: set[str] = set()
    request_methods: set[str] = set()
    notification_methods: set[str] = set()
    for path in transcript_paths():
        raw = path.read_bytes()
        assert raw.endswith(b"\n") and not raw.endswith(b"\n\n") and b"\r" not in raw
        lines = raw.decode("utf-8").splitlines()
        records = transcript(path.stem)
        assert len(lines) == len(records) > 0
        for number, (line, record) in enumerate(zip(lines, records), start=1):
            assert line == compact(record), f"{path.name}:{number} is not compact canonical JSON"
            assert record["id"] == f"{path.stem}-{number:04d}"
            assert record["id"] not in seen_ids
            seen_ids.add(record["id"])
            assert record["case_id"] is None or record["case_id"] in CASE_IDS
            method, params = record["method"], record["params"]
            if record["kind"] == "request":
                assert set(record) in (REQUEST_KEYS | {"result"}, REQUEST_KEYS | {"error"})
                request_methods.add(method)
                assert canon(wire.dump_wire(wire.validate_params(method, params))) == params
                if "result" in record:
                    validated = wire.validate_result(method, record["result"], query=params.get("query"))
                    assert canon(wire.dump_wire(validated)) == record["result"]
                else:
                    error = wire.JsonRpcError.model_validate(record["error"])
                    assert canon(wire.dump_wire(error)) == record["error"]
            else:
                assert record["kind"] == "notification" and set(record) == REQUEST_KEYS
                notification_methods.add(method)
                validated = wire.validate_notification(method, params)
                assert canon(wire.dump_wire(validated)) == params
            if "project_dir" in params:
                assert params["project_dir"] == f"{GEN.HOST_ROOT}/{record['case_id']}"
    assert request_methods == set(wire.METHOD_NAMES) and len(request_methods) == 14
    assert notification_methods == set(wire.NOTIFICATION_NAMES) and len(notification_methods) == 3
    queries = {r["params"]["query"] for r in all_records()
               if r["method"] == "emengine/results/load" and "result" in r}
    assert queries == set(wire.RESULTS_QUERIES) and len(queries) == 5


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_case_transcript_equals_the_files_on_disk(case_id: str) -> None:
    root, run = case_dir(case_id), run_dir(case_id)
    records = transcript(case_id)
    assert all(record["case_id"] == case_id for record in records)

    load = requests(case_id, "emengine/project/load")
    assert len(load) == 1
    on_disk = {"manifest": read_json(root / f"{case_id}.emengine")}
    for name, rel in wire.MODULE_FILES.items():
        on_disk[name] = read_json(root / rel) if (root / rel).is_file() else None
    # CD-054: one etag per module file that exists, the SHA-256 of its bytes on disk.
    on_disk["etags"] = {name: sha256(root / rel) for name, rel in wire.MODULE_FILES.items()
                        if (root / rel).is_file()}
    assert load[0]["result"] == on_disk
    assert (on_disk["stackup"] is not None) == (case_id == PCB_CASE)
    assert ("stackup" in on_disk["etags"]) == (case_id == PCB_CASE)
    assert len(on_disk["etags"]) == (7 if case_id == PCB_CASE else 6)
    assert wire.ABSENT_ETAG not in on_disk["etags"].values()

    assert requests(case_id, "emengine/project/validate")[0]["result"] == read_json(root / "expected" / "validate.json")
    builds = requests(case_id, "emengine/geometry/build")
    build_file = read_json(root / "expected" / "geometry_build.json")
    assert len(builds) == 2 and builds[0]["result"] == build_file
    assert "changed_node_ids" not in builds[0]["params"] or builds[0]["params"]["changed_node_ids"] is None
    changed = builds[1]["params"]["changed_node_ids"]
    assert changed and set(changed) <= {str(n.id) for n in load_modules(case_id)["geometry"].nodes}
    assert builds[1]["result"]["face_map"] == build_file["face_map"]
    preview = requests(case_id, "emengine/mesh/preview")[0]
    assert preview["result"] == read_json(root / "expected" / "mesh_preview.json")
    assert preview["params"]["solver_engine"] == load_modules(case_id)["solver"].engine

    metadata = read_json(run / "metadata.json")
    assert requests(case_id, "emengine/runs/list")[0]["result"] == {"runs": [metadata]}
    loads = [r for r in requests(case_id, "emengine/results/load")]
    assert {r["params"]["query"] for r in loads} == EXPECTED_PAYLOADS[case_id]
    for record in loads:
        assert record["params"]["run_id"] == run.name
        assert record["result"] == read_json(run / "outputs" / f"{record['params']['query']}.json")

    # Solve replay: the notifications right after the first solve/start are progress.jsonl.
    start_index = next(i for i, r in enumerate(records) if r["method"] == "emengine/solve/start")
    start = records[start_index]
    assert start["result"]["run_id"] == run.name
    assert start["result"]["log_path"] == f"runs/{run.name}/solver_raw.log"
    assert start["result"]["snapshot_dir"] == f"runs/{run.name}/input_snapshot"
    replay = []
    for record in records[start_index + 1:]:
        if record["kind"] != "notification" or record["method"] != "emengine/solve/event":
            break
        replay.append(record["params"])
    progress = [serialize.loads(line) for line in (run / "progress.jsonl").read_text(encoding="utf-8").splitlines()]
    assert replay == progress
    assert {event["kind"] for event in replay} == set(run_contract.EVENT_KINDS)

    # Every project-relative path named by a result or notification exists in the case.
    second_run = GEN.fixed_uuid7(f"{case_id}/run/2")
    project_fields = {name for name, kind in wire.PATH_FIELD_KINDS.items() if kind == "project"}
    checked = 0
    skipped_runs = 0
    for record in records:
        body = record.get("result", record["params"] if record["kind"] == "notification" else {})
        for key, value in walk(body):
            if key in project_fields and isinstance(value, str):
                if second_run in value:
                    # A cancelled or failed second run exists only in the transcript (see README).
                    assert case_id in TRANSCRIPT_ONLY_RUNS and not (root / "runs" / second_run).exists()
                    skipped_runs += 1
                    continue
                assert (root / value).exists(), f"{record['id']}: {key} -> {value}"
                checked += 1
    assert checked >= 5
    assert (skipped_runs > 0) == (case_id in TRANSCRIPT_ONLY_RUNS)


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_module_save_and_diagnostics_sequence(case_id: str) -> None:
    root = case_dir(case_id)
    records = list(transcript(case_id))
    all_saves = [i for i, r in enumerate(records) if r["method"] == "emengine/module/save"]
    saves = [i for i in all_saves if records[i]["params"]["module"] == "parameters"]
    # Every case saves ``parameters`` twice; one case adds the create-only ``stackup`` save
    # of test_rejected_first_save_of_an_absent_module (CD-054).
    assert len(saves) == 2 and saves == all_saves[:2]
    assert len(all_saves) == (3 if case_id == ABSENT_MODULE_SAVE_CASE else 2)
    good, bad = records[saves[0]], records[saves[1]]
    etag = sha256(root / wire.MODULE_FILES["parameters"])
    assert good["params"]["module"] == "parameters" and good["params"]["expected_etag"] == etag
    assert good["params"]["payload"] == read_json(root / wire.MODULE_FILES["parameters"])
    assert good["result"] == {"saved": True, "etag": etag, "diagnostics": []}
    after_good = records[saves[0] + 1:saves[0] + 3]
    assert [r["method"] for r in after_good] == ["emengine/project/diagnostics", "emengine/geometry/updated"]
    assert after_good[0]["params"]["diagnostics"] == []
    build_file = read_json(root / "expected" / "geometry_build.json")
    assert after_good[1]["params"]["face_map"] == build_file["face_map"]
    assert after_good[1]["params"]["bbox_si"] == build_file["bbox_si"]

    assert bad["result"]["saved"] is False and bad["result"]["etag"] == etag
    diagnostics = bad["result"]["diagnostics"]
    assert len(diagnostics) == 1 and diagnostics[0]["severity"] == "error"
    assert diagnostics[0]["code"] == int(ErrorCode.PARAM_SYNTAX)
    with pytest.raises(Exception) as caught:
        evaluate_parameter_table(models.ParameterTable.model_validate(bad["params"]["payload"]))
    assert getattr(caught.value, "code", None) == ErrorCode.PARAM_SYNTAX
    # 1R interim review (2026-12-14): the pointer must address the one value that was
    # broken, not merely some string in the payload.
    pointer = diagnostics[0]["json_pointer"]
    differing = _differing_pointers(good["params"]["payload"], bad["params"]["payload"])
    assert differing == [pointer], "the diagnostic pointer is the single path that differs from the good payload"
    assert re.fullmatch(r"/parameters/\d+/expression", pointer)
    target = _resolve_pointer(bad["params"]["payload"], pointer)
    before = _resolve_pointer(good["params"]["payload"], pointer)
    assert isinstance(target, str) and isinstance(before, str) and target != before
    with pytest.raises(Exception) as broken:
        evaluate_expression(target, dict(CONSTANTS))
    assert getattr(broken.value, "code", None) == ErrorCode.PARAM_SYNTAX
    row = _resolve_pointer(bad["params"]["payload"], pointer.rsplit("/", 1)[0])
    assert f"'{row['name']}'" in diagnostics[0]["message"]
    assert diagnostics[0]["file_rel_path"] == wire.MODULE_FILES["parameters"]
    follow = records[saves[1] + 1]
    assert follow["method"] == "emengine/project/diagnostics" and follow["params"]["diagnostics"] == diagnostics


def test_rejected_first_save_of_an_absent_module() -> None:
    """CD-054: a rejected create-only save of a module file that does not exist yet."""
    case_id = ABSENT_MODULE_SAVE_CASE
    root = case_dir(case_id)
    stackup_rel = wire.MODULE_FILES["stackup"]
    assert not (root / stackup_rel).exists()
    records = list(transcript(case_id))
    found = [(i, r) for i, r in enumerate(records)
             if r["method"] == "emengine/module/save" and r["params"]["module"] == "stackup"]
    assert len(found) == 1
    index, record = found[0]
    # No other transcript saves a module whose file is absent.
    for other in CASE_IDS:
        for r in requests(other, "emengine/module/save"):
            rel = wire.MODULE_FILES[r["params"]["module"]]
            assert (case_dir(other) / rel).is_file() or (other == case_id and r is record)
    assert wire.ABSENT_ETAG == hashlib.sha256(b"").hexdigest()
    assert record["params"]["expected_etag"] == wire.ABSENT_ETAG, "create only if the file is absent"
    result = wire.ModuleSaveResult.model_validate(record["result"])
    assert result.saved is False and result.etag == wire.ABSENT_ETAG
    (diagnostic,) = result.diagnostics
    assert diagnostic.severity == "error" and diagnostic.code is ErrorCode.SCHEMA_INVALID
    assert diagnostic.file_rel_path == stackup_rel
    # The pointer is the one the contract's own helper reports for this payload.
    with pytest.raises(Exception) as caught:
        wire.validate_module_payload("stackup", record["params"]["payload"])
    derived = diagnostics_from_validation_error(caught.value, stackup_rel, record["params"]["payload"])
    assert [d.json_pointer for d in derived] == [diagnostic.json_pointer] == ["/layers"]
    follow = records[index + 1]
    assert follow["method"] == "emengine/project/diagnostics"
    assert follow["params"]["diagnostics"] == record["result"]["diagnostics"]
    # The load result of the same case has no stackup etag, so the client knows the file is absent.
    (load,) = requests(case_id, "emengine/project/load")
    assert load["result"]["stackup"] is None and "stackup" not in load["result"]["etags"]


@pytest.mark.parametrize("case_id", sorted(set(TRANSCRIPT_ONLY_RUNS) - {"emc_slotted_enclosure"}))
def test_failed_run_sequence(case_id: str) -> None:
    """CD-061: a failed run ends with one fatal error event and one complete event; no stage fails."""
    status, code, exit_code, has_rss = TRANSCRIPT_ONLY_RUNS[case_id]
    records = list(transcript(case_id))
    on_disk = run_dir(case_id).name
    starts = requests(case_id, "emengine/solve/start")
    assert len(starts) == 2 and starts[0]["result"]["run_id"] == on_disk
    failed = starts[1]["result"]["run_id"]
    assert failed == GEN.fixed_uuid7(f"{case_id}/run/2") != on_disk
    assert not (case_dir(case_id) / "runs" / failed).exists()
    events = [run_contract.RUN_EVENT_ADAPTER.validate_python(r["params"]) for r in records
              if r["method"] == "emengine/solve/event" and r["params"]["run_id"] == failed]
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.timestamp for e in events] == sorted(e.timestamp for e in events)
    error, complete = events[-2], events[-1]
    assert isinstance(error, run_contract.ErrorEvent) and isinstance(complete, run_contract.CompleteEvent)
    assert sum(isinstance(e, run_contract.CompleteEvent) for e in events) == 1
    assert [e.fatal for e in events if isinstance(e, run_contract.ErrorEvent)] == [True]
    assert int(error.code) == code and complete.status == status and complete.exit_code == exit_code
    assert (complete.peak_rss_mb is not None) == has_rss
    # The stage that was running has a "started" event and no "completed" event.
    stages = [e for e in events if isinstance(e, run_contract.StageEvent)]
    open_stages = {e.stage for e in stages if e.status == "started"} - {
        e.stage for e in stages if e.status == "completed"}
    assert open_stages == {"solve"}
    assert not any(isinstance(e, run_contract.ArtifactEvent) for e in events)
    listings = requests(case_id, "emengine/runs/list")
    assert len(listings) == 2
    assert [(r["run_id"], r["status"]) for r in listings[1]["result"]["runs"]] == [
        (on_disk, "completed"), (failed, status)]
    metadata = models.RunMetadata.model_validate(listings[1]["result"]["runs"][1])
    assert (metadata.exit_code, metadata.wall_time_s, metadata.peak_rss_mb) == (
        complete.exit_code, complete.wall_time_s, complete.peak_rss_mb)
    # The error catalogue asks for the results of exactly this run and gets the same code.
    (asked,) = [r for r in transcript("errors") if r["error"]["code"] == code]
    assert asked["method"] == "emengine/results/load" and asked["params"]["run_id"] == failed
    assert asked["case_id"] == case_id and asked["error"]["message"] == error.message


def test_replay_keys_repeat_only_where_the_readme_says() -> None:
    """CD-060: the mock matches (method, case_id, params); repeats are answered in file order."""
    def key(record: dict[str, Any]) -> tuple[str, Any, str]:
        return record["method"], record["case_id"], json.dumps(record["params"], sort_keys=True)

    replay_keys: set[tuple[str, Any, str]] = set()
    for stem in ["global", *CASE_IDS]:
        counts: dict[tuple[str, Any, str], int] = {}
        for record in transcript(stem):
            if record["kind"] == "request":
                counts[key(record)] = counts.get(key(record), 0) + 1
        repeated = sorted({k[0] for k, count in counts.items() if count > 1})
        if stem in TRANSCRIPT_ONLY_RUNS:
            assert set(repeated) <= {"emengine/solve/start", "emengine/runs/list"} and repeated, stem
        else:
            assert repeated == [], stem
        assert all(count <= 2 for count in counts.values())
        replay_keys |= set(counts)
    # Six protocol-error records can be matched by params; ``internal_error`` shares its key
    # with a successful record and ``run_already_active`` depends on state: both are injected.
    protocol = [json.loads(line) for line in
                (CONTRACT / "rpc_transcript" / f"{PROTOCOL_STEM}.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len({key(r) for r in protocol}) == len(protocol) == 8
    assert {r["condition"] for r in protocol if key(r) in replay_keys} == {"internal_error"}
    # The error catalogue is injection-only because most of its keys do collide.
    assert {key(r) for r in transcript("errors")} & replay_keys


def test_transcript_only_runs_are_the_documented_ones() -> None:
    for case_id in CASE_IDS:
        starts = requests(case_id, "emengine/solve/start")
        assert len(starts) == (2 if case_id in TRANSCRIPT_ONLY_RUNS else 1)
        completes = [r["params"]["status"] for r in transcript(case_id)
                     if r["method"] == "emengine/solve/event" and r["params"]["kind"] == "complete"]
        expected = ["completed"] + ([TRANSCRIPT_ONLY_RUNS[case_id][0]] if case_id in TRANSCRIPT_ONLY_RUNS else [])
        assert completes == expected
    # Every status of the complete event is shown by some transcript.
    shown = {"completed"} | {entry[0] for entry in TRANSCRIPT_ONLY_RUNS.values()}
    assert shown == set(get_args(run_contract.CompleteEvent.model_fields["status"].annotation))
    # No error record asks for the results of a run that runs/list reports as completed.
    completed = {run_dir(c).name for c in CASE_IDS}
    for record in transcript("errors"):
        if record["method"] == "emengine/results/load":
            assert record["params"]["run_id"] not in completed, record["id"]


def _resolve_pointer(document: Any, pointer: str) -> Any:
    """Follow an RFC 6901 pointer (no escapes are needed by the fixtures)."""
    target = document
    for token in pointer.lstrip("/").split("/"):
        target = target[int(token)] if isinstance(target, list) else target[token]
    return target


def _differing_pointers(left: Any, right: Any, prefix: str = "") -> list[str]:
    """JSON pointers of every leaf (or shape difference) where two documents differ."""
    if isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys():
        found: list[str] = []
        for key in left:
            found += _differing_pointers(left[key], right[key], f"{prefix}/{key}")
        return found
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        found = []
        for index, (a, b) in enumerate(zip(left, right)):
            found += _differing_pointers(a, b, f"{prefix}/{index}")
        return found
    return [] if left == right and type(left) is type(right) else [prefix]


def test_differing_pointers_helper_reports_exact_paths() -> None:
    base = {"parameters": [{"name": "a", "expression": "1"}, {"name": "b", "expression": "2"}]}
    other = json.loads(json.dumps(base))
    assert _differing_pointers(base, other) == []
    other["parameters"][1]["expression"] = "2 +"
    assert _differing_pointers(base, other) == ["/parameters/1/expression"]
    assert _resolve_pointer(other, "/parameters/1/expression") == "2 +"
    other["parameters"].append({})
    assert _differing_pointers(base, other) == ["/parameters"]


def test_pcb_eda_import_record() -> None:
    root = case_dir(PCB_CASE)
    m = load_modules(PCB_CASE)
    (record,) = requests(PCB_CASE, "emengine/eda/import")
    assert record["params"]["file_path"] == KICAD_FILE and record["params"]["format"] == "kicad_pcb"
    assert (root / record["params"]["file_path"]).is_file()
    node = next(n for n in m["geometry"].nodes if isinstance(n, models.ImportEdaNode))
    result = record["result"]
    assert result["geometry_node_id"] == str(node.id)
    assert result["stackup_path"] == wire.MODULE_FILES["stackup"] == node.stackup_ref
    assert result["candidate_ports"] == canon([p.model_dump(mode="json") for p in m["setup"].ports])
    layers = {layer.source_layer_name for layer in m["stackup"].layers if layer.kind == "conductor"}
    assert set(result["imported_layers"]) == layers == {"F.Cu", "B.Cu"}
    kicad = (root / KICAD_FILE).read_text(encoding="utf-8")
    assert kicad.startswith("(kicad_pcb") and all(f'"{layer}"' in kicad for layer in layers)
    assert all(not requests(c, "emengine/eda/import") for c in CASE_IDS if c != PCB_CASE)


def test_cancelled_run_sequence_in_emc_transcript() -> None:
    case_id = "emc_slotted_enclosure"
    records = list(transcript(case_id))
    on_disk = run_dir(case_id).name
    starts = requests(case_id, "emengine/solve/start")
    assert len(starts) == 2 and starts[0]["result"]["run_id"] == on_disk
    cancelled = starts[1]["result"]["run_id"]
    assert cancelled == GEN.fixed_uuid7(f"{case_id}/run/2") != on_disk
    assert not (case_dir(case_id) / "runs" / cancelled).exists()
    (cancel,) = requests(case_id, "emengine/solve/cancel")
    assert cancel["params"] == {"run_id": cancelled} and cancel["result"] == {"cancelled": True}
    cancel_index = records.index(cancel)
    events = [(i, r["params"]) for i, r in enumerate(records)
              if r["method"] == "emengine/solve/event" and r["params"]["run_id"] == cancelled]
    assert [e["seq"] for _, e in events] == list(range(len(events)))
    before = [e for i, e in events if i < cancel_index]
    after = [e for i, e in events if i > cancel_index]
    assert before and all(e["kind"] in ("stage", "metric") for e in before)
    assert [e["kind"] for e in after] == ["error", "complete"]
    assert after[0]["code"] == int(ErrorCode.SOLVER_CANCELLED) == -32013 and after[0]["fatal"] is True
    assert after[1]["status"] == "cancelled"
    listings = requests(case_id, "emengine/runs/list")
    assert len(listings) == 2
    assert [(r["run_id"], r["status"]) for r in listings[1]["result"]["runs"]] == [
        (on_disk, "completed"), (cancelled, "cancelled")]
    assert all(not requests(c, "emengine/solve/cancel") for c in CASE_IDS if c != case_id)


def test_global_transcript_health_create_and_packages() -> None:
    health_file = read_json(CONTRACT / "health.json")
    health = wire.HealthResult.model_validate(health_file)
    assert (CONTRACT / "health.json").read_bytes() == serialize.canonical_bytes(health)
    assert set(health_file) == {"schema_version", "python_version", "runtimes"}
    assert health_file["schema_version"] == models.SCHEMA_VERSION == "1.0.1"  # CD-054
    assert set(health_file["runtimes"]) == {"kernel", "emerge", "openems", "nec2c", "gmsh", "build123d"}
    assert all(type(value) is bool for value in health_file["runtimes"].values())
    (record,) = requests("global", "emengine/health")
    assert record["params"] == {} and record["result"] == health_file

    creates = requests("global", "emengine/project/create")
    assert {r["params"]["domain_profile"] for r in creates} == _literal(models.ProjectManifest, "domain_profile")
    assert len(creates) == 4
    for record in creates:
        case_id = record["params"]["template_id"]
        assert case_id in CASE_IDS and record["params"]["name"] == case_id == record["case_id"]
        manifest = read_json(CONTRACT / case_id / f"{case_id}.emengine")
        assert record["result"]["manifest"] == manifest
        assert manifest["domain_profile"] == record["params"]["domain_profile"]
        assert record["result"]["project_file"] == f"{GEN.HOST_ROOT}/{case_id}/{case_id}.emengine"

    listings = requests("global", "emengine/packages/list")
    assert len(listings) == 2
    full = next(r for r in listings if r["params"] == {"domain": None, "filter": None})
    filtered = next(r for r in listings if r is not full)
    packages = full["result"]["packages"]
    assert {p["kind"] for p in packages} == _literal(models.PackageManifest, "kind")
    assert len({(p["package_id"], p["version"]) for p in packages}) == len(packages)
    assert all(re.fullmatch(r"[0-9a-f]{64}", p["sha256"]) and p["ed25519_sig"] for p in packages)
    assert filtered["params"]["domain"] in CASE_DOMAINS
    assert filtered["result"]["packages"] and all(p in packages for p in filtered["result"]["packages"])
    assert len(filtered["result"]["packages"]) < len(packages)
    (install,) = requests("global", "emengine/packages/install")
    assert (install["params"]["package_id"], install["params"]["version"]) in {
        (p["package_id"], p["version"]) for p in packages}
    assert install["result"]["verified_ed25519"] is True and install["result"]["verified_sha256"] is True


CASE_DOMAINS = {"rf_3d", "pcb_rfic", "bio_sar", "emc_emi"}
# CD-060: which error records carry no diagnostic, and which name the run as a whole.
NO_FILE_ERROR_CODES = {ErrorCode.PKG_SIGNATURE_INVALID}
RUN_LEVEL_ERROR_CODES = {ErrorCode.PROCESS_KILLED_OOM, ErrorCode.PROCESS_CRASHED,
                         ErrorCode.SOLVER_DIVERGED, ErrorCode.SOLVER_CANCELLED}


# --------------------------------------------------------------------------- 8. errors


def test_error_cases_cover_the_sixteen_frozen_codes() -> None:
    frozen = {int(code) for code in ErrorCode}
    assert frozen == set(range(-32016, -32000)) and len(frozen) == 16
    records = transcript("errors")
    assert [r["error"]["code"] for r in records] == list(range(-32001, -32017, -1))
    files = sorted(p.name for p in (CONTRACT / "error_cases").iterdir())
    assert files == sorted(f"{abs(int(c))}_{c.name.lower()}.json" for c in ErrorCode) and len(files) == 16
    file_codes: set[int] = set()
    quick_fixes = 0
    for record in records:
        code = ErrorCode(record["error"]["code"])
        path = CONTRACT / "error_cases" / f"{abs(int(code))}_{code.name.lower()}.json"
        assert path.read_bytes() == serialize.canonical_bytes(record)
        file_codes.add(read_json(path)["error"]["code"])
        assert record["kind"] == "request" and "result" not in record
        assert record["method"] in wire.METHOD_NAMES and record["case_id"] in CASE_IDS
        error = wire.JsonRpcError.model_validate(record["error"])
        assert error.code is code and error.message and error.data is not None
        # CD-060: a failure that concerns no project file carries no diagnostic; every
        # other error names exactly one file of its case.
        assert len(error.data.diagnostics) == (0 if code in NO_FILE_ERROR_CODES else 1)
        if code in RUN_LEVEL_ERROR_CODES:
            (run_diag,) = error.data.diagnostics
            assert (run_diag.file_rel_path, run_diag.json_pointer) == (wire.MODULE_FILES["solver"], "")
            assert record["method"] == "emengine/results/load"
        for diagnostic in error.data.diagnostics:
            assert diagnostic.code is code and diagnostic.severity == "error" and diagnostic.message
            assert (CONTRACT / record["case_id"] / diagnostic.file_rel_path).is_file()
            quick_fixes += diagnostic.quick_fix is not None
            if diagnostic.node_id is not None:
                node_ids = {str(n.id) for n in load_modules(record["case_id"])["geometry"].nodes}
                assert diagnostic.node_id in node_ids
        response = wire.JsonRpcErrorResponse.model_validate(
            {"jsonrpc": "2.0", "id": record["id"], "error": record["error"]})
        assert canon(wire.dump_wire(response))["error"] == record["error"]
    assert file_codes == frozen == {r["error"]["code"] for r in records}
    assert quick_fixes >= 4
    assert len({r["error"]["message"] for r in records}) == 16

    # No method-level transcript carries a code outside the closed set; the protocol codes
    # appear only in protocol_errors.jsonl (test_protocol_error_records_follow_the_condition_table).
    for record in all_records():
        if "error" in record:
            assert record["error"]["code"] in frozen
        for key, value in walk(record):
            if key == "code":
                assert value in frozen


# --------------------------------------------------------------------------- 8b. protocol errors


def test_protocol_error_records_follow_the_condition_table() -> None:
    """CD-060: one record per condition a request object can show, with the table's code."""
    path = CONTRACT / "rpc_transcript" / f"{PROTOCOL_STEM}.jsonl"
    raw = path.read_bytes()
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n") and b"\r" not in raw
    lines = raw.decode("utf-8").split("\n")[:-1]
    records = [serialize.loads(line) for line in lines]
    table = dict(wire.PROTOCOL_ERROR_CONDITIONS)
    protocol = {int(code) for code in wire.ProtocolErrorCode}
    assert protocol == {-32700, -32600, -32601, -32602, -32603}
    assert set(table.values()) == set(wire.ProtocolErrorCode), "every protocol code has a condition"
    below_method_layer = {"parse_error", "invalid_request"}
    assert [r["condition"] for r in records] and {r["condition"] for r in records} == set(table) - below_method_layer
    assert len(records) == len(table) - len(below_method_layer)
    other_ids = {r["id"] for r in all_records()}
    for number, (line, record) in enumerate(zip(lines, records, strict=True), start=1):
        assert line == compact(record)
        assert set(record) == REQUEST_KEYS | {"condition", "error"}
        assert record["id"] == f"{PROTOCOL_STEM}-{number:04d}" and record["id"] not in other_ids
        assert record["kind"] == "request"
        assert record["case_id"] is None or record["case_id"] in CASE_IDS
        error = wire.JsonRpcError.model_validate(record["error"])
        assert canon(wire.dump_wire(error)) == record["error"]
        assert int(error.code) == int(table[record["condition"]]) and int(error.code) in protocol
        assert error.message and error.data is not None and error.data.diagnostics == []
        response = wire.JsonRpcErrorResponse.model_validate(
            {"jsonrpc": "2.0", "id": record["id"], "error": record["error"]})
        assert canon(wire.dump_wire(response))["error"] == record["error"]
    assert len({r["error"]["message"] for r in records}) == len(records)
    by_condition = {r["condition"]: r for r in records}
    assert {r["error"]["code"] for r in records} == {-32601, -32602, -32603}

    # The request really is what its condition says.
    unknown = by_condition["method_not_found"]
    assert unknown["method"] not in wire.METHOD_NAMES and unknown["method"] not in wire.NOTIFICATION_NAMES
    for condition, record in by_condition.items():
        if condition != "method_not_found":
            assert record["method"] in wire.METHOD_NAMES
        if condition in ("method_not_found", "params_invalid"):
            continue
        # Valid params: the fault is elsewhere (an unknown id, a missing result, a state).
        wire.validate_params(record["method"], record["params"])
    bad = by_condition["params_invalid"]
    with pytest.raises(Exception):
        wire.validate_params(bad["method"], bad["params"])
    assert not (CONTRACT / by_condition["project_not_found"]["params"]["project_dir"].rsplit("/", 1)[1]).exists()
    assert by_condition["project_not_found"]["case_id"] is None
    wr90 = "rf3d_wr90_waveguide"
    known_runs = {r["params"]["run_id"] for c in CASE_IDS for r in transcript(c)
                  if r["method"] == "emengine/solve/event"}
    assert by_condition["run_not_found"]["params"]["run_id"] not in known_runs
    missing = by_condition["result_not_available"]
    assert missing["case_id"] == wr90 and missing["params"]["run_id"] == run_dir(wr90).name
    assert missing["params"]["query"] not in EXPECTED_PAYLOADS[wr90]
    listed = {(p["package_id"], p["version"]) for r in requests("global", "emengine/packages/list")
              for p in r["result"]["packages"]}
    absent = by_condition["package_not_found"]["params"]
    assert (absent["package_id"], absent["version"]) not in listed
    assert by_condition["run_already_active"]["method"] == "emengine/solve/start"


def test_compact_form_escapes_the_three_unicode_line_separators() -> None:
    """CD-058: one record is one line for every reader (str.splitlines, Node readline)."""
    value = {"message": "a\u0085b\u2028c\u2029d", "k\u2028": [1.0, None]}
    line = compact(value)
    assert line == serialize.dumps_line(value)
    assert line == '{"k\\u2028":[1.0,null],"message":"a\\u0085b\\u2028c\\u2029d"}'
    assert len(line.splitlines()) == 1 and serialize.loads(line) == value
    # The generator's own writers (CD-058 names the transcript writer), not only this file's helper.
    assert GEN.compact(value) == line
    assert GEN.jsonl([value, value]) == (line + "\n" + line + "\n").encode("utf-8")
    # No fixture line needs the escape today; a raw separator would split a record.
    for path in sorted((CONTRACT / "rpc_transcript").glob("*.jsonl")) + sorted(CONTRACT.glob("*/runs/*/progress.jsonl")):
        text = path.read_text(encoding="utf-8")
        assert not any(char in text for char in "\u0085\u2028\u2029"), path.name
        assert len(text.splitlines()) == text.count("\n")


# --------------------------------------------------------------------------- 9. UI surfaces


SURFACE_COVERAGE: dict[str, tuple[tuple[str, str], ...]] = {
    "Start Page": (("glob", "health.json"), ("method", "emengine/health"),
                   ("method", "emengine/project/load")),
    "New Project Wizard": (("method", "emengine/project/create"),),
    "3D CAD / Field Viewport": (
        ("glob", "*/expected/mesh.glb"), ("glob", "*/expected/preview.glb"),
        ("glob", "*/expected/geometry_build.json"), ("glob", "*/runs/*/outputs/field_slice.f32"),
        ("glob", "*/runs/*/outputs/sar_volume.f32"), ("method", "emengine/geometry/build"),
        ("method", "emengine/geometry/updated")),
    "Parameter Inspector": (("glob", "*/01_Geometry/parameters.json"),),
    "Material Inspector": (("glob", "*/02_Materials/materials.json"),),
    "Stackup Inspector": (("glob", "*/01_Geometry/stackup.json"), ("method", "emengine/eda/import")),
    "Port Inspector": (("glob", "*/03_Boundaries_Ports/setup.json"),),
    "Boundary Inspector": (("glob", "*/03_Boundaries_Ports/setup.json"),),
    "Solver Inspector": (("glob", "*/04_Mesh_Solver/solver.json"), ("method", "emengine/mesh/preview")),
    "Post-Processor": (
        ("glob", "*/05_PostProcessing/post.json"), ("glob", "*/runs/*/outputs/sparam.json"),
        ("glob", "*/runs/*/outputs/sparam.s2p"), ("glob", "*/runs/*/outputs/radiation.json"),
        ("glob", "*/runs/*/outputs/sar.json"), ("glob", "*/runs/*/outputs/emc.json"),
        ("method", "emengine/results/load"), ("method", "emengine/runs/list")),
    "Solver Monitor": (
        ("glob", "*/runs/*/progress.jsonl"), ("glob", "*/runs/*/solver_raw.log"),
        ("method", "emengine/solve/start"), ("method", "emengine/solve/cancel"),
        ("method", "emengine/solve/event")),
    "Packages Browser": (("method", "emengine/packages/list"), ("method", "emengine/packages/install")),
    "JSON Module Editor": (
        ("method", "emengine/module/save"), ("method", "emengine/project/validate"),
        ("method", "emengine/project/diagnostics")),
    "Check Python Runtime": (("glob", "health.json"), ("method", "emengine/health")),
}


def test_every_normative_ui_surface_has_fixture_evidence() -> None:
    text = UI_CONTEXT.read_text(encoding="utf-8")
    section = text.split("## 2. Screens and Panels", 1)[1].split("\n## ", 1)[0]
    rows = [line.split("|")[1].strip() for line in section.splitlines() if line.startswith("|")]
    assert rows[0] == "Surface" and set(rows[1]) <= set("-: ")
    surfaces = rows[2:]
    assert len(surfaces) == len(set(surfaces)) == 14
    assert set(surfaces) == set(SURFACE_COVERAGE)
    methods = {record["method"] for record in all_records()}
    known = set(wire.METHOD_NAMES) | set(wire.NOTIFICATION_NAMES)
    for surface, evidence in SURFACE_COVERAGE.items():
        assert evidence, surface
        for kind, value in evidence:
            if kind == "glob":
                assert any(p.is_file() for p in CONTRACT.glob(value)), f"{surface}: no file for {value}"
            else:
                assert kind == "method" and value in known
                assert value in methods, f"{surface}: no transcript record for {value}"
    # Every method and notification of the registry backs at least one surface.
    cited = {value for evidence in SURFACE_COVERAGE.values() for kind, value in evidence if kind == "method"}
    assert cited == known


# --------------------------------------------------------------------------- 10. manifest


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_manifest_lists_every_file_with_matching_checksum() -> None:
    path = CONTRACT / "manifest.json"
    manifest = read_json(path)
    assert path.read_bytes() == serialize.canonical_bytes(manifest)
    assert {k: v for k, v in manifest.items() if k != "files"} == {
        "schema_version": "1.0.1", "tier": "contract", "provenance": "synthetic",
        "generator": "tools/fixtures/generate_contract.py"}
    assert (ROOT / manifest["generator"]).is_file()
    entries = manifest["files"]
    paths = [entry["path"] for entry in entries]
    assert paths == sorted(paths) and len(set(paths)) == len(paths)
    on_disk = set(_tree(CONTRACT)) - {"manifest.json", "README.md"}
    assert set(paths) == on_disk, "manifest and tree must list exactly the same files"
    for entry in entries:
        assert set(entry) == {"path", "sha256", "size_bytes", "case_id", "schema_version", "provenance"}
        file = CONTRACT / entry["path"]
        assert entry["sha256"] == sha256(file) and entry["size_bytes"] == file.stat().st_size
        assert entry["schema_version"] == "1.0.1" and entry["provenance"] == "synthetic"
        first = entry["path"].split("/", 1)[0]
        assert entry["case_id"] == (first if first in CASE_IDS else None)
    assert {entry["case_id"] for entry in entries} == set(CASE_IDS) | {None}


def test_text_files_are_lf_utf8_and_machine_independent() -> None:
    suffixes = {p.suffix for p in CONTRACT.rglob("*") if p.is_file()} - {".md"}
    assert suffixes == TEXT_SUFFIXES | BINARY_SUFFIXES
    for path in sorted(CONTRACT.rglob("*")):
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        data = path.read_bytes()
        assert b"\r" not in data and not data.startswith(b"\xef\xbb\xbf") and b"\x00" not in data
        assert data.endswith(b"\n") and not data.endswith(b"\n\n")
        text = data.decode("utf-8")
        assert "\\" not in text, f"{path}: backslash"
        assert "Users" not in text and "/home/" not in text and "AppData" not in text
        assert re.search(r"[A-Za-z]:[\\/]", text) is None, f"{path}: drive-letter path"
        assert "localhost" not in text and "@" not in text


# --------------------------------------------------------------------------- 11. generator


def test_generator_reproduces_the_committed_bytes(tmp_path: Path) -> None:
    first = GEN.build_all()
    assert first == GEN.build_all()
    committed = _tree(CONTRACT)
    committed.pop("README.md")
    assert set(first) == set(committed)
    for rel, data in first.items():
        assert committed[rel] == data, f"{rel} differs from the generator output"

    for name in ("a", "b"):
        result = subprocess.run(
            [sys.executable, str(GENERATOR_PATH), "--out-dir", str(tmp_path / name)],
            capture_output=True, text=True, cwd=str(tmp_path), check=False)
        assert result.returncode == 0, result.stderr
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b") == first

    clean = subprocess.run([sys.executable, str(GENERATOR_PATH), "--check"],
                           capture_output=True, text=True, cwd=str(tmp_path), check=False)
    assert clean.returncode == 0, clean.stderr

    drift = tmp_path / "drift"
    shutil.copytree(tmp_path / "a", drift)
    stale = drift / CASE_IDS[0] / wire.MODULE_FILES["parameters"]
    stale.write_bytes(stale.read_bytes() + b" ")
    (drift / CASE_IDS[1] / "unexpected.json").write_bytes(b"{}\n")
    (drift / "health.json").unlink()
    dirty = subprocess.run([sys.executable, str(GENERATOR_PATH), "--check", "--out-dir", str(drift)],
                           capture_output=True, text=True, cwd=str(tmp_path), check=False)
    assert dirty.returncode == 1
    assert f"stale: {CASE_IDS[0]}/{wire.MODULE_FILES['parameters']}" in dirty.stderr
    assert f"unexpected: {CASE_IDS[1]}/unexpected.json" in dirty.stderr
    assert "missing: health.json" in dirty.stderr
    assert "stale: manifest.json" not in dirty.stderr

    # Regenerating over the drifted tree repairs it and removes the stray file.
    repair = subprocess.run([sys.executable, str(GENERATOR_PATH), "--out-dir", str(drift)],
                            capture_output=True, text=True, cwd=str(tmp_path), check=False)
    assert repair.returncode == 0 and _tree(drift) == first


def test_generator_ids_are_fixed_uuid7_and_cases_match() -> None:
    assert tuple(GEN.CASE_IDS) == CASE_IDS
    value = uuid.UUID(GEN.fixed_uuid7("a/b"))
    assert value.version == 7 and value.variant == uuid.RFC_4122
    assert GEN.fixed_uuid7("a/b") == GEN.fixed_uuid7("a/b") != GEN.fixed_uuid7("a/c")
    assert (value.int >> 80) == GEN.BASE_MS == 1_797_206_400_000  # 2026-12-14T00:00:00Z
    source = GENERATOR_PATH.read_text(encoding="utf-8")
    for banned in ("import random", "datetime.now", "uuid4(", "uuid7(", "time.time", "eval(", "exec("):
        assert banned not in source.replace("fixed_uuid7(", "fixed_id(")
    for solver in ("emerge", "gmsh", "openems", "nec2c", "palace", "CSXCAD"):
        assert re.search(rf"^\s*(import|from)\s+{solver}\b", source, flags=re.MULTILINE) is None


# ---------------------------------------------------------------------------
# 1R interim review (2026-12-14)
# ---------------------------------------------------------------------------


def test_generator_writes_atomically_and_removes_stale_files_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 28: temp file + os.replace; an interrupted run leaves whole files only."""
    case = GEN.CASE_IDS[0]
    old_files = {"manifest.json": b"old manifest\n", f"{case}/keep.json": b"old\n", f"{case}/stale.json": b"stale\n"}
    for rel, data in old_files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(data)
    (tmp_path / "README.md").write_bytes(b"hand written\n")
    new_files = {
        "manifest.json": b"new manifest\n",
        f"{case}/keep.json": b"new\n",
        f"{case}/sub/added.json": b"added\n",
    }

    real_replace = GEN.os.replace

    def failing_replace(src: Any, dst: Any) -> None:
        if Path(dst).name == "added.json":
            raise OSError("simulated crash")
        real_replace(src, dst)

    monkeypatch.setattr(GEN.os, "replace", failing_replace)
    with pytest.raises(OSError, match="simulated crash"):
        GEN.write(tmp_path, new_files)
    # Interrupted: every file is whole (old or new bytes), the stale file and the old
    # manifest are still there, and no temp file is left behind.
    assert (tmp_path / "manifest.json").read_bytes() == b"old manifest\n"
    assert (tmp_path / case / "stale.json").read_bytes() == b"stale\n"
    assert (tmp_path / case / "keep.json").read_bytes() in (b"old\n", b"new\n")
    assert not (tmp_path / case / "sub" / "added.json").exists()
    assert not [p for p in tmp_path.rglob("*") if p.name.endswith(".tmp")]

    calls: list[str] = []

    def recording_replace(src: Any, dst: Any) -> None:
        assert Path(src).parent == Path(dst).parent, "temp file is created next to its target"
        assert (tmp_path / case / "stale.json").exists(), "stale files go only after every write"
        calls.append(Path(dst).name)
        real_replace(src, dst)

    monkeypatch.setattr(GEN.os, "replace", recording_replace)
    GEN.write(tmp_path, new_files)
    assert calls and calls[-1] == "manifest.json", "the manifest is replaced last"
    assert {rel: (tmp_path / rel).read_bytes() for rel in new_files} == new_files
    assert not (tmp_path / case / "stale.json").exists()
    assert (tmp_path / "README.md").read_bytes() == b"hand written\n"
    assert GEN.check(tmp_path, new_files) == []
    assert not [p for p in tmp_path.rglob("*") if p.name.endswith(".tmp")]

    # Current files are not rewritten.
    calls.clear()
    GEN.write(tmp_path, new_files)
    assert calls == []


def test_generator_source_never_writes_fixture_files_in_place() -> None:
    source = GENERATOR_PATH.read_text(encoding="utf-8")
    assert 'open(path, "wb")' not in source
    assert "os.replace(" in source and "tempfile.mkstemp(" in source


def test_microstrip_eps_eff_is_the_deck_reference_value() -> None:
    """Finding 34: the fixture and deck 04 state one effective permittivity."""
    deck = serialize.loads((ROOT / "benchmarks" / "decks" / "04_microstrip.json").read_bytes())
    (ref,) = [r for r in deck["references"] if r["id"] == "ref_line_synthesized_z0"]
    table = load_modules(PCB_CASE)["parameters"]
    (row,) = [p for p in table.parameters if p.name == "eps_eff"]
    assert row.evaluated_si == ref["inputs"]["eps_eff"] == 2.786573270239
    assert "sqrt" not in row.expression, "no second closed-form estimate next to the deck value"
    assert GEN.DECK_REFERENCE_INPUT_CHECKS[PCB_CASE] == (("eps_eff", "ref_line_synthesized_z0", "eps_eff"),)


def test_fixture_cylinders_equal_the_deck_cylinders() -> None:
    """Finding 29: decks use the CD-017 base-face convention, so no conversion happens."""
    assert "geometric centre" not in GENERATOR_PATH.read_text(encoding="utf-8")
    assert "geometric centre" not in (CONTRACT / "README.md").read_text(encoding="utf-8")
    checked = 0
    for case_id in CASE_IDS:
        spec = next(s for s in GEN.CASES if s.case_id == case_id)
        deck = serialize.loads((ROOT / "benchmarks" / "decks" / spec.deck_file).read_bytes())
        deck_nodes = {g["name"]: g for g in deck["geometry"]}
        modules = load_modules(case_id)
        values = {row.name: row.evaluated_si for row in modules["parameters"].parameters}

        def number(value: Any) -> float:
            # A fixture value is a number or an expression over the parameter table.
            return value if isinstance(value, float) else evaluate_expression(value, values)

        for node in modules["geometry"].nodes:
            if getattr(node, "primitive_type", None) == "cylinder":
                params = deck_nodes[node.name]["params"]
                assert set(node.params) == set(params)
                for key, deck_value in params.items():
                    assert math.isclose(number(node.params[key]), deck_value, rel_tol=0, abs_tol=1e-12), key
                assert params["center_z_m"] == -params["height_m"] / 2
                checked += 1
    assert checked == 4


def test_gitattributes_keeps_checked_bytes_stable() -> None:
    """Finding 27: a checkout must not rewrite line endings of byte-checked files."""
    rules = [
        line.split()
        for line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    by_pattern = {rule[0]: set(rule[1:]) for rule in rules}
    assert by_pattern["*"] == {"text=auto", "eol=lf"}
    for tree in ("python/emengine/schema/generated/**", "fixtures/contract/**", "benchmarks/decks/**"):
        assert by_pattern[tree] == {"-text"}, tree
    for suffix in BINARY_SUFFIXES:
        assert by_pattern[f"*{suffix}"] == {"binary"}, suffix
    # The rules must be true of the files as they are now: LF only, no BOM.
    for base in (CONTRACT, ROOT / "benchmarks" / "decks", ROOT / "python" / "emengine" / "schema" / "generated"):
        for path in base.rglob("*"):
            if path.is_file() and path.suffix not in BINARY_SUFFIXES:
                data = path.read_bytes()
                assert b"\r" not in data and not data.startswith(b"\xef\xbb\xbf"), path
