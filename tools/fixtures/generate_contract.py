"""Generate the synthetic contract-tier fixtures under ``fixtures/contract/``.

The fixtures are SYNTHETIC (tier "contract", CD-012): no solver, mesher or CAD
kernel runs here.  Geometry, materials, ports, sweeps and limit tables are read
from ``benchmarks/decks/*.json`` so that the contract tier and the reference
tier describe the same six physical cases; result payloads are closed-form
approximations that are physically plausible but are not physics evidence.

Determinism: every id is a UUIDv7 derived from a fixed timestamp and a label
hash, every timestamp is a fixed offset from one base instant, and every value
that comes out of a transcendental function is quantized before it is stored,
so a rerun on another platform reproduces the same bytes.

Usage (from the repository root)::

    python tools/fixtures/generate_contract.py            # write fixtures/contract
    python tools/fixtures/generate_contract.py --check    # exit 1 on drift
    python tools/fixtures/generate_contract.py --out-dir DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Optional

from pygltflib import (
    ARRAY_BUFFER,
    ELEMENT_ARRAY_BUFFER,
    FLOAT,
    GLTF2,
    SCALAR,
    TRIANGLES,
    UNSIGNED_INT,
    VEC3,
    VEC4,
    Accessor,
    Asset,
    Buffer,
    BufferView,
    Mesh,
    Node,
    Primitive,
    Scene,
)

from emengine.schema import models, serialize, wire
from emengine.schema.errors import Diagnostic, ErrorCode, QuickFix
from emengine.schema.expression import (
    CONSTANTS,
    evaluate_expression,
    evaluate_parameter_table,
    evaluate_table,
)
from emengine.schema.run_contract import (
    ENGINE_RUNNER,
    RUN_EVENT_ADAPTER,
    ArtifactEvent,
    CompleteEvent,
    ErrorEvent,
    ExpectedArtifact,
    MetricEvent,
    RunSpec,
    StageEvent,
    dump_event_line,
)

ROOT: Final[Path] = Path(__file__).resolve().parents[2]
DECK_DIR: Final[Path] = ROOT / "benchmarks" / "decks"
DEFAULT_OUT_DIR: Final[Path] = ROOT / "fixtures" / "contract"
GENERATOR_ID: Final[str] = "tools/fixtures/generate_contract.py"
SCHEMA_VERSION: Final[str] = models.SCHEMA_VERSION
TIER: Final[str] = "contract"
PROVENANCE: Final[str] = "synthetic"

BASE_MS: Final[int] = 1_797_206_400_000  # 2026-12-14T00:00:00Z
HOST_ROOT: Final[str] = "/emengine-fixtures"
SOLVER_VERSION: Final[str] = "synthetic-contract-1.0.1"
PLATFORM: Final[str] = "synthetic"
GLB_GENERATOR: Final[str] = "emengine-contract-fixtures/1.0.1"
C0: Final[float] = CONSTANTS["c0"]
CYLINDER_SEGMENTS: Final[int] = 16
WIRE_SEGMENTS: Final[int] = 4
SLICE_NX: Final[int] = 64
SLICE_NY: Final[int] = 48
SAR_DIMS: Final[tuple[int, int, int]] = (40, 28, 25)
MODULE_ORDER: Final[tuple[str, ...]] = wire.MODULE_NAMES
OWNED_TOP_FILES: Final[tuple[str, ...]] = ("health.json", "manifest.json")
OWNED_DIRS: Final[tuple[str, ...]] = ("rpc_transcript", "error_cases")
UNOWNED_FILES: Final[frozenset[str]] = frozenset({"README.md"})

Vec3 = tuple[float, float, float]
Json = dict[str, Any]


# --------------------------------------------------------------------------- helpers


def fixed_uuid7(label: str) -> str:
    """Return a stable RFC 9562 UUIDv7: fixed 48-bit timestamp, hash-derived tail."""
    digest = hashlib.sha256(label.encode("utf-8")).digest()
    rand_a = int.from_bytes(digest[:2], "big") & 0xFFF
    rand_b = int.from_bytes(digest[2:10], "big") & ((1 << 62) - 1)
    value = (BASE_MS << 80) | (7 << 76) | (rand_a << 64) | (2 << 62) | rand_b
    return str(uuid.UUID(int=value))


def timestamp(offset_s: int) -> str:
    """Return the fixed base instant plus ``offset_s`` seconds as RFC 3339 UTC."""
    if not 0 <= offset_s < 3600:
        raise ValueError(f"timestamp offset out of range: {offset_s}")
    return f"2026-12-14T00:{offset_s // 60:02d}:{offset_s % 60:02d}Z"


def pretty(value: object) -> bytes:
    """Canonical pretty JSON bytes (CD-022)."""
    return serialize.canonical_bytes(value)


def compact(value: object) -> str:
    """One-line canonical JSON, the same form as ``run_contract.dump_event_line``."""
    return serialize.dumps_line(value)


def jsonl(records: Sequence[object]) -> bytes:
    """JSON-lines bytes: one compact canonical object per line, LF terminated."""
    return "".join(compact(record) + "\n" for record in records).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    """Lower-case SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()


def q9(value: float) -> float:
    """Quantize a synthesized value to 9 decimals so libm differences cannot leak."""
    rounded = round(float(value), 9)
    return 0.0 if rounded == 0.0 else rounded


def sig6(value: float) -> float:
    """Quantize to 6 significant digits (used before packing float32 payloads)."""
    return float(f"{float(value):.5e}")


def pack_f32(values: Sequence[float]) -> bytes:
    """Pack values as raw little-endian IEEE-754 float32."""
    return struct.pack(f"<{len(values)}f", *values)


def as_f32(value: float) -> float:
    """Return ``value`` after a float32 round trip."""
    return struct.unpack("<f", struct.pack("<f", value))[0]


def linspace(start: float, stop: float, count: int) -> list[float]:
    """Inclusive linear sweep, quantized to micro-hertz."""
    if count == 1:
        return [round(start, 6)]
    return [round(start + (stop - start) * i / (count - 1), 6) for i in range(count)]


def load_deck(name: str) -> Json:
    """Load one benchmark deck with the strict canonical loader."""
    return serialize.loads((DECK_DIR / name).read_bytes())


# --------------------------------------------------------------------------- vectors


def v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def v_cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def v_dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_norm(a: Vec3) -> float:
    return math.sqrt(v_dot(a, a))


def v_unit(a: Vec3) -> Vec3:
    length = v_norm(a)
    if length == 0.0:
        raise ValueError("cannot normalize a zero vector")
    return clean((a[0] / length, a[1] / length, a[2] / length))


def clean(a: Vec3) -> Vec3:
    """Round a point to 12 decimals and drop negative zero."""
    out = [round(c, 12) for c in a]
    return (out[0] + 0.0, out[1] + 0.0, out[2] + 0.0)


def unit_circle(count: int) -> list[tuple[float, float]]:
    """Regular polygon directions, quantized so they are platform independent."""
    return [
        (q9(math.cos(2.0 * math.pi * i / count)), q9(math.sin(2.0 * math.pi * i / count)))
        for i in range(count)
    ]


# --------------------------------------------------------------------------- geometry


@dataclass(frozen=True)
class Face:
    """One topological face: planar polygons that share a ``_FACE_ID``."""

    source: str
    tag: str
    polys: tuple[tuple[Vec3, ...], ...]
    normal: Vec3


def poly_area_vector(poly: Sequence[Vec3]) -> Vec3:
    """Newell area vector (length = polygon area, direction = right-hand normal)."""
    total: Vec3 = (0.0, 0.0, 0.0)
    for i in range(1, len(poly) - 1):
        total = v_add(total, v_cross(v_sub(poly[i], poly[0]), v_sub(poly[i + 1], poly[0])))
    return v_scale(total, 0.5)


def face_area(face: Face) -> float:
    return sum(v_norm(poly_area_vector(poly)) for poly in face.polys)


def face_centroid(face: Face) -> Vec3:
    """Area-weighted mean of the polygon vertex averages."""
    weighted: Vec3 = (0.0, 0.0, 0.0)
    total = 0.0
    for poly in face.polys:
        area = v_norm(poly_area_vector(poly))
        mean = v_scale(
            (sum(p[0] for p in poly), sum(p[1] for p in poly), sum(p[2] for p in poly)),
            1.0 / len(poly),
        )
        weighted = v_add(weighted, v_scale(mean, area))
        total += area
    return clean(v_scale(weighted, 1.0 / total))


def box_faces(name: str, center: Vec3, size: Vec3) -> list[Face]:
    """Faces of an axis-aligned box centred on ``center``; one zero size makes a sheet."""
    zero_axes = [axis for axis in range(3) if size[axis] == 0.0]
    lo = tuple(center[i] - size[i] / 2.0 for i in range(3))
    hi = tuple(center[i] + size[i] / 2.0 for i in range(3))

    def quad(axis: int, value: float, positive: bool) -> tuple[Vec3, ...]:
        u_axis, v_axis = [a for a in range(3) if a != axis]
        corners = []
        for u_val, v_val in ((lo[u_axis], lo[v_axis]), (hi[u_axis], lo[v_axis]),
                             (hi[u_axis], hi[v_axis]), (lo[u_axis], hi[v_axis])):
            point = [0.0, 0.0, 0.0]
            point[axis] = value
            point[u_axis] = u_val
            point[v_axis] = v_val
            corners.append(clean((point[0], point[1], point[2])))
        unit = [0.0, 0.0, 0.0]
        unit[axis] = 1.0
        outward = v_dot(poly_area_vector(corners), (unit[0], unit[1], unit[2])) > 0.0
        if outward != positive:
            corners.reverse()
        return tuple(corners)

    def axis_normal(axis: int, positive: bool) -> Vec3:
        unit = [0.0, 0.0, 0.0]
        unit[axis] = 1.0 if positive else -1.0
        return (unit[0], unit[1], unit[2])

    if len(zero_axes) == 1:
        axis = zero_axes[0]
        return [Face(name, "sheet", (quad(axis, center[axis], True),), axis_normal(axis, True))]
    if zero_axes:
        raise ValueError(f"box {name!r} is degenerate in more than one axis")
    faces = []
    for axis, letter in enumerate("xyz"):
        faces.append(Face(name, f"-{letter}", (quad(axis, lo[axis], False),), axis_normal(axis, False)))
        faces.append(Face(name, f"+{letter}", (quad(axis, hi[axis], True),), axis_normal(axis, True)))
    return faces


def prism_faces(
    name: str, start: Vec3, end: Vec3, radius: float, segments: int, tags: tuple[str, str, str]
) -> list[Face]:
    """N-gon prism from ``start`` to ``end``; tags are (side, start cap, end cap)."""
    axis = v_unit(v_sub(end, start))
    helper: Vec3 = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    u_dir = v_unit(v_cross(helper, axis)) if axis != (0.0, 0.0, 1.0) else (1.0, 0.0, 0.0)
    v_dir = v_unit(v_cross(axis, u_dir))
    ring = [
        v_add(v_scale(u_dir, radius * c), v_scale(v_dir, radius * s))
        for c, s in unit_circle(segments)
    ]
    bottom = [clean(v_add(start, offset)) for offset in ring]
    top = [clean(v_add(end, offset)) for offset in ring]
    side = tuple(
        (bottom[i], bottom[(i + 1) % segments], top[(i + 1) % segments], top[i])
        for i in range(segments)
    )
    return [
        Face(name, tags[0], side, axis),
        Face(name, tags[1], (tuple(reversed(bottom)),), v_scale(axis, -1.0)),
        Face(name, tags[2], (tuple(top),), axis),
    ]


def rotate_point(point: Vec3, axis: Vec3, angle_deg: float) -> Vec3:
    """Rodrigues rotation about the origin; cos/sin are quantized to 12 decimals."""
    k = v_unit(axis)
    cos_a = round(math.cos(math.radians(angle_deg)), 12)
    sin_a = round(math.sin(math.radians(angle_deg)), 12)
    term1 = v_scale(point, cos_a)
    term2 = v_scale(v_cross(k, point), sin_a)
    term3 = v_scale(k, v_dot(k, point) * (1.0 - cos_a))
    return clean(v_add(v_add(term1, term2), term3))


def map_faces(faces: Sequence[Face], fn: Callable[[Vec3], Vec3], linear: Callable[[Vec3], Vec3]) -> list[Face]:
    """Apply a point map (and its linear part to normals) to every face."""
    return [
        Face(
            face.source,
            face.tag,
            tuple(tuple(fn(p) for p in poly) for poly in face.polys),
            clean(linear(face.normal)),
        )
        for face in faces
    ]


def flip_face(face: Face, source: str) -> Face:
    """Reverse a tool face so it bounds the cavity left by a boolean cut."""
    return Face(
        source,
        face.tag,
        tuple(tuple(reversed(poly)) for poly in face.polys),
        clean(v_scale(face.normal, -1.0)),
    )


