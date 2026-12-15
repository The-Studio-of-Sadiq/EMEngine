# benchmarks — Stage 4 Physics Parity Gate

## Overview

Six numerical benchmarks that decide whether an implementation is physically trustworthy. Stage 4 is complete only when every benchmark passes on the target platforms.

## Interface

| # | Benchmark | Solver(s) | Pass criteria |
| --- | --- | --- | --- |
| 1 | Half-wave wire dipole | `nec2c` | Resonant `Z_in ≈ 73 + j42.5 Ω` within ±3%; symmetric doughnut pattern |
| 2 | WR-90 rectangular waveguide | `emerge` | TE10 cutoff within ±0.5% of 6.557 GHz; passband `|S21| > -0.1 dB` |
| 3 | 2.4 GHz inset-fed microstrip patch | `openems` vs `emerge` | Resonant f0 within ±1.5%; peak gain within ±0.5 dB |
| 4 | 50 Ω microstrip and coupled-line filter (KiCad/GDSII) | `openems` and `emerge` | Clean 2.5D layer import; `|S11| < -15 dB` on the 50 Ω line; filter passband parity within ±2% |
| 5 | IEEE 1528 flat-phantom dipole SAR | `openems` | Material Compiler active; 1g and 10g peak spatial-average SAR within ±10% of reference |
| 6 | Slotted metallic enclosure EMC/EMI | `openems` and `emerge` | Cavity resonance shielding-effectiveness dip within ±2 dB of analytical slot model; CISPR 32 / FCC Part 15 limit-line margin accurate |

## Reference Policy

Numeric references are fixed in `plan/design/benchmark-reference-register.md`. The policy:

- **Analytical first:** patch f0 from Balanis ch. 14; microstrip/filter geometry from Hammerstad-Jensen and Pozar; enclosure shielding from Robinson et al. (1998).
- **Published data second:** patch peak gain uses a published measurement for the same deck; if none exists, a recorded commercial solver run is the fallback.
- **Regulatory limits are normative:** CISPR 32:2015 (EN 55032:2015) and FCC 47 CFR Part 15 Subpart B supply the limit lines directly. The CISPR values in the register are not yet confirmed against the standard, and whether Amendment 1:2019 changes them has not been checked `[⚠️ UNVERIFIED]`.
- **Parity is not truth:** openEMS-vs-EMerge agreement is a cross-check. Using it as the only anchor requires human sign-off and a recorded Gate 4 limitation.

A benchmark cannot pass without a reference row that names its method, source, deck hash, and derived value.

The executable definition of each benchmark is its deck in `benchmarks/decks/` (`01_dipole.json` … `06_slotted_enclosure.json`). Deck format, hash rule, and current hashes: `plan/design/benchmark-decks.md`. The deck states how each pass criterion above is measured; where a criterion is qualitative ("symmetric doughnut pattern", "clean import", "margin accurate") the deck defines the check. The table above is frozen: a deck may not loosen it.

## Convergence Rule

From `plan/design/execution-plan.md` §10:

- Every run has three mesh levels in the deck: `base`, `finer_1`, `finer_2`. Each level is finer than the one before it. `finer_1` and `finer_2` are the "two successively finer meshes".
- A benchmark quantity is converged when its change from `finer_1` to `finer_2` is no more than half of its tolerance:

| Quantity | Tolerance | Maximum change `finer_1` → `finer_2` | Basis |
| --- | --- | --- | --- |
| Impedance (benchmark 1), per component | ±3% | 1.5% | explicit in §10 |
| Resonant f0 (benchmark 3) | ±1.5% | 0.75% | explicit in §10 |
| Peak gain (benchmark 3) | ±0.5 dB | 0.25 dB | explicit in §10 |
| SAR, 1 g and 10 g (benchmark 5) | ±10% | 5% | explicit in §10 |
| TE10 cutoff (benchmark 2) | ±0.5% | 0.25% | derived: half of tolerance |
| Passband `|S21|` (benchmark 2) | 0.1 dB threshold | 0.05 dB | derived: half of tolerance |
| Filter 3 dB passband edges (benchmark 4) | ±2% | 1% | derived: half of tolerance |
| Shielding-effectiveness dip (benchmark 6) | ±2 dB | 1 dB | derived: half of tolerance |

