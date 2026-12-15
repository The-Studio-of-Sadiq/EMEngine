# fixtures — Contract and Reference Tiers

## Overview

Two fixture tiers with different provenance. Stage 2 consumes only the contract tier. The reference tier proves what the solvers actually produce and is never used as mock data.

## Interface

- `./contract/README.md` — synthetic, frozen payloads for `MockEMEngineClient`.
- `./reference/README.md` — solver-generated outputs with version and checksum provenance.
- `tests/python/fixtures/` — validation, checksum, and parity tests.
- Schema version: `1.0.1`.

## Invariants

- Contract fixtures are hand-authored to the frozen schema and are byte-stable: sorted JSON, 2-space indent, `round(value, 12)`, `-0.0` → `0.0`.
- Reference fixtures are produced only by recorded solver runs; never hand-edited.
- Each tier has its own `manifest.json` with path, SHA-256, schema version, case ID, and provenance (`synthetic` or solver/version).
- Contract fixtures carry real UUIDv7 IDs; reference fixtures reuse the same IDs for the same case.
- No secrets, hostnames, usernames, or machine-specific paths.
- A parity test compares contract and reference data for the same case; it is the only bridge between tiers.

## Side Effects

- Read-only at runtime. Tests must not write into either tree.

## Verification

- Run: `pytest tests/python/fixtures`.
- Schema check: every JSON fixture validates at `1.0.1`.
- Manifest check: `fixtures/contract/manifest.json` and `fixtures/reference/manifest.json` checksums match.
- Parity check: structural diffs zero, numeric deltas within the declared tolerance.