class GeometryModel:
    """Synthetic evaluator turning a validated ``GeometryDAG`` into tagged faces."""

    def __init__(
        self,
        dag: models.GeometryDAG,
        values: Mapping[str, float],
        eda_rects: Mapping[str, Sequence[Json]],
    ) -> None:
        self._nodes = {str(node.id): node for node in dag.nodes}
        self._order = [str(node.id) for node in dag.nodes]
        self._values = dict(values)
        self._eda_rects = eda_rects
        consumed: set[str] = set()
        for node in dag.nodes:
            if isinstance(node, (models.BooleanNode, models.TransformNode)):
                consumed.add(str(node.target_id))
            if isinstance(node, models.BooleanNode):
                consumed.update(str(tool) for tool in node.tool_ids)
        self.rendered_ids: list[str] = [nid for nid in self._order if nid not in consumed]

    def number(self, value: float | str) -> float:
        """Resolve a numeric-or-expression geometry parameter to a float."""
        if isinstance(value, str):
            return evaluate_expression(value, self._values)
        return float(value)

    def node(self, node_id: str) -> Any:
        return self._nodes[node_id]

    def faces(self, node_id: str) -> list[Face]:
        """Faces of the solid/sheet produced by ``node_id``."""
        node = self._nodes[node_id]
        if isinstance(node, models.PrimitiveNode):
            return self._primitive(node)
        if isinstance(node, models.TransformNode):
            return self._transform(node)
        if isinstance(node, models.BooleanNode):
            return self._boolean(node)
        if isinstance(node, models.ImportEdaNode):
            faces = []
            for rect in self._eda_rects[node.name]:
                center = ((rect["x_min_m"] + rect["x_max_m"]) / 2.0,
                          (rect["y_min_m"] + rect["y_max_m"]) / 2.0, rect["z_m"])
                size = (rect["x_max_m"] - rect["x_min_m"], rect["y_max_m"] - rect["y_min_m"], 0.0)
                sheet = box_faces(node.name, center, size)[0]
                faces.append(Face(node.name, f"{rect['layer']}:{rect['name']}", sheet.polys, sheet.normal))
            return faces
        raise ValueError(f"contract generator cannot render node kind {node.kind!r}")

    def _primitive(self, node: models.PrimitiveNode) -> list[Face]:
        p = {key: self.number(value) for key, value in node.params.items()}
        center = (p.get("center_x_m", 0.0), p.get("center_y_m", 0.0), p.get("center_z_m", 0.0))
        if node.primitive_type == "box":
            return box_faces(node.name, center, (p["size_x_m"], p["size_y_m"], p["size_z_m"]))
        if node.primitive_type == "cylinder":
            # CD-017: axis +Z, center_* is the centre of the base face.
            top = (center[0], center[1], center[2] + p["height_m"])
            return prism_faces(node.name, center, top, p["radius_m"], CYLINDER_SEGMENTS,
                               ("side", "bottom", "top"))
        if node.primitive_type == "wire_segment":
            start = (p["start_x_m"], p["start_y_m"], p["start_z_m"])
            end = (p["end_x_m"], p["end_y_m"], p["end_z_m"])
            return prism_faces(node.name, start, end, p["radius_m"], WIRE_SEGMENTS,
                               ("side", "start", "end"))
        raise ValueError(f"contract generator cannot render primitive {node.primitive_type!r}")

    def _transform(self, node: models.TransformNode) -> list[Face]:
        faces = self.faces(str(node.target_id))
        if node.transform_type == "translate" and node.translation_m is not None:
            delta = (self.number(node.translation_m[0]), self.number(node.translation_m[1]),
                     self.number(node.translation_m[2]))
            return map_faces(faces, lambda pt: clean(v_add(pt, delta)), lambda n: n)
        if (node.transform_type == "rotate" and node.rotation_axis is not None
                and node.rotation_angle_deg is not None):
            axis = node.rotation_axis
            angle = self.number(node.rotation_angle_deg)
            rot = lambda pt: rotate_point(pt, axis, angle)  # noqa: E731
            return map_faces(faces, rot, rot)
        raise ValueError(f"contract generator cannot render transform {node.transform_type!r}")

    def _boolean(self, node: models.BooleanNode) -> list[Face]:
        target = self.faces(str(node.target_id))
        tools = [self.faces(str(tool)) for tool in node.tool_ids]
        target_is_sheet = all(face.tag == "sheet" for face in target)
        if node.operation == "cut":
            if target_is_sheet:
                # Synthetic approximation: a notched sheet keeps the blank outline.
                return target
            return target + [flip_face(face, face.source) for tool in tools for face in tool]
        if node.operation == "union":
            return target + [face for tool in tools for face in tool]
        raise ValueError(f"contract generator cannot render boolean {node.operation!r}")


@dataclass(frozen=True)
class BuiltGeometry:
    """Mesh bytes plus the face map and lookup tables derived from one case."""

    mesh_glb: bytes
    preview_glb: bytes
    face_map: dict[str, Json]
    bbox_min: Vec3
    bbox_max: Vec3
    min_quality: float
    refs: dict[tuple[str, str], Json]


def face_quality(face_id: int) -> float:
    """Synthetic element quality in [0.35, 0.95) for one face."""
    return round(0.35 + 0.6 * ((face_id * 37) % 100) / 100.0, 6)


