# F-007 — Six-Benchmark Physics Gate

- **Status:** Draft
- **Owner:** Physics lead
- **Stage:** 4
- **Sources:** `docs/EMEngine_Master_Plan.docx` §8; `benchmarks/README.md`

## Problem

The release criterion is numerical agreement, but the current criteria name tolerances without decks, reference sources, or measurement methods. They cannot be evaluated consistently.

## Goals / Non-goals

- Six benchmarks with executable decks, explicit quantities, reference sources, and convergence rules.
- A results matrix by benchmark × solver × platform.
- Non-goal: replacing commercial validation for certification.

## Requirements

1. Each benchmark defines geometry, frequency, materials, mesh settings, feed/port, and solver version.
2. Each criterion states the measured quantity, the reference source, and the tolerance as a formula.
3. A mesh-convergence study is required before a pass: run two successively finer meshes; the measured quantity must change by no more than half of that benchmark's tolerance (f0 ≤ 0.75%, gain ≤ 0.25 dB, SAR ≤ 5%, impedance ≤ 1.5% per component).
4. RunMetadata records solver version and platform.
5. A results matrix records measured values and pass/fail; partial passes are not averaged.
6. Failure for one solver/platform pair blocks that pair, not the whole matrix.
7. The Material Compiler is active and logged for benchmark 5.

## Benchmarks

| # | Case | Solver | Quantity and tolerance |
| --- | --- | --- | --- |
| 1 | Half-wave wire dipole | nec2c | Resonant input impedance `73 + j42.5 Ω` within ±3% per component; symmetric doughnut pattern |
| 2 | WR-90 waveguide | emerge | TE10 cutoff 6.557 GHz ±0.5%; `\|S21\| > -0.1 dB` in passband |
| 3 | 2.4 GHz inset-fed patch | openems vs emerge | Resonant f0 ±1.5%; peak gain ±0.5 dB |
| 4 | 50 Ω microstrip + coupled-line filter | openems, emerge | `\|S11\| < -15 dB`; passband edges ±2% |
| 5 | IEEE 1528 flat phantom | openems | 1g and 10g peak spatial-average SAR ±10% of IEEE reference |
| 6 | Slotted enclosure EMC | openems, emerge | Resonance dip ±2 dB vs analytical slot model; CISPR 32 / FCC Part 15 margin reported |

## Contracts Touched

- `benchmarks/`
- `RunMetadata` (solver version)
- Platform matrix declaration

## Acceptance Criteria

- Harness runs all six and emits a machine-readable matrix.
- Each case documents its reference source and convergence result.
- All six pass on the declared matrix, or failures are explicitly accepted by the human with rationale.
- A regression against the prior matrix fails the release.

## Open Questions

- Authoritative references for benchmarks 3, 4, and 6.
- Declared platform matrix and GPU coverage.
