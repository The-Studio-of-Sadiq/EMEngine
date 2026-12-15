# Benchmark Reference Register

> **Status:** Policy approved — Q5 closed 2026-12-13. Values recorded at `1R-12` on 2026-12-14. Solver versions and the measured values of benchmarks 1 to 3 recorded at `1R-08` on 2026-12-14 (section "1R-08 Measured"). **Not signed:** the human sign-off in the last section is open.
> **Owner:** Physics lead
> **Applied at:** `1R-12` (with `1R-08a`)
> **Rule:** A reference must be independent of the solver under test. The solver's own output cannot be the sole reference.

## Purpose

Defines what each benchmark is compared against, so a pass or fail is adjudicable. This file records, for every deck in `benchmarks/decks/`, the deck hash, the reference value, the formula and inputs that produce it, the source, and how far the value was verified. Deck format and hash rule: `plan/design/benchmark-decks.md`.

## Principles

1. **Analytical first.** Closed-form or textbook models are the primary reference where they exist. They are reproducible, license-free, and independent of every solver.
2. **Published data second.** Peer-reviewed measured or simulated values may anchor quantities that analytical models approximate (notably patch gain).
3. **Commercial anchor only as a fallback.** A CST/HFSS/Feko run is acceptable for patch gain when no published measurement matches the deck, but the vendor, version, and deck hash must be recorded.
4. **Regulatory limits are normative, not "references".** CISPR 32 and FCC Part 15 define the limit lines directly.
5. **Parity is not truth.** openEMS-vs-EMerge agreement is a cross-check, not an absolute reference. Using it as the only acceptance anchor requires explicit human sign-off and a recorded Gate 4 limitation.

## Verification Legend

| Mark | Meaning |
| --- | --- |
| Computed | Value produced by code from the stated formula and the deck inputs. Each value was computed three times: by a one-off script of the delegated worker that wrote the decks (1R-08a), by a separate one-off NumPy/SciPy script (1R-12), and by `tests/python/benchmarks/test_decks.py` (standard library only), which recomputes it from the deck on every test run. The two one-off scripts are not in the repository; the test is the retained evidence. |
| Confirmed (primary) | Read at 1R-12 in a primary source that was fetched; URL given. |
| Secondary only | Read at 1R-12 in a fetched secondary source; the primary source was not readable. |
| `[⚠️ UNVERIFIED]` | Not confirmed against a primary source. What is missing is stated. Must be resolved or accepted by the human before Gate 4. |

Constants used: `c0 = 299792458 m/s` (exact), `eta0 = 376.730313412 Ω` (`mu0 = 1.25663706127e-6 H/m`). The kernel expression evaluator uses the CODATA 2018 `mu0` (CD-026); the difference is below `1e-9` relative and does not change any digit quoted here.

## Platform Matrix (Q3)

| Platform | CPU | GPU | Solvers in the benchmark gate | Solver versions |
| --- | --- | --- | --- | --- |
| Windows 11 | x86-64 | not used | `nec2c`, `emerge`, `openems` | Recorded at 1R-08: `nec2c` 1.3.1; EMerge 3.0.10 (gmsh 4.15.2, sparta-solver 0.3.9); openEMS 0.37.0 (CSXCAD 0.7.0) |
| Ubuntu 22.04 | x86-64 | not used | `nec2c`, `emerge`, `openems` | Not run at 1R-08 (only a Windows 11 host was available). Open. |
| macOS 14 | arm64 | not used | `nec2c`, `emerge`, `openems` | Not run at 1R-08. Open. |

- **CPU baseline:** every benchmark runs CPU-only on all three platforms. No GPU, core count, or instruction-set level is declared beyond what the pinned solver builds themselves require; that requirement is recorded together with the solver versions when the solvers first run (`1R-08`). Recorded at 1R-08: the runs used one host, Windows 11 (build 10.0.26300), Intel64 Family 6 Model 140 (4 cores, 8 logical CPUs), 15.8 GB RAM. The solver builds were not tried on another CPU, so no instruction-set requirement is established. `[⚠️ UNVERIFIED]`
- **Pairs:** a pair is one benchmark × solver × platform. Benchmarks 1–6 use the solvers listed in `benchmarks/README.md`, so the declared matrix is 9 benchmark-solver combinations (1 `nec2c`; 2 `emerge`; 3, 4, 6 `openems` and `emerge`; 5 `openems`) × 3 platforms = 27 pairs. `palace_local`/`palace_ssh` are not part of the benchmark gate.
- **Exclusions:** none declared. A pair can be excluded only by explicit human sign-off in `4-10`.

## GPU Disposition (Q8)

CPU-only is the minimum and the only declared configuration. GPU acceleration (EMerge AMD Vulkan / Apple Metal back ends) is optional and is not a release requirement. No GPU pair is in the matrix above. If a release enables a GPU back end, one benchmark case run on that back end must match the CPU result of the same deck, platform, and mesh level within that benchmark's tolerance, and the pair is added to this register (GPU model, driver, solver version) before it is advertised. Until such a row exists, GPU results carry no benchmark claim.

## `nec2c` Licence Finding (Q9, CD-011)

| Item | Finding at 1R-12 | Source read |
| --- | --- | --- |
| Upstream `nec2c` 1.3.1 `README` (Neoklis Kyriazis, 5B4AZ) | States that nec2c is Public Domain, same as the original FORTRAN source, and asks that software incorporating it stay public domain or use an open licence such as GPL or BSD. | `https://sources.debian.org/data/main/n/nec2c/1.3.1-3/README` (Debian's copy of the upstream source) |
| Debian `debian/copyright` for `nec2c` 1.3.1-3 | Upstream files (`Files: *`): labelled "Permissive" with the same public-domain statement. Packaging files (`Files: debian/*`): GPL-2+. | `https://sources.debian.org/data/main/n/nec2c/1.3.1-3/debian/copyright` |
| GitHub mirror `KJ7LNW/nec2c` `README` | Same public-domain sentence. | `https://raw.githubusercontent.com/KJ7LNW/nec2c/master/README` |
| `xnec2c` (GTK front end by the same author) | A different program, distributed under the GPL. It is not what `runtimes/nec2c/` ships. | Not read at 1R-12; reported by the research delegate from Debian's `xnec2c` copyright page. `[⚠️ UNVERIFIED]` |

- **Finding:** the upstream `nec2c` C sources state Public Domain. The GPL statements found apply to Debian's packaging files and to `xnec2c`, not to the upstream `nec2c` sources. This agrees with the master plan §4 table ("Public Domain").
- **Not confirmed:** the tarball on the author's own site was not fetched (only Debian's copy of it); the research delegate reported that the GitHub mirror also carries a GPL-3.0 `LICENSE` file, which could not be fetched (`[⚠️ UNVERIFIED]`).
- **Source tarball read at 1R-08:** the binary `runtimes/nec2c/bin/nec2c.exe` (SHA-256 `16931378…9858`) was built from Debian's upstream tarball `nec2c_1.3.1.orig.tar.bz2` (SHA-256 `271bd2ea…0337`, recomputed from the downloaded file at 1R-08; both checksums are written in full in `fixtures/reference/wire_dipole_halfwave/run.json` under `runtime`, and this file quotes no full checksum other than deck hashes). That tarball contains **both** a `README` whose section 7 "License" states that nec2c is Public Domain, same as the original FORTRAN source, **and** a `COPYING` file that is the text of the GNU General Public License, version 3 (674 lines, SHA-256 `8ceb4b9e…b903`). The `README` also says, in its author section, that the author's source code may be used "respecting the GPL license where applicable". No `.c` or `.h` file in the tarball names a licence (searched for "public domain", "General Public", and "GPL"). So the upstream tarball itself is not unambiguous: the finding above ("the GPL statements apply to Debian's packaging files and to `xnec2c`") does not explain the `COPYING` file. This is a fact for the human, not a legal reading; Q9 / CD-011 stay open.
- **Proposed disposition (for the Release lead and the human to accept, not a legal opinion):** build the static `nec2c` binary in CI from the upstream 1.3.1 source tarball only (no Debian packaging files, no `xnec2c` code), record the tarball SHA-256 at `1R-08`, and quote the upstream `README` licence sentence in `THIRD_PARTY_NOTICES.md` (`4-08a`). CD-011 and Q9 stay open until the human accepts this.

