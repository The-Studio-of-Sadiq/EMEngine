# Benchmark Decks — Stage 1R (`1R-08a`)

> **Status:** Draft — decks authored at `1R-08a` (2026-12-14); pending human sign-off of the reference register
> **Decisions:** CD-027 (format and hash rule), CD-028, CD-029, CD-030, CD-031, CD-046 (format additions) in `plan/design/contract-decisions.md`
> **Checked by:** `tests/python/benchmarks/test_decks.py`
> **Owner:** Physics lead
> **Applied at:** `1R-08a`
> **Consumed by:** `1R-08` and `4-02`…`4-07`

## Purpose

Defines the six executable benchmark decks under `benchmarks/decks/` so that the reference fixture generator (`1R-08`) and the Stage 4 physics gate (`4-02`…`4-07`) evaluate identical geometry, materials, ports, boundaries, probes, frequency sweeps, mesh sequences, analytical/published references, and pass/convergence rules.

## Deck Format

Each deck is a single JSON document conforming to `emengine.benchmark_deck/1` with `schema_version` `"1.0.1"`. Unlike project files, entities are linked by unique `"name"` strings rather than UUIDv7 IDs, and all physical quantities are stored in SI units (`m`, `Hz`, `S/m`, `W`, `kg/m^3`, `rad`, with port phase in `deg`). Coordinates are right-handed Z-up. The deck files are the source of truth: there is no generator in the repository, and a deck is changed by editing it, recomputing `deck_hash`, and updating the hash tables here and in the reference register (the test suite fails otherwise).

Geometry conventions are those of CD-017, so a deck primitive means the same as a project primitive: a `box` is centred on `center_x_m`, `center_y_m`, `center_z_m`; for a `cylinder` they give the centre of the base face and the axis runs along `+Z` from there for `height_m` (omitted keys are `0`); a `rotate` transform turns its target about `rotation_axis` through the origin by `rotation_angle_deg` (right-hand rule) and a `translate` transform then moves it by `translation_m`. A `box` with one zero size is a zero-thickness sheet. Geometry nodes whose `material` is `null` are tools consumed by a boolean node.