def build_glb(
    rendered: Sequence[tuple[Any, list[Face]]], preview: bool
) -> bytes:
    """Write a binary glTF 2.0 file: one node, mesh and primitive per rendered node."""
    blob = bytearray()
    views: list[BufferView] = []
    accessors: list[Accessor] = []

    def add(data: bytes, component: int, kind: str, count: int, target: int,
            lo: Optional[list[float]] = None, hi: Optional[list[float]] = None) -> int:
        while len(blob) % 4:
            blob.append(0)
        views.append(BufferView(buffer=0, byteOffset=len(blob), byteLength=len(data), target=target))
        blob.extend(data)
        accessors.append(Accessor(bufferView=len(views) - 1, byteOffset=0, componentType=component,
                                  count=count, type=kind, min=lo, max=hi))
        return len(accessors) - 1

    meshes: list[Mesh] = []
    nodes: list[Node] = []
    face_id = 0
    for node, faces in rendered:
        positions: list[float] = []
        normals: list[float] = []
        ids: list[int] = []
        colors: list[float] = []
        indices: list[int] = []
        for face in faces:
            quality = face_quality(face_id)
            for poly in face.polys:
                normal = v_unit(poly_area_vector(poly))
                base = len(ids)
                for point in poly:
                    positions.extend(point)
                    normals.extend(normal)
                    ids.append(face_id)
                    colors.extend((round(1.0 - quality, 6), quality, 0.2, 1.0))
                for i in range(1, len(poly) - 1):
                    indices.extend((base, base + i, base + i + 1))
            face_id += 1
        packed = [as_f32(value) for value in positions]
        lo = [min(packed[axis::3]) for axis in range(3)]
        hi = [max(packed[axis::3]) for axis in range(3)]
        attributes: dict[str, int] = {
            "POSITION": add(pack_f32(positions), FLOAT, VEC3, len(ids), ARRAY_BUFFER, lo, hi),
            "NORMAL": add(pack_f32(normals), FLOAT, VEC3, len(ids), ARRAY_BUFFER),
            "_FACE_ID": add(struct.pack(f"<{len(ids)}I", *ids), UNSIGNED_INT, SCALAR, len(ids), ARRAY_BUFFER),
        }
        if preview:
            attributes["COLOR_0"] = add(pack_f32(colors), FLOAT, VEC4, len(ids), ARRAY_BUFFER)
        index_accessor = add(struct.pack(f"<{len(indices)}I", *indices), UNSIGNED_INT, SCALAR,
                             len(indices), ELEMENT_ARRAY_BUFFER)
        meshes.append(Mesh(name=node.name, primitives=[
            Primitive(attributes=attributes, indices=index_accessor, mode=TRIANGLES)]))
        nodes.append(Node(name=node.name, mesh=len(meshes) - 1, extras={
            "node_id": str(node.id),
            "material_id": None if node.material_id is None else str(node.material_id),
            "kind": node.kind,
        }))
    while len(blob) % 4:
        blob.append(0)
    gltf = GLTF2(
        asset=Asset(version="2.0", generator=GLB_GENERATOR),
        scene=0,
        scenes=[Scene(nodes=list(range(len(nodes))))],
        nodes=nodes,
        meshes=meshes,
        accessors=accessors,
        bufferViews=views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    return b"".join(gltf.save_to_bytes())


def build_geometry(model: GeometryModel) -> BuiltGeometry:
    """Evaluate the rendered nodes and derive both GLB files and the face map."""
    rendered = [(model.node(nid), model.faces(nid)) for nid in model.rendered_ids]
    face_map: dict[str, Json] = {}
    refs: dict[tuple[str, str], Json] = {}
    points: list[Vec3] = []
    face_id = 0
    for node, faces in rendered:
        for face in faces:
            tag = face.tag if face.source == node.name else f"{face.source}:{face.tag}"
            ref = {
                "node_id": str(node.id),
                "selector_kind": "semantic_tag",
                "semantic_tag": tag,
                "centroid_si": list(face_centroid(face)),
                "normal_si": list(v_unit(face.normal)),
                "area_si": face_area(face),
            }
            if (node.name, tag) in refs:
                raise ValueError(f"duplicate face tag {tag!r} on node {node.name!r}")
            refs[(node.name, tag)] = ref
            face_map[str(face_id)] = ref
            points.extend(p for poly in face.polys for p in poly)
            face_id += 1
    return BuiltGeometry(
        mesh_glb=build_glb(rendered, preview=False),
        preview_glb=build_glb(rendered, preview=True),
        face_map=face_map,
        bbox_min=(min(p[0] for p in points), min(p[1] for p in points), min(p[2] for p in points)),
        bbox_max=(max(p[0] for p in points), max(p[1] for p in points), max(p[2] for p in points)),
        min_quality=min(face_quality(i) for i in range(face_id)),
        refs=refs,
    )


def entry_face_tag(incidence: Sequence[float]) -> str:
    """Face tag of the box face a plane wave enters through (CD-052).

    The wave travels along ``incidence``; it enters through the face whose
    outward normal points against it (``+z`` travel enters at ``-z``).
    """
    axes = [i for i in range(3) if incidence[i] != 0.0]
    if len(axes) != 1:
        raise ValueError(f"plane-wave incidence {list(incidence)!r} is not along one axis")
    axis = axes[0]
    return ("-" if incidence[axis] > 0.0 else "+") + "xyz"[axis]


def ref_from_bbox(node_id: str, bbox: Json, direction: Sequence[float]) -> Json:
    """Geometric-signature ``TopologicalRef`` for a deck port location box."""
    lo, hi = bbox["min_m"], bbox["max_m"]
    extent = [hi[i] - lo[i] for i in range(3)]
    flat = [i for i in range(3) if extent[i] == 0.0]
    if len(flat) == 1:
        axis = flat[0]
    else:
        axis = max(range(3), key=lambda i: abs(direction[i]))
    normal = [0.0, 0.0, 0.0]
    normal[axis] = 1.0 if (len(flat) == 1 or direction[axis] >= 0.0) else -1.0
    others = [extent[i] for i in range(3) if i != axis]
    return {
        "node_id": node_id,
        "selector_kind": "geometric_signature",
        "semantic_tag": None,
        "centroid_si": [(lo[i] + hi[i]) / 2.0 for i in range(3)],
        "normal_si": normal,
        "area_si": others[0] * others[1],
    }


# --------------------------------------------------------------------------- case table


@dataclass(frozen=True)
class CaseSpec:
    """Static description of one contract case (everything else comes from the deck)."""

    case_id: str
    deck_file: str
    domain: str
    engine: str
    deck_run: str
    geometry: tuple[str, ...]
    ports: tuple[str, ...]
    boundaries: tuple[str, ...]
    probes: tuple[str, ...]
    parameters: tuple[tuple[str, str, str, str], ...]
    param_refs: tuple[tuple[str, str, str], ...]
    deck_checks: tuple[tuple[str, str], ...]
    sweep: Optional[tuple[float, float, int]]
    slice_plane: str
    est_ram_mb: float
    cell_count: int
    wall_time_s: float
    peak_rss_mb: float
    pid: int


CASES: Final[tuple[CaseSpec, ...]] = (
    CaseSpec(
        case_id="rf3d_wr90_waveguide", deck_file="02_wr90.json", domain="rf_3d", engine="emerge",
        deck_run="emerge_wr90", geometry=("wr90_vacuum_core",),
        ports=("waveport_1", "waveport_2"), boundaries=("wg_pec_walls",), probes=(),
        parameters=(
            ("wg_width_a", "22.86mm", "mm", "Broad wall width a of WR-90"),
            ("wg_height_b", "10.16mm", "mm", "Narrow wall height b of WR-90"),
            ("wg_length", "50mm", "mm", "Waveguide section length between the two waveports"),
            ("f_start", "8200MHz", "GHz", "Sweep start frequency"),
            ("f_stop", "12400MHz", "GHz", "Sweep stop frequency"),
            ("f_center", "(f_start + f_stop) / 2", "GHz", "Band centre frequency"),
            ("fc_te10", "c0 / (2 * wg_width_a)", "GHz", "Analytic TE10 cutoff frequency"),
            ("lambda_g_center", "c0 / f_center / sqrt(1 - (fc_te10 / f_center) ** 2)", "mm",
             "TE10 guide wavelength at band centre"),
        ),
        param_refs=(
            ("wr90_vacuum_core", "size_x_m", "wg_width_a"),
            ("wr90_vacuum_core", "size_y_m", "wg_height_b"),
            ("wr90_vacuum_core", "size_z_m", "wg_length"),
            ("wr90_vacuum_core", "center_z_m", "wg_length / 2"),
        ),
        deck_checks=(("wg_width_a", "wg_width_a_m"), ("wg_height_b", "wg_height_b_m"),
                     ("wg_length", "wg_length_m"), ("f_start", "f_start_hz"), ("f_stop", "f_stop_hz")),
        sweep=None, slice_plane="xz", est_ram_mb=820.0, cell_count=18432, wall_time_s=41.5,
        peak_rss_mb=796.0, pid=41001,
    ),
    CaseSpec(
        case_id="rf3d_patch_2g4", deck_file="03_patch.json", domain="rf_3d", engine="openems",
        deck_run="openems_patch_2g4",
        geometry=("air_box", "substrate", "ground_plane", "patch_blank", "inset_notch_left",
                  "inset_notch_right", "patch_notched", "inset_feed_line", "patch_conductor"),
        ports=("feed_port",), boundaries=("radiation_pml",), probes=("nf2ff_box",),
        parameters=(
            ("f0", "2.4GHz", "GHz", "Design resonance frequency"),
            ("er_substrate", "2.2", "", "Substrate relative permittivity"),
            ("substrate_h", "1.575mm", "mm", "Substrate thickness"),
            ("substrate_size", "100mm", "mm", "Square substrate and ground edge length"),
            ("patch_w", "49.38mm", "mm", "Patch width along x"),
            ("patch_l", "41.33mm", "mm", "Patch resonant length along y"),
            ("feed_w", "4.86mm", "mm", "50 ohm feed line width"),
            ("inset_y0", "14.49mm", "mm", "Inset feed depth"),
            ("lambda0", "c0 / f0", "mm", "Free-space wavelength at f0"),
            ("lambda_d", "lambda0 / sqrt(er_substrate)", "mm", "Wavelength in the substrate"),
        ),
        param_refs=(
            ("substrate", "size_x_m", "substrate_size"),
            ("substrate", "size_y_m", "substrate_size"),
            ("substrate", "size_z_m", "substrate_h"),
            ("substrate", "center_z_m", "substrate_h / 2"),
            ("patch_blank", "size_x_m", "patch_w"),
            ("patch_blank", "size_y_m", "patch_l"),
            ("patch_blank", "center_z_m", "substrate_h"),
        ),
        deck_checks=(("er_substrate", "er_substrate"), ("substrate_h", "substrate_thickness_h_m"),
                     ("patch_w", "patch_width_w_m"), ("patch_l", "patch_length_l_m"),
                     ("feed_w", "feed_line_width_m"), ("inset_y0", "inset_y0_m")),
        sweep=None, slice_plane="xy", est_ram_mb=1450.0, cell_count=412000, wall_time_s=318.0,
        peak_rss_mb=1388.0, pid=41002,
    ),
    CaseSpec(
        case_id="wire_dipole_halfwave", deck_file="01_dipole.json", domain="rf_3d", engine="nec2c",
        deck_run="nec2c_halfwave_dipole", geometry=("dipole_wire",), ports=("feed_gap",),
        boundaries=(), probes=(),
        parameters=(
            ("freq", "299.792458MHz", "MHz", "Design frequency (wavelength exactly 1 m)"),
            ("wavelength", "c0 / freq", "m", "Free-space wavelength"),
            ("dipole_length", "0.5 * wavelength", "m", "Exact half-wavelength dipole length"),
            ("wire_radius", "1um", "um", "Wire radius"),
            ("segment_count", "21", "", "Base-level segment count (odd, feed on the centre segment)"),
            ("segment_length", "dipole_length / segment_count", "mm", "Segment length"),
            ("z0_target", "50", "ohm", "Reference impedance"),
        ),
        param_refs=(
            ("dipole_wire", "start_z_m", "-dipole_length / 2"),
            ("dipole_wire", "end_z_m", "dipole_length / 2"),
            ("dipole_wire", "radius_m", "wire_radius"),
        ),
        deck_checks=(("freq", "freq_hz"), ("wavelength", "wavelength_m"),
                     ("dipole_length", "dipole_length_m"), ("wire_radius", "wire_radius_m")),
        sweep=(0.9, 1.1, 21), slice_plane="xz", est_ram_mb=24.0, cell_count=21, wall_time_s=0.8,
        peak_rss_mb=22.0, pid=41003,
    ),
    CaseSpec(
        case_id="pcb_microstrip_50ohm", deck_file="04_microstrip.json", domain="pcb_rfic",
        engine="openems", deck_run="openems_line", geometry=("line_air_box", "line_substrate"),
        ports=("line_port_1", "line_port_2"), boundaries=("line_bottom_pec", "line_outer_pml"),
        probes=(),
        parameters=(
            ("er_substrate", "3.55", "", "Substrate relative permittivity"),
            ("substrate_h", "1.524mm", "mm", "Substrate thickness (60 mil)"),
            ("substrate_h_mil", "60mil", "mil", "Substrate thickness entered in mil"),
            ("w50", "3.41mm", "mm", "50 ohm microstrip width"),
            ("line_length", "50mm", "mm", "Line length between the two ports"),
            ("substrate_y", "30mm", "mm", "Substrate width across the line"),
            ("copper_t", "35um", "um", "Nominal copper thickness (modelled as a sheet)"),
            ("air_top", "20mm", "mm", "Air margin above the substrate"),
            ("f_start", "1GHz", "GHz", "Sweep start frequency"),
            ("f_stop", "6GHz", "GHz", "Sweep stop frequency"),
            # The deck's Hammerstad-Jensen value (reference ref_line_synthesized_z0), not a second
            # formula: build_case() fails if the two differ.
            ("eps_eff", "2.786573270239", "",
             "Effective permittivity of the 50 ohm line (Hammerstad-Jensen, deck 04 reference)"),
            ("lambda_g_stop", "c0 / f_stop / sqrt(eps_eff)", "mm", "Guided wavelength at the stop frequency"),
        ),
        param_refs=(
            ("line_substrate", "size_x_m", "line_length"),
            ("line_substrate", "size_y_m", "substrate_y"),
            ("line_substrate", "size_z_m", "substrate_h"),
            ("line_substrate", "center_z_m", "substrate_h / 2"),
        ),
        deck_checks=(("er_substrate", "er_substrate"), ("substrate_h", "substrate_thickness_h_m"),
                     ("substrate_h_mil", "substrate_thickness_h_m"), ("w50", "w50_m"),
                     ("line_length", "line_length_m"), ("substrate_y", "line_substrate_y_m"),
                     ("copper_t", "nominal_copper_thickness_m"), ("air_top", "air_margin_top_m"),
                     ("f_start", "line_f_start_hz"), ("f_stop", "line_f_stop_hz")),
        sweep=None, slice_plane="xy", est_ram_mb=960.0, cell_count=268000, wall_time_s=142.0,
        peak_rss_mb=911.0, pid=41004,
    ),
    CaseSpec(
        case_id="bio_sar_flat_phantom", deck_file="05_sar.json", domain="bio_sar", engine="openems",
        deck_run="openems_sar_900mhz",
        geometry=("air_box", "phantom_shell", "head_liquid", "dipole_arm_pos_raw",
                  "dipole_arm_pos_rot", "dipole_arm_pos", "dipole_arm_neg_raw",
                  "dipole_arm_neg_rot", "dipole_arm_neg"),
        ports=("dipole_feed",), boundaries=("pml_outer",), probes=("sar_1g_box", "sar_10g_box"),
        parameters=(
            ("f0", "900MHz", "MHz", "SAR evaluation frequency"),
            ("liquid_x", "240mm", "mm", "Head liquid width along x"),
            ("liquid_y", "160mm", "mm", "Head liquid length along y"),
            ("liquid_depth", "150mm", "mm", "Head liquid depth along z"),
            ("shell_t", "2mm", "mm", "Phantom shell thickness"),
            ("dipole_arm_length", "74mm", "mm", "Length of one dipole arm"),
            ("dipole_radius", "1.8mm", "mm", "Dipole arm radius"),
            ("dipole_gap", "1mm", "mm", "Feed gap between the arms"),
            ("dipole_distance", "15mm", "mm", "Dipole axis to liquid surface distance"),
            ("arm_center_x", "dipole_gap / 2 + dipole_arm_length / 2", "mm", "Arm centre offset along x"),
            ("arm_rotation", "90deg", "deg", "Rotation that lays the +Z cylinder along x"),
        ),
        param_refs=(
            ("head_liquid", "size_x_m", "liquid_x"),
            ("head_liquid", "size_y_m", "liquid_y"),
            ("head_liquid", "size_z_m", "liquid_depth"),
            ("head_liquid", "center_z_m", "liquid_depth / 2"),
            ("dipole_arm_pos_raw", "radius_m", "dipole_radius"),
            ("dipole_arm_pos_raw", "height_m", "dipole_arm_length"),
        ),
        deck_checks=(("f0", "f0_hz"), ("liquid_x", "liquid_width_x_m"), ("liquid_y", "liquid_length_y_m"),
                     ("liquid_depth", "liquid_depth_z_m"), ("shell_t", "shell_thickness_m"),
                     ("dipole_arm_length", "dipole_arm_length_m"), ("dipole_radius", "dipole_radius_m"),
                     ("dipole_gap", "dipole_feed_gap_m"), ("dipole_distance", "dipole_to_liquid_surface_m"),
                     ("arm_center_x", "dipole_arm_center_x_m")),
        sweep=None, slice_plane="xz", est_ram_mb=6700.0, cell_count=5840000, wall_time_s=1260.0,
        peak_rss_mb=5720.0, pid=41005,
    ),
    CaseSpec(
        case_id="emc_slotted_enclosure", deck_file="06_slotted_enclosure.json", domain="emc_emi",
        engine="openems", deck_run="openems_se_with_enclosure",
        geometry=("air_box", "enclosure_outer", "cavity_inner", "front_slot", "slotted_enclosure",
                  "emission_dipole_pos_raw", "emission_dipole_pos_rot", "emission_dipole_pos",
                  "emission_dipole_neg_raw", "emission_dipole_neg_rot", "emission_dipole_neg"),
        ports=("se_plane_wave", "emission_port"), boundaries=("pml_outer",),
        probes=("se_e_field_center", "emission_nf2ff_box"),
        parameters=(
            ("cavity_a", "300mm", "mm", "Cavity width along x"),
            ("cavity_b", "120mm", "mm", "Cavity height along y"),
            ("cavity_d", "300mm", "mm", "Cavity depth along z"),
            ("wall_t", "1.5mm", "mm", "Wall thickness"),
            ("slot_l", "100mm", "mm", "Slot length along x"),
            ("slot_w", "5mm", "mm", "Slot width along y"),
            ("f_start", "100MHz", "MHz", "Sweep start frequency"),
            ("f_stop", "1GHz", "GHz", "Sweep stop frequency"),
            ("meas_distance", "3", "m", "Emission measurement distance"),
            ("f_te101", "c0 / 2 * sqrt((1 / cavity_a) ** 2 + (1 / cavity_d) ** 2)", "MHz",
             "Closed-cavity TE101 resonance"),
        ),
        param_refs=(
            ("cavity_inner", "size_x_m", "cavity_a"),
            ("cavity_inner", "size_y_m", "cavity_b"),
            ("cavity_inner", "size_z_m", "cavity_d"),
            ("cavity_inner", "center_z_m", "cavity_d / 2"),
            ("front_slot", "size_x_m", "slot_l"),
            ("front_slot", "size_y_m", "slot_w"),
            ("front_slot", "size_z_m", "wall_t"),
        ),
        deck_checks=(("cavity_a", "cavity_width_a_m"), ("cavity_b", "cavity_height_b_m"),
                     ("cavity_d", "cavity_depth_d_m"), ("wall_t", "wall_thickness_t_m"),
                     ("slot_l", "slot_length_l_m"), ("slot_w", "slot_width_w_m"),
                     ("f_start", "broadband_f_start_hz"), ("f_stop", "broadband_f_stop_hz"),
                     ("meas_distance", "measurement_distance_m")),
        sweep=None, slice_plane="xz", est_ram_mb=2300.0, cell_count=1910000, wall_time_s=2040.0,
        peak_rss_mb=2188.0, pid=41006,
    ),
)

CASE_IDS: Final[tuple[str, ...]] = tuple(spec.case_id for spec in CASES)

# Library / setup entries that the decks do not contain.  They exist so that every
# enum value of the contract reaches the Stage 2 inspectors; all of them are inert
# (unused materials, boundaries with no assigned faces, passive probes).
EXTRA_MATERIALS: Final[Mapping[str, tuple[Json, ...]]] = {
    "rf3d_wr90_waveguide": ({"name": "pmc_symmetry", "kind": "pmc"},),
    "pcb_microstrip_50ohm": (
        {"name": "copper_sheet", "kind": "sheet_impedance", "sigma_s_m": 58000000.0},),
    "bio_sar_flat_phantom": (
        {"name": "muscle_debye_900", "kind": "dispersive_debye", "eps_r": 4.0,
         "sigma_s_m": 0.7, "density_kg_m3": 1090.0,
         "dispersive_poles": [{"delta_eps": 51.0, "tau_s": 7e-12, "alpha": 0.0}]},),
}
EXTRA_BOUNDARIES: Final[Mapping[str, tuple[tuple[str, str], ...]]] = {
    "rf3d_wr90_waveguide": (("h_plane_symmetry_unassigned", "pmc"),),
    "rf3d_patch_2g4": (("array_lattice_unassigned", "periodic"),),
    "pcb_microstrip_50ohm": (("ground_finite_conductivity_unassigned", "impedance"),),
    "bio_sar_flat_phantom": (("mur_fallback_unassigned", "mur_abc"),),
}
EXTRA_PROBES: Final[Mapping[str, tuple[Json, ...]]] = {
    "rf3d_wr90_waveguide": (
        {"name": "e_center", "kind": "e_field_point", "position_si": [0.0, 0.0, 0.025]},
        {"name": "core_field_box", "kind": "field_box_3d",
         "bbox_si": {"min_m": [-0.01143, -0.00508, 0.0], "max_m": [0.01143, 0.00508, 0.05]}},
    ),
    "rf3d_patch_2g4": (
        {"name": "h_under_patch", "kind": "h_field_point", "position_si": [0.0, 0.0, 0.0007875]},),
    "wire_dipole_halfwave": (
        {"name": "e_broadside_3m", "kind": "e_field_point", "position_si": [3.0, 0.0, 0.0]},),
}
BOUNDARY_FACES: Final[Mapping[str, tuple[tuple[str, str], ...]]] = {
    "wg_pec_walls": tuple(("wr90_vacuum_core", tag) for tag in ("-x", "+x", "-y", "+y")),
    "radiation_pml": tuple(("air_box", tag) for tag in ("-x", "+x", "-y", "+y", "-z", "+z")),
    "pml_outer": tuple(("air_box", tag) for tag in ("-x", "+x", "-y", "+y", "-z", "+z")),
    "line_bottom_pec": (("line_air_box", "-z"),),
    "line_outer_pml": tuple(("line_air_box", tag) for tag in ("-x", "+x", "-y", "+y", "+z")),
}
PORT_FACE: Final[Mapping[str, tuple[str, str]]] = {
    "waveport_1": ("wr90_vacuum_core", "-z"),
    "waveport_2": ("wr90_vacuum_core", "+z"),
    "feed_gap": ("dipole_wire", "side"),
}
PORT_NODE: Final[Mapping[str, str]] = {
    "feed_port": "patch_conductor",
    "line_port_1": "line_layout",
    "line_port_2": "line_layout",
    "dipole_feed": "dipole_arm_pos",
    "se_plane_wave": "air_box",
    "emission_port": "emission_dipole_pos",
}
EDA_NODE_NAME: Final[str] = "line_layout"
EDA_FILE: Final[str] = "01_Geometry/imports/microstrip_50ohm.kicad_pcb"
STACKUP_FILE: Final[str] = wire.MODULE_FILES["stackup"]
EMC_MASK_TABLE: Final[str] = "3m_quasi_peak"


# --------------------------------------------------------------------------- modules


@dataclass
class Case:
    """Everything generated for one case, kept for the transcript builder."""

    spec: CaseSpec
    manifest: models.ProjectManifest
    modules: dict[str, models.EMEngineModel]
    module_bytes: dict[str, bytes]
    geometry: BuiltGeometry
    build: wire.GeometryBuildResult
    preview: wire.MeshPreviewResult
    validate: wire.ProjectValidateResult
    run_id: str
    metadata: models.RunMetadata
    events: list[Any]
    payloads: dict[str, models.EMEngineModel]
    values: dict[str, float]
    freqs: list[float]
    files: dict[str, bytes]


def build_parameters(spec: CaseSpec, deck: Json) -> tuple[models.ParameterTable, dict[str, float]]:
    """Build the table, evaluate it with the 1R-02b evaluator and check it against the deck."""
    raw = models.ParameterTable.model_validate({"parameters": [
        {"id": fixed_uuid7(f"{spec.case_id}/parameter/{name}"), "name": name, "expression": expr,
         "evaluated_si": 0.0, "display_unit": unit, "description": text}
        for name, expr, unit, text in spec.parameters]})
    table = evaluate_parameter_table(raw)
    # Full-precision values for the derived geometry; the table itself stores
    # the 12-decimal value (CD-059).
    values = evaluate_table({entry.name: entry.expression for entry in raw.parameters})
    for name, ref_id, input_key in DECK_REFERENCE_INPUT_CHECKS.get(spec.case_id, ()):
        (ref,) = [r for r in deck["references"] if r["id"] == ref_id]
        if abs(values[name] - float(ref["inputs"][input_key])) > 1e-12:
            raise ValueError(f"{spec.case_id}: parameter {name} != deck reference {ref_id}.inputs.{input_key}")
    for name, deck_key in spec.deck_checks:
        if abs(values[name] - float(deck["parameters"][deck_key])) > 1e-9 * max(1.0, abs(values[name])):
            raise ValueError(f"{spec.case_id}: parameter {name} disagrees with deck {deck_key}")
    return table, values


def build_materials(spec: CaseSpec, deck: Json) -> tuple[models.MaterialLibrary, dict[str, str]]:
    entries = [dict(item) for item in deck["materials"]] + [
        dict(item) for item in EXTRA_MATERIALS.get(spec.case_id, ())]
    ids = {item["name"]: fixed_uuid7(f"{spec.case_id}/material/{item['name']}") for item in entries}
    library = models.MaterialLibrary.model_validate(
        {"materials": [{**item, "id": ids[item["name"]]} for item in entries]})
    return library, ids


# Fixture parameters that restate an input of a deck reference row:
# case_id -> (parameter name, reference id, key in the reference's ``inputs``).
DECK_REFERENCE_INPUT_CHECKS: Final[Mapping[str, tuple[tuple[str, str, str], ...]]] = {
    "pcb_microstrip_50ohm": (("eps_eff", "ref_line_synthesized_z0", "eps_eff"),),
}


def build_geometry_dag(
    spec: CaseSpec, deck: Json, material_ids: Mapping[str, str], values: Mapping[str, float]
) -> tuple[models.GeometryDAG, dict[str, str]]:
    """Translate the deck's name-linked entities into an id-linked ``GeometryDAG``."""
    by_name = {item["name"]: item for item in deck["geometry"]}
    names = list(spec.geometry) + ([EDA_NODE_NAME] if spec.domain == "pcb_rfic" else [])
    ids = {name: fixed_uuid7(f"{spec.case_id}/geometry/{name}") for name in names}
    refs = {(node, key): expr for node, key, expr in spec.param_refs}
    nodes: list[Json] = []
    for name in spec.geometry:
        item = by_name[name]
        node: Json = {
            "id": ids[name], "name": name, "kind": item["kind"], "priority": item["priority"],
            "material_id": None if item["material"] is None else material_ids[item["material"]],
        }
        if item["kind"] == "primitive":
            params = dict(item["params"])
            for key in list(params):
                expr = refs.get((name, key))
                if expr is not None:
                    if abs(evaluate_expression(expr, values) - params[key]) > 1e-12:
                        raise ValueError(f"{spec.case_id}: {name}.{key} != {expr!r}")
                    params[key] = expr
            node.update(primitive_type=item["primitive_type"], params=params)
        elif item["kind"] == "boolean":
            node.update(operation=item["operation"], target_id=ids[item["target"]],
                        tool_ids=[ids[tool] for tool in item["tools"]])
        elif item["kind"] == "transform":
            node.update(target_id=ids[item["target"]], transform_type=item["transform_type"],
                        translation_m=item["translation_m"], rotation_axis=item["rotation_axis"],
                        rotation_angle_deg=item["rotation_angle_deg"])
        else:
            raise ValueError(f"unsupported deck geometry kind {item['kind']!r}")
        nodes.append(node)
    if spec.domain == "pcb_rfic":
        nodes.append({"id": ids[EDA_NODE_NAME], "name": EDA_NODE_NAME, "kind": "import_eda",
                      "material_id": material_ids["pec"], "priority": 2, "format": "kicad_pcb",
                      "file_rel_path": EDA_FILE, "stackup_ref": STACKUP_FILE,
                      "conductors_as_sheets": True})
    return models.GeometryDAG.model_validate({"nodes": nodes}), ids


def eda_rectangles(deck: Json) -> list[Json]:
    """Conductor rectangles of the 50 ohm line, taken from the deck's line_* sheets."""
    layer_z = {layer["source_layer_name"]: layer["z_bottom_m"] for layer in deck["stackup"]
               if layer["kind"] == "conductor"}
    by_name = {item["name"]: item for item in deck["geometry"]}
    rects = []
    for layer, name in (("B.Cu", "line_ground_plane"), ("F.Cu", "line_strip")):
        p = by_name[name]["params"]
        if abs(p["center_z_m"] - layer_z[layer]) > 1e-12:
            raise ValueError(f"deck sheet {name} is not on layer {layer}")
        rects.append({"layer": layer, "name": name, "z_m": layer_z[layer],
                      "x_min_m": p["center_x_m"] - p["size_x_m"] / 2.0,
                      "x_max_m": p["center_x_m"] + p["size_x_m"] / 2.0,
                      "y_min_m": p["center_y_m"] - p["size_y_m"] / 2.0,
                      "y_max_m": p["center_y_m"] + p["size_y_m"] / 2.0})
    return rects


def kicad_text(case_id: str, rects: Sequence[Json]) -> bytes:
    """Minimal synthetic KiCad board: one filled rectangle per conductor sheet (mm)."""
    lines = [
        "(kicad_pcb (version 20240108) (generator \"emengine_contract_fixture\")",
        "  (general (thickness 1.524))",
        "  (layers (0 \"F.Cu\" signal) (31 \"B.Cu\" signal))",
    ]
    for rect in rects:
        lines.append(
            "  (gr_rect (start {:.6f} {:.6f}) (end {:.6f} {:.6f}) (layer \"{}\") (fill solid) (uuid \"{}\"))".format(
                round(rect["x_min_m"] * 1000.0, 6), round(rect["y_min_m"] * 1000.0, 6),
                round(rect["x_max_m"] * 1000.0, 6), round(rect["y_max_m"] * 1000.0, 6),
                rect["layer"], fixed_uuid7(f"{case_id}/kicad/{rect['name']}")))
    lines.append(")")
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_stackup(spec: CaseSpec, deck: Json, material_ids: Mapping[str, str]) -> models.StackupSpec:
    return models.StackupSpec.model_validate({"layers": [
        {"id": fixed_uuid7(f"{spec.case_id}/stackup/{layer['name']}"), "name": layer["name"],
         "kind": layer["kind"], "thickness_m": layer["thickness_m"], "z_bottom_m": layer["z_bottom_m"],
         "material_id": material_ids[layer["material"]],
         "source_layer_name": layer["source_layer_name"]}
        for layer in deck["stackup"]]})


def build_setup(
    spec: CaseSpec, deck: Json, node_ids: Mapping[str, str], built: BuiltGeometry
) -> models.ExcitationBoundarySetup:
    """Ports, boundaries and probes.

    Boundary faces, the ``PORT_FACE`` ports and the plane-wave port point into
    the face map; the other ports carry a geometric signature built from the
    deck location box (``ref_from_bbox``).
    """
    deck_ports = {item["name"]: item for item in deck["ports"]}
    ports: list[Json] = []
    for name in spec.ports:
        item = deck_ports[name]
        if name in PORT_FACE:
            target = built.refs[PORT_FACE[name]]
        elif item["kind"] == "plane_wave":
            target = built.refs[(PORT_NODE[name], entry_face_tag(item["incidence_direction_si"]))]
        else:
            target = ref_from_bbox(node_ids[PORT_NODE[name]], item["location"]["bbox_si"],
                                   item["location"]["direction_si"])
        port = {"id": fixed_uuid7(f"{spec.case_id}/port/{name}"), "name": name, "kind": item["kind"],
                "target": target, "z0_target_ohm": item["z0_target_ohm"],
                "mode_count": item["mode_count"], "voltage_v": item["voltage_v"],
                "phase_deg": item["phase_deg"]}
        if item["kind"] == "plane_wave":
            port["incidence_direction_si"] = item["incidence_direction_si"]
            port["polarization_si"] = item["polarization_si"]
        ports.append(port)
    deck_boundaries = {item["name"]: item for item in deck["boundaries"]}
    boundaries: list[Json] = []
    for name in spec.boundaries:
        item = deck_boundaries[name]
        boundaries.append({"id": fixed_uuid7(f"{spec.case_id}/boundary/{name}"), "name": name,
                           "kind": item["kind"], "pml_layers": item["pml_layers"],
                           "assigned_faces": [built.refs[key] for key in BOUNDARY_FACES[name]]})
    for name, kind in EXTRA_BOUNDARIES.get(spec.case_id, ()):
        boundaries.append({"id": fixed_uuid7(f"{spec.case_id}/boundary/{name}"), "name": name,
                           "kind": kind, "pml_layers": 0, "assigned_faces": []})
    deck_probes = {item["name"]: item for item in deck["probes"]}
    probes = [{key: value for key, value in deck_probes[name].items()} for name in spec.probes]
    probes += [dict(item) for item in EXTRA_PROBES.get(spec.case_id, ())]
    for probe in probes:
        probe["id"] = fixed_uuid7(f"{spec.case_id}/probe/{probe['name']}")
    return models.ExcitationBoundarySetup.model_validate(
        {"ports": ports, "boundaries": boundaries, "probes": probes})


def build_solver(spec: CaseSpec, deck: Json) -> models.SolverConfig:
    """Solver config from the deck run (base mesh level); the dipole gets a narrow sweep."""
    run = next(item for item in deck["runs"] if item["run_id"] == spec.deck_run)
    if run["engine"] != spec.engine:
        raise ValueError(f"{spec.case_id}: deck run engine mismatch")
    f_start, f_stop, f_points = run["f_start_hz"], run["f_stop_hz"], run["f_points"]
    if spec.sweep is not None:
        f_start, f_stop, f_points = (round(f_start * spec.sweep[0], 6),
                                     round(f_stop * spec.sweep[1], 6), spec.sweep[2])
    return models.SolverConfig.model_validate({
        "engine": spec.engine, "analysis_type": run["analysis_type"], "f_start_hz": f_start,
        "f_stop_hz": f_stop, "f_points": f_points, "adaptive_sweep": run["adaptive_sweep"],
        "mesh_settings": run["mesh_levels"][0]["mesh_settings"],
        "hardware": {"threads": 0, "gpu_backend": "auto", "ssh_profile_id": None}})


# --------------------------------------------------------------------------- payloads


def _s_from_z(z: complex, z0: float = 50.0) -> complex:
    return (z - z0) / (z + z0)


def sparam_matrix(spec: CaseSpec, freq: float, values: Mapping[str, float], deck: Json) -> list[list[complex]]:
    """Closed-form synthetic S-matrix for one frequency."""
    case = spec.case_id
    if case == "rf3d_wr90_waveguide":
        fc = C0 / (2.0 * values["wg_width_a"])
        beta = 2.0 * math.pi * freq / C0 * math.sqrt(1.0 - (fc / freq) ** 2)
        line = complex(math.cos(beta * values["wg_length"]), -math.sin(beta * values["wg_length"]))
        s21 = 10.0 ** (-0.02 / 20.0) * line
        s11 = 0.01j * line
        return [[s11, s21], [s21, s11]]
    if case == "wire_dipole_halfwave":
        x = freq / values["freq"] - 1.0
        return [[_s_from_z(complex(73.0 + 150.0 * x, 42.5 + 430.0 * x))]]
    if case == "rf3d_patch_2g4":
        detune = freq / values["f0"] - values["f0"] / freq
        return [[_s_from_z(61.0 / complex(1.0, 40.0 * detune))]]
    if case == "pcb_microstrip_50ohm":
        eps_eff = values["eps_eff"]
        length = values["line_length"]
        beta = 2.0 * math.pi * freq * math.sqrt(eps_eff) / C0
        alpha = 0.35 * math.sqrt(freq / 1e9)
        decay = math.exp(-alpha * length)
        prop = decay * complex(math.cos(beta * length), -math.sin(beta * length))
        gamma0 = (51.0 - 50.0) / (51.0 + 50.0)
        den = 1.0 - gamma0 * gamma0 * prop * prop
        s11 = gamma0 * (1.0 - prop * prop) / den
        s21 = (1.0 - gamma0 * gamma0) * prop / den
        return [[s11, s21], [s21, s11]]
    if case == "bio_sar_flat_phantom":
        return [[complex(-0.21, 0.13)]]
    if case == "emc_slotted_enclosure":
        f_res = deck_dip_frequency(deck)
        lorentz = 1.0 / (1.0 + ((freq - f_res) / 2.0e6) ** 2)
        mag = 0.97 - 0.55 * lorentz
        phase = -2.0 * math.pi * freq * 0.2e-9
        return [[mag * complex(math.cos(phase), math.sin(phase))]]
    raise ValueError(case)


def deck_dip_frequency(deck: Json) -> float:
    """Analytic slot-aperture dip frequency recorded in deck 06 (ref_se_dip_freq_hz)."""
    for ref in deck["references"]:
        if ref["id"] == "ref_se_dip_freq_hz":
            return float(ref["value"])
    raise ValueError("deck 06 does not record ref_se_dip_freq_hz")


def build_sparam(spec: CaseSpec, freqs: Sequence[float], values: Mapping[str, float], deck: Json,
                 n_ports: int) -> wire.SparamPayload:
    s_re, s_im = [], []
    for freq in freqs:
        matrix = sparam_matrix(spec, freq, values, deck)
        if len(matrix) != n_ports:
            raise ValueError(f"{spec.case_id}: S-matrix size does not match the circuit port count")
        s_re.append([[q9(entry.real) for entry in row] for row in matrix])
        s_im.append([[q9(entry.imag) for entry in row] for row in matrix])
    return wire.SparamPayload.model_validate({
        "freqs_hz": list(freqs), "n_ports": n_ports, "z0_ohm": [50.0] * n_ports,
        "s_re": s_re, "s_im": s_im})


def touchstone_text(payload: wire.SparamPayload) -> bytes:
    """Touchstone v1 text (``# Hz S RI R 50``); 2-port data order is S11 S21 S12 S22."""
    n = payload.n_ports
    if n > 2:
        raise ValueError("contract fixtures only write 1- and 2-port Touchstone files")
    order = [(0, 0)] if n == 1 else [(0, 0), (1, 0), (0, 1), (1, 1)]
    lines = ["! EMEngine synthetic contract fixture (not solver output)", "# Hz S RI R 50"]
    for index, freq in enumerate(payload.freqs_hz):
        cells = [repr(float(freq))]
        for out_port, in_port in order:
            cells.append(repr(payload.s_re[index][out_port][in_port]))
            cells.append(repr(payload.s_im[index][out_port][in_port]))
        lines.append(" ".join(cells))
    return ("\n".join(lines) + "\n").encode("ascii")


def slice_definition(spec: CaseSpec, values: Mapping[str, float]) -> tuple[Vec3, Vec3, Vec3, Callable[[float, float, float], float], float]:
    """Return (origin, u extent, v extent, |E| function, plane offset) for the field slice."""
    case = spec.case_id
    if case == "rf3d_wr90_waveguide":
        a, length = values["wg_width_a"], values["wg_length"]
        fc = C0 / (2.0 * a)
        beta = 2.0 * math.pi * values["f_center"] / C0 * math.sqrt(1.0 - (fc / values["f_center"]) ** 2)
        fn = lambda x, y, z: 5000.0 * math.sin(math.pi * (x + a / 2.0) / a) * (1.0 + 0.01 * math.cos(2.0 * beta * z))  # noqa: E731
        return (-a / 2.0, 0.0, 0.0), (a, 0.0, 0.0), (0.0, 0.0, length), fn, 0.0
    if case == "rf3d_patch_2g4":
        h, w, l_patch, size = values["substrate_h"], values["patch_w"], values["patch_l"], values["substrate_size"]

        def patch(x: float, y: float, z: float) -> float:
            dx = max(abs(x) - w / 2.0, 0.0)
            dy = max(abs(y) - l_patch / 2.0, 0.0)
            inside = abs(math.sin(math.pi * min(max(y, -l_patch / 2.0), l_patch / 2.0) / l_patch))
            return 2000.0 * (0.05 + inside) * math.exp(-math.sqrt(dx * dx + dy * dy) / 0.004)

        return (-size / 2.0, -size / 2.0, h / 2.0), (size, 0.0, 0.0), (0.0, size, 0.0), patch, h / 2.0
    if case == "wire_dipole_halfwave":
        half = values["dipole_length"] / 2.0

        def dipole(x: float, y: float, z: float) -> float:
            dz = max(abs(z) - half, 0.0)
            radius = math.sqrt(x * x + dz * dz)
            return 1.0 / (radius + 0.02)

        return (-0.5, 0.0, -0.5), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), dipole, 0.0
    if case == "pcb_microstrip_50ohm":
        h, w, length, width = values["substrate_h"], values["w50"], values["line_length"], values["substrate_y"]

        def strip(x: float, y: float, z: float) -> float:
            return 650.0 * math.exp(-max(abs(y) - w / 2.0, 0.0) / h) * (1.0 + 0.02 * math.cos(2.0 * math.pi * x / 0.03))

        return (-length / 2.0, -width / 2.0, h / 2.0), (length, 0.0, 0.0), (0.0, width, 0.0), strip, h / 2.0
    if case == "bio_sar_flat_phantom":
        lx, depth = values["liquid_x"], values["liquid_depth"]
        fn = lambda x, y, z: 95.0 * math.exp(-z / 0.043) * math.exp(-x * x / (2.0 * 0.035 ** 2))  # noqa: E731
        return (-lx / 2.0, 0.0, 0.0), (lx, 0.0, 0.0), (0.0, 0.0, depth), fn, 0.0
    if case == "emc_slotted_enclosure":
        a, d = values["cavity_a"], values["cavity_d"]
        fn = lambda x, y, z: 12.0 * abs(math.sin(math.pi * (x + a / 2.0) / a) * math.sin(math.pi * z / d)) + 0.05  # noqa: E731
        return (-a / 2.0, 0.0, 0.0), (a, 0.0, 0.0), (0.0, 0.0, d), fn, 0.0
    raise ValueError(case)


