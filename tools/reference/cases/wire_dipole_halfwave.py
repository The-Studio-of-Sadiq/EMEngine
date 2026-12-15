"""Reference case ``wire_dipole_halfwave``: benchmark deck 01 solved by nec2c.

This module is the worked example for the other reference cases. It shows the
whole path: deck -> solver input -> solver subprocess -> parsed raw output ->
contract payloads -> measured quantities -> run record.

Physics of the set-up
---------------------
- Geometry: the deck's single ``wire_segment`` becomes one NEC-2 ``GW`` card
  (straight wire, equal-length segments, the deck's radius). Free space
  (``GE 0``, no ground card).
- Mesh: segment count ``N = max(min_segments_per_wire, ceil(segments_per_wavelength
  * L / lambda))`` with ``lambda = c0 / f`` from the deck constants, made odd so
  that one segment is centred on the feed point.
- Port: the deck's ``voltage_gap_wire`` becomes an applied-field voltage source
  (``EX 0``) on the segment that contains the port location; amplitude and phase
  come from the port's ``voltage_v`` and ``phase_deg``.
- Sweep: the deck run's ``f_start_hz``/``f_stop_hz``/``f_points`` become one
  ``FR`` card (linear stepping, MHz).
- Far field: one ``RP`` card, free-space far field, power gain. The deck does not
  define the angular grid (see ``PATTERN_GRID_FALLBACK``).

Quantities extracted
--------------------
- ``Z_in`` is the feed-segment impedance nec2c prints under ``ANTENNA INPUT
  PARAMETERS`` (5 significant digits). ``S11 = (Z_in - z0) / (Z_in + z0)`` with
  ``z0`` = the port's ``z0_target_ohm``. The deck's ``zin_*`` quantities are then
  computed back from the stored S11 exactly as the deck method says.
- Gain is NEC power gain (relative to the power accepted at the feed, so it does
  not include mismatch to ``z0``; the same definition as the IEEE gain the patch
  reference units store): ``G = 2*pi*(|E_theta|^2 + |E_phi|^2) / (eta0 * P_in)``,
  from the far-field magnitudes (peak volts, normalised to 1 m) and the ``INPUT
  POWER`` nec2c prints, both with 5 significant digits. nec2c also prints the
  same gain in dB, but only with 2 decimals; that table is used as a cross-check
  (they must agree within ``GAIN_CROSS_CHECK_DB``).
- Deck 01 words ``peak_gain_dbi`` as "realized gain". The realized gain (relative
  to the power available from a ``z0`` source) is ``G * (1 - |S11|^2)``; its peak
  is recorded per mesh level under ``far_field`` and is not what the payload
  carries.
- nec2c prints ``-999.99`` dB instead of a gain whose linear value is below
  ``1e-20`` (the wire axis, where the field of a z-directed wire vanishes). That
  number is a print marker, not a gain, and is not stored. Such a sample carries
  ``GAIN_FLOOR_UPPER_BOUND_DBI = -200`` dBi, the largest gain the print rule
  allows there, so the stored value is an upper bound of the gain and
  ``pattern_null_depth_db`` is a lower bound of the null depth. The run record
  says so in ``mesh_levels.<level>.measured_quantity_bounds``.
"""

from __future__ import annotations

import math
import re
from typing import Any, Final, Mapping, Optional, Sequence

CASE_ID: Final[str] = "wire_dipole_halfwave"
ENGINE: Final[str] = "nec2c"
DECK_FILE: Final[str] = "01_dipole.json"

# Pinned runtime (installed 2026-12-14; see tools/reference/README.md).
NEC2C_EXE: Final[str] = "runtimes/nec2c/bin/nec2c.exe"
NEC2C_EXE_SHA256: Final[str] = "1693137806b25a17a2bf38e6d238a43d6feb2b36571633fede1ff30d13759858"
NEC2C_SOURCE_TARBALL: Final[str] = "nec2c_1.3.1.orig.tar.bz2"
NEC2C_SOURCE_TARBALL_SHA256: Final[str] = "271bd2ea6037f896912139a66e3abb75981c72315bab5221fcf384a1736d0337"
NEC2C_HEADER: Final[str] = "runtimes/nec2c/nec2c-1.3.1/nec2c.h"
DOWNLOADS_DIR: Final[str] = "runtimes/_downloads"  # kept download archives

DEFAULT_LEVELS: Final[tuple[str, ...]] = ("base", "finer_1", "finer_2")
SOLVE_TIMEOUT_S: Final[float] = 300.0

# FALLBACK, not from the deck: deck 01 asks for a 3D pattern
# (post.nf2ff_3d_pattern) and its criteria need theta = 0, pi/2, pi and the full
# phi circle, but it does not define the angular sampling. 1 degree in theta is
# the coarsest step that can resolve the deck's "peak within 1 deg" criterion;
# phi uses 5 degrees and includes both 0 and 360 degrees, as the contract
# fixture does. Reported as an open issue of task 1R-08.
PATTERN_GRID_FALLBACK: Final[Mapping[str, float]] = {
    "theta_start_deg": 0.0, "theta_step_deg": 1.0, "theta_count": 181,
    "phi_start_deg": 0.0, "phi_step_deg": 5.0, "phi_count": 73,
}

