# Project Overview — EMEngine

> **Status:** Draft — pending EGM Goldfish review
> **Owner:** Project lead
> **Sources:** `docs/EMEngine.docx`, `docs/EMEngine_Master_Plan.docx`, `docs/00_Overview/Master_Comparison_Table.docx`, `docs/06_Open_Source_Alternatives/*`
> **Last updated:** 2026-12-13

## One-Line Thesis

EMEngine is "VS Code + Figma + GitHub for electromagnetics": a procedural, GUI-first, AI-programmable IDE that orchestrates validated open-source solvers and removes the scripting, licensing, and installation friction that keeps engineers out of open-source CEM.

## Problem

Commercial 3D full-wave suites (Ansys HFSS, CST Studio Suite, Altair FEKO, COMSOL, Remcom XFdtd) are quoted per seat, store designs in opaque binary formats, and resist version control and automation. List prices are not public; every vendor row in the master comparison reads "Contact vendor / Not publicly disclosed" as of December 2026.

Free student editions are capped and restricted:
- Ansys AEDT Student: 64k 3D volume / 8k surface elements, Windows installer only.
- CST Learning Edition: 100k hexahedra / 20k second-order tets / 500 CAD faces, Windows only, periodic/unit-cell boundaries and the circuit simulator disabled.
- Feko Student Edition: no mesh limit, but requires university-email registration.
- COMSOL and XFdtd: no free student edition; COMSOL's 14-day trial is barred for thesis work, XFdtd's 30-day trial is subject to U.S. export control.

Open-source solvers (openEMS, EMerge, AWS Palace, NEC-2, MEEP) deliver validated physics at zero cost, but users pay in other currencies: 100–300-line scripts, manual rectilinear meshing, fragmented post-processors, and painful Linux/WSL/Docker setup on Windows laptops.

## Product Thesis

Do not write a new Maxwell solver. Writing a numerically validated FEM/FDTD/MoM kernel is a multi-year CEM effort. Wrap existing engines behind a frozen adapter contract and compete on authoring, reproducibility, automation, and cross-validation.

The architectural pivot is non-negotiable:
- **GUI-first authoring** for 3D antennas, waveguides, filters, PCBs/RFICs, SAR phantoms, and EMC enclosures.
- **Procedural source of truth**: every GUI action mutates human-readable, Pydantic-validated JSON in fixed SI units.
- **AI-native interfaces**: headless `emengine` CLI and local `emengine-mcp` server, with zero baked-in LLM API lock-in.
- **Native performance**: no Docker, no WSL; relocatable runtimes on Windows, Linux, and macOS.

## Target Users

| User | Pain today | EMEngine value |
| --- | --- | --- |
| University labs and EEE students, especially cost-constrained regions | Enterprise licenses unaffordable; student caps at 64k–100k cells | Uncapped, zero-cost, cross-platform GUI without raw-script onboarding |
| IEEE researchers and peer reviewers | Reproducing a paper means rebuilding dimensions from a PDF table | Versioned project + exact parameters + mesh convergence logs + dual-solver verification |
| AI/ML and inverse-design teams | GUI-locked tools resist 10k+ sample generation | Procedural files + headless orchestration for S-parameter/gain datasets |
| Hardware startups and open RFIC/PCB communities | Fragmented open PDK/EDA flows | One coherent environment for KiCad/GDSII 2.5D import and solver runs |

## Competitive Gap

| Capability | Commercial suites | Raw open source | EMEngine |
| --- | --- | --- | --- |
| Procedural CAD-as-code | Partial macros/bolt-ons | Script-only, fragmented | Native `build123d` JSON DAG |
| IDE / plugin ecosystem | Proprietary GUI | None | Native Code - OSS workbench |
| Real-time collaboration | File-based PDM | None | Deferred post-v1.0; UUIDv7 + deterministic JSON prepare it |
| Multi-solver cross-check | Vendor-locked | Manual, incompatible formats | One project, emergent/openEMS/NEC/Palace adapters |
| Community model registry | Closed vendor libraries | Scattered repos | Ed25519-signed `emengine-index` |
| Cost and caps | High; strict student caps | Free, uncapped | Free, uncapped, AGPL/MIT split |

## v1.0 Scope

In scope:
- Four domain profiles: `rf_3d`, `pcb_rfic`, `bio_sar`, `emc_emi`.
- Solvers: EMerge (FEM), openEMS (FDTD), nec2c (wire MoM), Palace local/SSH (FEM HPC).
- Three-process architecture with license isolation.
- Native workbench UI, 3D viewport, inspectors, post-processor, solver monitor, package browser.
- Headless CLI, MCP server, signed package index.
- Windows/macOS/Linux native packaging.

Out of scope for v1.0:
- Live CRDT multiplayer (deferred post-v1.0; schema prepared for Yjs attach).
- Cloud hosting or managed compute.
- A custom Maxwell solver.
- MEEP and Elmer backends.
- Docker/WSL as a required runtime.

## License Model

- Workbench, Python RPC kernel, CLI, and MCP server: AGPL-3.0 over a MIT Code - OSS base.
- Solver/mesher runner shims: MIT, standalone packages, strict process isolation.
- This split is what allows GPL-2.0 (EMerge, Gmsh), GPL-3.0+ (openEMS), Apache-2.0 (Palace), and public-domain (NEC-2) engines to coexist without contaminating the kernel.

## Delivery Model

1. **Stage 1 (baseline, documented):** schema, RPC methods, binary wire formats, subprocess protocols, fixtures. The contract text is frozen at `1.0.0`; no artifacts exist yet.
1a. **Stage 1R (contract re-baseline):** materialize the contract at `1.0.1`, including wire models, contract/reference fixtures, codegen, CI, and the contract-decision log.
2. **Stage 2:** full UI/UX against `IEMEngineClient` with `MockEMEngineClient` and fixtures; no RPC.
3. **Stage 3:** all Python modules, runner shims, CLI, MCP, and package client implemented in parallel; DI swap to `RpcEMEngineClient`.
4. **Stage 4:** incremental verification against the six-benchmark physics gate.

## Success Criteria

- Six benchmarks pass within their published tolerances (`benchmarks/README.md`).
- Stage 2 UI runs with no Python runtime installed.
- Stage 3 swap requires zero UI component edits.
- Install works on a clean Windows machine without Python, Docker, or WSL.
- Every project is inspectable as deterministic JSON and diffable in Git.

## Open Questions

- Exact supported Python language version and minimum OS versions are not specified in the source docs. `[⚠️ UNVERIFIED]`
- Whether the Code - OSS fork pins an upstream release or tracks main is undecided.
- Package-index hosting and key rotation policy are not defined.
- Stage 4 target platform matrix (which OS/GPU combinations must pass) is not defined.