| Top-level key | Type | Meaning |
| --- | --- | --- |
| `deck_format` | `string` | Format identifier `"emengine.benchmark_deck/1"`. |
| `schema_version` | `string` | Frozen EMEngine contract version `"1.0.1"`. |
| `benchmark_id` | `int` | Benchmark index `1` through `6`. |
| `case_id` | `string` | Canonical benchmark identifier (`wire_dipole_halfwave`, `rf3d_wr90_waveguide`, `rf3d_patch_2g4`, `pcb_microstrip_50ohm`, `bio_sar_flat_phantom`, `emc_slotted_enclosure`). |
| `title` | `string` | Short plain-text benchmark title. |
| `domain_profile` | `string` | Target domain (`rf_3d`, `pcb_rfic`, `bio_sar`, or `emc_emi`). |
| `units` | `string` | Always `"SI"`. |
| `constants` | `object` | Physical constants `c0_m_s` (`299792458.0`) and `eta0_ohm` (`376.730313412`) only. `mu0` and `eps0` are not stored because 12-decimal rounding corrupts them (CD-030); derive `mu0 = eta0/c0` and `eps0 = 1/(eta0·c0)`. |
| `parameters` | `object` | Flat `name -> number` table holding every dimension, frequency, and design value used by geometry, ports, and probes. |
| `materials` | `array` | Material definitions using contract `kind` values (`pec`, `isotropic`, `dispersive_cole_cole`, etc.). |
| `geometry` | `array` | Geometry DAG nodes (`primitive`, `boolean`, `transform`) with `PRIMITIVE_PARAM_TABLE` parameter keys. |
| `ports` | `array` | Excitation ports (`waveport`, `lumped_port`, `voltage_gap_wire`, `plane_wave`) with bounding box and direction. |
| `boundaries` | `array` | Outer/wall boundary conditions (`pml`, `pec`, etc.) and `pml_layers`. |
| `probes` | `array` | Field, NF2FF, and SAR probes (`e_field_point`, `nf2ff_box`, `sar_box`). |
| `runs` | `array` | Solver runs (`run_id`, `engine`, `analysis_type`, sweep, `solver_version`, entity refs, and three `mesh_levels`). A run may carry `post_overrides`: a non-empty subset of the `post` keys whose values replace the deck `post` values for that run only (CD-046). It is used where one run returns one result variant: the 10 g SAR pass of deck 5 and the per-mask emission runs of deck 6. |
| `post` | `object` | Post-processing configuration mirroring `PostProcessConfig`. |
| `measured_quantities` | `array` | Extracted quantities, units, `results/load` query type (`result_query`), and extraction recipe. A quantity that does not come from `results/load` has `result_query: null` and a `source` (`eda_import_result` or `solver_raw_log`). |
| `references` | `array` | Analytical, published, normative, or parity reference rows with formula, inputs, source, and `verification_status`. |
| `pass_criteria` | `array` | Pass/fail rules, tolerances, quoted normative text from `benchmarks/README.md`, and `blocking` flag. |
| `convergence` | `object` | Mesh-convergence rule and per-quantity change limits between `finer_1` and `finer_2`. |
| `known_risks` | `array` | Known modeling assumptions, analytical approximations, and unverified reference warnings. |
| `deck_hash` | `string` | Lowercase 64-character hex SHA-256 of the canonical deck bytes without `deck_hash`. |
| `stackup` | `array` | Deck 4 only: multilayer PCB stackup (`B.Cu`, dielectric, `F.Cu`) with `conductors_as_sheets: true`. |
| `eda_sources` | `array` | Deck 4 only: pending KiCad and GDSII source declarations (`status: "pending 4-05"`). |
| `layout_rectangles` | `array` | Deck 4 only: normative `F.Cu` conductor rectangles (`x_min_m`, `x_max_m`, `y_min_m`, `y_max_m`) for EDA import verification. |
| `material_compiler` | `object` | Deck 5 only: required `narrowband_lock` settings at `900 MHz` and log-evidence requirement. |
| `limit_tables` | `object` | Deck 6 only: normative CISPR 32 and FCC Part 15 limit-line tables in `dBuV/m`. |

## Canonical Form and Hash Rule

Every deck file on disk is serialized using `emengine.schema.serialize.canonical_bytes`:

- Dictionary keys are sorted recursively (`sort_keys=True`), formatted with 2-space indentation and `separators=(",", ": ")`.
- Every float is rounded to 12 decimal places (`round(value, 12)`), `-0.0` is normalized to `0.0`, and floats keep a float spelling (e.g., `50.0`); integers remain integers.
- Output is UTF-8 without BOM (`ensure_ascii=False`), uses LF (`\n`) line endings, and ends with exactly one trailing `\n`.
- `deck_hash` is computed over the `canonical_bytes` of the deck dictionary **without** the `deck_hash` key (including the single trailing `\n`). After inserting `deck_hash`, the complete deck is serialized again with `canonical_bytes`.

```python
import hashlib
from emengine.schema.serialize import canonical_bytes, loads

deck = loads(path.read_bytes())
expected = deck["deck_hash"]
payload = {k: v for k, v in deck.items() if k != "deck_hash"}
actual = hashlib.sha256(canonical_bytes(payload)).hexdigest()
assert actual == expected
```

## Mesh Levels and the Convergence Rule

Every run defines exactly three `mesh_levels` in increasing resolution order: `base`, `finer_1`, and `finer_2`, using only engine-valid keys and types from `MESH_SETTINGS_TABLE`.