# nec2c prints -999.99 dB for any gain whose linear value is below 1e-20
# (function db10 in misc.c). -999.99 is a print marker, not a gain: it is only
# used to recognise such rows. A sample below the floor is stored as the largest
# gain that rule allows, 10*log10(1e-20) = -200 dBi (an upper bound of the gain).
NEC_GAIN_PRINT_MARKER_DB: Final[float] = -999.99
NEC_GAIN_FLOOR_LINEAR: Final[float] = 1.0e-20
GAIN_FLOOR_UPPER_BOUND_DBI: Final[float] = 10.0 * math.log10(NEC_GAIN_FLOOR_LINEAR)
# The derived gain must reproduce the 2-decimal dB table nec2c prints: 0.005 dB
# print rounding plus the rounding of the 5-digit field and power values.
GAIN_CROSS_CHECK_DB: Final[float] = 0.01

_FLOAT: Final[str] = r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?"


# --------------------------------------------------------------------------
# Deck -> NEC-2 card deck
# --------------------------------------------------------------------------


def segment_count(mesh_settings: Mapping[str, Any], wire_length_m: float, wavelength_m: float) -> int:
    """Segments on the wire for one deck mesh level (odd, so a segment is centred on the feed)."""
    by_density = math.ceil(float(mesh_settings["segments_per_wavelength"]) * wire_length_m / wavelength_m - 1e-9)
    count = max(int(mesh_settings["min_segments_per_wire"]), by_density)
    return count if count % 2 == 1 else count + 1


def feed_segment(wire: Mapping[str, float], port_point: Sequence[float], count: int) -> int:
    """1-based index of the segment that contains ``port_point``; it must be that segment's centre."""
    start = (wire["start_x_m"], wire["start_y_m"], wire["start_z_m"])
    end = (wire["end_x_m"], wire["end_y_m"], wire["end_z_m"])
    axis = [e - s for s, e in zip(start, end)]
    length_sq = sum(c * c for c in axis)
    fraction = sum((p - s) * a for p, s, a in zip(port_point, start, axis)) / length_sq
    off_axis = math.sqrt(sum((s + fraction * a - p) ** 2 for p, s, a in zip(port_point, start, axis)))
    if not (0.0 < fraction < 1.0) or off_axis > 1e-9:
        raise ValueError(f"port location {list(port_point)} is not on the wire")
    index = int(math.floor(fraction * count)) + 1
    if abs((index - 0.5) / count - fraction) > 1e-9:
        raise ValueError(
            f"port location is not the centre of a segment for {count} segments (fraction {fraction})"
        )
    return index


def build_nec_deck(
    *,
    comment: str,
    wire: Mapping[str, float],
    count: int,
    feed_index: int,
    voltage: complex,
    f_start_hz: float,
    f_stop_hz: float,
    f_points: int,
    grid: Mapping[str, float],
) -> str:
    """Return the NEC-2 card deck (free-format cards) for one mesh level.

    Cards: ``CM``/``CE`` comment, ``GW`` wire (tag 1), ``GE 0`` free space,
    ``EX 0`` voltage source on segment ``feed_index`` of tag 1, ``FR 0`` linear
    sweep in MHz, ``RP 0`` far field with ``XNDA = 1001`` (vertical/horizontal/
    total gain columns, no normalisation, power gain, average power gain
    computed), ``EN``.
    """
    def num(value: float) -> str:
        return format(float(value), ".15g")

    step_mhz = 0.0 if f_points == 1 else (f_stop_hz - f_start_hz) / (f_points - 1) / 1.0e6
    cards = [
        f"CM {comment}",
        "CE",
        "GW 1 {n} {x1} {y1} {z1} {x2} {y2} {z2} {r}".format(
            n=count,
            x1=num(wire["start_x_m"]), y1=num(wire["start_y_m"]), z1=num(wire["start_z_m"]),
            x2=num(wire["end_x_m"]), y2=num(wire["end_y_m"]), z2=num(wire["end_z_m"]),
            r=num(wire["radius_m"]),
        ),
        "GE 0",
        f"EX 0 1 {feed_index} 0 {num(voltage.real)} {num(voltage.imag)}",
        f"FR 0 {f_points} 0 0 {num(f_start_hz / 1.0e6)} {num(step_mhz)}",
        "RP 0 {nth} {nph} 1001 {th0} {ph0} {dth} {dph}".format(
            nth=int(grid["theta_count"]), nph=int(grid["phi_count"]),
            th0=num(grid["theta_start_deg"]), ph0=num(grid["phi_start_deg"]),
            dth=num(grid["theta_step_deg"]), dph=num(grid["phi_step_deg"]),
        ),
        "EN",
    ]
    return "\n".join(cards) + "\n"


# --------------------------------------------------------------------------
# nec2c output -> numbers
# --------------------------------------------------------------------------


def _one(pattern: str, text: str, what: str) -> re.Match[str]:
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"nec2c output: {what} not found")
    return match