def build_field_slice(spec: CaseSpec, values: Mapping[str, float], freq: float,
                      data_path: str) -> tuple[wire.FieldSlicePayload, bytes, float]:
    """Field slice: sample (i, j) sits at origin + i*u_axis + j*v_axis; data index = i + nx*j."""
    origin, u_extent, v_extent, fn, offset = slice_definition(spec, values)
    u_step = v_scale(u_extent, 1.0 / (SLICE_NX - 1))
    v_step = v_scale(v_extent, 1.0 / (SLICE_NY - 1))
    data: list[float] = []
    for j in range(SLICE_NY):
        for i in range(SLICE_NX):
            point = v_add(origin, v_add(v_scale(u_step, float(i)), v_scale(v_step, float(j))))
            data.append(as_f32(sig6(fn(*point))))
    payload = wire.FieldSlicePayload.model_validate({
        "freq_hz": freq, "nx": SLICE_NX, "ny": SLICE_NY, "origin_m": list(origin),
        "u_axis_m": list(u_step), "v_axis_m": list(v_step), "min_val": min(data),
        "max_val": max(data), "data_f32_path": data_path})
    return payload, pack_f32(data), offset


def build_radiation(spec: CaseSpec, freq: float) -> wire.RadiationPayload:
    theta = [q9(math.pi * i / 36.0) for i in range(37)]
    phi = [q9(2.0 * math.pi * i / 72.0) for i in range(73)]
    gain: list[list[float]] = []
    for t_index in range(37):
        t = math.pi * t_index / 36.0
        row = []
        for p_index in range(73):
            if spec.case_id == "wire_dipole_halfwave":
                sin_t = math.sin(t)
                linear = 0.0 if t_index in (0, 36) else 1.640922376984585 * (math.cos(math.pi / 2.0 * math.cos(t)) / sin_t) ** 2
                efficiency = 1.0
            else:
                p = 2.0 * math.pi * p_index / 72.0
                front = max(math.cos(t), 0.0)
                linear = 10.0 ** 0.7 * front ** (2.4 + 0.6 * math.cos(p) ** 2) + 10.0 ** -1.3 * (1.0 - front)
                efficiency = 0.88
            row.append(round(max(-40.0, 10.0 * math.log10(linear)) if linear > 0.0 else -40.0, 6))
        gain.append(row)
    return wire.RadiationPayload.model_validate({
        "freq_hz": freq, "theta_rad": theta, "phi_rad": phi, "gain_dbi": gain,
        "peak_gain_dbi": max(max(row) for row in gain), "efficiency": efficiency})