- Convergence is evaluated between `finer_1` and `finer_2`: the measured quantity must change by no more than half of the benchmark tolerance (`f0 <= 0.75%`, `gain <= 0.25 dB`, `SAR <= 5%`, `impedance <= 1.5%` per component as explicit in `plan/design/execution-plan.md` §10; `TE10 cutoff <= 0.25%`, `S21 <= 0.05 dB`, `filter edges <= 1%`, and `SE dip <= 1.0 dB` derived as half of the benchmark tolerance).
- `finer_2` is the reported result evaluated against `pass_criteria`.
- In Deck 4, `line_s11_max_db` is a design threshold check (`< -15 dB`) evaluated on `finer_2` and has no defined convergence change limit. The same holds for the Deck 1 pattern checks and the Deck 6 limit-line checks, which are evaluated on `finer_2` only.
- A convergence failure blocks that solver/platform pair; it is not a warning (`plan/design/execution-plan.md` §10).

## Deck Summary Table

| File | `case_id` | Solver(s) | `deck_hash` |
| --- | --- | --- | --- |
| `benchmarks/decks/01_dipole.json` | `wire_dipole_halfwave` | `nec2c` | `a20999c28e785719cf6d9b6e181cd2ec119b9cb9d3b8f4a770590294346089e8` |
| `benchmarks/decks/02_wr90.json` | `rf3d_wr90_waveguide` | `emerge` | `94f04718adae903c865af676bf97af6655af46db6a184837973d621d1594f860` |
| `benchmarks/decks/03_patch.json` | `rf3d_patch_2g4` | `openems`, `emerge` | `04d5f3cfba7df0c749726c72616e352ec368f1ac4e8cbbb22e5b47c400394906` |
| `benchmarks/decks/04_microstrip.json` | `pcb_microstrip_50ohm` | `openems`, `emerge` | `3134ae3e4d9b0e80fdc971515a8cc2564b6cd909d56c11235748f1cd1167ba06` |
| `benchmarks/decks/05_sar.json` | `bio_sar_flat_phantom` | `openems` | `b86d7c8452d58cb21f4a9e6720593de4e1031ea072da49d474159f53e59d7a8c` |
| `benchmarks/decks/06_slotted_enclosure.json` | `emc_slotted_enclosure` | `openems`, `emerge` | `974208e27325cb0c862b9d591df626210b86943b5803ebdfa3df9cf005319e16` |

## Per-Deck Summaries

### 1. `01_dipole.json` (`wire_dipole_halfwave`)
- **Geometry & excitation:** Z-directed PEC `wire_segment` from `z = -0.25 m` to `+0.25 m` (`L = 0.5 m = lambda/2` at `299.792458 MHz`), radius `1.0e-6 m`, free-space boundary, `voltage_gap_wire` (`1 V`) at the centre segment (`21 / 41 / 81` segments).
- **Sweep:** Single point at `299792458.0 Hz` (`nec2c`, `driven_frequency`).
- **References:** Induced-EMF analytical `R = 73.079010236 ohm`, `X = 42.515114677 ohm`, information-only directivity `2.150880 dBi` (applies strictly to `L = lambda/2`, not the shorter `X = 0` resonant length).
- **Pass criteria:** `R` and `X` within `+/-3%` of induced-EMF reference; four pattern symmetry/null checks (`<= 0.05 dB` phi variation, `<= 0.05 dB` theta mirror asymmetry, `>= 30 dB` polar null depth, peak within `1 deg` of `theta = pi/2`).

### 2. `02_wr90.json` (`rf3d_wr90_waveguide`)
- **Geometry & excitation:** Vacuum-filled WR-90 rectangular waveguide (`0.02286 m x 0.01016 m x 0.05 m`) along `+Z` with PEC side walls and TE10 `waveport` excitation at `z = 0` and `z = 0.05 m`.
- **Sweep:** `8.2 GHz` to `12.4 GHz`, `43` points (`100 MHz` step, `emerge`, `driven_frequency`, `adaptive_sweep: false`).
- **References:** Analytical TE10 cutoff `fc10 = 6557140376.203 Hz` (`6.557 GHz` rounded in frozen table); `beta(f)` extracted by unwrapping `arg(S21)` anchored to `beta(8.2 GHz) * 0.05 in (pi, 2*pi)` (`5.159772 rad`).
- **Pass criteria:** Extracted `te10_cutoff_hz` within `+/-0.5%` of `6557140376.203 Hz`; `min(|S21|_dB) > -0.1 dB`.