def parse_nec_output(text: str, *, feed_tag: int, feed_index: int) -> dict[str, Any]:
    """Parse one nec2c output file into ``{"segments": int, "frequencies": [...]}``.

    Each frequency entry holds the numbers exactly as printed: ``frequency_mhz``
    and ``wavelength_m`` (5 digits), the feed row of ``ANTENNA INPUT PARAMETERS``
    (``voltage``, ``current``, ``impedance``, ``admittance`` as complex, ``power_w``),
    the ``POWER BUDGET`` (``input_power_w``, ``radiated_power_w``,
    ``structure_loss_w``, ``network_loss_w``, ``efficiency_percent``), the
    radiation pattern ``rows`` as ``(theta_deg, phi_deg, total_gain_db,
    e_theta_v, e_phi_v)`` in print order, and ``average_power_gain`` with
    ``average_solid_angle_pi_sr``.
    """
    text = text.replace("\r\n", "\n")
    segments = int(_one(r"TOTAL SEGMENTS USED:\s*(\d+)", text, "segment total").group(1))
    blocks = re.split(r"-+ FREQUENCY -+\n", text)[1:]
    if not blocks:
        raise ValueError("nec2c output: no FREQUENCY block")
    frequencies: list[dict[str, Any]] = []
    for block in blocks:
        entry: dict[str, Any] = {
            "frequency_mhz": float(_one(rf"FREQUENCY\s*:\s*({_FLOAT})\s*MHz", block, "frequency").group(1)),
            "wavelength_m": float(_one(rf"WAVELENGTH\s*:\s*({_FLOAT})\s*Mtr", block, "wavelength").group(1)),
        }
        feed = _one(
            rf"ANTENNA INPUT PARAMETERS[^\n]*\n[^\n]*\n[^\n]*\n((?:\s*\d+\s+\d+(?:\s+{_FLOAT}){{9}}\s*\n)+)",
            block, "input parameter table",
        ).group(1)
        for line in feed.splitlines():
            tokens = line.split()
            if int(tokens[0]) == feed_tag and int(tokens[1]) == feed_index:
                values = [float(token) for token in tokens[2:]]
                entry.update({
                    "voltage": complex(values[0], values[1]),
                    "current": complex(values[2], values[3]),
                    "impedance": complex(values[4], values[5]),
                    "admittance": complex(values[6], values[7]),
                    "power_w": values[8],
                })
                break
        else:
            raise ValueError(f"nec2c output: no input parameter row for tag {feed_tag} segment {feed_index}")
        for key, label in (
            ("input_power_w", "INPUT POWER"), ("radiated_power_w", "RADIATED POWER"),
            ("structure_loss_w", "STRUCTURE LOSS"), ("network_loss_w", "NETWORK LOSS"),
        ):
            entry[key] = float(_one(rf"{label}\s*=\s*({_FLOAT})\s*Watts", block, label).group(1))
        entry["efficiency_percent"] = float(
            _one(rf"EFFICIENCY\s*=\s*({_FLOAT})\s*Percent", block, "efficiency").group(1)
        )
        pattern = _one(r"RADIATION PATTERNS[^\n]*\n(?:[^\n]*\n){4}((?:[^\n]*\S[^\n]*\n)+)", block,
                       "radiation pattern table").group(1)
        rows: list[tuple[float, float, float, float, float]] = []
        for line in pattern.splitlines():
            tokens = line.split()
            # theta phi vert horiz total axial tilt [sense] |Eth| arg(Eth) |Eph| arg(Eph)
            if len(tokens) not in (11, 12):
                raise ValueError(f"nec2c output: unexpected radiation pattern row {line!r}")
            rows.append((float(tokens[0]), float(tokens[1]), float(tokens[4]),
                         float(tokens[-4]), float(tokens[-2])))
        entry["rows"] = rows
        average = _one(
            rf"AVERAGE POWER GAIN:\s*({_FLOAT})\s*- SOLID ANGLE USED IN AVERAGING:\s*\(\s*({_FLOAT})\)\*PI",
            block, "average power gain",
        )
        entry["average_power_gain"] = float(average.group(1))
        entry["average_solid_angle_pi_sr"] = float(average.group(2))
        frequencies.append(entry)
    return {"segments": segments, "frequencies": frequencies}


def gain_grid(
    rows: Sequence[tuple[float, float, float, float, float]],
    *,
    grid: Mapping[str, float],
    input_power_w: float,
    eta0_ohm: float,
) -> tuple[list[float], list[float], list[list[float]], float, list[tuple[int, int]]]:
    """Turn pattern rows into ``(theta_rad, phi_rad, gain_dbi[theta][phi], max_table_difference_db, floor_samples)``.

    ``gain = 2*pi*(|E_theta|^2 + |E_phi|^2) / (eta0 * P_in)`` (far-field peak
    amplitude at 1 m, so ``U = |E|^2 / (2*eta0)`` and ``G = 4*pi*U / P_in``).
    The fourth item is the largest difference between this gain and the dB value
    nec2c printed for the same direction (samples at the print floor excluded).
    ``floor_samples`` lists the ``(theta index, phi index)`` whose linear gain is
    below nec2c's print floor; they carry ``GAIN_FLOOR_UPPER_BOUND_DBI``, an
    upper bound, because the printed field has too few digits to give a level.
    """
    n_theta, n_phi = int(grid["theta_count"]), int(grid["phi_count"])
    if len(rows) != n_theta * n_phi:
        raise ValueError(f"nec2c output: {len(rows)} pattern rows, expected {n_theta * n_phi}")
    theta_deg = [grid["theta_start_deg"] + i * grid["theta_step_deg"] for i in range(n_theta)]
    phi_deg = [grid["phi_start_deg"] + j * grid["phi_step_deg"] for j in range(n_phi)]
    gains = [[0.0] * n_phi for _ in range(n_theta)]
    floor_samples: list[tuple[int, int]] = []
    worst = 0.0
    for index, (theta, phi, printed_db, e_theta, e_phi) in enumerate(rows):
        j, i = divmod(index, n_theta)  # nec2c loops phi (outer) then theta (inner)
        if abs(theta - theta_deg[i]) > 0.005 or abs(phi - phi_deg[j]) > 0.005:
            raise ValueError(f"nec2c output: pattern row {index} is at ({theta}, {phi}), not on the requested grid")
        linear = 2.0 * math.pi * (e_theta**2 + e_phi**2) / (eta0_ohm * input_power_w)
        if linear < NEC_GAIN_FLOOR_LINEAR:
            gains[i][j] = GAIN_FLOOR_UPPER_BOUND_DBI
            floor_samples.append((i, j))
            if printed_db != NEC_GAIN_PRINT_MARKER_DB:
                raise ValueError(f"nec2c printed {printed_db} dB where the field is below its print floor")
        else:
            gains[i][j] = 10.0 * math.log10(linear)
            if printed_db == NEC_GAIN_PRINT_MARKER_DB:
                raise ValueError(f"nec2c printed its floor at ({theta}, {phi}) but the field gives {gains[i][j]} dB")
            worst = max(worst, abs(gains[i][j] - printed_db))
    return ([math.radians(v) for v in theta_deg], [math.radians(v) for v in phi_deg], gains, worst,
            sorted(floor_samples))