def build_sar(deck: Json, volume_path: str) -> tuple[wire.SarPayload, bytes]:
    """1 g SAR volume: voxel centres fill bbox_si uniformly; index = ix + nx*(iy + ny*iz)."""
    probe = next(item for item in deck["probes"] if item["name"] == "sar_1g_box")
    lo, hi = probe["bbox_si"]["min_m"], probe["bbox_si"]["max_m"]
    nx, ny, nz = SAR_DIMS
    step = [(hi[0] - lo[0]) / nx, (hi[1] - lo[1]) / ny, (hi[2] - lo[2]) / nz]
    data: list[float] = []
    best = (-1.0, (0, 0, 0))
    for iz in range(nz):
        z = lo[2] + (iz + 0.5) * step[2]
        for iy in range(ny):
            y = lo[1] + (iy + 0.5) * step[1]
            for ix in range(nx):
                x = lo[0] + (ix + 0.5) * step[0]
                value = as_f32(sig6(10.8 * math.exp(-(z - 0.5 * step[2]) / 0.0215)
                                    * math.exp(-x * x / (2.0 * 0.03 ** 2) - y * y / (2.0 * 0.02 ** 2))))
                data.append(value)
                if value > best[0]:
                    best = (value, (ix, iy, iz))
    ix, iy, iz = best[1]
    payload = wire.SarPayload.model_validate({
        "mass_g": probe["sar_mass_g"], "peak_w_kg": best[0],
        "peak_location_m": [lo[0] + (ix + 0.5) * step[0], lo[1] + (iy + 0.5) * step[1],
                            lo[2] + (iz + 0.5) * step[2]],
        "volume_f32_path": volume_path, "dims": list(SAR_DIMS), "bbox_si": probe["bbox_si"]})
    return payload, pack_f32(data)


def emc_limit(deck: Json, mask: str, freq: float) -> float:
    """Limit of ``mask`` at ``freq``; the lower limit applies at a band edge."""
    bands = deck["limit_tables"][mask][EMC_MASK_TABLE]
    hits = [band["limit_dbuv_m"] for band in bands if band["f_min_hz"] <= freq <= band["f_max_hz"]]
    if not hits:
        raise ValueError(f"no {mask} limit at {freq} Hz")
    return float(min(hits))


def build_emc(deck: Json, freqs: Sequence[float], mask: str) -> wire.EmcPayload:
    f_res = deck_dip_frequency(deck)
    field = [round(22.0 + 8.0 * math.log10(f / 1.0e8) + 18.0 / (1.0 + ((f - f_res) / 4.0e6) ** 2), 6)
             for f in freqs]
    limit = [emc_limit(deck, mask, f) for f in freqs]
    margins = [serialize.to_canonical_data(lim - val) for lim, val in zip(limit, field)]
    worst = min(range(len(freqs)), key=lambda i: margins[i])
    return wire.EmcPayload.model_validate({
        "freqs_hz": list(freqs), "e_field_dbuv_m": field, "limit_mask_id": mask,
        "limit_dbuv_m": limit, "min_margin_db": margins[worst], "worst_freq_hz": freqs[worst]})


ARTIFACT_KINDS: Final[Mapping[str, str]] = {
    "sparam.json": "sparam", "field_slice.json": "field_slice", "field_slice.f32": "field_slice",
    "radiation.json": "radiation", "sar.json": "sar", "sar_volume.f32": "sar", "emc.json": "emc",
}


def artifact_kind(name: str) -> str:
    if name.startswith("sparam.s") and name.endswith("p"):
        return "touchstone"
    return ARTIFACT_KINDS[name]


# --------------------------------------------------------------------------- one case


RAM_BUDGET_MB: Final[Mapping[str, float]] = {
    "rf3d_wr90_waveguide": 1024.0, "rf3d_patch_2g4": 1792.0, "pcb_microstrip_50ohm": 1152.0,
    "bio_sar_flat_phantom": 8192.0, "emc_slotted_enclosure": 2816.0,
}
RAM_WARNING_FRACTION: Final[float] = 0.8


def ram_message(spec: CaseSpec) -> str:
    """Plain statement of the memory estimate against the run's budget."""
    budget = RAM_BUDGET_MB[spec.case_id]
    percent = math.floor(100.0 * spec.est_ram_mb / budget)
    return (f"Estimated memory {spec.est_ram_mb:.0f} MB is {percent} percent of the "
            f"{budget:.0f} MB budget (warning threshold {RAM_WARNING_FRACTION * 100:.0f} percent)")


def run_warning(spec: CaseSpec) -> tuple[ErrorCode, str, Json]:
    """The non-fatal error event of a completed run (code, message, details)."""
    if spec.case_id not in RAM_BUDGET_MB:
        # A 21-segment wire model needs a few megabytes; its warning is a capability note.
        return (ErrorCode.UNSUPPORTED_FEATURE,
                "Engine nec2c has no GPU backend; hardware.gpu_backend 'auto' resolved to CPU.",
                {"setting": "gpu_backend", "resolved": "cpu"})
    budget = RAM_BUDGET_MB[spec.case_id]
    if not RAM_WARNING_FRACTION * budget < spec.est_ram_mb <= budget:
        raise ValueError(f"{spec.case_id}: memory estimate is not in the warning band")
    return (ErrorCode.OOM_RISK, ram_message(spec) + "; continuing.",
            {"estimated_ram_mb": spec.est_ram_mb, "budget_mb": budget})