### 3. `03_patch.json` (`rf3d_patch_2g4`)
- **Geometry & excitation:** `0.1 m x 0.1 m x 0.001575 m` substrate (`eps_r = 2.2`, `tan_d = 0.0009`) over PEC ground, zero-thickness PEC patch (`W = 0.04938 m`, `L = 0.04133 m`) with `0.001 m` inset notches (`y0 = 0.01449 m`) and `0.00486 m` 50 ohm feed line, vertical `lumped_port` at `y = -0.05 m`, `nf2ff_box`, and 8-layer PML air box (`[-0.095, 0.095]^2 x [-0.04, 0.08] m`).
- **Sweep:** `2.0 GHz` to `2.8 GHz`, `401` points (`openems` FDTD and `emerge` FEM).
- **References:** Balanis ch. 14 / Hammerstad analytical `f0 = 2400216600.26 Hz`; peak gain parity anchor (`value: null`, `PENDING_HUMAN_SIGNOFF`); information-only Balanis directivity `7.07599 dBi`.
- **Pass criteria:** Cross-solver `f0` parity `<= 1.5%`; each solver `f0` within `+/-1.5%` of `2400216600.26 Hz`; peak gain parity `<= 0.5 dB`.

### 4. `04_microstrip.json` (`pcb_microstrip_50ohm`)
- **Geometry & excitation:** `eps_r = 3.55`, `tan_d = 0.0027`, `h = 0.001524 m`, zero-thickness PEC sheets (`conductors_as_sheets: true`, nominal copper `35 um`). Part 4A is a `0.05 m` 50 ohm line (`W = 0.00341 m`). Part 4B is a 4-section Chebyshev `N = 3`, `0.5 dB` ripple, `10%` BW coupled-line filter at `2.4 GHz` (`10` `F.Cu` rectangles recorded in `layout_rectangles`; KiCad/GDSII files pending `4-05`).
- **Sweep:** 4A: `1.0–6.0 GHz` (`251` pts); 4B: `1.8–3.0 GHz` (`601` pts), both in `openems` and `emerge`.
- **References:** Hammerstad-Jensen synthesized line `Z0 = 49.9981 ohm` (`eps_eff = 2.78657327`); Pozar §8.7 ideal coupled-line 3 dB edges `2260847326.82 Hz` and `2539152673.18 Hz` (plus informational 0.5 dB edges `2280896651.35 Hz` / `2519103348.65 Hz` and Kirschning-Jansen realized parameters).
- **Pass criteria:** Clean 2.5D import (`0` diagnostics, rectangles within `1e-9 m`); 4A `max(|S11|_dB) < -15 dB`; 4B cross-solver 3 dB edge parity `<= 2%` and each solver within `+/-2%` of analytical 3 dB edges.

