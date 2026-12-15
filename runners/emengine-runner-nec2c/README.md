# emengine-runner-nec2c — Wire MoM Runner

## Overview

Wraps a CI-compiled static `nec2c` (NEC-2, public domain) for frequency-domain wire Method of Moments: dipoles, Yagis, loops, and wire arrays.

## Interface

- CLI: `emengine-runner-nec2c --run-dir <dir> --events-file <dir>/progress.jsonl`.
- Reads `run_spec.json` with `driven_frequency`, `wire_segment` geometry only, `voltage_gap_wire` or `plane_wave` ports, and PEC/finite-conductivity wires.
- Emits impedance, gain, and radiation-pattern artifacts.

## Invariants

- Rejects non-wire geometry, dielectric substrates, and buried wires with `UNSUPPORTED_FEATURE` before launch.
- Segment count and radius warnings are emitted when the model exceeds NEC-2 validity guidance.
- Never imports `emengine.*`; the binary is static and self-contained.
- Ground/ Sommerfeld-Norton settings come only from `run_spec.json`, never host defaults.

## Side Effects

- Writes NEC input/output decks and pattern data under the run directory.
- CPU-bound; no GPU or network access.

## Verification

- Run: `pytest tests/nec2c`.
- Golden check: half-wave dipole `Z_in ≈ 73 + j42.5 Ω` within ±3% with a symmetric doughnut pattern.
- Rejection test: a microstrip project returns `UNSUPPORTED_FEATURE`.
