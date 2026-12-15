# emengine/index — Signed Package Client

## Overview

Client for `emengine-index`, an Ed25519-signed catalog of parametric models, material libraries, PDK stackups, and benchmark cases. Verifies integrity before installing anything into a project.

## Interface

- Catalog entry: `PackageManifest` (`package_id`, `version`, `name`, `kind`, `author`, `sha256`, `ed25519_sig`, `description`).
- `kind`: `parametric_model` | `material_library` | `pdk_stackup` | `benchmark_case`.
- RPC: `emengine/packages/list`, `emengine/packages/install`.

## Invariants

- Install requires both a valid Ed25519 signature and a matching SHA-256; failure returns `PKG_SIGNATURE_INVALID` (`-32015`).
- The trusted public key set ships with the app; users cannot add keys silently.
- Installed content is read-only until explicitly imported into a project.
- Package content never executes during install; CI, not the client, validates builds and benchmarks.

## Side Effects

- Downloads index and package archives over HTTPS.
- Writes to the local package cache and, when requested, the target project.

## Verification

- Run: `pytest tests/index`.
- Negative test: tampered archive and wrong signature both fail closed.
- Offline test: cached index remains usable without network.
