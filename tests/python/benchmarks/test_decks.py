"""Checks for the six benchmark decks in ``benchmarks/decks/`` (tasks 1R-08a / 1R-12).

Every analytical reference stored in a deck is recomputed here from the deck's own
``parameters`` with standard-library arithmetic only, so a deck edit that changes a
dimension without updating the reference (or the hash) fails the suite.
"""

from __future__ import annotations

import cmath
import hashlib
import math
import re
from pathlib import Path
from typing import Any

import pytest

from emengine.schema.models import (
    CAPABILITY_MATRIX,
    MESH_SETTINGS_TABLE,
    PRIMITIVE_PARAM_TABLE,
    SolverConfig,
)
from emengine.schema.serialize import canonical_bytes, loads, to_canonical_data

REPO_ROOT = Path(__file__).resolve().parents[3]
DECK_DIR = REPO_ROOT / "benchmarks" / "decks"
DECKS_DOC = REPO_ROOT / "plan" / "design" / "benchmark-decks.md"
REGISTER_DOC = REPO_ROOT / "plan" / "design" / "benchmark-reference-register.md"
README_DOC = REPO_ROOT / "benchmarks" / "README.md"

DECK_FILES = {
    1: ("01_dipole.json", "wire_dipole_halfwave", "rf_3d", {"nec2c"}),
    2: ("02_wr90.json", "rf3d_wr90_waveguide", "rf_3d", {"emerge"}),
    3: ("03_patch.json", "rf3d_patch_2g4", "rf_3d", {"openems", "emerge"}),
    4: ("04_microstrip.json", "pcb_microstrip_50ohm", "pcb_rfic", {"openems", "emerge"}),
    5: ("05_sar.json", "bio_sar_flat_phantom", "bio_sar", {"openems"}),
    6: ("06_slotted_enclosure.json", "emc_slotted_enclosure", "emc_emi", {"openems", "emerge"}),
}

REQUIRED_KEYS = {
    "deck_format", "schema_version", "benchmark_id", "case_id", "title",
    "domain_profile", "units", "constants", "parameters", "materials", "geometry",
    "ports", "boundaries", "probes", "runs", "post", "measured_quantities",
    "references", "pass_criteria", "convergence", "known_risks", "deck_hash",
}

# Master plan section 4.1 capability matrix: the contract's own table (CD-053), not a
# private copy. tests/python/schema/test_models.py compares it with the plan text.
CAPABILITY = {
    engine: {
        "analysis": set(row["analysis_types"]),
        "materials": set(row["material_kinds"]),
        "ports": set(row["port_kinds"]),
    }
    for engine, row in CAPABILITY_MATRIX.items()
}
BOUNDARY_KINDS = {"pml", "mur_abc", "pec", "pmc", "impedance", "periodic"}
PROBE_KINDS = {"e_field_point", "h_field_point", "field_box_3d", "nf2ff_box", "sar_box"}
RESULT_QUERIES = {"sparam", "radiation", "field_slice", "sar", "emc"}
# Quantities that do not come from ``results/load`` (``result_query`` is null) and the
# source each is read from (1R interim review 2026-12-14, finding 32).
NON_QUERY_SOURCES = {"eda_import_result", "solver_raw_log"}
NON_QUERY_QUANTITIES = {
    4: {
        "eda_import_diagnostics_count": "eda_import_result",
        "eda_import_max_geom_error_m": "eda_import_result",
    },
    5: {"material_compiler_fit_error": "solver_raw_log"},
}
POST_KEYS = {
    "emc_limit_mask", "measurement_distance_m", "nf2ff_3d_pattern", "sar_averaging",
    "smith_chart", "touchstone_export",
}
VERIFICATION_STATUSES = {"computed", "confirmed_primary", "UNVERIFIED", "PENDING_HUMAN_SIGNOFF"}

C0 = 299792458.0
EULER_GAMMA = 0.5772156649015329


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------


def _load(benchmark_id: int) -> dict[str, Any]:
    return loads((DECK_DIR / DECK_FILES[benchmark_id][0]).read_bytes())


@pytest.fixture(scope="module")
def decks() -> dict[int, dict[str, Any]]:
    return {bid: _load(bid) for bid in DECK_FILES}


def _ref(deck: dict[str, Any], ref_id: str) -> dict[str, Any]:
    matches = [r for r in deck["references"] if r["id"] == ref_id]
    assert len(matches) == 1, f"reference {ref_id!r} missing or duplicated"
    return matches[0]


def _geom(deck: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [g for g in deck["geometry"] if g["name"] == name]
    assert len(matches) == 1, f"geometry node {name!r} missing or duplicated"
    return matches[0]


def _walk(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)
    else:
        yield value


def _rel(a: float, b: float) -> float:
    return abs(a - b) / abs(b)


def _si(x: float) -> float:
    """Sine integral by its Maclaurin series (adequate for x <= 2*pi)."""
    total, term, n = 0.0, x, 0
    while abs(term) > 1e-18:
        total += term / (2 * n + 1)
        n += 1
        term *= -x * x / ((2 * n) * (2 * n + 1))
    return total


def _cin(x: float) -> float:
    """Cin(x) = integral_0^x (1 - cos t)/t dt = gamma + ln x - Ci(x)."""
    total, term, n = 0.0, 1.0, 0
    while True:
        n += 1
        term *= -x * x / ((2 * n - 1) * (2 * n))
        contribution = -term / (2 * n)
        total += contribution
        if abs(contribution) < 1e-18:
            return total


def _simpson(fn, a: float, b: float, n: int) -> float:
    assert n % 2 == 0
    h = (b - a) / n
    total = fn(a) + fn(b)
    for i in range(1, n):
        total += fn(a + i * h) * (4 if i % 2 else 2)
    return total * h / 3


def _j0(x: float) -> float:
    return _simpson(lambda t: math.cos(x * math.sin(t)), 0.0, math.pi, 200) / math.pi


def _bisect(fn, lo: float, hi: float, tol: float = 1e-3) -> float:
    f_lo = fn(lo)
    assert f_lo * fn(hi) < 0, "root not bracketed"
    while hi - lo > tol:
        mid = 0.5 * (lo + hi)
        f_mid = fn(mid)
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return 0.5 * (lo + hi)


def _golden_min(fn, lo: float, hi: float, tol: float) -> float:
    ratio = (math.sqrt(5) - 1) / 2
    c, d = hi - ratio * (hi - lo), lo + ratio * (hi - lo)
    fc, fd = fn(c), fn(d)
    while hi - lo > tol:
        if fc < fd:
            hi, d, fd = d, c, fc
            c = hi - ratio * (hi - lo)
            fc = fn(c)
        else:
            lo, c, fc = c, d, fd
            d = lo + ratio * (hi - lo)
            fd = fn(d)
    return 0.5 * (lo + hi)


def _hammerstad_jensen(u: float, er: float, eta0: float) -> tuple[float, float]:
    f_u = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    z01 = eta0 / (2 * math.pi) * math.log(f_u / u + math.sqrt(1 + (2 / u) ** 2))
    a = (
        1
        + math.log((u**4 + (u / 52) ** 2) / (u**4 + 0.432)) / 49
        + math.log(1 + (u / 18.1) ** 3) / 18.7
    )
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    eps_eff = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)
    return z01 / math.sqrt(eps_eff), eps_eff


def _kirschning_jansen(u: float, g: float, er: float, eta0: float) -> tuple[float, float, float, float]:
    zl, eps_eff = _hammerstad_jensen(u, er, eta0)
    v = u * (20 + g * g) / (10 + g * g) + g * math.exp(-g)
    a_e = (
        1
        + math.log((v**4 + (v / 52) ** 2) / (v**4 + 0.432)) / 49
        + math.log(1 + (v / 18.1) ** 3) / 18.7
    )
    b_e = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    eps_e = 0.5 * (er + 1) + 0.5 * (er - 1) * (1 + 10 / v) ** (-a_e * b_e)
    a_o = 0.7287 * (eps_eff - 0.5 * (er + 1)) * (1 - math.exp(-0.179 * u))
    b_o = 0.747 * er / (0.15 + er)
    c_o = b_o - (b_o - 0.207) * math.exp(-0.414 * u)
    d_o = 0.593 + 0.694 * math.exp(-0.562 * u)
    eps_o = (0.5 * (er + 1) + a_o - eps_eff) * math.exp(-c_o * g**d_o) + eps_eff
    q1 = 0.8695 * u**0.194
    q2 = 1 + 0.7519 * g + 0.189 * g**2.31
    q3 = 0.1975 + (16.6 + (8.4 / g) ** 6) ** -0.387 + math.log(g**10 / (1 + (g / 3.4) ** 10)) / 241
    q4 = 2 * q1 / q2 / (math.exp(-g) * u**q3 + (2 - math.exp(-g)) * u**-q3)
    q5 = 1.794 + 1.14 * math.log(1 + 0.638 / (g + 0.517 * g**2.43))
    q6 = 0.2305 + math.log(g**10 / (1 + (g / 5.8) ** 10)) / 281.3 + math.log(1 + 0.598 * g**1.154) / 5.1
    q7 = (10 + 190 * g * g) / (1 + 82.3 * g**3)
    q8 = math.exp(-6.5 - 0.95 * math.log(g) - (g / 0.15) ** 5)
    q9 = math.log(q7) * (q8 + 1 / 16.5)
    q10 = (q2 * q4 - q5 * math.exp(math.log(u) * q6 * u**-q9)) / q2
    z0e = math.sqrt(eps_eff / eps_e) * zl / (1 - zl / 377 * math.sqrt(eps_eff) * q4)
    z0o = math.sqrt(eps_eff / eps_o) * zl / (1 - zl / 377 * math.sqrt(eps_eff) * q10)
    return z0e, z0o, eps_e, eps_o