def build_events(spec: CaseSpec, run_id: str, outputs: Mapping[str, bytes]) -> list[Any]:
    """The run's ``progress.jsonl`` events: all five kinds, seq 0..n-1."""
    raw: list[Json] = []

    def push(offset: int, kind: str, **fields: Any) -> None:
        raw.append({"run_id": run_id, "seq": len(raw), "timestamp": timestamp(offset), "kind": kind, **fields})

    push(0, "stage", stage="mesh", status="started", message="Meshing the input snapshot", progress=0.0)
    push(2, "metric", name="cell_count", value=float(spec.cell_count), unit="cells", step=0)
    push(3, "stage", stage="mesh", status="completed", message="Mesh ready", progress=0.15)
    push(4, "stage", stage="solve", status="started", message=f"Running {spec.engine}", progress=0.15)
    code, message, details = run_warning(spec)
    push(5, "error", code=int(code), message=message, fatal=False, entity_ids=[], details=details)
    for step, (residual, progress) in enumerate(((1.0e-2, 0.35), (1.0e-3, 0.55), (1.0e-4, 0.75), (1.0e-5, 0.9))):
        push(6 + 2 * step, "metric", name="residual", value=residual, unit="", step=step + 1)
        push(7 + 2 * step, "metric", name="ram_mb", value=round(spec.peak_rss_mb * (0.7 + 0.1 * step), 3),
             unit="MB", step=step + 1)
        push(7 + 2 * step, "stage", stage="solve", status="started",
             message=f"Iteration block {step + 1} of 4", progress=progress)
    push(15, "stage", stage="solve", status="completed", message="Solver converged", progress=0.92)
    push(16, "stage", stage="postprocess", status="started", message="Writing result payloads", progress=0.92)
    for name in sorted(outputs):
        push(17, "artifact", artifact_kind=artifact_kind(name), rel_path=f"outputs/{name}",
             sha256=sha256_hex(outputs[name]), size_bytes=len(outputs[name]))
    push(18, "stage", stage="postprocess", status="completed", message="Results written", progress=1.0)
    push(19, "complete", status="completed", exit_code=0, wall_time_s=spec.wall_time_s,
         peak_rss_mb=spec.peak_rss_mb)
    return [RUN_EVENT_ADAPTER.validate_python(item) for item in raw]