### 5. `05_sar.json` (`bio_sar_flat_phantom`)
- **Geometry & excitation:** Flat phantom liquid (`0.24 m x 0.16 m x 0.15 m`, `density = 1000 kg/m^3`) modelled with `dispersive_cole_cole` (`eps_r = 4.0` as `eps_infinity`, `delta_eps = 37.576746043823`, `tau_s = 8.0e-12 s`, `alpha = 0.0`, `sigma_s = 0.885059514205 S/m` yielding `41.5` and `0.97 S/m` at `900 MHz`), `2 mm` lossless shell (`eps_r = 3.7`), `149 mm` x-directed dipole (`r = 1.8 mm`, `1 mm` gap) at `15 mm` below liquid (`z = -0.015 m`, balun `0.0833 m` unmodelled), 8-layer PML (`0.05 m` margin), and `1 g` / `10 g` `sar_box` probes.
- **Sweep:** Single frequency `900 MHz` (`openems`, `time_domain_broadband`) with Material Compiler `narrowband_lock`. Two runs: `openems_sar_900mhz` gives the 1 g result (deck `post`), `openems_sar_900mhz_10g` gives the 10 g result (`post_overrides.sar_averaging`), because a run returns one averaging mass.
- **References:** IEEE Std 1528-2013 targets `10.9 W/kg` (`1 g`) and `6.99 W/kg` (`10 g`) per `1 W` forward power (`UNVERIFIED` pending primary standard check).
- **Pass criteria:** `1 g` and `10 g` SAR within `+/-10%` of IEEE 1528 targets; Material Compiler fit error `<= 0.001` logged in `solver_raw.log`.

### 6. `06_slotted_enclosure.json` (`emc_slotted_enclosure`)
- **Geometry & excitation:** `0.3 m x 0.12 m x 0.3 m` PEC cavity with `1.5 mm` walls and a `0.1 m x 0.005 m` front-wall slot. Runs for both `openems` and `emerge`: `se_with_enclosure` and `se_reference_empty` (`1 V/m` `+z` plane wave polarized along `+y`, point probe at `(0,0,0.15) m`), broadband `100–1000 MHz` (`901` pts) plus `dip_window` `690–716 MHz` (`2601` pts at `10 kHz`), and `emission` (internal y-directed `60 mm` dipole at cavity centre, `nf2ff_box`, evaluated at `(0,0,-3.0) m` against CISPR 32 Class A/B and FCC Part 15 Class B masks; one emission run per solver and mask, the Class A and FCC runs using `post_overrides.emc_limit_mask`).
- **References:** Lossless Robinson et al. (1998) dip `-36.2082 dB` at `703149001.8 Hz` (2 dB width `~230 kHz`), broadband SE spot table (`100–1000 MHz`), cavity cutoff `499.654 MHz`, closed `TE101` `706.618 MHz`, and `Q = 100` dip `-8.7666 dB` (`699.774 MHz`, informational); CISPR 32:2015 tables (`UNVERIFIED`) and 47 CFR 15.109 FCC limits (`confirmed_primary`).
- **Pass criteria:** `se_dip_db` within `+/-2 dB` of `-36.2082 dB` per solver; returned EMC `limit_dbuv_m` arrays and `min_margin_db` / `worst_freq_hz` consistent with `limit_tables` within `0.01 dB`.

## Deck-Defined Interpretations

The following thresholds are defined in the benchmark decks because `benchmarks/README.md` and `execution-plan.md` §10 state qualitative or ambiguous criteria:

1. **Deck 1 (`"symmetric doughnut pattern"`):** Interpreted as four blocking checks: azimuthal `phi` variation `<= 0.05 dB`, equatorial `theta` mirror asymmetry `<= 0.05 dB`, polar null depth `>= 30.0 dB` below peak, and peak `theta` within `1.0 deg` of `pi/2`.
2. **Deck 4 (`"Clean 2.5D EDA layer import"` and filter analytical check):** Interpreted as zero import diagnostics and every imported `F.Cu` rectangle matching `layout_rectangles` within `1e-9 m`. Filter passband edges are checked against both cross-solver parity (`<= 2%`) and the Pozar analytical 3 dB edges (`<= 2%`, per the reference register). `line_s11_max_db` is evaluated on `finer_2` without a convergence change limit.
3. **Deck 5 (`"Material Compiler active"` and `dispersive_cole_cole` `eps_infinity`):** Interpreted as `max_abs_rel_error <= 0.001` at `900 MHz` in `solver_raw.log`, and `MaterialSpec.eps_r` (`4.0`) acting as `eps_infinity` for `dispersive_cole_cole`.
4. **Deck 6 (`"CISPR 32 / FCC Part 15 limit-line margin accurate"`):** Interpreted as returned `limit_dbuv_m` arrays matching `limit_tables` within `0.01 dB` at every frequency, `min_margin_db` matching `min(limit_dbuv_m - e_field_dbuv_m)` within `0.01 dB`, and `worst_freq_hz` matching the `argmin` frequency.

