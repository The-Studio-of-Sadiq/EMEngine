# packaging — Relocatable Native Installers

## Overview

Ships EMEngine on Windows, macOS, and Linux without Docker, WSL, or global Python. Each native runtime is isolated so OCCT, Gmsh, EMerge/SPARTA, openEMS, and nec2c DLLs cannot collide.

## Interface

- Isolated runtime directories: `runtimes/kernel/` (RPC, build123d, scikit-rf), `runtimes/emerge/` (EMerge, SPARTA, Gmsh), `runtimes/openems/` (openEMS, CSXCAD, native DLLs), `runtimes/nec2c/` (static `nec2c`).
- Windows: Inno Setup installer, per-user install, cache redirects to `%LOCALAPPDATA%\EMEngine\cache`.
- macOS: `.dmg`. Linux: `.AppImage` and `.deb`.
- Runtime registration: `os.add_dll_directory()` at runner startup on Windows.

## Invariants

- No shared `site-packages`; runtimes are relocatable and versioned independently.
- The installer never requires admin rights or MSIX virtualization.
- `PYTHONPYCACHEPREFIX`, Vulkan, and SPARTA shader caches point to the user cache directory.
- Uninstall leaves user projects and runs untouched.
- Attack surface: no auto-run scripts from project folders; installers are signed where the platform supports it.

## Side Effects

- Writes application files, runtime directories, and cache directories.
- Registers Start Menu/desktop entries and file associations for `.emengine`.
- May request network access for optional package downloads (never during install).

## Verification

- Run: installer smoke test on a clean Windows VM without Python installed.
- Relocation test: move the install directory and launch every runtime check.
- DLL collision test: `emengine/health` reports all runtimes true with OCCT, Gmsh, EMerge, openEMS, and nec2c present.
- Uninstall test: projects and `runs/` remain.