def build_case(spec: CaseSpec) -> Case:
    """Generate every file of one case directory."""
    deck = load_deck(spec.deck_file)
    if deck["case_id"] != spec.case_id or deck["domain_profile"] != spec.domain:
        raise ValueError(f"deck {spec.deck_file} does not describe {spec.case_id}")
    case_id = spec.case_id
    table, values = build_parameters(spec, deck)
    materials, material_ids = build_materials(spec, deck)
    dag, node_ids = build_geometry_dag(spec, deck, material_ids, values)
    rects = {EDA_NODE_NAME: eda_rectangles(deck)} if spec.domain == "pcb_rfic" else {}
    built = build_geometry(GeometryModel(dag, values, rects))
    setup = build_setup(spec, deck, node_ids, built)
    solver = build_solver(spec, deck)
    post = models.PostProcessConfig.model_validate(deck["post"])
    manifest = models.ProjectManifest.model_validate({
        "project_id": fixed_uuid7(f"{case_id}/project"), "name": case_id,
        "domain_profile": spec.domain, "active_solver": spec.engine, "created_at": timestamp(0)})
    modules: dict[str, models.EMEngineModel] = {
        "parameters": table, "geometry": dag, "materials": materials, "setup": setup,
        "solver": solver, "post": post}
    if spec.domain == "pcb_rfic":
        modules["stackup"] = build_stackup(spec, deck, material_ids)

    files: dict[str, bytes] = {f"{case_id}.emengine": pretty(manifest)}
    module_bytes: dict[str, bytes] = {}
    for name in MODULE_ORDER:
        if name in modules:
            module_bytes[name] = pretty(modules[name])
            files[wire.MODULE_FILES[name]] = module_bytes[name]
    if spec.domain == "pcb_rfic":
        files[EDA_FILE] = kicad_text(case_id, rects[EDA_NODE_NAME])
    project_files = dict(files)

    build = wire.GeometryBuildResult.model_validate({
        "mesh_binary_path": "expected/mesh.glb", "face_map": built.face_map,
        "bbox_si": {"min_m": list(built.bbox_min), "max_m": list(built.bbox_max)},
        "build_ms": round(12.5 + 1.5 * len(built.face_map), 3)})
    preview = wire.MeshPreviewResult.model_validate({
        "preview_mesh_path": "expected/preview.glb", "cell_count": spec.cell_count,
        "min_quality": built.min_quality, "est_ram_mb": spec.est_ram_mb})
    diagnostics: list[Json] = []
    warnings: list[str] = []
    if case_id == "bio_sar_flat_phantom":
        diagnostics.append({
            "code": int(ErrorCode.OOM_RISK), "severity": "warning",
            "file_rel_path": wire.MODULE_FILES["solver"], "json_pointer": "/mesh_settings/max_cell_size_m",
            "node_id": None, "message": ram_message(spec) + ".",
            "quick_fix": {"id": "coarsen_mesh", "title": "Increase max_cell_size_m to 0.003 m"}})
        warnings.append("Estimated memory is above the warning threshold of the memory budget.")
    validate = wire.ProjectValidateResult.model_validate({
        "valid": True, "diagnostics": diagnostics, "estimated_ram_mb": spec.est_ram_mb,
        "warnings": warnings})
    files["expected/geometry_build.json"] = pretty(build)
    files["expected/mesh_preview.json"] = pretty(preview)
    files["expected/validate.json"] = pretty(validate)
    files["expected/mesh.glb"] = built.mesh_glb
    files["expected/preview.glb"] = built.preview_glb

    run_id = fixed_uuid7(f"{case_id}/run/1")
    run_root = f"runs/{run_id}"
    freqs = linspace(solver.f_start_hz, solver.f_stop_hz, solver.f_points)
    f_mid = freqs[len(freqs) // 2]
    n_ports = sum(1 for port in setup.ports if port.kind != "plane_wave")
    payloads: dict[str, models.EMEngineModel] = {}
    outputs: dict[str, bytes] = {}
    sparam = build_sparam(spec, freqs, values, deck, n_ports)
    payloads["sparam"] = sparam
    outputs["sparam.json"] = pretty(sparam)
    if post.touchstone_export:
        outputs[f"sparam.s{n_ports}p"] = touchstone_text(sparam)
    slice_payload, slice_bytes, _offset = build_field_slice(
        spec, values, f_mid, f"{run_root}/outputs/field_slice.f32")
    payloads["field_slice"] = slice_payload
    outputs["field_slice.json"] = pretty(slice_payload)
    outputs["field_slice.f32"] = slice_bytes
    if case_id in ("rf3d_patch_2g4", "wire_dipole_halfwave"):
        f_rad = values["f0"] if case_id == "rf3d_patch_2g4" else f_mid
        payloads["radiation"] = build_radiation(spec, f_rad)
        outputs["radiation.json"] = pretty(payloads["radiation"])
    if post.sar_averaging is not None:
        if post.sar_averaging != "ieee_1528_1g":
            raise ValueError("contract SAR fixture is written for 1 g averaging")
        sar_payload, sar_bytes = build_sar(deck, f"{run_root}/outputs/sar_volume.f32")
        payloads["sar"] = sar_payload
        outputs["sar.json"] = pretty(sar_payload)
        outputs["sar_volume.f32"] = sar_bytes
    if post.emc_limit_mask is not None:
        payloads["emc"] = build_emc(deck, freqs, post.emc_limit_mask)
        outputs["emc.json"] = pretty(payloads["emc"])

    run_spec = RunSpec.model_validate({
        "run_id": run_id, "runner": ENGINE_RUNNER[spec.engine], "engine": spec.engine,
        "solver": solver.model_dump(mode="json"),
        "expected_artifacts": [
            ExpectedArtifact(kind=artifact_kind(name), rel_path=f"outputs/{name}").model_dump(mode="json")
            for name in sorted(outputs)]})
    metadata = models.RunMetadata.model_validate({
        "run_id": run_id, "timestamp": timestamp(19), "solver_engine": spec.engine,
        "solver_version": SOLVER_VERSION, "platform": PLATFORM,
        "mesh_settings_hash": sha256_hex(pretty(solver.mesh_settings)), "status": "completed",
        "wall_time_s": spec.wall_time_s, "peak_rss_mb": spec.peak_rss_mb, "exit_code": 0})
    events = build_events(spec, run_id, outputs)
    files[f"{run_root}/run_spec.json"] = pretty(run_spec)
    files[f"{run_root}/metadata.json"] = pretty(metadata)
    files[f"{run_root}/progress.jsonl"] = "".join(dump_event_line(e) + "\n" for e in events).encode("utf-8")
    files[f"{run_root}/solver_raw.log"] = (
        f"EMEngine synthetic contract fixture: {case_id}\n"
        f"engine={spec.engine} version={SOLVER_VERSION}\n"
        "No solver was executed; this log exists so that log tailing can be exercised.\n"
        "exit_code=0\n").encode("ascii")
    for rel, data in project_files.items():
        files[f"{run_root}/input_snapshot/{rel}"] = data
    for name, data in outputs.items():
        files[f"{run_root}/outputs/{name}"] = data
    return Case(spec=spec, manifest=manifest, modules=modules, module_bytes=module_bytes,
                geometry=built, build=build, preview=preview, validate=validate, run_id=run_id,
                metadata=metadata, events=events, payloads=payloads, values=values, freqs=freqs,
                files=files)


# --------------------------------------------------------------------------- transcripts


class Transcript:
    """Collects validated transcript records for one ``rpc_transcript/<stem>.jsonl`` file."""

    def __init__(self, stem: str) -> None:
        self.stem = stem
        self.records: list[Json] = []

    def _next_id(self) -> str:
        return f"{self.stem}-{len(self.records) + 1:04d}"

    def request(self, method: str, params: Json, *, result: Any = None, error: Any = None,
                case_id: Optional[str]) -> Json:
        """Append a request record; params/result/error are validated through ``wire``."""
        if (result is None) == (error is None):
            raise ValueError("a request record carries exactly one of result or error")
        valid_params = wire.dump_wire(wire.validate_params(method, params))
        record: Json = {"id": self._next_id(), "kind": "request", "method": method,
                        "params": valid_params, "case_id": case_id}
        if result is not None:
            raw = wire.dump_wire(result) if isinstance(result, models.EMEngineModel) else result
            record["result"] = wire.dump_wire(
                wire.validate_result(method, raw, query=valid_params.get("query")))
        else:
            record["error"] = wire.dump_wire(wire.JsonRpcError.model_validate(error))
        self.records.append(record)
        return record

    def notify(self, method: str, params: Any, *, case_id: Optional[str]) -> None:
        raw = wire.dump_wire(params) if not isinstance(params, dict) else params
        self.records.append({"id": self._next_id(), "kind": "notification", "method": method,
                             "params": wire.dump_wire(wire.validate_notification(method, raw)),
                             "case_id": case_id})


def project_dir(case_id: str) -> str:
    return f"{HOST_ROOT}/{case_id}"


def case_transcript(case: Case) -> Transcript:
    """The replay sequence of one case, in the order a workbench session produces it."""
    spec, cid = case.spec, case.spec.case_id
    pdir = project_dir(cid)
    t = Transcript(cid)
    t.request("emengine/project/load", {"project_dir": pdir}, case_id=cid,
              result={"manifest": case.manifest.model_dump(mode="json"),
                      **{name: model.model_dump(mode="json") for name, model in case.modules.items()},
                      "etags": {name: sha256_hex(data)
                                for name, data in sorted(case.module_bytes.items())}})
    t.request("emengine/project/validate", {"project_dir": pdir}, result=case.validate, case_id=cid)
    t.request("emengine/geometry/build", {"project_dir": pdir}, result=case.build, case_id=cid)
    partial = case.build.model_dump(mode="json")
    partial["build_ms"] = 4.25
    first_node = partial["face_map"]["0"]["node_id"]
    t.request("emengine/geometry/build", {"project_dir": pdir, "changed_node_ids": [first_node]},
              result=partial, case_id=cid)
    t.request("emengine/mesh/preview", {"project_dir": pdir, "solver_engine": spec.engine},
              result=case.preview, case_id=cid)

    etag = sha256_hex(case.module_bytes["parameters"])
    good_payload = case.modules["parameters"].model_dump(mode="json")
    t.request("emengine/module/save",
              {"project_dir": pdir, "module": "parameters", "payload": good_payload, "expected_etag": etag},
              result={"saved": True, "etag": etag, "diagnostics": []}, case_id=cid)
    t.notify("emengine/project/diagnostics", {"project_dir": pdir, "diagnostics": []}, case_id=cid)
    t.notify("emengine/geometry/updated",
             {"project_dir": pdir, "mesh_binary_path": case.build.mesh_binary_path,
              "face_map": partial["face_map"], "bbox_si": partial["bbox_si"]}, case_id=cid)
    bad_payload = json.loads(json.dumps(good_payload))
    bad_payload["parameters"][0]["expression"] = bad_payload["parameters"][0]["expression"] + " +"
    bad_diag = Diagnostic(
        code=ErrorCode.PARAM_SYNTAX, severity="error", file_rel_path=wire.MODULE_FILES["parameters"],
        json_pointer="/parameters/0/expression", node_id=None,
        message=f"Expression for parameter '{bad_payload['parameters'][0]['name']}' ends with an operator.",
        quick_fix=QuickFix(id="revert_expression", title="Restore the last valid expression"),
    ).model_dump(mode="json")
    t.request("emengine/module/save", {"project_dir": pdir, "module": "parameters", "payload": bad_payload},
              result={"saved": False, "etag": etag, "diagnostics": [bad_diag]}, case_id=cid)
    t.notify("emengine/project/diagnostics", {"project_dir": pdir, "diagnostics": [bad_diag]}, case_id=cid)

    if cid == ABSENT_MODULE_SAVE_CASE:
        absent_module_save(t, case)

    if spec.domain == "pcb_rfic":
        geometry = case.modules["geometry"]
        setup = case.modules["setup"]
        assert isinstance(geometry, models.GeometryDAG) and isinstance(setup, models.ExcitationBoundarySetup)
        eda_node = next(node for node in geometry.nodes if node.kind == "import_eda")
        t.request("emengine/eda/import",
                  {"project_dir": pdir, "file_path": EDA_FILE, "format": "kicad_pcb",
                   "stackup_preset": "ro4003c_60mil_2layer"},
                  result={"stackup_path": STACKUP_FILE, "imported_layers": ["B.Cu", "F.Cu"],
                          "geometry_node_id": str(eda_node.id),
                          "candidate_ports": [port.model_dump(mode="json") for port in setup.ports]},
                  case_id=cid)

    run_root = f"runs/{case.run_id}"
    t.request("emengine/solve/start", {"project_dir": pdir}, case_id=cid,
              result={"run_id": case.run_id, "pid": spec.pid, "log_path": f"{run_root}/solver_raw.log",
                      "snapshot_dir": f"{run_root}/input_snapshot"})
    for event in case.events:
        t.notify("emengine/solve/event", event, case_id=cid)
    t.request("emengine/runs/list", {"project_dir": pdir}, case_id=cid,
              result={"runs": [case.metadata.model_dump(mode="json")]})
    for query, payload in case.payloads.items():
        params: Json = {"project_dir": pdir, "run_id": case.run_id, "query": query}
        if query == "field_slice":
            assert isinstance(payload, wire.FieldSlicePayload)
            offset = slice_definition(spec, case.values)[4]
            params.update(freq_hz=payload.freq_hz, plane=spec.slice_plane, offset_si=offset, component="e_mag")
        elif query in ("radiation", "sar"):
            params["freq_hz"] = getattr(payload, "freq_hz", case.freqs[len(case.freqs) // 2])
        t.request("emengine/results/load", params, result=payload, case_id=cid)

    if cid == "emc_slotted_enclosure":
        cancel_transcript(t, case)
    for failed in FAILED_RUNS:
        if failed.case_id == cid:
            failed_run_transcript(t, case, failed)
    return t


ABSENT_MODULE_SAVE_CASE: Final[str] = "rf3d_patch_2g4"


def absent_module_save(t: Transcript, case: Case) -> None:
    """A rejected create-only save of ``stackup``, a module file this case does not have (CD-054)."""
    cid = case.spec.case_id
    pdir = project_dir(cid)
    if "stackup" in case.modules:
        raise ValueError(f"{cid}: the absent-module save needs a case without stackup.json")
    payload: Json = {"schema_version": SCHEMA_VERSION, "layers": "RO4003C 60 mil"}
    diagnostic = Diagnostic(
        code=ErrorCode.SCHEMA_INVALID, severity="error", file_rel_path=STACKUP_FILE,
        json_pointer="/layers", node_id=None,
        message="stackup.json does not match schema 1.0.1: layers must be a list of layers.",
        quick_fix=None,
    ).model_dump(mode="json")
    t.request("emengine/module/save",
              {"project_dir": pdir, "module": "stackup", "payload": payload,
               "expected_etag": wire.ABSENT_ETAG},
              result={"saved": False, "etag": wire.ABSENT_ETAG, "diagnostics": [diagnostic]}, case_id=cid)
    t.notify("emengine/project/diagnostics", {"project_dir": pdir, "diagnostics": [diagnostic]}, case_id=cid)


@dataclass(frozen=True)
class FailedRun:
    """A second run of a case that ends without results; it exists only in the transcript."""

    case_id: str
    code: ErrorCode
    status: str
    exit_code: int
    wall_time_s: float
    peak_rss_mb: Optional[float]
    message: str
    details: Json


# One run per run-level failure code. ``errors.jsonl`` asks for the results of
# these runs, so an error record never contradicts a run that ``runs/list``
# reports as completed. A crashed process leaves no memory figure (null).
FAILED_RUNS: Final[tuple[FailedRun, ...]] = (
    FailedRun("bio_sar_flat_phantom", ErrorCode.PROCESS_KILLED_OOM, "oom_killed", 137, 11.0, 8192.0,
              "The solver process was killed by the operating system for exceeding available memory.",
              {"signal": "kill"}),
    FailedRun("rf3d_patch_2g4", ErrorCode.PROCESS_CRASHED, "failed", 139, 9.0, None,
              "The solver process exited with code 139 before writing results; see solver_raw.log.",
              {"exit_code": 139}),
    FailedRun("pcb_microstrip_50ohm", ErrorCode.SOLVER_DIVERGED, "failed", 1, 12.0, 512.0,
              "The time-domain energy grew past the stability limit at timestep 48213.",
              {"timestep": 48213}),
)


def failed_run_id(case_id: str) -> str:
    """Run id of the failed second run of ``case_id`` (transcript only, no directory)."""
    return fixed_uuid7(f"{case_id}/run/2")


def failed_run_transcript(t: Transcript, case: Case, failed: FailedRun) -> None:
    """Start a second run that fails: the kernel writes the fatal error and the complete event."""
    cid = case.spec.case_id
    pdir = project_dir(cid)
    run_id = failed_run_id(cid)
    run_root = f"runs/{run_id}"
    t.request("emengine/solve/start", {"project_dir": pdir}, case_id=cid,
              result={"run_id": run_id, "pid": case.spec.pid + 100, "log_path": f"{run_root}/solver_raw.log",
                      "snapshot_dir": f"{run_root}/input_snapshot"})
    raw: list[Json] = []

    def push(offset: int, kind: str, **fields: Any) -> None:
        raw.append({"run_id": run_id, "seq": len(raw), "timestamp": timestamp(60 + offset), "kind": kind, **fields})

    end = int(failed.wall_time_s)
    push(0, "stage", stage="mesh", status="started", message="Meshing the input snapshot", progress=0.0)
    push(3, "stage", stage="mesh", status="completed", message="Mesh ready", progress=0.15)
    push(4, "stage", stage="solve", status="started", message=f"Running {case.spec.engine}", progress=0.15)
    push(6, "metric", name="energy_db", value=-3.5, unit="dB", step=1)
    # No "completed" event for stage "solve": that is how a failed stage reads (CD-061).
    push(end, "error", code=int(failed.code), message=failed.message, fatal=True, entity_ids=[],
         details=failed.details)
    push(end, "complete", status=failed.status, exit_code=failed.exit_code, wall_time_s=failed.wall_time_s,
         peak_rss_mb=failed.peak_rss_mb)
    for item in raw:
        t.notify("emengine/solve/event", item, case_id=cid)
    metadata = models.RunMetadata.model_validate({
        "run_id": run_id, "timestamp": timestamp(60 + end), "solver_engine": case.spec.engine,
        "solver_version": SOLVER_VERSION, "platform": PLATFORM,
        "mesh_settings_hash": case.metadata.mesh_settings_hash, "status": failed.status,
        "wall_time_s": failed.wall_time_s, "peak_rss_mb": failed.peak_rss_mb, "exit_code": failed.exit_code})
    t.request("emengine/runs/list", {"project_dir": pdir}, case_id=cid,
              result={"runs": [case.metadata.model_dump(mode="json"), metadata.model_dump(mode="json")]})


def cancel_transcript(t: Transcript, case: Case) -> None:
    """A second, cancelled run that exists only in the transcript (Solver Monitor cancel path)."""
    cid = case.spec.case_id
    pdir = project_dir(cid)
    run_id = fixed_uuid7(f"{cid}/run/2")
    run_root = f"runs/{run_id}"
    t.request("emengine/solve/start", {"project_dir": pdir, "override_solver": "openems"}, case_id=cid,
              result={"run_id": run_id, "pid": case.spec.pid + 100, "log_path": f"{run_root}/solver_raw.log",
                      "snapshot_dir": f"{run_root}/input_snapshot"})
    raw: list[Json] = []

    def push(offset: int, kind: str, **fields: Any) -> None:
        raw.append({"run_id": run_id, "seq": len(raw), "timestamp": timestamp(60 + offset), "kind": kind, **fields})

    push(0, "stage", stage="mesh", status="started", message="Meshing the input snapshot", progress=0.0)
    push(3, "stage", stage="mesh", status="completed", message="Mesh ready", progress=0.15)
    push(4, "stage", stage="solve", status="started", message="Running openems", progress=0.15)
    push(6, "metric", name="energy_db", value=-12.5, unit="dB", step=1)
    for item in raw:
        t.notify("emengine/solve/event", item, case_id=cid)
    t.request("emengine/solve/cancel", {"run_id": run_id}, result={"cancelled": True}, case_id=cid)
    tail_start = len(raw)
    push(8, "error", code=int(ErrorCode.SOLVER_CANCELLED), message="Run cancelled by the user; solver process group terminated.",
         fatal=True, entity_ids=[], details={"signal": "terminate"})
    push(8, "complete", status="cancelled", exit_code=1, wall_time_s=8.0, peak_rss_mb=640.0)
    for item in raw[tail_start:]:
        t.notify("emengine/solve/event", item, case_id=cid)
    cancelled = models.RunMetadata.model_validate({
        "run_id": run_id, "timestamp": timestamp(68), "solver_engine": "openems",
        "solver_version": SOLVER_VERSION, "platform": PLATFORM,
        "mesh_settings_hash": case.metadata.mesh_settings_hash, "status": "cancelled",
        "wall_time_s": 8.0, "peak_rss_mb": 640.0, "exit_code": 1})
    t.request("emengine/runs/list", {"project_dir": pdir}, case_id=cid,
              result={"runs": [case.metadata.model_dump(mode="json"), cancelled.model_dump(mode="json")]})


PACKAGES: Final[tuple[tuple[str, str, str, str, str], ...]] = (
    ("emengine.models.patch-antenna-inset", "1.2.0", "Inset-fed patch antenna", "parametric_model",
     "Parametric inset-fed microstrip patch with substrate and feed parameters."),
    ("emengine.models.rectangular-waveguide", "1.0.3", "Rectangular waveguide section", "parametric_model",
     "Parametric WR-series waveguide section with two waveports."),
    ("emengine.materials.rf-laminates", "2.1.0", "RF laminate library", "material_library",
     "Isotropic laminate materials with loss tangent values at 10 GHz."),
    ("emengine.materials.ieee1528-liquids", "1.0.0", "IEEE 1528 tissue-equivalent liquids", "material_library",
     "Cole-Cole head and body liquid models for 300 MHz to 6 GHz."),
    ("emengine.pdk.generic-2layer-60mil", "1.1.0", "Generic 2-layer 60 mil stackup", "pdk_stackup",
     "Two copper layers on a 1.524 mm dielectric for KiCad imports."),
    ("emengine.benchmarks.wr90-te10", "1.0.1", "WR-90 TE10 benchmark", "benchmark_case",
     "Benchmark deck 2: TE10 cutoff and passband insertion loss."),
)
PACKAGE_DOMAINS: Final[Mapping[str, tuple[str, ...]]] = {
    "emengine.models.patch-antenna-inset": ("rf_3d",),
    "emengine.models.rectangular-waveguide": ("rf_3d",),
    "emengine.materials.rf-laminates": ("rf_3d", "pcb_rfic"),
    "emengine.materials.ieee1528-liquids": ("bio_sar",),
    "emengine.pdk.generic-2layer-60mil": ("pcb_rfic",),
    "emengine.benchmarks.wr90-te10": ("rf_3d",),
}
TEMPLATE_CASES: Final[Mapping[str, str]] = {
    "rf_3d": "rf3d_patch_2g4", "pcb_rfic": "pcb_microstrip_50ohm",
    "bio_sar": "bio_sar_flat_phantom", "emc_emi": "emc_slotted_enclosure",
}


def package_manifest(entry: tuple[str, str, str, str, str]) -> Json:
    package_id, version, name, kind, description = entry
    label = f"package/{package_id}/{version}"
    return {"package_id": package_id, "version": version, "name": name, "kind": kind,
            "author": "EMEngine contract fixtures", "sha256": sha256_hex(label.encode("utf-8")),
            "ed25519_sig": hashlib.sha512(("synthetic-signature/" + label).encode("utf-8")).hexdigest(),
            "description": description + " Synthetic listing; the signature is not a real Ed25519 signature."}


def global_transcript(cases: Mapping[str, Case], health: wire.HealthResult) -> Transcript:
    """Project-independent requests: health, project creation, package browsing."""
    t = Transcript("global")
    t.request("emengine/health", {}, result=health, case_id=None)
    for domain, case_id in TEMPLATE_CASES.items():
        t.request("emengine/project/create",
                  {"target_dir": HOST_ROOT, "name": case_id, "domain_profile": domain, "template_id": case_id},
                  result={"project_file": f"{project_dir(case_id)}/{case_id}.emengine",
                          "manifest": cases[case_id].manifest.model_dump(mode="json")},
                  case_id=case_id)
    listing = [package_manifest(entry) for entry in PACKAGES]
    t.request("emengine/packages/list", {}, result={"packages": listing}, case_id=None)
    t.request("emengine/packages/list", {"filter": "stackup", "domain": "pcb_rfic"}, case_id=None,
              result={"packages": [item for item in listing
                                   if "pcb_rfic" in PACKAGE_DOMAINS[item["package_id"]]
                                   and "stackup" in item["name"].lower()]})
    t.request("emengine/packages/install",
              {"package_id": "emengine.pdk.generic-2layer-60mil", "version": "1.1.0",
               "target_project_dir": project_dir("pcb_microstrip_50ohm")},
              result={"installed_path": f"{project_dir('pcb_microstrip_50ohm')}/packages/emengine.pdk.generic-2layer-60mil-1.1.0",
                      "verified_ed25519": True, "verified_sha256": True}, case_id="pcb_microstrip_50ohm")
    return t


@dataclass(frozen=True)
class ErrorCase:
    """One frozen error code with the request that plausibly produces it."""

    code: ErrorCode
    case_id: str
    method: str
    extra_params: Json
    message: str
    # ``None``: the failure concerns no project file, so the error carries no
    # diagnostic and the text travels in ``message`` only (CD-060).
    file_rel_path: Optional[str]
    json_pointer: str
    node: Optional[str]
    quick_fix: Optional[tuple[str, str]]


def error_cases() -> tuple[ErrorCase, ...]:
    """The 16-entry error catalogue (one request per ``ErrorCode``)."""
    f = wire.MODULE_FILES
    wr90, patch, dipole = "rf3d_wr90_waveguide", "rf3d_patch_2g4", "wire_dipole_halfwave"
    pcb, sar, emc = "pcb_microstrip_50ohm", "bio_sar_flat_phantom", "emc_slotted_enclosure"
    failed = {item.code: item for item in FAILED_RUNS}

    def run_failure(code: ErrorCode) -> ErrorCase:
        """``results/load`` on the failed run of ``FAILED_RUNS``: run-level, so solver.json and ``""``."""
        item = failed[code]
        return ErrorCase(code, item.case_id, "emengine/results/load",
                         {"run_id": failed_run_id(item.case_id), "query": "sparam"},
                         item.message, f["solver"], "", None, None)

    return (
        ErrorCase(ErrorCode.SCHEMA_INVALID, wr90, "emengine/project/load", {},
                  "solver.json does not match schema 1.0.1: f_points must be an integer.",
                  f["solver"], "/f_points", None, ("open_module", "Open solver.json at the invalid field")),
        ErrorCase(ErrorCode.PARAM_SYNTAX, wr90, "emengine/geometry/build", {},
                  "Parameter 'wg_width_a' has an invalid expression: unexpected end of input after '22.86mm +'.",
                  f["parameters"], "/parameters/0/expression", None,
                  ("revert_expression", "Restore the last valid expression")),
        ErrorCase(ErrorCode.PARAM_CYCLE, patch, "emengine/geometry/build", {},
                  "Parameters form a dependency cycle: lambda0 -> lambda_d -> lambda0.",
                  f["parameters"], "/parameters/8/expression", None, None),
        ErrorCase(ErrorCode.TOPO_REF_UNRESOLVED, wr90, "emengine/geometry/build", {},
                  "Port 'waveport_2' references face '+z' that no longer exists on node 'wr90_vacuum_core'.",
                  f["setup"], "/ports/1/target", "wr90_vacuum_core",
                  ("reselect_face", "Pick the port face again in the viewport")),
        ErrorCase(ErrorCode.UNSUPPORTED_FEATURE, dipole, "emengine/solve/start", {"override_solver": "emerge"},
                  "Engine 'emerge' does not support port kind 'voltage_gap_wire'.",
                  f["setup"], "/ports/0/kind", None, ("switch_engine", "Switch the active solver to nec2c")),
        ErrorCase(ErrorCode.CAD_BUILD_FAILED, emc, "emengine/geometry/build", {},
                  "Boolean cut 'slotted_enclosure' produced an empty solid.",
                  f["geometry"], "/nodes/4", "slotted_enclosure", None),
        ErrorCase(ErrorCode.MESH_FAILED, patch, "emengine/mesh/preview", {"solver_engine": "openems"},
                  "Mesh generation failed: min_cell_size_m is larger than the substrate thickness.",
                  f["solver"], "/mesh_settings/min_cell_size_m", None,
                  ("reduce_min_cell", "Set min_cell_size_m to 0.0002 m")),
        ErrorCase(ErrorCode.OOM_RISK, sar, "emengine/solve/start", {},
                  "Estimated memory 14200 MB exceeds the configured budget of 8192 MB; the run was not started.",
                  f["solver"], "/mesh_settings/max_cell_size_m", None,
                  ("coarsen_mesh", "Increase max_cell_size_m to 0.003 m")),
        run_failure(ErrorCode.PROCESS_KILLED_OOM),
        run_failure(ErrorCode.PROCESS_CRASHED),
        ErrorCase(ErrorCode.SOLVER_NOT_FOUND, wr90, "emengine/solve/start", {},
                  "Runtime 'emerge' is not installed; run Check Python Runtime for details.",
                  f["solver"], "/engine", None, ("check_runtime", "Run Check Python Runtime")),
        run_failure(ErrorCode.SOLVER_DIVERGED),
        ErrorCase(ErrorCode.SOLVER_CANCELLED, emc, "emengine/results/load",
                  {"run_id": fixed_uuid7(f"{emc}/run/2"), "query": "emc"},
                  "The run was cancelled before results were written.", f["solver"], "", None, None),
        ErrorCase(ErrorCode.SSH_CONNECTION_FAILED, patch, "emengine/solve/start", {"override_solver": "palace_ssh"},
                  "Could not open the SSH session for the configured profile: connection timed out after 30 s.",
                  f["solver"], "/hardware/ssh_profile_id", None,
                  ("edit_ssh_profile", "Open the SSH profile settings")),
        ErrorCase(ErrorCode.PKG_SIGNATURE_INVALID, pcb, "emengine/packages/install", {},
                  "Package 'emengine.pdk.generic-2layer-60mil' 1.1.0 failed Ed25519 signature verification; nothing was installed.",
                  None, "", None, None),
        ErrorCase(ErrorCode.WRITE_CONFLICT, pcb, "emengine/module/save", {},
                  "parameters.json changed on disk since it was loaded; the save was rejected.",
                  f["parameters"], "", None, ("reload_module", "Reload parameters.json and reapply the edit")),
    )


def error_transcript(cases: Mapping[str, Case]) -> Transcript:
    """One error response per frozen error code, in code order -32001..-32016."""
    t = Transcript("errors")
    catalogue = error_cases()
    if [int(item.code) for item in catalogue] != sorted((int(c) for c in ErrorCode), reverse=True):
        raise ValueError("error catalogue must list every ErrorCode once, in code order")
    for item in catalogue:
        case = cases[item.case_id]
        params: Json = {"project_dir": project_dir(item.case_id), **item.extra_params}
        if item.method == "emengine/packages/install":
            params = {"package_id": "emengine.pdk.generic-2layer-60mil", "version": "1.1.0",
                      "target_project_dir": project_dir(item.case_id)}
        if item.method == "emengine/module/save":
            params.update(module="parameters", payload=case.modules["parameters"].model_dump(mode="json"),
                          expected_etag=sha256_hex(b"stale:" + case.module_bytes["parameters"]))
        node_id = None
        if item.node is not None:
            geometry = case.modules["geometry"]
            assert isinstance(geometry, models.GeometryDAG)
            node_id = next(str(node.id) for node in geometry.nodes if node.name == item.node)
        diagnostics: list[Json] = []
        if item.file_rel_path is not None:
            diagnostics.append(Diagnostic(
                code=item.code, severity="error", file_rel_path=item.file_rel_path,
                json_pointer=item.json_pointer, node_id=node_id, message=item.message,
                quick_fix=None if item.quick_fix is None else QuickFix(id=item.quick_fix[0], title=item.quick_fix[1]),
            ).model_dump(mode="json"))
        t.request(item.method, params, case_id=item.case_id,
                  error={"code": int(item.code), "message": item.message, "data": {"diagnostics": diagnostics}})
    return t


# --------------------------------------------------------------------------- protocol errors

PROTOCOL_TRANSCRIPT: Final[str] = "protocol_errors"
UNKNOWN_METHOD: Final[str] = "emengine/project/close"


def protocol_error_records(cases: Mapping[str, Case]) -> list[Json]:
    """One record per ``wire.PROTOCOL_ERROR_CONDITIONS`` entry that a request object can show (CD-060).

    The params of these records are sent as written: two of them are not valid
    for their method on purpose, so they are not passed through ``wire``.
    ``parse_error`` and ``invalid_request`` happen below the method layer (the
    bytes are not a request object) and have no record.
    """
    wr90, patch, pcb = "rf3d_wr90_waveguide", "rf3d_patch_2g4", "pcb_microstrip_50ohm"
    unknown_run = fixed_uuid7("protocol/unknown-run")
    active_run = fixed_uuid7("protocol/active-run")
    entries: tuple[tuple[str, str, Optional[str], Json, str], ...] = (
        ("method_not_found", UNKNOWN_METHOD, wr90, {"project_dir": project_dir(wr90)},
         f"Method '{UNKNOWN_METHOD}' is not part of wire version {SCHEMA_VERSION}."),
        ("params_invalid", "emengine/project/load", wr90, {"project_dir": project_dir(wr90), "read_only": True},
         "Invalid params for emengine/project/load: unknown field 'read_only'."),
        ("project_not_found", "emengine/project/load", None, {"project_dir": f"{HOST_ROOT}/no_such_project"},
         "No project manifest (*.emengine) was found in the given project_dir."),
        ("run_not_found", "emengine/results/load", wr90,
         {"project_dir": project_dir(wr90), "run_id": unknown_run, "query": "sparam"},
         f"Run '{unknown_run}' does not exist in this project."),
        ("result_not_available", "emengine/results/load", wr90,
         {"project_dir": project_dir(wr90), "run_id": cases[wr90].run_id, "query": "sar"},
         f"Run '{cases[wr90].run_id}' produced no 'sar' result."),
        ("package_not_found", "emengine/packages/install", pcb,
         {"package_id": "emengine.pdk.no-such-package", "version": "9.9.9",
          "target_project_dir": project_dir(pcb)},
         "Package 'emengine.pdk.no-such-package' version 9.9.9 is not in the package index."),
        ("run_already_active", "emengine/solve/start", patch, {"project_dir": project_dir(patch)},
         f"Run '{active_run}' of this project is still active; cancel it or wait for it to end."),
        ("internal_error", "emengine/project/validate", wr90, {"project_dir": project_dir(wr90)},
         "Internal kernel error; see the kernel log."),
    )
    coverable = set(wire.PROTOCOL_ERROR_CONDITIONS) - {"parse_error", "invalid_request"}
    if {entry[0] for entry in entries} != coverable or len(entries) != len(coverable):
        raise ValueError("protocol error records must cover every condition a request object can show, once")
    records: list[Json] = []
    for number, (condition, method, case_id, params, message) in enumerate(entries, start=1):
        error = wire.JsonRpcError.model_validate({
            "code": int(wire.PROTOCOL_ERROR_CONDITIONS[condition]), "message": message,
            "data": {"diagnostics": []}})
        records.append({"id": f"{PROTOCOL_TRANSCRIPT}-{number:04d}", "kind": "request", "method": method,
                        "params": params, "case_id": case_id, "condition": condition,
                        "error": wire.dump_wire(error)})
    return records


# --------------------------------------------------------------------------- assembly


def build_all() -> dict[str, bytes]:
    """Return every generated file as ``posix relative path -> bytes`` (manifest included)."""
    out: dict[str, bytes] = {}
    cases: dict[str, Case] = {}
    for spec in CASES:
        case = build_case(spec)
        cases[spec.case_id] = case
        for rel, data in case.files.items():
            out[f"{spec.case_id}/{rel}"] = data
    health = wire.HealthResult.model_validate({
        "schema_version": SCHEMA_VERSION,
        "python_version": "3.12.10",
        "runtimes": {"kernel": True, "emerge": True, "openems": True, "nec2c": True,
                     "gmsh": True, "build123d": True}})
    out["health.json"] = pretty(health)
    transcripts = [global_transcript(cases, health)]
    transcripts += [case_transcript(cases[case_id]) for case_id in CASE_IDS]
    errors = error_transcript(cases)
    transcripts.append(errors)
    for transcript in transcripts:
        out[f"rpc_transcript/{transcript.stem}.jsonl"] = jsonl(transcript.records)
    out[f"rpc_transcript/{PROTOCOL_TRANSCRIPT}.jsonl"] = jsonl(protocol_error_records(cases))
    for record in errors.records:
        code = ErrorCode(record["error"]["code"])
        out[f"error_cases/{abs(int(code))}_{code.name.lower()}.json"] = pretty(record)
    entries = [
        {"path": path, "sha256": sha256_hex(data), "size_bytes": len(data),
         "case_id": next((cid for cid in CASE_IDS if path.startswith(cid + "/")), None),
         "schema_version": SCHEMA_VERSION, "provenance": PROVENANCE}
        for path, data in sorted(out.items())]
    out["manifest.json"] = pretty({
        "schema_version": SCHEMA_VERSION, "tier": TIER, "provenance": PROVENANCE,
        "generator": GENERATOR_ID, "files": entries})
    return out


def owned_files(out_dir: Path) -> set[str]:
    """Posix paths under ``out_dir`` that belong to the generator (README.md never does)."""
    found: set[str] = set()
    for name in OWNED_TOP_FILES:
        if (out_dir / name).is_file():
            found.add(name)
    for directory in CASE_IDS + OWNED_DIRS:
        base = out_dir / directory
        if base.is_dir():
            found.update(path.relative_to(out_dir).as_posix() for path in base.rglob("*") if path.is_file())
    return found - UNOWNED_FILES


def check(out_dir: Path, files: Mapping[str, bytes]) -> list[str]:
    """Return drift lines (``stale:``, ``missing:``, ``unexpected:``); empty means clean."""
    problems: list[str] = []
    for rel in sorted(files):
        path = out_dir / rel
        if not path.is_file():
            problems.append(f"missing: {rel}")
        elif path.read_bytes() != files[rel]:
            problems.append(f"stale: {rel}")
    problems.extend(f"unexpected: {rel}" for rel in sorted(owned_files(out_dir) - set(files)))
    return problems


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to a temp file next to ``path`` and ``os.replace`` it (code-standards section 3)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write(out_dir: Path, files: Mapping[str, bytes]) -> None:
    """Write every file atomically, then remove stale generator-owned files.

    Each file goes to a temp file in its own directory and is moved into place with
    ``os.replace``, so an interrupted run never leaves a half-written fixture. A file
    whose bytes are already current is not rewritten. ``manifest.json`` is replaced
    last, and stale files are removed only after every write has succeeded, so until
    then the old manifest still lists files that exist.
    """
    stale = sorted(owned_files(out_dir) - set(files))
    ordered = sorted(rel for rel in files if rel != "manifest.json")
    ordered += [rel for rel in files if rel == "manifest.json"]
    for rel in ordered:
        path = out_dir / rel
        if path.is_file() and path.read_bytes() == files[rel]:
            continue
        _atomic_write_bytes(path, files[rel])
    for rel in stale:
        (out_dir / rel).unlink()
    for directory in CASE_IDS + OWNED_DIRS:
        base = out_dir / directory
        if base.is_dir():
            for path in sorted((p for p in base.rglob("*") if p.is_dir()), reverse=True):
                if not any(path.iterdir()):
                    path.rmdir()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entry point; exit code 0 is clean, 1 is drift under ``--check``."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--check", action="store_true", help="compare only; exit 1 on drift")
    args = parser.parse_args(argv)
    files = build_all()
    if args.check:
        problems = check(args.out_dir, files)
        for line in problems:
            print(line, file=sys.stderr)
        if problems:
            return 1
        print(f"contract fixtures are up to date ({len(files)} files)")
        return 0
    write(args.out_dir, files)
    print(f"wrote {len(files)} files to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