- The value compared with the pass criterion is the `finer_2` result. `base` is recorded to show the trend.
- A quantity that is not converged fails the benchmark for that solver/platform pair. It is a failure, not a warning.
- Threshold-only checks (`|S11| < -15 dB`, the dipole pattern checks, the limit-line checks) are evaluated on `finer_2` and have no convergence limit.

## Tolerance Rationale

A tolerance has to be wider than the error of the reference and of a converged discretisation, and narrow enough that a wrong setup (wrong material, port, unit, or normalisation) fails. Half of each tolerance is reserved for discretisation error by the convergence rule; the other half is left for model differences between the solver and the reference.

| # | Tolerance | Why this width |
| --- | --- | --- |
| 1 | ±3% per impedance component | The reference is the induced-EMF value for an infinitely thin `λ/2` wire. 3% (2.2 Ω and 1.3 Ω) separates the half-wave value from a wrong length, feed position, or normalisation. A converged finite-radius solution may differ by more than 3% in resistance (register, Benchmark 1; CD-028 is open). |
| 2 | ±0.5% cutoff; `|S21| > -0.1 dB` | The cutoff `c0/(2a)` is exact for a PEC guide, so the window only has to cover discretisation of the width `a` and the phase extraction. A lossless, matched guide transmits everything; 0.1 dB (2.3% of the power) bounds numerical loss and port mismatch. |
| 3 | ±1.5% f0; ±0.5 dB gain | The transmission-line model is typically within 1–2% of full-wave f0, and FDTD and FEM results for the same patch differ by a similar amount through meshing of the substrate and edges; a 1.5% window (36 MHz at 2.4 GHz, about the antenna's impedance bandwidth) still catches a wrong permittivity or length. 0.5 dB (12% in power) allows for differences in the near-field to far-field transform, absorbing boundary, and loss treatment between two solvers on a finite ground plane. Gain has parity only (register, Benchmark 3). |
| 4 | `|S11| < -15 dB`; ±2% passband edges | −15 dB is a reflection coefficient of 0.178 (VSWR 1.43, 3.2% of the power reflected): a line whose impedance is between about 42 Ω and 60 Ω passes at any length (worst case `|S11| = |Z² − Z0²|/(Z² + Z0²)`), so the check catches a wrong width, substrate, or port reference impedance and is insensitive to mesh detail. The filter edges are compared between two solvers and with an ideal-network design value that ignores dispersion, loss, and unequal even/odd-mode velocities; 2% (about 48 MHz) is one fifth of the 240 MHz passband. |
| 5 | ±10% SAR | Peak spatial-average SAR depends on the field squared, on the averaging-volume algorithm, and on the feed model; ±10% (about 5% in field) allows for those differences while still catching a wrong conductivity, density, distance, or power normalisation. The targets themselves are not yet confirmed against the standard (register, Benchmark 5). |
| 6 | ±2 dB shielding-effectiveness dip | Shielding effectiveness is a ratio of two fields on a dB scale, and the reference is a single-mode circuit model; 2 dB (about 26% in field) is small compared with the depth of the resonance. At the resonance minimum the value is very sensitive to loss and frequency resolution, so this may be tighter than the model supports (register, Benchmark 6; CD-029 is open). |

The master plan and the execution plan state the tolerances without a rationale; the rationales above were written at `1R-12` and are for the Physics lead to confirm. They explain the frozen numbers; they do not change them. Where a rationale says a tolerance may be unattainable, the decision belongs to the human sign-off in the reference register, not to the benchmark runner.

## Invariants

- Each benchmark pins solver version, mesh settings, and reference data.
- A benchmark is pass/fail; partial passes are not averaged into a score.
- Cross-solver benchmarks report both runs and the delta, not a single merged number.
- Reference values come from published/analytical sources or validated commercial runs recorded in `docs/`.
- A benchmark failure blocks Stage 4 sign-off for that solver/platform pair.

## Side Effects

- Writes run artifacts and a results matrix under a scratch or CI output directory.
- Long-running; may use significant RAM/GPU.

## Verification

- Run: `emengine benchmark all`.
- Report: matrix of benchmark × solver × platform with measured values and pass/fail.
- Regression: compare against the previous matrix; any tolerance regression is a failure.