# --------------------------------------------------------------------------
# Payloads -> the deck's measured quantities
# --------------------------------------------------------------------------


def measure(sparam: Any, radiation: Any, *, freq_hz: float) -> dict[str, float]:
    """Compute the deck 01 ``measured_quantities`` from the stored payloads, following each ``method``.

    ``pattern_null_depth_db`` follows the deck method on the stored gains. Where
    the polar samples are floor samples (see ``gain_grid``) the result is a lower
    bound; ``quantity_bounds`` reports that.
    """
    index = sparam.freqs_hz.index(freq_hz)
    s11 = complex(sparam.s_re[index][0][0], sparam.s_im[index][0][0])
    z_in = sparam.z0_ohm[0] * (1.0 + s11) / (1.0 - s11)

    theta, gain = radiation.theta_rad, radiation.gain_dbi
    n_theta = len(theta)
    if any(abs(theta[i] + theta[n_theta - 1 - i] - math.pi) > 1e-9 for i in range(n_theta)):
        raise ValueError("theta grid is not symmetric about pi/2")
    interior = [i for i in range(n_theta) if 1e-9 < theta[i] < math.pi - 1e-9]
    phi_variation = max(max(gain[i]) - min(gain[i]) for i in interior)
    asymmetry = max(
        abs(a - b)
        for i in range(n_theta) if theta[i] <= math.pi / 2.0 + 1e-9
        for a, b in zip(gain[i], gain[n_theta - 1 - i])
    )
    mean = [sum(row) / len(row) for row in gain]
    if abs(theta[0]) > 1e-9 or abs(theta[-1] - math.pi) > 1e-9:
        raise ValueError("theta grid does not contain 0 and pi")
    null_depth = radiation.peak_gain_dbi - max(mean[0], mean[-1])
    # "theta maximizing mean_phi gain": if several samples tie exactly, the one
    # farthest from pi/2 is reported, so a tie can never make the result look better.
    peak_offset = max(
        abs(theta[i] - math.pi / 2.0) * 180.0 / math.pi for i in range(n_theta) if mean[i] == max(mean)
    )
    return {
        "zin_re_ohm": z_in.real,
        "zin_im_ohm": z_in.imag,
        "pattern_phi_variation_db": phi_variation,
        "pattern_theta_asymmetry_db": asymmetry,
        "pattern_null_depth_db": null_depth,
        "pattern_peak_theta_offset_deg": peak_offset,
        "peak_gain_dbi": radiation.peak_gain_dbi,
    }


def quantity_bounds(radiation: Any, floor_samples: Sequence[tuple[int, int]]) -> dict[str, str]:
    """Which measured quantities are bounds instead of values, given the floor samples of the pattern.

    ``pattern_null_depth_db`` is ``"lower_bound"`` when a polar sample (theta = 0
    or pi) is a floor sample: its stored gain is an upper bound, so the depth of
    the null is at least the reported number.
    """
    polar = {0, len(radiation.theta_rad) - 1}
    if any(i in polar for i, _ in floor_samples):
        return {"pattern_null_depth_db": "lower_bound"}
    return {}


def realized_gain_facts(sparam: Any, radiation: Any, *, freq_hz: float) -> dict[str, float]:
    """Peak realized gain at ``freq_hz`` from the stored payloads (information; not in the payload).

    ``realized = power gain * (1 - |S11|^2)`` with S11 referred to the port's
    ``z0_ohm``: the gain relative to the power available from a ``z0`` source.
    """
    index = sparam.freqs_hz.index(freq_hz)
    s11_sq = sparam.s_re[index][0][0] ** 2 + sparam.s_im[index][0][0] ** 2
    mismatch_loss_db = -10.0 * math.log10(1.0 - s11_sq)
    return {
        "mismatch_loss_db": mismatch_loss_db,
        "peak_power_gain_dbi": radiation.peak_gain_dbi,
        "peak_realized_gain_dbi": radiation.peak_gain_dbi - mismatch_loss_db,
        "s11_magnitude": math.sqrt(s11_sq),
    }


# --------------------------------------------------------------------------
# Deck -> problem set-up, raw solver output -> payloads
# --------------------------------------------------------------------------


