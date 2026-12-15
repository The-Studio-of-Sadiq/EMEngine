# F-006 — Native Packaging, Runtimes, and License Compliance

- **Status:** Draft
- **Owner:** Release lead
- **Stage:** 4
- **Sources:** `docs/EMEngine_Master_Plan.docx` §3.1; `packaging/README.md`; `plan/project-overview.md` §License Model

## Problem

Mixing OCCT, Gmsh, EMerge/SPARTA, openEMS, and nec2c in one Python environment causes DLL collisions and non-relocatable installs. Shipping GPL binaries also creates distribution obligations that process isolation alone does not satisfy.

## Goals / Non-goals

- Relocatable isolated runtimes and per-OS installers.
- No Docker, WSL, or admin-rights requirement.
- Distribution-license compliance.
- Non-goal: cloud installers or container images.

## Requirements

1. Runtime dirs: `runtimes/{kernel,emerge,openems,nec2c}` with independent versions.
2. Windows: Inno Setup per-user install, `os.add_dll_directory()`, cache redirects to `%LOCALAPPDATA%\EMEngine\cache`.
3. macOS `.dmg`; Linux `.AppImage`/`.deb`.
4. Per-OS install, uninstall, relocation, low-privilege, and DLL-collision tests.
5. Release builds cannot enable the mock backend or export fixture data.
6. NOTICE files, third-party license texts, and a written offer of corresponding source for GPL binaries ship with the installer.
7. Signing identity and process are defined per platform; unsigned artifacts are blocked from release.
8. `nec2c` upstream license is verified before it ships as MIT/public domain.

## Contracts Touched

- `packaging/`
- Installer scripts and release pipeline
- `THIRD_PARTY_NOTICES.md`

## Acceptance Criteria

- Clean Windows VM without Python, Docker, or WSL installs and passes `emengine/health`.
- Relocation test: move install dir; all runtimes healthy.
- Uninstall leaves projects and `runs/` intact.
- macOS and Linux install/uninstall tests pass.
- Release artifact contains all required notices and source-offer text.
- Mock flag unavailable in release builds.

## Open Questions

- Per-engine side-load packages versus one installer.
- Signing identities and CI provider.