def _robinson_se_db(f: float, p: dict[str, float], eta0: float, q: float | None = None) -> float:
    a, b, d = p["cavity_width_a_m"], p["cavity_height_b_m"], p["cavity_depth_d_m"]
    l, w, t, pos = p["slot_length_l_m"], p["slot_width_w_m"], p["wall_thickness_t_m"], p["probe_depth_p_m"]
    we = w - 5 * t / (4 * math.pi) * (1 + math.log(4 * math.pi * w / t))
    r4 = (1 - (we / b) ** 2) ** 0.25
    z0s = 120 * math.pi**2 / math.log(2 * (1 + r4) / (1 - r4))
    k0 = 2 * math.pi * f / C0
    lam = C0 / f
    zap = 0.5 * (l / a) * 1j * z0s * math.tan(k0 * l / 2)
    v1 = zap / (eta0 + zap)
    z1 = eta0 * zap / (eta0 + zap)
    root = cmath.sqrt(1 - (lam / (2 * a)) ** 2)
    loss = 1.0 if q is None else complex(1 + 1 / q, -1 / q)
    kg, zg = loss * k0 * root, loss * eta0 / root
    v2 = v1 / (cmath.cos(kg * pos) + 1j * (z1 / zg) * cmath.sin(kg * pos))
    z2 = (z1 + 1j * zg * cmath.tan(kg * pos)) / (1 + 1j * (z1 / zg) * cmath.tan(kg * pos))
    z3 = 1j * zg * cmath.tan(kg * (d - pos))
    vp = v2 * z3 / (z2 + z3)
    return -20 * math.log10(abs(2 * vp))


def _rotate(point: tuple[float, float, float], axis: list[float], angle_deg: float) -> tuple[float, float, float]:
    """Rodrigues rotation about a unit coordinate axis through the origin."""
    ax, ay, az = axis
    assert math.isclose(ax * ax + ay * ay + az * az, 1.0)
    x, y, z = point
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    dot = ax * x + ay * y + az * z
    cross = (ay * z - az * y, az * x - ax * z, ax * y - ay * x)
    return (
        x * c + cross[0] * s + ax * dot * (1 - c),
        y * c + cross[1] * s + ay * dot * (1 - c),
        z * c + cross[2] * s + az * dot * (1 - c),
    )


def _cylinder_axis_endpoints(deck: dict[str, Any], final_name: str) -> list[tuple[float, float, float]]:
    """Resolve translate(rotate(cylinder)) to the two axis end points.

    CD-017: ``center_*`` of a cylinder is the centre of its base face and the axis
    runs along +Z from there (1R interim review 2026-12-14; the decks used the
    geometric centre before).
    """
    translate = _geom(deck, final_name)
    assert translate["kind"] == "transform" and translate["transform_type"] == "translate"
    rotate = _geom(deck, translate["target"])
    assert rotate["kind"] == "transform" and rotate["transform_type"] == "rotate"
    raw = _geom(deck, rotate["target"])
    assert raw["primitive_type"] == "cylinder"
    prm = raw["params"]
    centre = (prm.get("center_x_m", 0.0), prm.get("center_y_m", 0.0), prm.get("center_z_m", 0.0))
    ends = []
    for fraction in (0.0, 1.0):
        pt = (centre[0], centre[1], centre[2] + fraction * prm["height_m"])
        pt = _rotate(pt, rotate["rotation_axis"], rotate["rotation_angle_deg"])
        tr = translate["translation_m"]
        ends.append((pt[0] + tr[0], pt[1] + tr[1], pt[2] + tr[2]))
    return ends


# ----------------------------------------------------------------------------
# format, hash, vocabulary
# ----------------------------------------------------------------------------