## Deck Hashes (from 1R-08a)

`deck_hash` is the SHA-256 of the canonical deck bytes without the `deck_hash` key (`plan/design/benchmark-decks.md`). Solver versions: every deck run still carries `solver_version: "pending 1R-08"`. That field is part of the hashed deck bytes (the hash excludes only the `deck_hash` key) and `tests/python/benchmarks/test_decks.py` pins the text, so the decks were not changed at 1R-08. The versions that ran are recorded in the platform matrix above, in section "1R-08 Measured", and in every `fixtures/reference/**/run.json` (`solver_version`).

| # | Deck | `case_id` | Solver(s) | `deck_hash` |
| --- | --- | --- | --- | --- |
| 1 | `benchmarks/decks/01_dipole.json` | `wire_dipole_halfwave` | `nec2c` | `a20999c28e785719cf6d9b6e181cd2ec119b9cb9d3b8f4a770590294346089e8` |
| 2 | `benchmarks/decks/02_wr90.json` | `rf3d_wr90_waveguide` | `emerge` | `94f04718adae903c865af676bf97af6655af46db6a184837973d621d1594f860` |
| 3 | `benchmarks/decks/03_patch.json` | `rf3d_patch_2g4` | `openems`, `emerge` | `04d5f3cfba7df0c749726c72616e352ec368f1ac4e8cbbb22e5b47c400394906` |
| 4 | `benchmarks/decks/04_microstrip.json` | `pcb_microstrip_50ohm` | `openems`, `emerge` | `3134ae3e4d9b0e80fdc971515a8cc2564b6cd909d56c11235748f1cd1167ba06` |
| 5 | `benchmarks/decks/05_sar.json` | `bio_sar_flat_phantom` | `openems` | `b86d7c8452d58cb21f4a9e6720593de4e1031ea072da49d474159f53e59d7a8c` |
| 6 | `benchmarks/decks/06_slotted_enclosure.json` | `emc_slotted_enclosure` | `openems`, `emerge` | `974208e27325cb0c862b9d591df626210b86943b5803ebdfa3df9cf005319e16` |

## Benchmark 1 — Half-Wave Wire Dipole

Deck: `f = 299792458 Hz` (`λ = 1 m`), wire along z from `-0.25 m` to `+0.25 m` (`L = 0.5 m = λ/2` exactly), radius `1e-6 m`, centre-fed (`voltage_gap_wire`), 21 / 41 / 81 segments (odd, so the feed segment is centred; segment length `λ/42`, `λ/82`, `λ/162`).

| Quantity | Formula and inputs | Value | Source | Verification |
| --- | --- | --- | --- | --- |
| `R_in` | `R = (eta0/4π)·Cin(2π)`, `Cin(x) = γ + ln x − Ci(x)` | `73.079010236 Ω` | Induced-EMF method, sinusoidal current, infinitely thin wire, `L = λ/2` (e.g. Balanis, *Antenna Theory*, 4th ed., ch. 8) | Computed. Textbook equation number not checked. |
| `X_in` | `X = (eta0/4π)·Si(2π)` | `42.515114677 Ω` | same | Computed |
| Peak directivity (information) | `D = eta0/(π·R)` | `1.64092` = `2.15088 dBi` | same | Computed |

- **Which model this is:** `73 + j42.5 Ω` is the induced-EMF input impedance of an infinitely thin dipole whose length is exactly half a wavelength, with an assumed sinusoidal current. It is not the impedance at resonance: resonance (`X = 0`) occurs at a shorter length (about `0.47–0.48 λ`, radius dependent) where `R` is lower. The deck therefore uses `L = λ/2` exactly, and the reference applies only to that length. For `L = λ/2` the induced-EMF reactance does not depend on the wire radius.
- **Risk (CD-028):** a converged thin-wire moment-method solution for a finite radius has a larger resistance than the induced-EMF value. An independent Hallén-equation estimate made at 1R-12 (pulse basis, point matching, 80 cells per arm; not nec2c) gave about `76.8 + j43.4 Ω` at radius `1e-6 λ`, `78.0 + j43.8 Ω` at `1e-5 λ`, and `80.2 + j44.6 Ω` at `1e-4 λ`. The frozen ±3 % window on `R` is `70.89–75.27 Ω`. nec2c may therefore fail the resistance criterion for a reason that is not a solver defect. The reactance of this estimate is not mesh-converged: a reviewer's independent Hallén solve at the 1R interim review (2026-12-14, same method, not rerun by the resolver) gave `76.83 + j43.44`, `76.87 + j43.77` and `76.90 + j43.96 Ω` at 160, 320 and 640 cells for radius `1e-6 λ`, so the quoted `X` is one point of a drifting sequence while `R` is stable to 0.1 Ω. The criterion is left as frozen; the decision is deferred to the Physics lead and the human (CD-028).
- **Pattern:** "symmetric doughnut" is checked by four deck-defined thresholds (φ variation ≤ 0.05 dB, mirror symmetry about `θ = π/2` ≤ 0.05 dB, nulls on the axis ≥ 30 dB below the peak, peak within 1° of `θ = π/2`); see `plan/design/benchmark-decks.md`.

## Benchmark 2 — WR-90 Rectangular Waveguide