Criteria of this kind, and the other threshold or parity criteria (`s21_min_db > -0.1`, `line_s11_max_db < -15`, cross-solver differences, Material Compiler fit error), have `reference_id: null`: the bound in `rule` is the whole criterion and there is no reference value to record. Every other measured quantity has a row in `references`. `se_dip_freq_emerge_hz` is reported for information next to `se_dip_freq_openems_hz`, which carries the reference row.

## Known Risks

- **Deck 1:** Induced-EMF `73.08 + j42.52 ohm` assumes an infinitely thin wire with sinusoidal current; converged thin-wire MoM for finite wire radius yields higher resistance (`~76.8 + j43.4 ohm` at `1e-6 lambda` from a Hallen-equation estimate), so `+/-3%` resistance may not be reachable by `nec2c` (CD-028).
- **Deck 3:** Balanis transmission-line `f0` ignores inset-notch perturbation (~1–2% inherent uncertainty), and peak gain currently lacks an independent published or commercial anchor (`PENDING_HUMAN_SIGNOFF` Gate 4 limitation).
- **Deck 4:** Ideal coupled-line edges neglect modal velocity dispersion, dielectric/conductor loss, and residual open-end error against a `+/-2%` window; the Kirschning-Jansen static values used for the section geometry agreed with an independent finite-difference quasi-static cross-check only to within about `2.5%`; KiCad/GDSII files are pending `4-05`.
- **Deck 5:** IEEE Std 1528-2013 target values (`10.9` and `6.99 W/kg`) are `UNVERIFIED` against the paywalled primary standard; `eps_r` is overloaded as `eps_infinity` (CD-031); the `0.0833 m` balun is omitted.
- **Deck 6:** Lossless Robinson dip (`-36.2 dB`) has only a `~230 kHz` 2 dB bandwidth, requiring `10 kHz` frequency steps and long FDTD ring-down; as a single-mode circuit approximation, `+/-2 dB` agreement at the resonance minimum may not be physically attainable (CD-029). The dip window (`690–716 MHz`) is centred on the model's dip; a solver whose resonance falls outside it fails the criterion. CISPR 32:2015 limits are `UNVERIFIED` pending primary standard inspection. The shielding-effectiveness quantities are read from a point probe, for which the contract has no `results/load` query; their `result_query` (`field_slice`) does not yet state the call parameters (open owner decision, CD-046).

## Rounding Hazard (CD-030)

`emengine.schema.serialize` enforces `FLOAT_DECIMALS = 12` (`round(value, 12)`). Any positive magnitude smaller than `5e-13` rounds to `0.0`, and quantities around `1e-12` retain only 1–2 significant digits:

- Free-space permittivity `eps0` (`~8.8541878188e-12 F/m`) would be corrupted by 12-decimal rounding, and `mu0` (`~1.25663706127e-6 H/m`) would keep only seven significant digits, so neither is stored in `constants`. Derive them in code: `mu0 = eta0_ohm / c0_m_s`, `eps0 = 1.0 / (eta0_ohm * c0_m_s)`.
- `eta0_ohm` corresponds to `mu0 = 1.25663706127e-6 H/m`; the kernel expression evaluator uses the CODATA 2018 value `1.25663706212e-6` (CD-026). The relative difference is below `1e-9` and changes no reference digit quoted in the register.
- Sub-picosecond dispersive relaxation times (`tau_s < 1e-12 s`) cannot be represented faithfully under `round(value, 12)`. In Deck 5, `tau_s = 8.0e-12 s` is exact at the 12th decimal place, but this 12-decimal rounding rule is a contract limitation for faster Debye/Cole-Cole poles.