def test_exactly_the_six_decks_exist() -> None:
    assert sorted(p.name for p in DECK_DIR.glob("*.json")) == sorted(v[0] for v in DECK_FILES.values())


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_deck_files_are_canonical_and_hashes_match(benchmark_id: int) -> None:
    path = DECK_DIR / DECK_FILES[benchmark_id][0]
    raw = path.read_bytes()
    deck = loads(raw)
    assert canonical_bytes(deck) == raw, "file is not in canonical byte form"
    assert b"\r" not in raw
    stored = deck["deck_hash"]
    assert re.fullmatch(r"[0-9a-f]{64}", stored)
    payload = {k: v for k, v in deck.items() if k != "deck_hash"}
    assert hashlib.sha256(canonical_bytes(payload)).hexdigest() == stored
    # The hash covers the content: any change to a dimension changes it.
    tampered = loads(raw)
    tampered.pop("deck_hash")
    first_param = sorted(tampered["parameters"])[0]
    tampered["parameters"][first_param] = tampered["parameters"][first_param] + 1
    assert hashlib.sha256(canonical_bytes(tampered)).hexdigest() != stored


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_deck_header_and_required_sections(benchmark_id: int, decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[benchmark_id]
    _, case_id, domain, engines = DECK_FILES[benchmark_id]
    assert REQUIRED_KEYS <= set(deck)
    assert deck["deck_format"] == "emengine.benchmark_deck/1"
    assert deck["schema_version"] == "1.0.1"
    assert deck["benchmark_id"] == benchmark_id
    assert deck["case_id"] == case_id
    assert deck["domain_profile"] == domain
    assert deck["units"] == "SI"
    assert {r["engine"] for r in deck["runs"]} == engines
    assert set(deck["constants"]) == {"c0_m_s", "eta0_ohm"}
    assert deck["constants"]["c0_m_s"] == C0
    assert math.isclose(deck["constants"]["eta0_ohm"], 376.730313412, rel_tol=1e-9)
    for section in ("parameters", "materials", "geometry", "ports", "runs",
                    "measured_quantities", "references", "pass_criteria", "known_risks"):
        assert deck[section], f"{section} is empty"
    for value in deck["parameters"].values():
        assert isinstance(value, (int, float)) and not isinstance(value, bool)
    for run in deck["runs"]:
        assert run["solver_version"] == "pending 1R-08"
    for text in _walk(deck):
        if isinstance(text, str):
            assert not re.search(r"[A-Za-z]:[\\/]", text), f"absolute path in {text!r}"
            assert not text.startswith(("/", "\\", "~")), f"absolute path in {text!r}"


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_deck_vocabulary_matches_contract(benchmark_id: int, decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[benchmark_id]
    materials = {m["name"]: m for m in deck["materials"]}
    assert len(materials) == len(deck["materials"])
    geometry = {g["name"]: g for g in deck["geometry"]}
    assert len(geometry) == len(deck["geometry"])
    ports = {p["name"]: p for p in deck["ports"]}
    probes = {p["name"]: p for p in deck["probes"]}
    boundaries = {b["name"]: b for b in deck["boundaries"]}

    for node in deck["geometry"]:
        if node["material"] is not None:
            assert node["material"] in materials
        if node["kind"] == "primitive":
            rule = PRIMITIVE_PARAM_TABLE[node["primitive_type"]]
            keys = set(node["params"])
            assert rule.required <= keys <= rule.required | rule.optional, node["name"]
            for value in node["params"].values():
                assert isinstance(value, float), f"{node['name']}: dimensions are SI floats"
        elif node["kind"] == "boolean":
            assert node["operation"] in {"union", "cut", "intersect"}
            assert node["target"] in geometry and set(node["tools"]) <= set(geometry)
        elif node["kind"] == "transform":
            assert node["transform_type"] in {"translate", "rotate", "mirror", "linear_array"}
            assert node["target"] in geometry
        else:
            pytest.fail(f"geometry kind {node['kind']!r} is not allowed in a deck")

    for port in deck["ports"]:
        if port["kind"] == "plane_wave":
            for key in ("incidence_direction_si", "polarization_si"):
                assert len(port[key]) == 3
            dot = sum(a * b for a, b in zip(port["incidence_direction_si"], port["polarization_si"]))
            assert abs(dot) < 1e-12, "polarization must be transverse to the incidence direction"
    for boundary in deck["boundaries"]:
        assert boundary["kind"] in BOUNDARY_KINDS
    for probe in deck["probes"]:
        assert probe["kind"] in PROBE_KINDS
        if probe["kind"] == "sar_box":
            assert probe["sar_mass_g"] in (1, 10)
    # A quantity either names the results/load query that returns it, or (null query)
    # the non-query source it is read from. The null-query set is pinned per deck.
    null_query = {q["id"] for q in deck["measured_quantities"] if q["result_query"] is None}
    assert null_query == set(NON_QUERY_QUANTITIES.get(benchmark_id, {}))
    for quantity in deck["measured_quantities"]:
        if quantity["result_query"] is None:
            assert quantity["source"] == NON_QUERY_QUANTITIES[benchmark_id][quantity["id"]]
            assert quantity["source"] in NON_QUERY_SOURCES
        else:
            assert quantity["result_query"] in RESULT_QUERIES
            assert "source" not in quantity
    assert deck["post"]["sar_averaging"] in (None, "ieee_1528_1g", "ieee_1528_10g")
    assert deck["post"]["emc_limit_mask"] in (None, "cispr32_class_a", "cispr32_class_b", "fcc_part15_class_b")

    for run in deck["runs"]:
        cap = CAPABILITY[run["engine"]]
        assert run["analysis_type"] in cap["analysis"]
        assert set(run["geometry_refs"]) <= set(geometry)
        assert set(run["boundary_refs"]) <= set(boundaries)
        assert set(run["probe_refs"]) <= set(probes)
        assert run["port_refs"] and set(run["port_refs"]) <= set(ports)
        for port_name in run["port_refs"]:
            assert ports[port_name]["kind"] in cap["ports"], (run["run_id"], port_name)

        def material_names(name: str) -> set[str]:
            node = geometry[name]
            found = {node["material"]} if node["material"] is not None else set()
            for child in [node.get("target")] + list(node.get("tools", [])):
                if child is not None:
                    found |= material_names(child)
            return found

        used = set().union(*(material_names(n) for n in run["geometry_refs"]))
        for name in used:
            assert materials[name]["kind"] in cap["materials"], (run["run_id"], name)
        if run["engine"] == "nec2c":
            for name in run["geometry_refs"]:
                assert geometry[name].get("primitive_type") == "wire_segment"
        assert run["f_start_hz"] <= run["f_stop_hz"] and run["f_points"] >= 1


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_every_run_has_three_successively_finer_mesh_levels(
    benchmark_id: int, decks: dict[int, dict[str, Any]]
) -> None:
    finer_when_larger = {"elements_per_wavelength", "cells_per_wavelength",
                         "segments_per_wavelength", "min_segments_per_wire"}
    finer_when_smaller = {"max_element_size_m", "max_cell_size_m"}
    for run in decks[benchmark_id]["runs"]:
        levels = run["mesh_levels"]
        assert [lv["level"] for lv in levels] == ["base", "finer_1", "finer_2"]
        for level in levels:
            settings = level["mesh_settings"]
            assert settings, run["run_id"]
            for key, value in settings.items():
                expected = MESH_SETTINGS_TABLE[run["engine"]][key]
                assert type(value) is expected, (run["run_id"], key, value)
            # The contract model (CD-005/CD-018 validators) must accept the settings as written.
            config = SolverConfig(
                engine=run["engine"], analysis_type=run["analysis_type"],
                f_start_hz=run["f_start_hz"], f_stop_hz=run["f_stop_hz"],
                f_points=run["f_points"], adaptive_sweep=run["adaptive_sweep"],
                mesh_settings=settings,
            )
            assert config.mesh_settings == settings
        for coarse, fine in zip(levels, levels[1:]):
            a, b = coarse["mesh_settings"], fine["mesh_settings"]
            assert set(a) == set(b)
            refined = False
            for key in a:
                if key in finer_when_larger:
                    assert b[key] > a[key], (run["run_id"], key)
                    refined = True
                elif key in finer_when_smaller:
                    assert b[key] < a[key], (run["run_id"], key)
                    refined = True
            assert refined, f"{run['run_id']}: {fine['level']} is not finer than {coarse['level']}"


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_criteria_link_to_quantities_references_and_frozen_text(
    benchmark_id: int, decks: dict[int, dict[str, Any]]
) -> None:
    deck = decks[benchmark_id]
    quantities = {q["id"] for q in deck["measured_quantities"]}
    references = {r["id"]: r for r in deck["references"]}
    assert len(references) == len(deck["references"])
    for ref in deck["references"]:
        assert ref["kind"] in {"analytical", "published", "normative", "parity"}
        assert ref["verification_status"] in VERIFICATION_STATUSES
        assert ref["quantity_id"] in quantities
        assert ref["source"] and ref["formula"]
        if ref["verification_status"] == "computed":
            assert ref["value"] is not None

    # The frozen pass criterion is the benchmarks/README.md table row for this benchmark.
    row = next(
        line for line in README_DOC.read_text(encoding="utf-8").splitlines()
        if line.startswith(f"| {benchmark_id} |")
    )
    # Fourth table cell; cells may contain "|" inside code spans (e.g. |S21|).
    frozen = row.split(" | ", 3)[3].rstrip().rstrip("|").rstrip().replace("`", "")
    assert deck["pass_criteria"], "no pass criteria"
    ids = [c["id"] for c in deck["pass_criteria"]]
    assert len(ids) == len(set(ids))
    for criterion in deck["pass_criteria"]:
        assert criterion["quantity_id"] in quantities
        assert criterion["reference_id"] is None or criterion["reference_id"] in references
        assert criterion["blocking"] is True
        assert criterion["rule"]
        assert criterion["normative_source"].startswith(frozen), (
            f"{criterion['id']} does not quote the frozen README criterion {frozen!r}"
        )

    for limit in deck["convergence"]["limits"]:
        assert limit["quantity_id"] in quantities
        assert limit["basis"] in {"explicit in execution-plan section 10", "derived: half of tolerance"}
    assert "finer_1" in deck["convergence"]["rule"] and "finer_2" in deck["convergence"]["rule"]


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_every_measured_quantity_is_judged(benchmark_id: int, decks: dict[int, dict[str, Any]]) -> None:
    """A quantity has a reference row, or a threshold/parity criterion, or feeds one by name."""
    deck = decks[benchmark_id]
    referenced = {r["quantity_id"] for r in deck["references"]}
    judged = {c["quantity_id"] for c in deck["pass_criteria"]}
    rules = " ".join(c["rule"] for c in deck["pass_criteria"])
    # Reported for information next to its openEMS twin, which carries the reference row.
    information_only = {6: {"se_dip_freq_emerge_hz"}}.get(benchmark_id, set())
    for quantity in deck["measured_quantities"]:
        qid = quantity["id"]
        if qid in information_only:
            assert "se_dip_freq_openems_hz" in referenced
            continue
        assert qid in referenced or qid in judged or qid in rules, f"{qid} is measured but never judged"
    for criterion in deck["pass_criteria"]:
        if criterion["reference_id"] is None:
            # No reference row: the rule itself must carry the bound.
            assert re.search(r"(<=|>=|<|>|==)\s*-?\d", criterion["rule"]), criterion["id"]
            assert isinstance(criterion["tolerance"], float)


def test_convergence_limits_are_half_the_tolerances(decks: dict[int, dict[str, Any]]) -> None:
    def limits(bid: int) -> dict[str, tuple[float, str, str]]:
        return {
            lim["quantity_id"]: (lim["max_change"], lim["unit"], lim["basis"])
            for lim in decks[bid]["convergence"]["limits"]
        }

    explicit, derived = "explicit in execution-plan section 10", "derived: half of tolerance"
    assert limits(1) == {
        "zin_re_ohm": (0.015, "relative", explicit),
        "zin_im_ohm": (0.015, "relative", explicit),
    }
    assert limits(2) == {
        "te10_cutoff_hz": (0.0025, "relative", derived),
        "s21_min_db": (0.05, "dB", derived),
    }
    assert limits(3) == {
        "f0_openems_hz": (0.0075, "relative", explicit),
        "f0_emerge_hz": (0.0075, "relative", explicit),
        "peak_gain_openems_dbi": (0.25, "dB", explicit),
        "peak_gain_emerge_dbi": (0.25, "dB", explicit),
    }
    assert set(limits(4).values()) == {(0.01, "relative", derived)}
    assert len(limits(4)) == 4
    assert limits(5) == {
        "sar_1g_w_kg_per_w": (0.05, "relative", explicit),
        "sar_10g_w_kg_per_w": (0.05, "relative", explicit),
    }
    assert limits(6) == {
        "se_dip_openems_db": (1.0, "dB", derived),
        "se_dip_emerge_db": (1.0, "dB", derived),
    }
    # Every convergence limit is half of the matching pass tolerance.
    for bid, deck in decks.items():
        tolerances: dict[str, float] = {}
        for criterion in deck["pass_criteria"]:
            if criterion["reference_id"] is not None or bid in (2,):
                tolerances.setdefault(criterion["quantity_id"], abs(criterion["tolerance"]))
        for lim in deck["convergence"]["limits"]:
            if lim["quantity_id"] in tolerances:
                assert math.isclose(lim["max_change"], tolerances[lim["quantity_id"]] / 2), (
                    bid, lim["quantity_id"])


# ----------------------------------------------------------------------------
# analytical references, recomputed from the deck parameters
# ----------------------------------------------------------------------------


def test_dipole_deck_is_exact_half_wave_and_reference_is_induced_emf(decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[1]
    prm, eta0 = deck["parameters"], deck["constants"]["eta0_ohm"]
    wire = _geom(deck, "dipole_wire")["params"]
    length = wire["end_z_m"] - wire["start_z_m"]
    wavelength = C0 / prm["freq_hz"]
    assert math.isclose(length, wavelength / 2, rel_tol=1e-12), "deck length must be exactly lambda/2"
    assert length == prm["dipole_length_m"] == 0.5 and wire["radius_m"] == prm["wire_radius_m"] == 1e-6
    assert wire["start_z_m"] == -wire["end_z_m"], "feed must sit at the wire centre"
    run = deck["runs"][0]
    assert run["f_start_hz"] == run["f_stop_hz"] == prm["freq_hz"] and run["f_points"] == 1
    assert deck["ports"][0]["kind"] == "voltage_gap_wire"

    r_ref = eta0 / (4 * math.pi) * _cin(2 * math.pi)
    x_ref = eta0 / (4 * math.pi) * _si(2 * math.pi)
    assert _rel(_ref(deck, "ref_zin_re")["value"], r_ref) < 1e-10
    assert _rel(_ref(deck, "ref_zin_im")["value"], x_ref) < 1e-10
    # This is the "73 + j42.5 ohm" of the frozen criterion.
    assert abs(r_ref - 73.0) < 0.1 and abs(x_ref - 42.5) < 0.05
    assert _rel(_ref(deck, "ref_peak_directivity")["value"], 10 * math.log10(eta0 / (math.pi * r_ref))) < 1e-10
    for ref_id in ("ref_zin_re", "ref_zin_im"):
        note = _ref(deck, ref_id)["note"]
        assert "lambda/2" in note and "NOT" in note, "reference must state the length it applies to"
        assert "Induced-EMF" in _ref(deck, ref_id)["source"]

    rules = {c["id"]: c for c in deck["pass_criteria"]}
    assert rules["pass_zin_re"]["tolerance"] == rules["pass_zin_im"]["tolerance"] == 0.03
    assert rules["pass_zin_re"]["reference_id"] == "ref_zin_re"
    assert rules["pass_zin_im"]["reference_id"] == "ref_zin_im"
    assert any("CD-028" in risk for risk in deck["known_risks"])

    # Odd segment counts (centre feed) that match the nec2c mesh settings.
    counts = [prm[f"segment_count_{lv}"] for lv in ("base", "finer_1", "finer_2")]
    assert counts == [21, 41, 81]
    for level, count in zip(run["mesh_levels"], counts):
        assert count % 2 == 1
        settings = level["mesh_settings"]
        assert settings["min_segments_per_wire"] == count
        assert math.isclose(settings["segments_per_wavelength"] * length / wavelength, count)
        segment_length = length / count
        assert segment_length < wavelength / 10 and segment_length / wire["radius_m"] > 8


def test_wr90_cutoff_reference(decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[2]
    prm = deck["parameters"]
    a, b, length = prm["wg_width_a_m"], prm["wg_height_b_m"], prm["wg_length_m"]
    assert (a, b) == (0.02286, 0.01016)
    core = _geom(deck, "wr90_vacuum_core")["params"]
    assert (core["size_x_m"], core["size_y_m"], core["size_z_m"]) == (a, b, length)
    fc10 = C0 / (2 * a)
    ref = _ref(deck, "ref_fc10")
    assert _rel(ref["value"], fc10) < 1e-12
    assert abs(fc10 - 6.557e9) < 0.5e6, "frozen text quotes 6.557 GHz"
    run = deck["runs"][0]
    # Single-mode band: above TE10 cutoff, below the TE20 and TE01 cutoffs.
    assert fc10 < run["f_start_hz"] and run["f_stop_hz"] < min(C0 / a, C0 / (2 * b))
    beta_l = 2 * math.pi * run["f_start_hz"] / C0 * math.sqrt(1 - (fc10 / run["f_start_hz"]) ** 2) * length
    assert math.isclose(prm["expected_beta_l_8g2_rad"], beta_l, rel_tol=1e-9)
    assert math.pi < beta_l < 2 * math.pi, "phase-unwrap branch stated in the deck"
    step = (run["f_stop_hz"] - run["f_start_hz"]) / (run["f_points"] - 1)
    worst_phase_step = max(
        2 * math.pi * (f + step) / C0 * math.sqrt(1 - (fc10 / (f + step)) ** 2) * length
        - 2 * math.pi * f / C0 * math.sqrt(1 - (fc10 / f) ** 2) * length
        for f in [run["f_start_hz"] + i * step for i in range(run["f_points"] - 1)]
    )
    assert worst_phase_step < math.pi / 2, "sweep step must allow unambiguous phase unwrapping"
    rules = {c["id"]: c for c in deck["pass_criteria"]}
    assert rules["pass_te10_cutoff"]["tolerance"] == 0.005
    assert rules["pass_s21_min"]["rule"] == "s21_min_db > -0.1"
    assert {p["kind"] for p in deck["ports"]} == {"waveport"} and len(deck["ports"]) == 2


def test_patch_reference_and_geometry(decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[3]
    prm, eta0 = deck["parameters"], deck["constants"]["eta0_ohm"]
    er, h = prm["er_substrate"], prm["substrate_thickness_h_m"]
    w, length = prm["patch_width_w_m"], prm["patch_length_l_m"]
    eps_reff = (er + 1) / 2 + (er - 1) / 2 * (1 + 12 * h / w) ** -0.5
    d_l = 0.412 * h * (eps_reff + 0.3) * (w / h + 0.264) / ((eps_reff - 0.258) * (w / h + 0.8))
    f0 = C0 / (2 * (length + 2 * d_l) * math.sqrt(eps_reff))
    ref = _ref(deck, "ref_f0")
    assert _rel(ref["value"], f0) < 1e-12
    assert abs(f0 - 2.4e9) / 2.4e9 < 0.001, "deck is a 2.4 GHz patch"
    assert _rel(ref["inputs"]["eps_reff"], eps_reff) < 1e-9 and _rel(ref["inputs"]["dl_m"], d_l) < 1e-8

    k0 = 2 * math.pi * f0 / C0

    def slot_integrand(theta: float, mutual: bool) -> float:
        cos_t, sin_t = math.cos(theta), math.sin(theta)
        x = k0 * w / 2 * cos_t
        pattern = (k0 * w / 2) if abs(x) < 1e-12 else math.sin(x) / cos_t
        value = pattern**2 * sin_t**3
        return value * _j0(k0 * length * sin_t) if mutual else value

    g1 = _simpson(lambda t: slot_integrand(t, False), 0.0, math.pi, 400) / (120 * math.pi**2)
    g12 = _simpson(lambda t: slot_integrand(t, True), 0.0, math.pi, 400) / (120 * math.pi**2)
    rin0 = 1 / (2 * (g1 + g12))
    y0 = length / math.pi * math.acos(math.sqrt(prm["z0_target_ohm"] / rin0))
    assert _rel(ref["inputs"]["rin0_ohm"], rin0) < 1e-6
    assert _rel(ref["inputs"]["y0_exact_m"], y0) < 1e-6
    assert abs(prm["inset_y0_m"] - y0) <= 5.1e-6, "deck inset is the model value rounded to 0.01 mm"
    directivity = 10 * math.log10((2 * math.pi * w / (C0 / f0)) ** 2 / (120 * math.pi**2 * g1) * 2 / (1 + g12 / g1))
    assert abs(_ref(deck, "ref_balanis_directivity_info")["value"] - directivity) < 1e-5

    z_feed, _ = _hammerstad_jensen(prm["feed_line_width_m"] / h, er, eta0)
    assert abs(z_feed - 50.0) < 0.05, "feed line is the 50 ohm width rounded to 0.01 mm"

    # Geometry is built from the parameters.
    patch = _geom(deck, "patch_blank")["params"]
    assert (patch["size_x_m"], patch["size_y_m"], patch["center_z_m"]) == (w, length, h)
    half_feed = prm["feed_line_width_m"] / 2
    inset_end_y = -length / 2 + prm["inset_y0_m"]
    for name, sign in (("inset_notch_left", -1), ("inset_notch_right", 1)):
        notch = _geom(deck, name)["params"]
        assert math.isclose(notch["size_x_m"], prm["inset_notch_width_m"])
        assert math.isclose(notch["size_y_m"], prm["inset_y0_m"])
        assert math.isclose(notch["center_x_m"], sign * (half_feed + prm["inset_notch_width_m"] / 2))
        assert math.isclose(notch["center_y_m"] + notch["size_y_m"] / 2, inset_end_y)
        assert math.isclose(notch["center_y_m"] - notch["size_y_m"] / 2, -length / 2)
    feed = _geom(deck, "inset_feed_line")["params"]
    assert math.isclose(feed["size_x_m"], prm["feed_line_width_m"])
    assert math.isclose(feed["center_y_m"] - feed["size_y_m"] / 2, -prm["substrate_length_y_m"] / 2)
    assert math.isclose(feed["center_y_m"] + feed["size_y_m"] / 2, inset_end_y)
    assert _geom(deck, "patch_notched")["operation"] == "cut"
    assert _geom(deck, "patch_conductor")["operation"] == "union"
    substrate = _geom(deck, "substrate")["params"]
    assert substrate["size_z_m"] == h and math.isclose(substrate["center_z_m"], h / 2)
    material = next(m for m in deck["materials"] if m["name"] == "substrate_er2p2")
    assert (material["eps_r"], material["tan_d"]) == (er, prm["tan_d_substrate"])

    # Gain: no confirmed independent anchor, so the deck must not pretend to have one.
    gain_ref = _ref(deck, "ref_peak_gain")
    assert gain_ref["value"] is None and gain_ref["kind"] == "parity"
    assert gain_ref["verification_status"] == "PENDING_HUMAN_SIGNOFF"
    rules = {c["id"]: c for c in deck["pass_criteria"]}
    assert rules["pass_f0_parity"]["tolerance"] == 0.015
    assert rules["pass_gain_parity"]["tolerance"] == 0.5
    assert rules["pass_f0_openems_vs_ref"]["tolerance"] == rules["pass_f0_emerge_vs_ref"]["tolerance"] == 0.015


def test_microstrip_line_and_filter_references(decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[4]
    prm, eta0 = deck["parameters"], deck["constants"]["eta0_ohm"]
    er, h = prm["er_substrate"], prm["substrate_thickness_h_m"]

    z_line, eps_line = _hammerstad_jensen(prm["w50_m"] / h, er, eta0)
    line_ref = _ref(deck, "ref_line_synthesized_z0")
    assert _rel(line_ref["value"], z_line) < 1e-10 and abs(z_line - 50.0) < 0.05
    assert _rel(line_ref["inputs"]["eps_eff"], eps_line) < 1e-10
    w_exact = _bisect(lambda u: _hammerstad_jensen(u, er, eta0)[0] - 50.0, 0.5, 10.0, 1e-13) * h
    assert _rel(line_ref["inputs"]["w50_exact_m"], w_exact) < 1e-8
    assert abs(prm["w50_m"] - w_exact) <= 5.1e-6

    # Chebyshev prototype and coupled-line design equations (Pozar sec. 8.7).
    n_order, ripple, delta, f0, z0 = 3, prm["filter_ripple_db"], prm["filter_fractional_bw"], prm["filter_f0_hz"], 50.0
    beta = math.log(1 / math.tanh(ripple / 17.37))
    gamma = math.sinh(beta / (2 * n_order))
    a = [math.sin((2 * k - 1) * math.pi / (2 * n_order)) for k in range(1, n_order + 1)]
    b = [gamma**2 + math.sin(k * math.pi / n_order) ** 2 for k in range(1, n_order + 1)]
    g = [1.0, 2 * a[0] / gamma]
    for k in range(2, n_order + 1):
        g.append(4 * a[k - 2] * a[k - 1] / (b[k - 2] * g[k - 1]))
    g.append(1.0)
    jz = ([math.sqrt(math.pi * delta / (2 * g[1]))]
          + [math.pi * delta / (2 * math.sqrt(g[k - 1] * g[k])) for k in range(2, n_order + 1)]
          + [math.sqrt(math.pi * delta / (2 * g[n_order] * g[n_order + 1]))])
    z0e = [z0 * (1 + j + j * j) for j in jz]
    z0o = [z0 * (1 - j + j * j) for j in jz]
    # Pozar's worked example for this prototype (N = 3, 0.5 dB, 10 %).
    assert [round(v, 2) for v in z0e] == [70.6, 56.64, 56.64, 70.6]
    assert [round(v, 2) for v in z0o] == [39.24, 44.77, 44.77, 39.24]

    low_ref, high_ref = _ref(deck, "ref_filter_f_low_3db"), _ref(deck, "ref_filter_f_high_3db")
    for got, want in ((low_ref["inputs"]["g_prototype"], g), (low_ref["inputs"]["jz0_targets"], jz),
                      (low_ref["inputs"]["z0e_targets_ohm"], z0e), (low_ref["inputs"]["z0o_targets_ohm"], z0o)):
        assert len(got) == len(want)
        assert all(_rel(x, y) < 1e-10 for x, y in zip(got, want))

    def insertion_loss_db(f: float) -> float:
        theta = math.pi / 2 * f / f0
        m = [[1 + 0j, 0j], [0j, 1 + 0j]]
        for ze, zo in zip(z0e, z0o):
            z11 = -0.5j * (ze + zo) / math.tan(theta)
            z12 = -0.5j * (ze - zo) / math.sin(theta)
            s = [[z11 / z12, (z11 * z11 - z12 * z12) / z12], [1 / z12, z11 / z12]]
            m = [[m[0][0] * s[0][0] + m[0][1] * s[1][0], m[0][0] * s[0][1] + m[0][1] * s[1][1]],
                 [m[1][0] * s[0][0] + m[1][1] * s[1][0], m[1][0] * s[0][1] + m[1][1] * s[1][1]]]
        s21 = 2 / (m[0][0] + m[0][1] / z0 + m[1][0] * z0 + m[1][1])
        return -20 * math.log10(abs(s21))

    f_low = _bisect(lambda f: insertion_loss_db(f) - 3.0103, 2.0e9, 2.3e9)
    f_high = _bisect(lambda f: insertion_loss_db(f) - 3.0103, 2.5e9, 2.8e9)
    assert abs(low_ref["value"] - f_low) < 5.0 and abs(high_ref["value"] - f_high) < 5.0
    ripple_edges = _ref(deck, "ref_filter_equal_ripple_info")["value"]
    assert abs(ripple_edges[0] - _bisect(lambda f: insertion_loss_db(f) - 0.5, 2.0e9, 2.285e9)) < 5.0
    assert abs(ripple_edges[1] - _bisect(lambda f: insertion_loss_db(f) - 0.5, 2.515e9, 2.8e9)) < 5.0
    # The ideal passband is the stated equal-ripple band to within 0.1 %.
    assert _rel(ripple_edges[0], f0 * (1 - delta / 2)) < 1e-3 and _rel(ripple_edges[1], f0 * (1 + delta / 2)) < 1e-3
    assert max(insertion_loss_db(f0 * (0.955 + 0.0001 * i)) for i in range(901)) < 0.5 + 1e-6

    # Realised geometry: Kirschning-Jansen values for the rounded deck dimensions.
    realised = _ref(deck, "ref_filter_equal_ripple_info")["inputs"]
    sections = [(prm[f"filter_sec{k}_w_m"], prm[f"filter_sec{k}_s_m"], prm[f"filter_sec{k}_l_m"]) for k in (1, 2, 3, 4)]
    assert sections[0] == sections[3] and sections[1] == sections[2]
    for (w, s, l_phys), key, ze_t, zo_t in ((sections[0], "kj_sec1_4", z0e[0], z0o[0]),
                                            (sections[1], "kj_sec2_3", z0e[1], z0o[1])):
        ze, zo, eps_e, eps_o = _kirschning_jansen(w / h, s / h, er, eta0)
        row = realised[key]
        assert _rel(row["z0e_ohm"], ze) < 1e-9 and _rel(row["z0o_ohm"], zo) < 1e-9
        assert _rel(row["eps_e"], eps_e) < 1e-9 and _rel(row["eps_o"], eps_o) < 1e-9
        # Rounding the synthesised width and gap to 0.01 mm keeps the targets within 0.3 %.
        assert _rel(ze, ze_t) < 3e-3 and _rel(zo, zo_t) < 3e-3
        quarter = C0 / (2 * f0 * (math.sqrt(eps_e) + math.sqrt(eps_o)))
        e_avg = ((math.sqrt(eps_e) + math.sqrt(eps_o)) / 2) ** 2
        d_open = 0.412 * h * (e_avg + 0.3) * (w / h + 0.264) / ((e_avg - 0.258) * (w / h + 0.8))
        assert _rel(row["lq_m"], quarter) < 1e-8 and _rel(row["dl_m"], d_open) < 1e-8
        assert l_phys == row["l_phys_m"] == round(quarter - d_open, 5)

    # Layout: rectangles follow from the section table and equal the geometry boxes.
    rects = {r["name"]: r for r in deck["layout_rectangles"]}
    assert len(rects) == 10 and {r["layer"] for r in rects.values()} == {"F.Cu"}
    x_start, y_centre = 0.0, 0.0
    for k, (w, s, l_phys) in enumerate(sections, start=1):
        strip_a, strip_b = rects[f"filter_sec{k}_strip_a"], rects[f"filter_sec{k}_strip_b"]
        for strip, yc in ((strip_a, y_centre), (strip_b, y_centre + w + s)):
            assert math.isclose(strip["x_min_m"], x_start, abs_tol=1e-12)
            assert math.isclose(strip["x_max_m"], x_start + l_phys, abs_tol=1e-12)
            assert math.isclose(strip["y_min_m"], yc - w / 2, abs_tol=1e-12)
            assert math.isclose(strip["y_max_m"], yc + w / 2, abs_tol=1e-12)
        assert math.isclose(strip_b["y_min_m"] - strip_a["y_max_m"], s, abs_tol=1e-12), "coupling gap"
        x_start, y_centre = x_start + l_phys, y_centre + w + s
    feed_in, feed_out = rects["filter_feed_in"], rects["filter_feed_out"]
    assert math.isclose(feed_in["x_max_m"], 0.0, abs_tol=1e-12)
    assert math.isclose(feed_in["x_min_m"], prm["filter_substrate_x_min_m"], abs_tol=1e-12)
    assert math.isclose(feed_out["x_min_m"], x_start, abs_tol=1e-12)
    assert math.isclose(feed_out["x_max_m"], prm["filter_substrate_x_max_m"], abs_tol=1e-12)
    assert math.isclose((feed_in["y_min_m"] + feed_in["y_max_m"]) / 2, 0.0, abs_tol=1e-12)
    assert math.isclose((feed_out["y_min_m"] + feed_out["y_max_m"]) / 2, y_centre, abs_tol=1e-12)
    for feed in (feed_in, feed_out):
        assert math.isclose(feed["y_max_m"] - feed["y_min_m"], prm["w50_m"], abs_tol=1e-12)
    for name, rect in rects.items():
        box = _geom(deck, name)["params"]
        assert box["size_z_m"] == 0.0 and box["center_z_m"] == h
        assert math.isclose(box["center_x_m"] - box["size_x_m"] / 2, rect["x_min_m"], abs_tol=1e-12)
        assert math.isclose(box["center_x_m"] + box["size_x_m"] / 2, rect["x_max_m"], abs_tol=1e-12)
        assert math.isclose(box["center_y_m"] - box["size_y_m"] / 2, rect["y_min_m"], abs_tol=1e-12)
        assert math.isclose(box["center_y_m"] + box["size_y_m"] / 2, rect["y_max_m"], abs_tol=1e-12)

    rules = {c["id"]: c for c in deck["pass_criteria"]}
    assert rules["pass_line_s11_openems"]["rule"] == "line_s11_max_db_openems < -15.0"
    assert rules["pass_line_s11_emerge"]["rule"] == "line_s11_max_db_emerge < -15.0"
    for rule_id in ("pass_f_low_parity", "pass_f_high_parity", "pass_f_low_openems_vs_ref",
                    "pass_f_low_emerge_vs_ref", "pass_f_high_openems_vs_ref", "pass_f_high_emerge_vs_ref"):
        assert rules[rule_id]["tolerance"] == 0.02
    assert rules["pass_eda_zero_diagnostics"]["rule"] == "eda_import_diagnostics_count == 0"
    assert {s["format"] for s in deck["eda_sources"]} == {"kicad_pcb", "gdsii"}
    assert all(s["status"] == "pending 4-05" for s in deck["eda_sources"])


def test_sar_liquid_model_reproduces_target_at_900_mhz(decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[5]
    prm, eta0 = deck["parameters"], deck["constants"]["eta0_ohm"]
    eps0 = 1 / (eta0 * C0)
    liquid = next(m for m in deck["materials"] if m["name"] == "head_liquid_900")
    assert liquid["kind"] == "dispersive_cole_cole" and liquid["density_kg_m3"] == 1000.0
    assert len(liquid["dispersive_poles"]) == 1
    pole = liquid["dispersive_poles"][0]
    omega = 2 * math.pi * prm["f0_hz"]
    eps = (liquid["eps_r"]
           + pole["delta_eps"] / (1 + (1j * omega * pole["tau_s"]) ** (1 - pole["alpha"]))
           - 1j * liquid["sigma_s_m"] / (omega * eps0))
    assert abs(eps.real - prm["target_eps_r_at_f0"]) < 1e-9
    assert abs(-eps.imag * omega * eps0 - prm["target_sigma_s_m_at_f0"]) < 1e-9
    assert (prm["target_eps_r_at_f0"], prm["target_sigma_s_m_at_f0"]) == (41.5, 0.97)
    compiler = deck["material_compiler"]
    assert compiler["required"] is True and compiler["mode"] == "narrowband_lock"
    assert (compiler["f0_hz"], compiler["expected_eps_r"], compiler["expected_sigma_s_m"]) == (9.0e8, 41.5, 0.97)
    run = deck["runs"][0]
    assert run["f_start_hz"] == run["f_stop_hz"] == prm["f0_hz"] == 9.0e8 and run["f_points"] == 1
    assert any("CD-031" in risk for risk in deck["known_risks"])


def test_sar_setup_geometry_and_unverified_targets(decks: dict[int, dict[str, Any]]) -> None:
    deck = decks[5]
    prm = deck["parameters"]
    liquid = _geom(deck, "head_liquid")["params"]
    wavelength = C0 / prm["f0_hz"]
    assert liquid["size_x_m"] >= 0.6 * wavelength and liquid["size_y_m"] >= 0.4 * wavelength
    assert liquid["size_z_m"] == prm["liquid_depth_z_m"] == 0.15
    assert math.isclose(liquid["center_z_m"] - liquid["size_z_m"] / 2, 0.0, abs_tol=1e-15), "liquid surface at z = 0"
    shell = _geom(deck, "phantom_shell")["params"]
    assert shell["size_z_m"] == prm["shell_thickness_m"] == 0.002
    assert math.isclose(shell["center_z_m"] + shell["size_z_m"] / 2, 0.0, abs_tol=1e-15)
    assert next(m for m in deck["materials"] if m["name"] == "phantom_shell")["eps_r"] < 5.0

    # Dipole: 149 mm overall, 3.6 mm diameter, axis 15 mm below the liquid surface, along x.
    ends = _cylinder_axis_endpoints(deck, "dipole_arm_pos") + _cylinder_axis_endpoints(deck, "dipole_arm_neg")
    for x, y, z in ends:
        assert abs(y) < 1e-12 and math.isclose(z, -prm["dipole_to_liquid_surface_m"], abs_tol=1e-12)
    xs = sorted(x for x, _, _ in ends)
    assert math.isclose(xs[3] - xs[0], prm["dipole_overall_length_m"], abs_tol=1e-12)
    assert math.isclose(xs[2] - xs[1], prm["dipole_feed_gap_m"], abs_tol=1e-12)
    assert math.isclose(xs[1], -xs[2], abs_tol=1e-12), "feed gap centred on x = 0"
    assert (prm["dipole_overall_length_m"], prm["dipole_radius_m"], prm["dipole_to_liquid_surface_m"]) == (0.149, 0.0018, 0.015)
    port = deck["ports"][0]
    assert port["kind"] == "lumped_port" and port["z0_target_ohm"] == 50.0
    assert math.isclose(port["location"]["bbox_si"]["min_m"][0], xs[1], abs_tol=1e-12)
    assert math.isclose(port["location"]["bbox_si"]["max_m"][0], xs[2], abs_tol=1e-12)
    assert sorted(p["sar_mass_g"] for p in deck["probes"]) == [1, 10]
    for probe in deck["probes"]:
        assert probe["bbox_si"]["min_m"] == [-liquid["size_x_m"] / 2, -liquid["size_y_m"] / 2, 0.0]
        assert probe["bbox_si"]["max_m"] == [liquid["size_x_m"] / 2, liquid["size_y_m"] / 2, liquid["size_z_m"]]

    # Target values were not read from the standard: they must stay flagged.
    for ref_id, value in (("ref_sar_1g", 10.9), ("ref_sar_10g", 6.99)):
        ref = _ref(deck, ref_id)
        assert ref["value"] == value and ref["kind"] == "published"
        assert ref["verification_status"] == "UNVERIFIED"
    rules = {c["id"]: c for c in deck["pass_criteria"]}
    assert rules["pass_sar_1g"]["tolerance"] == rules["pass_sar_10g"]["tolerance"] == 0.10


def test_enclosure_reference_matches_robinson_model_and_records_conditioning(
    decks: dict[int, dict[str, Any]]
) -> None:
    deck = decks[6]
    prm, eta0 = deck["parameters"], deck["constants"]["eta0_ohm"]
    assert (prm["cavity_width_a_m"], prm["cavity_height_b_m"], prm["cavity_depth_d_m"]) == (0.3, 0.12, 0.3)
    assert (prm["slot_length_l_m"], prm["slot_width_w_m"], prm["probe_depth_p_m"]) == (0.1, 0.005, 0.15)

    def se(f: float) -> float:
        return _robinson_se_db(f, prm, eta0)

    coarse = min((se(600e6 + 1e5 * i), 600e6 + 1e5 * i) for i in range(2001))[1]
    f_dip = _golden_min(se, coarse - 2e5, coarse + 2e5, 0.5)
    dip_ref, freq_ref = _ref(deck, "ref_se_dip_db"), _ref(deck, "ref_se_dip_freq_hz")
    assert abs(dip_ref["value"] - se(f_dip)) < 1e-4
    assert abs(freq_ref["value"] - f_dip) < 50.0
    assert se(f_dip) < -30.0, "field enhancement at the cavity resonance"
    we = prm["slot_width_w_m"] - 5 * prm["wall_thickness_t_m"] / (4 * math.pi) * (
        1 + math.log(4 * math.pi * prm["slot_width_w_m"] / prm["wall_thickness_t_m"]))
    assert _rel(dip_ref["inputs"]["we_m"], we) < 1e-8

    spot = _ref(deck, "ref_se_spot_table_info")
    assert len(spot["value"]) == len(spot["inputs"]["freqs_hz"]) == 9
    for f, value in zip(spot["inputs"]["freqs_hz"], spot["value"]):
        assert abs(value - se(f)) < 1e-8
    cutoff = C0 / (2 * prm["cavity_width_a_m"])
    te101 = C0 / 2 * math.hypot(1 / prm["cavity_width_a_m"], 1 / prm["cavity_depth_d_m"])
    assert _rel(freq_ref["inputs"]["fc_te10_hz"], cutoff) < 1e-12
    assert _rel(freq_ref["inputs"]["f_te101_closed_hz"], te101) < 1e-12
    assert cutoff < f_dip < te101, "aperture loading pulls the resonance below the closed-cavity TE101"

    # Conditioning: the +/-2 dB neighbourhood of the minimum is narrow; the deck records it and
    # the dip-window run resolves it with at least 20 points.
    lo = _bisect(lambda f: se(f) - (se(f_dip) + 2.0), f_dip - 1e6, f_dip, 1.0)
    hi = _bisect(lambda f: se(f) - (se(f_dip) + 2.0), f_dip, f_dip + 1e6, 1.0)
    assert abs(freq_ref["inputs"]["band_within_2db_lo_hz"] - lo) < 100.0
    assert abs(freq_ref["inputs"]["band_within_2db_hi_hz"] - hi) < 100.0
    assert 2.0e5 < hi - lo < 2.6e5
    dip_runs = [r for r in deck["runs"] if r["run_id"].endswith("_dip_window")]
    assert len(dip_runs) == 4
    for run in dip_runs:
        step = (run["f_stop_hz"] - run["f_start_hz"]) / (run["f_points"] - 1)
        assert math.isclose(step, 1.0e4)
        assert (hi - lo) / step >= 20
        assert run["f_start_hz"] + 5e6 < f_dip < run["f_stop_hz"] - 5e6
        assert (run["f_start_hz"], run["f_stop_hz"], run["f_points"]) == (
            prm["dip_window_f_start_hz"], prm["dip_window_f_stop_hz"], prm["dip_window_f_points"])
    q100 = _ref(deck, "ref_se_q100_info")
    f_q = _golden_min(lambda f: _robinson_se_db(f, prm, eta0, 100.0), 690e6, 710e6, 0.5)
    assert abs(q100["value"] - _robinson_se_db(f_q, prm, eta0, 100.0)) < 1e-4
    assert q100["value"] - dip_ref["value"] > 20.0, "dip depth depends strongly on the loss assumption"
    assert any("CD-029" in risk for risk in deck["known_risks"])

    rules = {c["id"]: c for c in deck["pass_criteria"]}
    for rule_id in ("pass_se_dip_openems", "pass_se_dip_emerge"):
        assert rules[rule_id]["tolerance"] == 2.0 and rules[rule_id]["reference_id"] == "ref_se_dip_db"

    # Geometry: PEC shell around the cavity with the slot through the front wall.
    t = prm["wall_thickness_t_m"]
    inner, outer, slot = (_geom(deck, n)["params"] for n in ("cavity_inner", "enclosure_outer", "front_slot"))
    assert (inner["size_x_m"], inner["size_y_m"], inner["size_z_m"]) == (0.3, 0.12, 0.3)
    assert math.isclose(inner["center_z_m"] - inner["size_z_m"] / 2, 0.0, abs_tol=1e-15)
    for axis in ("x", "y", "z"):
        assert math.isclose(outer[f"size_{axis}_m"], inner[f"size_{axis}_m"] + 2 * t)
        assert outer[f"center_{axis}_m"] == inner[f"center_{axis}_m"]
    assert (slot["size_x_m"], slot["size_y_m"], slot["size_z_m"]) == (0.1, 0.005, t)
    assert math.isclose(slot["center_z_m"], -t / 2) and slot["center_x_m"] == slot["center_y_m"] == 0.0
    shell = _geom(deck, "slotted_enclosure")
    assert shell["operation"] == "cut" and shell["target"] == "enclosure_outer"
    assert set(shell["tools"]) == {"cavity_inner", "front_slot"} and shell["material"] == "pec"
    wave = next(p for p in deck["ports"] if p["kind"] == "plane_wave")
    # E perpendicular to the long (x) side of the slot, incidence normal to the slotted face.
    assert wave["incidence_direction_si"] == [0.0, 0.0, 1.0] and wave["polarization_si"] == [0.0, 1.0, 0.0]
    probe = next(p for p in deck["probes"] if p["kind"] == "e_field_point")
    assert probe["position_si"] == [0.0, 0.0, prm["probe_depth_p_m"]]
    ends = _cylinder_axis_endpoints(deck, "emission_dipole_pos") + _cylinder_axis_endpoints(deck, "emission_dipole_neg")
    ys = sorted(y for _, y, _ in ends)
    assert all(abs(x) < 1e-12 and math.isclose(z, 0.15, abs_tol=1e-12) for x, _, z in ends)
    assert math.isclose(ys[3] - ys[0], prm["emission_dipole_length_m"], abs_tol=1e-12)
    assert math.isclose(ys[2] - ys[1], prm["emission_dipole_gap_m"], abs_tol=1e-12)
    assert math.isclose(ys[1], -ys[2], abs_tol=1e-12)


def test_emc_limit_tables(decks: dict[int, dict[str, Any]]) -> None:
    tables = decks[6]["limit_tables"]
    below_1ghz = [(30e6, 230e6), (230e6, 1e9)]
    for mask, at_3m, at_10m, above in (
        ("cispr32_class_a", (50.0, 57.0), (40.0, 47.0), ((56.0, 76.0), (60.0, 80.0))),
        ("cispr32_class_b", (40.0, 47.0), (30.0, 37.0), ((50.0, 70.0), (54.0, 74.0))),
    ):
        table = tables[mask]
        # CISPR 32 could not be read from the standard itself: the flag must stay.
        assert table["verification_status"] == "UNVERIFIED"
        for key, limits in (("3m_quasi_peak", at_3m), ("10m_quasi_peak", at_10m)):
            assert [(r["f_min_hz"], r["f_max_hz"]) for r in table[key]] == below_1ghz
            assert tuple(r["limit_dbuv_m"] for r in table[key]) == limits
        # 3 m and 10 m limits differ by the 20 dB/decade distance factor (10.46 dB), rounded to 10 dB.
        assert all(a - b == 10.0 for a, b in zip(at_3m, at_10m))
        assert [(r["f_min_hz"], r["f_max_hz"]) for r in table["3m_above_1ghz"]] == [(1e9, 3e9), (3e9, 6e9)]
        assert tuple((r["avg_limit_dbuv_m"], r["peak_limit_dbuv_m"]) for r in table["3m_above_1ghz"]) == above
        assert all(r["peak_limit_dbuv_m"] - r["avg_limit_dbuv_m"] == 20.0 for r in table["3m_above_1ghz"])

    for mask, distance, micro_volts in (
        ("fcc_part15_class_b", 3.0, (100.0, 150.0, 200.0, 500.0)),
        ("fcc_part15_class_a_info", 10.0, (90.0, 150.0, 210.0, 300.0)),
    ):
        table = tables[mask]
        assert table["verification_status"] == "confirmed_primary"
        assert table["measurement_distance_m"] == distance
        bands = table["bands"]
        assert [(b["f_min_hz"], b["f_max_hz"]) for b in bands] == [
            (30e6, 88e6), (88e6, 216e6), (216e6, 960e6), (960e6, None)]
        assert tuple(b["limit_uv_m"] for b in bands) == micro_volts
        for band in bands:
            assert abs(band["limit_dbuv_m"] - 20 * math.log10(band["limit_uv_m"])) < 1e-11
    assert "lower limit" in tables["transition_rule"]
    assert decks[6]["post"]["emc_limit_mask"] == "cispr32_class_b"
    assert decks[6]["post"]["measurement_distance_m"] == 3.0


def test_small_magnitudes_survive_canonical_rounding(decks: dict[int, dict[str, Any]]) -> None:
    """CD-030: 12-decimal rounding must not have altered any number stored in a deck."""
    for bid, deck in decks.items():
        assert "eps0" not in " ".join(deck["constants"]) and "mu0" not in " ".join(deck["constants"])
        for value in _walk(deck):
            if isinstance(value, float) and value != 0.0:
                # Values below 1e-9 keep fewer than four significant digits after rounding:
                # only values that are exact at 12 decimals are allowed there.
                if abs(value) < 1e-9:
                    assert math.isclose(value * 1e12, round(value * 1e12), rel_tol=1e-9), (bid, value)
    pole = next(m for m in decks[5]["materials"] if m["name"] == "head_liquid_900")["dispersive_poles"][0]
    assert pole["tau_s"] == 8e-12 == round(8e-12, 12)
    # The hazard itself, through the contract serializer (not a bare ``round``): constants of
    # this size do not survive canonical rounding, which is why they are derived.
    assert to_canonical_data(pole["tau_s"]) == 8e-12
    assert to_canonical_data(8.8541878188e-12) == 9e-12 != 8.8541878188e-12
    assert to_canonical_data(1.25663706127e-06) == 1.256637e-06 != 1.25663706127e-06
    assert to_canonical_data(4.9e-13) == 0.0, "a value below 5e-13 becomes zero"
    eta0 = decks[1]["constants"]["eta0_ohm"]
    assert math.isclose(eta0 / C0, 1.25663706127e-06, rel_tol=1e-9)


def test_documents_list_the_current_hashes(decks: dict[int, dict[str, Any]]) -> None:
    decks_doc = DECKS_DOC.read_text(encoding="utf-8")
    register = REGISTER_DOC.read_text(encoding="utf-8")
    for bid, deck in decks.items():
        file_name = DECK_FILES[bid][0]
        for doc_name, text in (("benchmark-decks.md", decks_doc), ("benchmark-reference-register.md", register)):
            rows = [line for line in text.splitlines() if file_name in line and deck["deck_hash"] in line]
            assert rows, f"{doc_name} does not list {file_name} with its current deck_hash"
    stale = set(re.findall(r"\b[0-9a-f]{64}\b", decks_doc + register)) - {d["deck_hash"] for d in decks.values()}
    assert not stale, f"documents mention hashes that match no deck: {sorted(stale)}"


# ----------------------------------------------------------------------------
# 1R interim review (2026-12-14)
# ----------------------------------------------------------------------------


def _effective_post(deck: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    return {**deck["post"], **run.get("post_overrides", {})}


@pytest.mark.parametrize("benchmark_id", sorted(DECK_FILES))
def test_run_post_overrides_use_post_keys_and_contract_values(
    benchmark_id: int, decks: dict[int, dict[str, Any]]
) -> None:
    deck = decks[benchmark_id]
    assert set(deck["post"]) == POST_KEYS
    run_ids = [run["run_id"] for run in deck["runs"]]
    assert len(run_ids) == len(set(run_ids))
    for run in deck["runs"]:
        overrides = run.get("post_overrides")
        if overrides is None:
            continue
        assert overrides and set(overrides) <= POST_KEYS, run["run_id"]
        assert all(deck["post"][key] != value for key, value in overrides.items()), (
            f"{run['run_id']}: an override must differ from the deck post value"
        )
        post = _effective_post(deck, run)
        assert post["sar_averaging"] in (None, "ieee_1528_1g", "ieee_1528_10g")
        assert post["emc_limit_mask"] in (None, "cispr32_class_a", "cispr32_class_b", "fcc_part15_class_b")
    with_overrides = {run["run_id"] for run in deck["runs"] if "post_overrides" in run}
    assert with_overrides == {
        5: {"openems_sar_900mhz_10g"},
        6: {
            "openems_emission_cispr32_class_a", "openems_emission_fcc_part15_class_b",
            "emerge_emission_cispr32_class_a", "emerge_emission_fcc_part15_class_b",
        },
    }.get(benchmark_id, set())


def test_sar_deck_defines_one_run_per_averaging_mass(decks: dict[int, dict[str, Any]]) -> None:
    """Finding 30: a blocking 10 g criterion needs a run whose post settings give 10 g."""
    deck = decks[5]
    mass_runs = {
        _effective_post(deck, run)["sar_averaging"]: run for run in deck["runs"]
    }
    assert set(mass_runs) == {"ieee_1528_1g", "ieee_1528_10g"} and len(deck["runs"]) == 2
    one, ten = mass_runs["ieee_1528_1g"], mass_runs["ieee_1528_10g"]
    assert (one["run_id"], ten["run_id"]) == ("openems_sar_900mhz", "openems_sar_900mhz_10g")
    # The 10 g pass differs from the 1 g run only in its id, purpose and post override.
    strip = lambda run: {k: v for k, v in run.items() if k not in ("run_id", "purpose", "post_overrides")}  # noqa: E731
    assert strip(one) == strip(ten)
    quantities = {q["id"]: q for q in deck["measured_quantities"]}
    for qid, run, mass in (("sar_1g_w_kg_per_w", one, 1), ("sar_10g_w_kg_per_w", ten, 10)):
        method = quantities[qid]["method"]
        assert re.search(rf"\brun {run['run_id']} \(", method), qid
        assert f"mass_g={mass})" in method
        assert quantities[qid]["result_query"] == "sar"
    blocking = {c["quantity_id"] for c in deck["pass_criteria"] if c["blocking"]}
    assert {"sar_1g_w_kg_per_w", "sar_10g_w_kg_per_w"} <= blocking
    assert "run openems_sar_900mhz " in quantities["material_compiler_fit_error"]["method"]


def test_emc_deck_defines_one_emission_run_per_solver_and_mask(decks: dict[int, dict[str, Any]]) -> None:
    """Finding 31: the limit-line criteria name three masks; an emc payload holds one."""
    deck = decks[6]
    masks = {"cispr32_class_a", "cispr32_class_b", "fcc_part15_class_b"}
    emission = [run for run in deck["runs"] if "_emission" in run["run_id"]]
    seen = {(run["engine"], _effective_post(deck, run)["emc_limit_mask"]): run["run_id"] for run in emission}
    assert len(seen) == len(emission) == 6
    assert set(seen) == {(engine, mask) for engine in ("openems", "emerge") for mask in masks}
    strip = lambda run: {k: v for k, v in run.items() if k not in ("run_id", "purpose", "post_overrides")}  # noqa: E731
    for engine in ("openems", "emerge"):
        base = next(run for run in emission if run["run_id"] == f"{engine}_emission")
        for run in emission:
            if run["engine"] == engine:
                assert strip(run) == strip(base)
    quantities = {q["id"]: q for q in deck["measured_quantities"]}
    for qid in ("emission_limit_line_max_err_db", "emission_margin_calc_max_err_db"):
        method = quantities[qid]["method"]
        for run_id in seen.values():
            assert re.search(rf"\b{run_id}\b", method), (qid, run_id)
        for mask in masks:
            assert mask in method
    assert masks <= set(deck["limit_tables"])


def test_enclosure_spot_quantity_describes_the_nine_reference_frequencies(
    decks: dict[int, dict[str, Any]]
) -> None:
    deck = decks[6]
    freqs = _ref(deck, "ref_se_spot_table_info")["inputs"]["freqs_hz"]
    assert len(freqs) == 9
    quantity = next(q for q in deck["measured_quantities"] if q["id"] == "se_spot_frequencies_db")
    mhz = [int(round(f / 1e6)) for f in freqs]
    listed = [int(n) for n in re.findall(r"\d+", quantity["description"].split("MHz")[0])]
    assert listed == mhz
    assert [float(x) for x in re.findall(r"(\d+e6)", quantity["method"])] == freqs


def test_cylinders_follow_the_cd017_base_face_convention(decks: dict[int, dict[str, Any]]) -> None:
    """Finding 29: a deck cylinder is stored exactly as the contract reads it."""
    found = 0
    for deck in decks.values():
        for node in deck["geometry"]:
            if node.get("primitive_type") == "cylinder":
                found += 1
                prm = node["params"]
                # Every deck cylinder is one dipole arm, centred on the origin before its transform.
                assert prm["center_z_m"] == -prm["height_m"] / 2, node["name"]
    assert found == 4
    text = DECKS_DOC.read_text(encoding="utf-8")
    assert "geometric centre of the solid" not in text
    assert "base face" in text and "CD-017" in text


def test_cispr_edition_and_table_numbers_agree_across_documents(decks: dict[int, dict[str, Any]]) -> None:
    """Finding 35: one edition everywhere; Class A is Tables A.2-A.3, Class B is A.4-A.5."""
    tables = decks[6]["limit_tables"]
    assert tables["cispr32_class_a"]["source"] == "CISPR 32:2015 (EN 55032:2015) Annex A, Tables A.2-A.3"
    assert tables["cispr32_class_b"]["source"] == "CISPR 32:2015 (EN 55032:2015) Annex A, Tables A.4-A.5"
    readme = README_DOC.read_text(encoding="utf-8")
    assert "CISPR 32:2015" in readme
    assert "2015 edition with Amendment 1:2019" not in readme
    register = REGISTER_DOC.read_text(encoding="utf-8")
    assert "CISPR 32:2015 (EN 55032:2015), Annex A, Tables A.2\u2013A.3" in register
    assert "CISPR 32:2015, Annex A, Tables A.4\u2013A.5" in register