Deck: vacuum-filled guide `a = 22.86 mm`, `b = 10.16 mm`, length `50 mm`, PEC walls, two TE10 waveports, 8.2–12.4 GHz in 43 points.

| Quantity | Formula and inputs | Value | Source | Verification |
| --- | --- | --- | --- | --- |
| TE10 cutoff | `fc10 = c0/(2a)`, `a = 0.02286 m` | `6557140376.2 Hz` (`6.557140 GHz`) | Rectangular-waveguide theory (e.g. Pozar, *Microwave Engineering*, 4th ed., ch. 3) | Computed |
| Next cutoffs (information) | `fc20 = c0/a`; `fc01 = c0/(2b)` | `13.114281 GHz`; `14.753566 GHz` | same | Computed |
| Electrical length at 8.2 GHz | `β·L`, `β = (2πf/c0)·sqrt(1 − (fc/f)²)`, `L = 0.05 m` | `5.159772 rad` | same | Computed |

- The frozen text quotes `6.557 GHz`; the criterion is applied to the computed value above (difference `0.002 %`). An air fill (`ε_r ≈ 1.0006`) would lower the cutoff by `0.03 %`; the deck uses vacuum.
- Measured cutoff: from the unwrapped phase of `S21` over the sweep (the contract's `sparam` payload is the only S-parameter result), `β(f) = −arg S21/L`, `fc = sqrt(f² − (β·c0/2π)²)`, median over the sweep. The branch is fixed by `β·L ∈ (π, 2π)` at 8.2 GHz.
- Passband `|S21| > −0.1 dB` is a threshold on the lossless guide, with no reference value.

## Benchmark 3 — 2.4 GHz Inset-Fed Patch

Deck: substrate `ε_r = 2.2`, `tan δ = 0.0009`, `h = 1.575 mm`, `100 × 100 mm` substrate and ground; patch `W = 49.38 mm`, `L = 41.33 mm`; inset depth `y0 = 14.49 mm`, notch width `1.00 mm` each side; feed line `4.86 mm` wide; zero-thickness PEC conductors. The substrate values are deck inputs, not a claim about a commercial laminate.

| Quantity | Formula and inputs | Value | Source | Verification |
| --- | --- | --- | --- | --- |
| `ε_reff` | `(ε_r+1)/2 + (ε_r−1)/2·(1 + 12h/W)^−1/2` | `2.110246503` | C. A. Balanis, *Antenna Theory: Analysis and Design*, 4th ed., Wiley, 2016, ch. 14 (transmission-line model) | Computed. Equation numbers not checked against the book. |
| Length extension | `ΔL = 0.412·h·(ε_reff+0.3)(W/h+0.264) / ((ε_reff−0.258)(W/h+0.8))` | `0.830308 mm` | E. O. Hammerstad, "Equations for Microstrip Circuit Design," 1975, as used in Balanis ch. 14 | Computed. Original paper not read. |
| **Resonant f0** | `f0 = c0 / (2·(L + 2ΔL)·sqrt(ε_reff))` | **`2400216600 Hz` (`2.400217 GHz`)** | Balanis ch. 14 | Computed |
| Edge resistance | `G1 = (1/120π²)·∫0..π [sin(k0·W·cosθ/2)/cosθ]²·sin³θ dθ`; `G12` = same integrand × `J0(k0·L·sinθ)`; `R_in(0) = 1/(2(G1+G12))` | `G1 = 1.572895e-3 S`, `G12 = 4.70119e-4 S`, `R_in(0) = 244.736 Ω` | Balanis ch. 14 | Computed |
| Inset depth for 50 Ω | `y0 = (L/π)·acos(sqrt(50/R_in(0)))` | `14.4949 mm` (deck `14.49 mm`) | Balanis ch. 14 (`cos²` inset model) | Computed |
| 50 Ω feed width | Hammerstad-Jensen synthesis (see Benchmark 4), `ε_r = 2.2`, `h = 1.575 mm` | `4.8554 mm` (deck `4.86 mm`) | Hammerstad & Jensen 1980 | Computed |
| Directivity (information only) | `D = [(2πW/λ0)²/(120π²·G1)]·2/(1 + G12/G1)` | `7.076 dBi` | Balanis ch. 14 | Computed. Directivity is not a gain reference. |
| **Peak gain** | — | **none** | see below | **PENDING human sign-off** |

- **f0 tolerance:** ±1.5 % of the computed value for each solver, and ±1.5 % between the solvers. The transmission-line model ignores the inset notches and is itself usually within 1–2 % of full-wave results, so the analytical comparison is tight.
- **Peak gain anchor — not found.** The research pass (ChatGPT, web search) found no published measurement whose substrate and dimensions match this deck. One candidate was reported from its abstract only: "Performance Analysis of Rectangular Microstrip Patch Antenna with Different Substrate Material at 2.4 GHz for WLAN Applications" (IEEE Xplore document 9768753), RT/duroid 5880, measured gain 6.2 dBi. Its authors, DOI, dimensions, feed type, and measured f0 were not read, it was not fetched at 1R-12, and nothing shows it matches this deck. `[⚠️ UNVERIFIED]` It is not used. No commercial solver run exists.
- **Parity fallback (Principle 5):** recorded as **PENDING human sign-off**. Until an independent anchor is recorded here, the only gain check is openEMS-vs-EMerge parity within 0.5 dB. **Gate 4 limitation:** benchmark 3 does not establish absolute gain accuracy. The human decides whether to accept this (signature below), supply a measured or commercial anchor for this deck, or change the deck to match a published antenna (which changes the deck hash).

## Benchmark 4 — 50 Ω Microstrip and Coupled-Line Filter

Deck: substrate `ε_r = 3.55`, `tan δ = 0.0027`, `h = 1.524 mm`; conductors are zero-thickness PEC sheets (`conductors_as_sheets`; nominal copper `35 µm` recorded but not modelled). Part 4A: 50 Ω line, `50 mm` long. Part 4B: third-order coupled-line band-pass filter.

| Quantity | Formula and inputs | Value | Source | Verification |
| --- | --- | --- | --- | --- |
| 50 Ω line width | Hammerstad-Jensen, `t = 0`, `u = W/h`: `Z0 = (eta0/2π)·ln(f(u)/u + sqrt(1+(2/u)²))/sqrt(ε_eff)`, `f(u) = 6 + (2π−6)·exp(−(30.666/u)^0.7528)`, `ε_eff = (ε_r+1)/2 + (ε_r−1)/2·(1+10/u)^(−a·b)`, `a = 1 + ln((u⁴+(u/52)²)/(u⁴+0.432))/49 + ln(1+(u/18.1)³)/18.7`, `b = 0.564·((ε_r−0.9)/(ε_r+3))^0.053` | `W = 3.4098 mm` → deck `3.41 mm`, `Z0 = 49.9981 Ω`, `ε_eff = 2.786573` | E. Hammerstad and O. Jensen, "Accurate Models for Microstrip Computer-Aided Design," IEEE MTT-S, 1980 | Computed. Formulas: secondary only (Qucs technical documentation, `https://qucs.github.io/tech/node75.html`; the page text was cut inside `a(u)`, the standard form was used). Original paper not read. |
| Prototype | Chebyshev low-pass, `N = 3`, 0.5 dB ripple | `g = 1, 1.596331, 1.096681, 1.596331, 1` | D. M. Pozar, *Microwave Engineering*, 4th ed., Wiley, 2011, ch. 8 | Computed from the closed-form `g` recursion. Book not read at 1R-12. |
| Coupling | `Δ = 0.10`, `f0 = 2.4 GHz`, `Z0 = 50 Ω`: `Z0J1 = sqrt(πΔ/(2g1))`, `Z0Jn = πΔ/(2·sqrt(g(n−1)·g(n)))`, `Z0J(N+1) = sqrt(πΔ/(2·gN·g(N+1)))` | `Z0J = 0.313688, 0.118718, 0.118718, 0.313688` | Pozar §8.7 | Computed |
| Even/odd targets | `Z0e = Z0·(1 + JZ0 + (JZ0)²)`, `Z0o = Z0·(1 − JZ0 + (JZ0)²)` | `Z0e = 70.604, 56.641, 56.641, 70.604 Ω`; `Z0o = 39.236, 44.769, 44.769, 39.236 Ω` | Pozar §8.7 | Computed |
| **Passband edges (3 dB)** | Cascade of four ideal open-circuited coupled-line sections (`Z11 = Z22 = −j(Z0e+Z0o)·cot θ/2`, `Z12 = Z21 = −j(Z0e−Z0o)·csc θ/2`, `θ = (π/2)·f/f0`), outermost frequencies where insertion loss = 3.0103 dB | **`2260847327 Hz`** and **`2539152673 Hz`** | Pozar §8.7; J.-S. Hong and M. J. Lancaster, *Microstrip Filters for RF/Microwave Applications*, Wiley, 2001 | Computed |
| Equal-ripple edges (information) | Same network, insertion loss = 0.5 dB | `2280896651 Hz` and `2519103349 Hz` (design band `2.28–2.52 GHz`) | same | Computed |
| Section geometry | Kirschning-Jansen static coupled-microstrip model (`u = W/h`, `g = s/h`), solved for the targets and rounded to `0.01 mm` | Sections 1 and 4: `W = 2.71 mm`, `s = 0.36 mm` → `Z0e = 70.524 Ω`, `Z0o = 39.312 Ω`, `ε_e = 2.907802`, `ε_o = 2.414737`. Sections 2 and 3: `W = 3.30 mm`, `s = 1.58 mm` → `Z0e = 56.654 Ω`, `Z0o = 44.797 Ω`, `ε_e = 2.953723`, `ε_o = 2.550493` | M. Kirschning and R. H. Jansen, 1984, as given in Hong & Lancaster ch. 4 | Computed. Formulas: secondary only (Qucs technical documentation, `https://qucs.github.io/tech/node77.html`). Cross-check: an independent finite-difference quasi-static solve (1R-12 throwaway script, Richardson-extrapolated, shielded box) at nearby geometries agreed within 2.4 % in impedance and 1.0 % in effective permittivity. |
| Section lengths | `l_q = c0/(2·f0·(sqrt(ε_e)+sqrt(ε_o)))`, shortened by the open-end length `Δl = 0.412·h·(e+0.3)(W/h+0.264)/((e−0.258)(W/h+0.8))`, `e = ((sqrt(ε_e)+sqrt(ε_o))/2)²` | Sections 1 and 4: `l_q = 19.163 mm`, `Δl = 0.613 mm`, deck `18.55 mm`. Sections 2 and 3: `l_q = 18.837 mm`, `Δl = 0.630 mm`, deck `18.21 mm` | Hammerstad 1975 (open-end extension), applied to the coupled lines as an approximation | Computed |
| 2.5D EDA import | Layout rectangles in the deck (`layout_rectangles`, 10 rectangles on `F.Cu`) | Import passes with zero diagnostics and every rectangle within `1e-9 m` | Deck | KiCad and GDSII files are **not yet created** (`pending 4-05`); no KiCad demo project was recorded at 1R-12. |

- **Line criterion:** `|S11| < −15 dB` over 1–6 GHz for each solver. The reference is the synthesized geometry, not a solver output.
- **Filter criterion:** each 3 dB edge within ±2 % between the solvers (frozen parity criterion) and within ±2 % of the analytical edge for each solver (this register). The ideal network ignores unequal even/odd phase velocities, dispersion, loss, and residual open-end error, so the analytical comparison is tight (±2 % is ±45 MHz and ±51 MHz).

## Benchmark 5 — IEEE 1528 Flat-Phantom Dipole SAR

Deck: 900 MHz; liquid `0.24 × 0.16 × 0.15 m` with `ε_r = 41.5`, `σ = 0.97 S/m` at 900 MHz, density `1000 kg/m³`; shell `2 mm`, `ε_r = 3.7`, lossless (bottom only); dipole `149 mm` long, `3.6 mm` diameter, `1 mm` feed gap, axis `15 mm` below the liquid surface; balun not modelled.

| Quantity | Value | Source | Verification |
| --- | --- | --- | --- |
| **1 g peak spatial-average SAR** | **`10.9 W/kg` per 1 W forward power** | IEEE Std 1528-2013, system-validation numerical target values, 900 MHz reference dipole | `[⚠️ UNVERIFIED]` The standard is paywalled and was not read. Reported by the research delegate from an FCC equipment SAR report (10.90 / 6.99 at 900 MHz) and seen in a search-result extract of a dipole calibration report citing IEEE 1528 / IEC 62209 (835 MHz: 9.56 / 6.22; 900 MHz: 10.9 / 6.99, normalised to 1 W forward power). Neither document could be fetched at 1R-12 (HTTP 403). Missing: the table and its number in the standard, and confirmation of the normalisation (forward vs. net power). |
| **10 g peak spatial-average SAR** | **`6.99 W/kg` per 1 W forward power** | same | `[⚠️ UNVERIFIED]`, same gap |
| Liquid at 900 MHz | `ε_r = 41.5`, `σ = 0.97 S/m` | IEEE 1528 head tissue-equivalent liquid | Secondary only: A. Kartal Doğan, M. Celep, S. Ogan, *Pamukkale Univ. J. Eng. Sci.* 20(8), 310–313, 2014, doi 10.5505/pajes.2014.32767 (open access, read at 1R-12) |
| Reference dipole, 900 MHz | `L = 149 mm`, `h = 83.3 mm` (balun), `d = 3.6 mm` | IEEE 1528 reference-dipole table | Secondary only: same article, Table 1 (cites IEEE 1528) |
| Dipole distance | `s = 15 mm` for `f ≤ 1000 MHz` | IEEE 1528 | Secondary only: Remcom XFdtd flat-phantom application note (cites IEEE Std 1528-2003), read at 1R-12. The deck measures `s` from the dipole axis to the liquid surface; the note words it as distance to the shell/liquid interface. `[⚠️ UNVERIFIED]` against the standard's exact definition. |
| Shell | `2 mm`, `ε_r < 5`, loss tangent `< 0.05` | IEEE 1528 | Secondary only: same Remcom note. Deck choice `ε_r = 3.7`, lossless. |
| Phantom size | at least `0.6 λ × 0.4 λ` (`199.9 × 133.2 mm` at 900 MHz); liquid depth `150 mm` | IEEE 1528 | Secondary only: Remcom note (lateral size; depth "100 mm or more"); a SPEAG/IT'IS report on 3.9–4.9 GHz validation dipoles (read at 1R-12) uses a 150 mm phantom with a 2 mm lossless shell and normalises targets to 1 W forward power. |
| Density | `1000 kg/m³` | IEEE 1528 convention | `[⚠️ UNVERIFIED]` not read in any fetched source |
| Liquid model in the deck | `ε(ω) = ε_∞ + Δε/(1 + jωτ) − jσ_s/(ω·ε0)` with `ε_∞ = 4.0`, `τ = 8 ps`, `Δε = 37.576746043823`, `σ_s = 0.885059514205 S/m` | Deck construction (one-pole model matched at 900 MHz, so that the Material Compiler path is exercised) | Computed: gives `ε' = 41.5`, effective `σ = 0.97 S/m` at 900 MHz. The model is only meaningful at 900 MHz. `eps_r` as `ε_∞`: CD-031. |

- **Criterion:** 1 g and 10 g SAR per watt of forward power within ±10 % of the targets (`9.81–11.99` and `6.291–7.689 W/kg`), and the Material Compiler log line shows the narrowband lock to `41.5` / `0.97 S/m` within `0.1 %`.
- **Before Gate 4:** someone with access to IEEE Std 1528-2013 (or IEC/IEEE 62209-1528:2020, which superseded it) confirms the two targets, the normalisation, `s`, shell, liquid, and phantom dimensions, and updates this row. Until then benchmark 5 has no confirmed reference.

## Benchmark 6 — Slotted Metallic Enclosure

Deck: cavity `a × b × d = 300 × 120 × 300 mm`, PEC walls `t = 1.5 mm`, slot `l × w = 100 × 5 mm` centred in the front face, observation point on the axis at `p = 150 mm` (cavity centre); plane wave at normal incidence with `E` perpendicular to the long side of the slot.

| Quantity | Formula and inputs | Value | Source | Verification |
| --- | --- | --- | --- | --- |
| Slot line impedance | `w_e = w − (5t/4π)(1 + ln(4πw/t))`; `Z0s = 120π² / ln(2(1+q)/(1−q))`, `q = (1−(w_e/b)²)^¼` | `w_e = 2.174007 mm`, `Z0s = 109.7205 Ω` | M. P. Robinson, T. M. Benson, C. Christopoulos, J. F. Dawson, M. D. Ganley, A. C. Marvin, S. J. Porter, D. W. P. Thomas, "Analytical formulation for the shielding effectiveness of enclosures with apertures," *IEEE Trans. Electromagn. Compat.*, vol. 40, no. 3, pp. 240–248, Aug. 1998, doi 10.1109/15.709422 | Computed. Equations: taken from the co-author's public calculator script (`https://www-users.york.ac.uk/~jfd1/javascript/plotscreening.js`, read at 1R-12). `[⚠️ UNVERIFIED]` The 1R-12 note that the calculator's defaults are this deck's dimensions is not confirmed: the 1R interim review (2026-12-14) found that the script reads every input from an HTML form and holds no default values, and the form page was not read. The equation images in the accepted manuscript (`https://eprints.whiterose.ac.uk/90051/`) could not be read as text. |
| Circuit | `Zap = ½(l/a)·j·Z0s·tan(k0·l/2)`; `v1 = v0·Zap/(Z0+Zap)`, `Z1 = Z0·Zap/(Z0+Zap)`; `kg = k0·sqrt(1−(λ/2a)²)`, `Zg = Z0/sqrt(1−(λ/2a)²)`; `v2 = v1/(cos kg·p + j(Z1/Zg)·sin kg·p)`; `Z2 = (Z1 + j·Zg·tan kg·p)/(1 + j(Z1/Zg)·tan kg·p)`; `Z3 = j·Zg·tan kg(d−p)`; `vp = v2·Z3/(Z2+Z3)`; `SE = −20·log10|2vp/v0|`; `Z0 = eta0` | — | same | same |
| **Dip depth (lossless)** | Minimum of `SE` between 600 and 800 MHz | **`−36.208 dB`** | same | Computed |
| **Dip frequency (lossless)** | Frequency of that minimum | **`703.149 MHz`** | same | Computed. The manuscript text states that this enclosure "resonates at approximately 700 MHz" with negative shielding, and that the TE10 cutoff is 500 MHz (read at 1R-12). |
| Width of the dip | Band where `SE` is within 2 dB of the minimum | `703.034–703.264 MHz` (230 kHz) | same | Computed |
| Off-resonance SE (information) | `SE` at 100, 200, 300, 400, 500, 600, 800, 900, 1000 MHz | `53.79, 46.88, 41.79, 36.83, 31.11, 22.98, 17.40, 20.48, 20.15 dB` | same | Computed |
| TE10 cutoff of the box; closed-cavity TE101 | `c0/(2a)`; `(c0/2)·sqrt(1/a² + 1/d²)` | `499.654 MHz`; `706.618 MHz` | Waveguide/cavity theory | Computed |
| Dip with loss term `Q = 100` (information) | Same model with `kg` and `Zg` multiplied by `(1 + 1/Q − j/Q)` (calculator default) | `−8.767 dB` at `699.774 MHz` | Calculator script above | Computed |

- **Criterion:** `|SE_dip − (−36.208 dB)| ≤ 2 dB` for each solver, with `SE_dip` the minimum over 690–716 MHz at 10 kHz resolution. The lossless variant is the reference because the deck walls are PEC.
- **Risk (CD-029):** the minimum is narrow (230 kHz within 2 dB) and its depth depends strongly on loss (27 dB shallower with the calculator's default `Q = 100`). The model is a single-mode circuit approximation; the paper reports "good agreement" with measurements, not ±2 dB at the resonance minimum. The wall thickness of the paper's measured enclosure (its Table I) was not readable; `t = 1.5 mm` was recorded at 1R-12 as the calculator default `[⚠️ UNVERIFIED]` (the cited script holds no defaults; see the slot line impedance row). Dip frequency and off-resonance SE are recorded so that the human can replace the comparison if the ±2 dB criterion proves unattainable.

### Regulatory Limit Tables (used by `emc_limit_mask`)

Radiated emission limits in dB(µV/m). At a transition frequency the lower limit applies.

| Mask | Distance, detector | Frequency range | Limit | Source | Verification |
| --- | --- | --- | --- | --- | --- |
| `cispr32_class_a` | 10 m, quasi-peak | 30–230 MHz / 230–1000 MHz | 40 / 47 | CISPR 32:2015 (EN 55032:2015), Annex A, Tables A.2–A.3 | `[⚠️ UNVERIFIED]` The standard is paywalled and was not read. Values reported by the research delegate from a copy that could not be fetched at 1R-12, and consistent with a third-party summary seen in search results. Missing: the standard's tables, and whether A1:2019 changed them. |
| `cispr32_class_a` | 3 m, quasi-peak | 30–230 MHz / 230–1000 MHz | 50 / 57 | same | `[⚠️ UNVERIFIED]` |
| `cispr32_class_a` | 3 m, average / peak | 1–3 GHz; 3–6 GHz | 56 / 76; 60 / 80 | same | `[⚠️ UNVERIFIED]` |
| `cispr32_class_b` | 10 m, quasi-peak | 30–230 MHz / 230–1000 MHz | 30 / 37 | CISPR 32:2015, Annex A, Tables A.4–A.5 | `[⚠️ UNVERIFIED]` |
| `cispr32_class_b` | 3 m, quasi-peak | 30–230 MHz / 230–1000 MHz | 40 / 47 | same | `[⚠️ UNVERIFIED]` |
| `cispr32_class_b` | 3 m, average / peak | 1–3 GHz; 3–6 GHz | 50 / 70; 54 / 74 | same | `[⚠️ UNVERIFIED]` |
| `fcc_part15_class_b` | 3 m | 30–88 / 88–216 / 216–960 / above 960 MHz | 100 / 150 / 200 / 500 µV/m = 40.000 / 43.522 / 46.021 / 53.979 | 47 CFR §15.109(a) | Confirmed (primary): `https://www.govinfo.gov/content/pkg/CFR-2023-title47-vol1/xml/CFR-2023-title47-vol1-sec15-109.xml`. dB values computed as `20·log10(µV/m)`. |
| FCC Class A (information; no mask in the contract) | 10 m | 30–88 / 88–216 / 216–960 / above 960 MHz | 90 / 150 / 210 / 300 µV/m = 39.085 / 43.522 / 46.444 / 49.542 | 47 CFR §15.109(b) | Confirmed (primary): same document |

- §15.109(c) (read in the same document): at a band edge the tighter limit applies, and §15.33/§15.35 govern the frequency range and detector functions. The detector rule itself (quasi-peak below 1 GHz, average above 1 GHz with a peak limit 20 dB higher, §15.35) was reported by the research delegate and not read at 1R-12. `[⚠️ UNVERIFIED]`
- The contract has masks for CISPR 32 Class A, CISPR 32 Class B, and FCC Part 15 Class B only (`PostProcessConfig.emc_limit_mask`); `measurement_distance_m` selects the 3 m or 10 m column.
- **Margin criterion:** benchmark 6 reports the margin of a defined internal source against each mask at 3 m. No reference field strength exists for that source; "limit-line margin accurate" is checked as: the limit line returned by the kernel equals this table, and the reported minimum margin and worst frequency follow from the returned spectrum (deck-defined interpretation, CD-029).

## 1R-08 Measured

All numbers in this section are copied from `fixtures/reference/**/run.json`. Each unit was written by one run of `tools/reference/generate.py` on 2026-12-14 on the Windows 11 host named in the platform matrix, one unit at a time with no other solve running:

- `python\.venv\Scripts\python.exe tools\reference\generate.py --case wire_dipole_halfwave`
- `python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_wr90_waveguide`
- `python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_patch_2g4 --engine openems --timeout-s 21600`
- `python\.venv\Scripts\python.exe tools\reference\generate.py --case rf3d_patch_2g4 --engine emerge`

Every command ended with exit code 0. Nothing was tuned to reach a criterion and no deck was changed. "Reference" is the deck's reference value (this register); "Result" is the deck rule evaluated by `generate.py`. The three tables below are checked against the fixtures by `tests/python/fixtures/test_reference.py`. The contract-tier comparison (1R-09) is in `tools/reference/README.md`.

### Solver Versions and Mesh Levels

<!-- 1R-08 units: begin -->

| Unit (fixture directory) | Solver version | Reported level | Levels completed (mesh size, wall time of the solve) | Levels not completed (mesh size: reason) | Wall time of all launches, s | Peak working set, MB | Run (UTC) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `fixtures/reference/wire_dipole_halfwave` | nec2c 1.3.1 | finer_2 | base (21 segments, 0.056333 s); finer_1 (41 segments, 0.054841 s); finer_2 (81 segments, 0.068212 s) | none | 0.17939 | 5.1562 | 2026-12-14T10:15:56Z to 2026-12-14T10:15:56Z |
| `fixtures/reference/rf3d_wr90_waveguide` | EMerge 3.0.10 (gmsh 4.15.2, sparta-solver 0.3.9) | finer_2 | finer_1 (95834 unknowns, 29.73 s); finer_2 (298676 unknowns, 339.14 s) | none | 368.87 | 5209.2 | 2026-12-14T10:16:04Z to 2026-12-14T10:22:14Z |
| `fixtures/reference/rf3d_patch_2g4/runs/openems` | openEMS v0.37.0 (CSXCAD v0.7.0) | finer_2 | finer_1 (1428162 cells, 1048.7 s); finer_2 (3098446 cells, 2313.1 s) | none | 3371.2 | 506.85 | 2026-12-14T10:25:18Z to 2026-12-14T11:21:30Z |
| `fixtures/reference/rf3d_patch_2g4/runs/emerge` | EMerge 3.0.10 (gmsh 4.15.2, sparta-solver 0.3.9) | finer_1 | base (191682 unknowns, 127.63 s); finer_1 (520146 unknowns, 930.65 s) | finer_2 (1717172 unknowns): not solved: the solver memory estimated for this level, 32145 MB, is above the 12964 MB ceiling of 80 % of the installed RAM and above the installed RAM of 16205 MB. The estimate scales the 9737 MB the solver process held at finer_1 (520146 unknowns) in proportion to the 1717172 unknowns of this level, which is a low estimate for a sparse direct solver. It is an estimate: the level was not run, so its memory was not measured | 1074.1 | 8471.7 | 2026-12-14T11:22:12Z to 2026-12-14T11:40:07Z |

<!-- 1R-08 units: end -->

- `finer_2` is the deck's reporting level. Benchmarks 1 and 2 and the openEMS run of benchmark 3 report it. The EMerge run of benchmark 3 reports `finer_1`, so its rows below and the two cross-solver rows are **not** deck verdicts ("no verdict: below finer_2").
- Wall time is the sum of every solver launch of the run, including the launches that only size a level; peak working set is the largest of any launch. WR-90 `finer_2` peaked at 8388 MB of committed memory (5209 MB working set).
- openEMS `finer_2` (3 098 446 cells, timestep 0.4646 ps): the FDTD time estimated from the `finer_1` speed was 3388 s; the launch took 2313 s, of which 2288 s FDTD (47 808 timesteps, end criterion −50 dB reached, 7 engine threads). The per-launch time limit of the case module is 21 600 s; it guards against a run that has gone wrong and does not decide which level is reported.
- EMerge patch, measured memory of the solver process (larger of working set and private bytes): `base` (191 682 unknowns) 3067 MB; `finer_1` (520 146 unknowns) 9737 MB (working set 8318 MB), completed in 931 s. During that solve the machine's available memory fell to 15 MB of the installed 16 205 MB; the process stayed below the script's ceiling of 80 % of the installed RAM, 12 964 MB. In an earlier run of the same day `finer_1` was stopped by the script's memory guard on its machine-wide condition (less than 300 MB available on the whole machine for four samples) with the solver process at 8.4 GB; that run's record was replaced by the later run. Same mesh, same solver, different outcome: `finer_1` is at the edge of what this host can do while its other programs are running, and it was not run on the host with nothing else running.
- EMerge patch `finer_2` (1 717 172 unknowns) was meshed and **not solved**: its memory estimated from `finer_1` in proportion to the unknowns is 32 145 MB, above the installed RAM of 16 205 MB. Proportional scaling is a low estimate for a sparse direct solver. This is an estimate: the level was not run, so its memory need is not measured. (An earlier run of the same day that did start it was stopped by the memory guard after 26.7 s, on the machine-wide condition, with the solver process at 9.2 GB.)

### Measured Values Against the Deck Criteria

<!-- 1R-08 measured values: begin -->

| Case | Engine | Mesh level | Quantity | Measured | Reference | Tolerance (rule value, operator, bound) | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_null_depth_db` | >= 202.160555 | - | 202.160555 >= 30 (dB) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_peak_theta_offset_deg` | 6e-12 | - | 6e-12 <= 1 (deg) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_phi_variation_db` | 0 | - | 0 <= 0.05 (dB) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `pattern_theta_asymmetry_db` | 0 | - | 0 <= 0.05 (dB) | pass |
| `wire_dipole_halfwave` | nec2c | finer_2 | `peak_gain_dbi` | 2.160555042 | - | - | information only |
| `wire_dipole_halfwave` | nec2c | finer_2 | `zin_im_ohm` | 43.998 | 42.51511468 | 0.03487901501 <= 0.03 (relative) | FAIL |
| `wire_dipole_halfwave` | nec2c | finer_2 | `zin_re_ohm` | 76.824 | 73.07901024 | 0.05124576471 <= 0.03 (relative) | FAIL |
| `rf3d_wr90_waveguide` | emerge | finer_2 | `s21_min_db` | -1.505796e-06 | - | -1.505796e-06 > -0.1 (dB) | pass |
| `rf3d_wr90_waveguide` | emerge | finer_2 | `te10_cutoff_hz` | 6557149626 | 6557140376 | 1.4107e-06 <= 0.005 (relative) | pass |
| `rf3d_patch_2g4` | openems | finer_2 | `f0_openems_hz` | 2389949227 | 2400216600 | 0.004277686063 <= 0.015 (relative) | pass |
| `rf3d_patch_2g4` | openems | finer_2 | `peak_gain_openems_dbi` | 7.754789453 | - | - | information only |
| `rf3d_patch_2g4` | emerge | finer_1 | `f0_emerge_hz` | 2349567888 | 2400216600 | 0.02110172567 <= 0.015 (relative) | no verdict: below finer_2 (rule does not hold at this level) |
| `rf3d_patch_2g4` | emerge | finer_1 | `peak_gain_emerge_dbi` | 7.834680027 | - | - | information only |
| `rf3d_patch_2g4` | openems vs emerge | emerge finer_1, openems finer_2 | `f0_parity_rel_diff` | 0.01704027569 | - | 0.01704027569 <= 0.015 (relative) | no verdict: below finer_2 (rule does not hold at this level) |
| `rf3d_patch_2g4` | openems vs emerge | emerge finer_1, openems finer_2 | `peak_gain_parity_diff_db` | 0.07989057496 | - | 0.07989057496 <= 0.5 (dB) | no verdict: below finer_2 (rule holds at this level) |

<!-- 1R-08 measured values: end -->

- "Tolerance" shows the value the deck rule compares, the operator, and the bound. A row without a criterion is information only.
- `pattern_null_depth_db` of the dipole is a lower bound: nec2c prints a floor marker on the wire axis, and the fixture stores −200 dBi there as an upper bound of the gain.
- `peak_gain_dbi` of the dipole is NEC power gain (no mismatch loss), the same definition as the IEEE gain of the patch units. The peak realized gain of the same run is 1.468 dBi (mismatch loss 0.692 dB against 50 Ω). Deck 01 words the quantity "realized gain"; which definition the payload should carry is an open owner question.

### Mesh Convergence (`finer_1` Against `finer_2`, Limit = Half the Tolerance)

<!-- 1R-08 convergence: begin -->

| Case | Engine | Quantity | finer_1 | finer_2 | Change | Limit | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `wire_dipole_halfwave` | nec2c | `zin_re_ohm` | 76.755 | 76.824 | 0.000898156825 | 0.015 (relative) | pass |
| `wire_dipole_halfwave` | nec2c | `zin_im_ohm` | 43.907 | 43.998 | 0.002068275829 | 0.015 (relative) | pass |
| `rf3d_wr90_waveguide` | emerge | `te10_cutoff_hz` | 6557184713 | 6557149626 | 5.350902e-06 | 0.0025 (relative) | pass |
| `rf3d_wr90_waveguide` | emerge | `s21_min_db` | -7.325266e-06 | -1.505796e-06 | 5.81947e-06 | 0.05 (dB) | pass |
| `rf3d_patch_2g4` | openems | `f0_openems_hz` | 2387965612 | 2389949227 | 0.000829982275 | 0.0075 (relative) | pass |
| `rf3d_patch_2g4` | openems | `peak_gain_openems_dbi` | 7.750696596 | 7.754789453 | 0.004092856125 | 0.25 (dB) | pass |
| `rf3d_patch_2g4` | emerge | `f0_emerge_hz` | - | - | - | 0.0075 (relative) | not evaluated |
| `rf3d_patch_2g4` | emerge | `peak_gain_emerge_dbi` | - | - | - | 0.25 (dB) | not evaluated |

<!-- 1R-08 convergence: end -->

### Findings

- **Benchmark 1 (CD-028 has materialised):** nec2c gives `76.824 + j43.998 Ω` at 81 segments, converged to 0.09 % and 0.21 % between 41 and 81 segments. Against the induced-EMF reference this is +5.12 % in `R` and +3.49 % in `X`, so **both impedance criteria fail** (limit 3 %). The value agrees with the independent Hallén estimates quoted under Benchmark 1 (`76.8` to `76.9 Ω`, `43.4` to `44.0 Ω`). The four pattern checks pass. The decision (keep the criterion and accept the failure, replace the reference, or change the tolerance) is the human's; nothing was changed. nec2c prints the impedance with 5 significant digits and computes the wavelength with its own constant `CVEL = 299.8` MHz·m, so the wire is 0.499987 wavelengths long in the solver.
- **Benchmark 2:** both criteria and both convergence checks pass at `finer_2`. The cutoff is taken from the FEM `S21` phase, not from the port's analytic mode. The passband loss of the PEC guide is numerically zero (`-1.5e-6 dB`). The S-parameters are normalised to the TE10 wave impedance (627 Ω at 8.2 GHz), not to the 50 Ω the payload's `z0_ohm` field and the Touchstone `R 50` carry; how the contract should express a modal reference is an open owner question.
- **Benchmark 3, openEMS at `finer_2` (deck level):** `f0 = 2.389949 GHz`, 0.43 % below the analytical value (**passes** ±1.5 %). Peak IEEE gain `7.755 dBi` (directivity `8.027 dBi`, radiation efficiency `0.939`). Mesh convergence **passes**: `f0` changes by 0.083 % from `finer_1` to `finer_2` (limit 0.75 %) and the peak gain by 0.004 dB (limit 0.25 dB).
- **Benchmark 3, EMerge at `finer_1` (below the deck level, no verdict):** `f0 = 2.349568 GHz`, 2.11 % below the analytical value, outside the ±1.5 % band. At `base` it was `2.328780 GHz` (2.98 % below), so `f0` rose by 20.8 MHz (0.9 %) from `base` to `finer_1` and is not shown to be mesh-converged. Peak IEEE gain `7.835 dBi` (directivity `8.040 dBi`, radiation efficiency `0.954`). **Deviation from the deck:** the run closes the air box with EMerge's second-order absorbing boundary condition where the deck asks for an 8-layer PML (`details.deck_deviations` in the run record). No PML variant was run, so the effect of the substitution on `f0` and gain is not measured.
- **Benchmark 3, parity (no verdict):** between openEMS at `finer_2` and EMerge at `finer_1`, `f0` differs by 1.70 % (the ±1.5 % rule does not hold at these levels) and the peak gain by 0.080 dB (within ±0.5 dB). Because EMerge is below the deck level and uses another boundary, neither statement is the benchmark's parity verdict. The patch-gain anchor is still open (Benchmark 3 above).
- **Repeatability of openEMS:** openEMS tests its end criterion only at progress checkpoints whose spacing depends on the measured speed, so the number of timesteps differs between runs. Three `finer_1` runs of the same deck on 2026-12-14 gave `f0` = 2 387 965 928, 2 387 965 741, and 2 387 965 612 Hz (spread 317 Hz) and peak gain 7.7628, 7.7683, and 7.7507 dBi (spread 0.018 dB). The run record's own note still quotes 0.012 dB from the first two runs. `finer_2` was run once.

## Procedure at 1R-12 — Status

| Step | Status on 2026-12-14 |
| --- | --- |
| 1. Record the deck hash and dimensions from `1R-08a`. | Done: table "Deck Hashes" and the deck summaries above. |
| 2. Compute the analytical value for each row and store it in this register. | Done: rows marked Computed; recomputed by `tests/python/benchmarks/test_decks.py`. |
| 3. For patch gain, record either the published source or the commercial run. | Not possible: no matching published measurement confirmed, no commercial run available. |
| 4. Record the tolerance rationale in `benchmarks/README.md`. | Done. |
| 5. If patch gain has no independent anchor, record the parity fallback and the human sign-off; mark the Gate 4 limitation. | Fallback and Gate 4 limitation recorded under Benchmark 3. Human sign-off: **open**. |
| 6. Sign the register; Gate 1R does not exit without it. | **Open** — see below. |

## Open

- Human decisions: patch-gain parity fallback (Benchmark 3); CD-028 (dipole reference: nec2c now fails both impedance criteria, see "1R-08 Measured"); CD-029 (enclosure dip criterion); Q9/CD-011 (`nec2c` licence disposition; the source tarball carries both a Public Domain `README` statement and a GPL-3 `COPYING` file).
- `[⚠️ UNVERIFIED]` values to confirm against the primary standard before Gate 4: IEEE 1528 SAR targets and setup (Benchmark 5); CISPR 32 limit tables; FCC §15.35 detector rule.
- Textbook equation numbers (Balanis ch. 8 and 14, Pozar ch. 3 and 8, Hong & Lancaster ch. 4) and the original Hammerstad (1975), Hammerstad-Jensen (1980), and Kirschning-Jansen (1984) papers were not read; the formulas used are written out above and in the test file.
- Solver versions: recorded at `1R-08` for Windows 11 only; Ubuntu 22.04 and macOS 14 were not run. The solver builds' CPU requirements are not established (one host).
- Benchmark 3, EMerge at the deck's reporting mesh level `finer_2`: not solved on the 16 GB recording host (estimated solver memory 32 GB, an estimate from the 9.7 GB measured at `finer_1`). Its `f0` criterion, its convergence check, and the two cross-solver criteria at `finer_2` are open; they need a host with more memory or an owner decision on another EMerge solver set-up. openEMS reached `finer_2` (see "1R-08 Measured").
- Benchmark 3, EMerge boundary: the EMerge run uses an absorbing boundary condition where deck 03 asks for a PML. Owner decision: have the EMerge run model a PML with a thickness and grading the deck does not define, or let deck 03 allow EMerge's absorbing boundary (changes the deck hash).
- Benchmark 1 gain wording (deck 01 says "realized gain", the payload carries NEC power gain) and Benchmark 2 S-parameter reference (modal wave impedance, while `z0_ohm` carries 50 Ω): owner decisions, see "1R-08 Measured".
- KiCad and GDSII files for Benchmark 4: created at `4-05` from `layout_rectangles`.

## Sign-off

Gate 1R does not exit without this signature. It is left blank for the human.

| Role | Name | Date | Decision |
| --- | --- | --- | --- |
| Physics lead (human) | | | Register accepted / rejected |
| Human sign-off: patch-gain parity fallback and Gate 4 limitation (Benchmark 3) | | | Accepted / anchor supplied / deck changed |