def problem_setup(lib: Any, deck: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
    """Everything the case reads from the deck, checked; used by ``run_case`` and by the rebuild test."""
    if run["analysis_type"] != "driven_frequency":
        raise ValueError(f"unsupported analysis_type {run['analysis_type']!r}")
    if deck["boundaries"] or run["boundary_refs"]:
        raise ValueError("deck 01 is expected to be a free-space problem without boundaries")
    (geometry_name,) = run["geometry_refs"]
    (port_name,) = run["port_refs"]
    node = lib.deck_named(deck, "geometry", geometry_name)
    port = lib.deck_named(deck, "ports", port_name)
    material = lib.deck_named(deck, "materials", node["material"])
    if node["primitive_type"] != "wire_segment" or material["kind"] != "pec" or port["kind"] != "voltage_gap_wire":
        raise ValueError("deck 01 must be a PEC wire_segment with a voltage_gap_wire port")
    wire = node["params"]
    bbox = port["location"]["bbox_si"]
    phase = math.radians(float(port["phase_deg"]))
    f_start, f_stop, f_points = float(run["f_start_hz"]), float(run["f_stop_hz"]), int(run["f_points"])
    freqs_hz = [f_start if f_points == 1 else f_start + k * (f_stop - f_start) / (f_points - 1)
                for k in range(f_points)]
    freq_hz = float(deck["parameters"]["freq_hz"])  # frequency of the deck's measured quantities
    if freq_hz not in freqs_hz:
        raise ValueError("the deck's measurement frequency is not a point of the sweep")
    return {
        "geometry_name": geometry_name, "port_name": port_name, "node": node, "port": port, "wire": wire,
        "wire_length": math.dist(
            (wire["start_x_m"], wire["start_y_m"], wire["start_z_m"]),
            (wire["end_x_m"], wire["end_y_m"], wire["end_z_m"]),
        ),
        "port_point": [(lo + hi) / 2.0 for lo, hi in zip(bbox["min_m"], bbox["max_m"])],
        "voltage": complex(port["voltage_v"] * math.cos(phase), port["voltage_v"] * math.sin(phase)),
        "z0": float(port["z0_target_ohm"]),
        "f_start": f_start, "f_stop": f_stop, "f_points": f_points, "freqs_hz": freqs_hz, "freq_hz": freq_hz,
        "c0": float(deck["constants"]["c0_m_s"]), "eta0": float(deck["constants"]["eta0_ohm"]),
        "grid": PATTERN_GRID_FALLBACK,
    }


def level_geometry(setup: Mapping[str, Any], mesh_settings: Mapping[str, Any]) -> tuple[int, int]:
    """``(segment count, 1-based feed segment)`` of one deck mesh level."""
    count = segment_count(mesh_settings, setup["wire_length"], setup["c0"] / setup["freq_hz"])
    return count, feed_segment(setup["wire"], setup["port_point"], count)


def payloads_from_nec_output(
    lib: Any, out_text: str, *, setup: Mapping[str, Any], count: int, feed_index: int, level: str
) -> dict[str, Any]:
    """Build the contract payloads of one mesh level from the text of its nec2c output file.

    Pure function of ``raw/<level>/dipole.out`` and the deck: ``run_case`` writes
    what this returns, and ``tests/python/fixtures/test_reference.py`` calls it
    again on the stored raw file and compares the bytes. Returns ``sparam``,
    ``radiation`` (validated payload models), ``at_f`` (the parsed block of the
    measurement frequency), ``table_difference`` and ``floor_samples``.
    """
    freqs_hz, freq_hz, z0 = setup["freqs_hz"], setup["freq_hz"], setup["z0"]
    parsed = parse_nec_output(out_text, feed_tag=1, feed_index=feed_index)
    if parsed["segments"] != count or len(parsed["frequencies"]) != setup["f_points"]:
        raise RuntimeError(f"nec2c output for {level} does not match the request (segments or frequency count)")
    at_f = parsed["frequencies"][freqs_hz.index(freq_hz)]
    if abs(at_f["voltage"] - setup["voltage"]) > 1e-4 * abs(setup["voltage"]):
        raise RuntimeError("nec2c did not apply the deck's feed voltage")
    s11 = [(entry["impedance"] - z0) / (entry["impedance"] + z0) for entry in parsed["frequencies"]]
    sparam = lib.validate_payload("sparam", {
        "freqs_hz": freqs_hz, "n_ports": 1, "z0_ohm": [z0],
        "s_re": [[[value.real]] for value in s11], "s_im": [[[value.imag]] for value in s11],
    })
    theta_rad, phi_rad, gains, table_difference, floor_samples = gain_grid(
        at_f["rows"], grid=setup["grid"], input_power_w=at_f["input_power_w"], eta0_ohm=setup["eta0"])
    if table_difference > GAIN_CROSS_CHECK_DB:
        raise RuntimeError(
            f"derived gain differs from nec2c's printed gain table by {table_difference} dB (level {level})")
    radiation = lib.validate_payload("radiation", {
        "freq_hz": freq_hz, "theta_rad": theta_rad, "phi_rad": phi_rad, "gain_dbi": gains,
        "peak_gain_dbi": max(max(row) for row in gains),
        "efficiency": at_f["efficiency_percent"] / 100.0,
    })
    return {"sparam": sparam, "radiation": radiation, "at_f": at_f, "parsed": parsed,
            "table_difference": table_difference, "floor_samples": floor_samples}


def measure_stored(lib: Any, sparam: Any, radiation: Any, *, setup: Mapping[str, Any]) -> tuple[Any, Any, dict[str, float]]:
    """Measure on what a consumer reads back: the canonical (12-decimal) form of the payloads."""
    stored_sparam = lib.validate_payload("sparam", lib.serialize.loads(lib.serialize.canonical_bytes(sparam)))
    stored_radiation = lib.validate_payload(
        "radiation", lib.serialize.loads(lib.serialize.canonical_bytes(radiation)))
    freq = stored_sparam.freqs_hz[setup["freqs_hz"].index(setup["freq_hz"])]
    return stored_sparam, stored_radiation, measure(stored_sparam, stored_radiation, freq_hz=freq)


def touchstone_comments(*, solver_version: str, level: str, deck_file: str, deck_hash: str) -> list[str]:
    """Comment lines of ``outputs/sparam.s1p``."""
    return [
        f"EMEngine reference fixture {CASE_ID}: {solver_version}, mesh level {level}",
        f"deck {deck_file} deck_hash {deck_hash}",
        "S11 = (Zin - z0) / (Zin + z0), Zin = feed-segment impedance printed by nec2c",
    ]


# --------------------------------------------------------------------------
# The case
# --------------------------------------------------------------------------


def _compiled_constant(header_text: str, name: str) -> Optional[float]:
    match = re.search(rf"#define\s+{name}\s+({_FLOAT})", header_text)
    return float(match.group(1)) if match else None


def run_case(ctx: Any) -> None:
    """Run deck 01 with nec2c at the selected mesh levels and write the run directory."""
    lib = ctx.lib
    deck = ctx.deck
    run = ctx.deck_run()
    setup = problem_setup(lib, deck, run)
    geometry_name, port_name, node, port = (setup[key] for key in ("geometry_name", "port_name", "node", "port"))
    wire, wire_length, voltage, z0 = setup["wire"], setup["wire_length"], setup["voltage"], setup["z0"]
    f_start, f_stop, f_points = setup["f_start"], setup["f_stop"], setup["f_points"]
    freqs_hz, freq_hz, c0, grid = setup["freqs_hz"], setup["freq_hz"], setup["c0"], setup["grid"]

    # Runtime provenance: the binary must be the pinned build; the source archive
    # it was built from is compared with its pinned checksum when it is on disk.
    exe = ctx.repo_root / NEC2C_EXE
    exe_sha256 = lib.check_pinned_sha256(
        {"nec2c.exe": exe}, {"nec2c.exe": NEC2C_EXE_SHA256}, what=NEC2C_EXE)["nec2c.exe"]
    source_archive = lib.check_archive_sha256(
        ctx.repo_root / DOWNLOADS_DIR / NEC2C_SOURCE_TARBALL, NEC2C_SOURCE_TARBALL_SHA256,
        what="nec2c source archive")
    version_run = ctx.run_solver([exe, "-v"], cwd=ctx.work_dir, timeout_s=30.0)
    solver_version = (version_run.stdout + version_run.stderr).strip()
    if not solver_version:
        raise RuntimeError("nec2c -v printed nothing")
    header_path = ctx.repo_root / NEC2C_HEADER
    header_text = header_path.read_text(encoding="utf-8", errors="replace") if header_path.is_file() else ""
    nec_cvel = _compiled_constant(header_text, "CVEL")  # MHz * m; nec2c's speed of light
    nec_eta = _compiled_constant(header_text, "ETA")

    progress = ctx.progress(run["run_id"])
    level_entries = ctx.select_levels(run, DEFAULT_LEVELS)
    levels: dict[str, dict[str, Any]] = {}
    payloads: dict[str, tuple[Any, Any]] = {}
    geometry: dict[str, tuple[int, int]] = {}

    for step, level_entry in enumerate(level_entries):
        level = level_entry["level"]
        settings = level_entry["mesh_settings"]
        stage_span = 0.9 / len(level_entries)

        progress.stage("mesh", "started", message=f"Segmenting the wire for mesh level {level}",
                       progress=round(step * stage_span, 6))
        count, feed_index = level_geometry(setup, settings)
        declared = deck["parameters"].get(f"segment_count_{level}")
        if declared is not None and int(declared) != count:
            raise ValueError(f"mesh level {level}: {count} segments from mesh_settings, deck parameters say {declared}")
        geometry[level] = (count, feed_index)
        progress.metric("cell_count", count, unit="segments", step=step)
        progress.stage("mesh", "completed", message=f"{count} segments, feed on segment {feed_index}",
                       progress=round((step + 0.1) * stage_span, 6))

        raw_dir = ctx.run_dir / "raw" / level
        nec_path, out_path = raw_dir / "dipole.nec", raw_dir / "dipole.out"
        card_deck = build_nec_deck(
            comment=f"EMEngine reference {CASE_ID} deck_hash {ctx.deck_hash[:16]} mesh {level}",
            wire=wire, count=count, feed_index=feed_index, voltage=voltage,
            f_start_hz=f_start, f_stop_hz=f_stop, f_points=f_points, grid=grid,
        )
        nec_sha, nec_size = lib.write_text_lf(nec_path, card_deck, encoding="ascii")

        progress.stage("solve", "started", message=f"Running {solver_version} for mesh level {level}",
                       progress=round((step + 0.1) * stage_span, 6))
        solved = ctx.run_solver([exe, "-i", nec_path.name, "-o", out_path.name], cwd=raw_dir,
                                timeout_s=SOLVE_TIMEOUT_S)
        if not out_path.is_file():
            raise RuntimeError(f"nec2c wrote no output file for mesh level {level}")
        out_bytes = out_path.read_bytes()
        out_text = out_bytes.decode("ascii", errors="replace")
        if "ERROR" in out_text.upper():
            raise RuntimeError(f"nec2c reported an error for mesh level {level}; see {out_path}")
        progress.metric("wall_time_s", solved.wall_time_s, unit="s", step=step)
        if solved.peak_rss_mb is not None:
            progress.metric("ram_mb", solved.peak_rss_mb, unit="MB", step=step)
        progress.artifact("other", ctx.rel(nec_path), sha256=nec_sha, size_bytes=nec_size)
        progress.artifact("log", ctx.rel(out_path), sha256=lib.sha256_bytes(out_bytes), size_bytes=len(out_bytes))
        progress.stage("solve", "completed", message=f"nec2c exit code {solved.exit_code}",
                       progress=round((step + 0.8) * stage_span, 6))

        built = payloads_from_nec_output(lib, out_text, setup=setup, count=count, feed_index=feed_index, level=level)
        sparam, radiation, at_f, parsed = built["sparam"], built["radiation"], built["at_f"], built["parsed"]
        table_difference, floor_samples = built["table_difference"], built["floor_samples"]
        stored_sparam, stored_radiation, measured = measure_stored(lib, sparam, radiation, setup=setup)
        payloads[level] = (sparam, radiation)
        progress.metric("zin_re_ohm", measured["zin_re_ohm"], unit="ohm", step=step)
        progress.metric("zin_im_ohm", measured["zin_im_ohm"], unit="ohm", step=step)

        feed_power = 0.5 * (at_f["voltage"] * at_f["current"].conjugate()).real
        levels[level] = {
            "mesh_settings": settings,
            "mesh": {
                "segment_count": count,
                "segment_length_m": wire_length / count,
                "feed_segment": feed_index,
                "segments_reported_by_solver": parsed["segments"],
            },
            "command_line": solved.command_display,
            "exit_code": solved.exit_code,
            "wall_time_s": solved.wall_time_s,
            "peak_rss_mb": solved.peak_rss_mb,
            "peak_commit_mb": solved.peak_commit_mb,
            "measured_quantities": measured,
            "measured_quantity_bounds": quantity_bounds(stored_radiation, floor_samples),
            "far_field": {
                **realized_gain_facts(stored_sparam, stored_radiation,
                                      freq_hz=stored_sparam.freqs_hz[freqs_hz.index(freq_hz)]),
                "gain_floor_samples": len(floor_samples),
                "gain_floor_sample_theta_indices": sorted({i for i, _ in floor_samples}),
                "gain_floor_stored_value_dbi": GAIN_FLOOR_UPPER_BOUND_DBI,
            },
            "raw_files": [ctx.rel(nec_path), ctx.rel(out_path)],
            "solver_printed": {
                "frequency_mhz": at_f["frequency_mhz"],
                "wavelength_m": at_f["wavelength_m"],
                "zin_re_ohm": at_f["impedance"].real,
                "zin_im_ohm": at_f["impedance"].imag,
                "feed_current_re_a": at_f["current"].real,
                "feed_current_im_a": at_f["current"].imag,
                "input_power_w": at_f["input_power_w"],
                "radiated_power_w": at_f["radiated_power_w"],
                "structure_loss_w": at_f["structure_loss_w"],
                "efficiency_percent": at_f["efficiency_percent"],
                "average_power_gain": at_f["average_power_gain"],
                "average_solid_angle_pi_sr": at_f["average_solid_angle_pi_sr"],
            },
            "cross_checks": {
                "gain_vs_printed_table_max_db": table_difference,
                "gain_vs_printed_table_limit_db": GAIN_CROSS_CHECK_DB,
                "feed_power_from_v_i_w": feed_power,
                "feed_power_rel_diff_to_printed": abs(feed_power - at_f["input_power_w"]) / at_f["input_power_w"],
                "gain_samples_at_print_floor": len(floor_samples),
            },
        }

    reported = lib.REPORTED_LEVEL if lib.REPORTED_LEVEL in levels else level_entries[-1]["level"]
    progress.stage("postprocess", "started", message=f"Writing payloads of mesh level {reported}", progress=0.9)
    sparam, radiation = payloads[reported]
    out_dir = ctx.run_dir / "outputs"
    outputs: dict[str, str] = {}
    stored_sparam, digest, size = lib.write_payload(out_dir / "sparam.json", "sparam", sparam)
    outputs["sparam"] = ctx.rel(out_dir / "sparam.json")
    progress.artifact("sparam", outputs["sparam"], sha256=digest, size_bytes=size)
    _, digest, size = lib.write_payload(out_dir / "radiation.json", "radiation", radiation)
    outputs["radiation"] = ctx.rel(out_dir / "radiation.json")
    progress.artifact("radiation", outputs["radiation"], sha256=digest, size_bytes=size)
    digest, size = lib.write_touchstone(
        out_dir / "sparam.s1p", stored_sparam,
        comments=touchstone_comments(solver_version=solver_version, level=reported,
                                     deck_file=ctx.deck_file, deck_hash=ctx.deck_hash),
    )
    outputs["touchstone"] = ctx.rel(out_dir / "sparam.s1p")
    progress.artifact("touchstone", outputs["touchstone"], sha256=digest, size_bytes=size)

    # mesh.glb: the wire segmentation given to nec2c (equal segments of the GW card) as a line strip.
    count, feed_index = geometry[reported]
    start = (wire["start_x_m"], wire["start_y_m"], wire["start_z_m"])
    end = (wire["end_x_m"], wire["end_y_m"], wire["end_z_m"])
    nodes = [tuple(s + (e - s) * k / count for s, e in zip(start, end)) for k in range(count + 1)]
    digest, size = lib.write_glb(
        ctx.run_dir / "mesh.glb",
        [{
            "name": geometry_name,
            "mode": "lines",
            "positions": nodes,
            "indices": [index for k in range(count) for index in (k, k + 1)],
            "extras": {"kind": "wire_segments", "material": node["material"], "radius_m": wire["radius_m"],
                       "segment_count": count, "feed_segment": feed_index, "mesh_level": reported},
        }],
        extras={"case_id": CASE_ID, "provenance": "reference", "units": "m", "up_axis": "Z"},
    )
    outputs["mesh"] = "mesh.glb"
    progress.artifact("mesh", "mesh.glb", sha256=digest, size_bytes=size)
    progress.stage("postprocess", "completed", message="Payloads written", progress=1.0)

    totals = lib.run_totals(levels)
    progress.complete("completed", 0, totals["wall_time_s"], totals["peak_rss_mb"])

    wavelength_deck = c0 / freq_hz
    notes = [
        "Z_in is the feed-segment impedance printed by nec2c (5 significant digits); S11 is referenced to the "
        f"deck port z0_target_ohm = {z0} ohm; zin_re_ohm and zin_im_ohm are computed back from the stored S11.",
        "gain_dbi and peak_gain_dbi are NEC power gain (relative to the power accepted at the feed, no mismatch "
        "loss to z0; the same definition as the IEEE gain of the patch reference units), computed from the "
        "printed far-field magnitudes and input power with eta0 from the deck, and cross-checked against "
        "nec2c's printed 2-decimal gain table. Deck 01 words peak_gain_dbi as 'realized gain'; the peak realized "
        "gain (power gain times 1 - |S11|^2, z0 from the deck port) is recorded per level in "
        "mesh_levels.<level>.far_field and is not what the payload carries.",
        f"nec2c prints the marker {NEC_GAIN_PRINT_MARKER_DB} dB where the linear gain is below "
        f"{NEC_GAIN_FLOOR_LINEAR} (the wire axis, theta = 0 and pi). The marker is not stored: such a sample "
        f"carries {GAIN_FLOOR_UPPER_BOUND_DBI} dBi in gain_dbi, the largest gain that rule allows (an upper "
        "bound). pattern_null_depth_db is therefore a lower bound of the null depth, not a computed field "
        "level; see mesh_levels.<level>.measured_quantity_bounds and far_field.gain_floor_samples.",
        "The far-field angular grid is not defined by the deck; this case uses a fixed fallback grid "
        "(see details.pattern_grid).",
        "pattern_peak_theta_offset_deg: if several theta samples tie exactly for the maximum, the one farthest "
        "from pi/2 is reported.",
    ]
    if nec_cvel is not None:
        notes.append(
            f"nec2c computes the wavelength with its compiled constant CVEL = {nec_cvel} MHz*m instead of "
            f"c0 = {c0} m/s, so at the deck frequency the solver's wavelength is {nec_cvel * 1e6 / freq_hz:.9f} m "
            f"and the {wire_length} m wire is {wire_length * freq_hz / (nec_cvel * 1e6):.9f} wavelengths long "
            f"in the solver, against {wire_length / wavelength_deck:.9f} from the deck constants."
        )
    ctx.write_run_record(
        deck_run_id=run["run_id"],
        solver_version=solver_version,
        solver_version_source="stdout of 'nec2c.exe -v' at run time",
        runtime={
            "executable": lib.display_path(exe),
            "executable_sha256": exe_sha256,
            "executable_sha256_pinned": NEC2C_EXE_SHA256,
            "executable_sha256_matches_pinned": True,
            "source_tarball": NEC2C_SOURCE_TARBALL,
            "source_tarball_sha256_declared": NEC2C_SOURCE_TARBALL_SHA256,
            "source_tarball_sha256_verified_at_run_time": source_archive["verified_at_run_time"],
            "source_tarball_check": source_archive,
            "build": "static MinGW-w64 gcc build of the unmodified Debian upstream source plus "
                     "runtimes/nec2c/win_compat/sys/times.h",
            "compiled_constants": {"CVEL_mhz_m": nec_cvel, "ETA_ohm": nec_eta,
                                   "source": lib.display_path(header_path)},
        },
        levels=levels,
        reported_level=reported,
        outputs=outputs,
        notes=notes,
        dropped_raw=[],
        extra={
            "pattern_grid": {**dict(grid), "source": "fallback constant in the case module; not in the deck"},
            "port": {"name": port_name, "kind": port["kind"], "z0_ohm": z0,
                     "voltage_re_v": voltage.real, "voltage_im_v": voltage.imag},
            "wire": {"name": geometry_name, "length_m": wire_length, "radius_m": wire["radius_m"]},
            "sweep_hz": freqs_hz,
            "measurement_freq_hz": freq_hz,
            "nec_cards": "CM, CE, GW, GE 0, EX 0, FR 0, RP 0 (XNDA 1001), EN",
            "gain_definition": "NEC power gain = 4*pi*U / P_in (power accepted at the feed; no mismatch loss)",
            "gain_floor": {
                "nec2c_print_marker_db": NEC_GAIN_PRINT_MARKER_DB,
                "nec2c_floor_linear": NEC_GAIN_FLOOR_LINEAR,
                "stored_value_dbi": GAIN_FLOOR_UPPER_BOUND_DBI,
                "meaning": "upper bound of the gain of a sample nec2c prints at its marker",
            },
        },
    )
