# Third-Party Notices and Distribution Compliance

**Project:** AspicioQDA (provisional name), version `0.1.0`  
**Copyright:** Copyright (C) 2026 Marco Javier Artavia Pacheco  
**License:** `GPL-3.0-or-later` (see [LICENSE](LICENSE))  
**Repository:** <https://github.com/OcraOcra/AspicioQDA>

AspicioQDA is an independent software project. No affiliation with or endorsement by The Qt Company, the Python Software Foundation, or any qualitative data analysis vendor is implied. No use of the Qt name or logo is made in a manner implying endorsement.

In accordance with LGPL-3.0 obligations (`docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`), AspicioQDA imposes **no extra restrictions** on users' rights under the GNU Lesser General Public License version 3 (`LGPL-3.0-only`): nothing in AspicioQDA or its distribution terms forbids modifying the dynamically linked Qt / PySide6 / shiboken6 libraries or reverse engineering for debugging such modifications.

---

## 1. Runtime Components Summary

| Component | Version | Upstream License / Verified Metadata | Usage Scope | Bundled in Runtime Package? |
|---|---|---|---|---|
| **PySide6-Essentials** (Qt 6.12.0) | `6.12.0` | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (used under `LGPL-3.0-only`) | GUI layer (`src/aspicioqda/ui/`) using `QtCore`, `QtGui`, `QtWidgets` (`QtTest` tests-only) | Yes (dynamically linked `onedir` in `A14.2`, excluding GPL-only & network/TLS modules) |
| **shiboken6** | `6.12.0` | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (used under `LGPL-3.0-only`) | Python/C++ binding runtime for `PySide6-Essentials` | Yes (dynamically linked `onedir` in `A14.2`) |
| **regex** | `2026.9.29` | `Apache-2.0 AND CNRI-Python` | Grapheme segmentation (`src/aspicioqda/text/graphemes.py` only) | Yes |
| **CPython runtime & stdlib** | `3.15.2` | `PSF-2.0` | Application runtime (`>=3.15,<3.16`, MSC v.1951 x64) | Yes (via frozen `onedir` runtime in `A14.2`) |
| **SQLite** | `3.53.4` | `Public Domain` | Embedded relational storage engine (`sqlite3.dll` / `_sqlite3.pyd` from official PSF CPython 3.15.2 build) | Yes |
| **REFI-QDA 1.0 `Project.xsd`** | `1.0` | Rotterdam Exchange Format Initiative (`urn:QDA-XML:project:1.0`) | **Test-only** offline XSD validation (`docs/research-baseline/Project.xsd`) | **No** (not loaded at runtime; `OQ-18` open) |
| **Rust crates** | `N/A` | `N/A` (none present) | None present in runtime code or `requirements/runtime.txt` | **No** |

---

## 2. Verified Runtime Component Details

### 2.1 Qt 6.12.0, `PySide6-Essentials==6.12.0`, and `shiboken6==6.12.0`

- **Verified `.dist-info` metadata (`pyside6_essentials-6.12.0.dist-info`, `shiboken6-6.12.0.dist-info`):**
  - `Name`: `PySide6_Essentials` (`6.12.0`), `shiboken6` (`6.12.0`)
  - `License`: `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`
  - `License-File`: `LicenseRef-Qt-Commercial.txt` *(included by upstream PyPI wheels for commercial Qt licensees; AspicioQDA uses no commercial Qt license and relies solely on `LGPL-3.0-only`)*
  - `Author-email`: `Qt for Python Team <pyside@qt-project.org>`
  - `Homepage`: <https://pyside.org>
  - `Documentation`: <https://doc.qt.io/qtforpython>
  - `Repository`: <https://code.qt.io/cgit/pyside/pyside-setup.git/>
- **Pinned Windows x64 (`cp310-abi3`) wheel SHA-256 digests (`requirements/runtime.txt`):**
  - `PySide6-Essentials==6.12.0`: `sha256:c9a95102aa23c1f86516a30d5a9be37552d324eee7e567eb7508973f1218cb42`
  - `shiboken6==6.12.0`: `sha256:a1906cb8116869178c64b6bab52623bbc8b4ceed7b30bfc3c9aa0f6e67f6438e`
- **Restricted Qt module policy (`docs/decisions/ADR-001-stack.md`, `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md` §1):**
  - Application source under `src/aspicioqda/` imports strictly `PySide6.QtCore`, `PySide6.QtGui`, and `PySide6.QtWidgets` (`PySide6.QtTest` is permitted in automated tests only). This is enforced automatically by `tools/check.py` and `import-linter`.
  - `PySide6-Addons` is not installed.
  - `QtNetwork` and Qt TLS plugins are excluded where feasible in packaging; offline no-network operation is enforced separately via `import-linter` (banning Python network modules) and release verification.
  - Upstream `PySide6-Essentials` wheels contain modules licensed solely under `GPL-3.0-only` (such as `Qt6Lottie*`, `Qt6QuickTimeline*`, `Qt6QmlCompiler*`, Quick 3D, Virtual Keyboard, and Graphs). Those GPL-only Qt libraries are **never** imported by AspicioQDA and must **never** be bundled into distribution packages (`A14.2` release allowlist gate).
- **Third-party libraries embedded inside Qt 6.12.0 binaries (`LGPL_COMPLIANCE_CHECKLIST.md` §2):**
  - Qt 6 binaries incorporate third-party components including FreeType (*Portions of this software are copyright The FreeType Project, `www.freetype.org`*, FreeType License), libjpeg-turbo / Independent JPEG Group (IJG acknowledgement), libpng, libtiff, libwebp, HarfBuzz, zlib, PCRE2, double-conversion, and Unicode Character Database data, alongside Microsoft Visual C++ Redistributable runtime components on Windows.
  - In `A14.2`, the Windows `0.1.0` `onedir` build (`tools/build_windows.py`, `packaging/aspicioqda.spec`, `packaging/qt_allowlist.json`) generates the exact per-file inventory (`dist/dist-inventory.json`), bundles `LICENSES/` (`GPL-3.0-or-later.txt`, `LGPL-3.0-only.txt`, `PSF-2.0.txt`, `REGEX-Apache-2.0-CNRI.txt`, `SQLITE-Public-Domain.txt`, `QT6-THIRD-PARTY-COMPONENTS.txt`), and enforces the Qt allowlist (zero `Qt6Network.dll`, zero TLS/network plugins, zero GPL-only Qt libraries, and zero `LicenseRef-Qt-Commercial.txt` in `dist/AspicioQDA/`). PyInstaller retains CPython's transitive stdlib extensions (`_socket.pyd`, `_ssl.pyd`, `libssl-3.dll`) inside `_internal/`, while `aspicioqda` itself contains zero imports of `socket`, `ssl`, `urllib`, or `http` (enforced by `import-linter`) and opens zero TCP/UDP sockets at runtime.
- **Corresponding source availability (`LGPL_COMPLIANCE_CHECKLIST.md` §4):**
  - Upstream source repositories for exact versions `Qt 6.12.0`, `PySide6-Essentials 6.12.0`, and `shiboken6 6.12.0` are <https://code.qt.io/cgit/pyside/pyside-setup.git/> and <https://download.qt.io/official_releases/qt/6.12/6.12.0/>.
  - Before any public binary distribution of AspicioQDA, a project-operated SHA-256-verified mirror of the exact Qt `6.12.0` and PySide6/shiboken6 `6.12.0` source archives and/or a written offer valid for at least three years must be published and linked from the distribution package and `Acerca de -> Licencias`.

### 2.2 `regex==2026.9.29`

- **Verified `.dist-info` metadata (`regex-2026.9.29.dist-info`):**
  - `Name`: `regex`
  - `Version`: `2026.9.29`
  - `License-Expression`: `Apache-2.0 AND CNRI-Python`
  - `License-File`: `LICENSE.txt`
  - `Author-email`: `Matthew Barnett <regex@mrabarnett.plus.com>`
  - `Homepage`: <https://github.com/mrabarnett/mrab-regex>
- **Attribution (`regex-2026.9.29.dist-info/licenses/LICENSE.txt`):**
  - Derived from the `re` module of CPython 2.6 and CPython 3.1, copyright (c) 1998-2001 by Secret Labs AB and licensed under CNRI's Python 1.6 license.
  - All additions and alterations are licensed under the Apache License, Version 2.0.
- **Pinned wheel SHA-256 (`requirements/runtime.txt`):**
  - `sha256:b3e445b66c80b4eb4234e855ce94d9adc183eedbd632816228d89930b91b2c5b`
- **Usage scope:** Imported exclusively in `src/aspicioqda/text/graphemes.py` for UAX #29 grapheme cluster boundary detection (`tools/check.py` + `import-linter`).

### 2.3 Python `3.15.2` Runtime and Standard Library

- **Verified runtime:** CPython `3.15.2 (tags/v3.15.2:5e58eaa, Oct 25 2026, 17:27:03) [MSC v.1951 64 bit (AMD64)]`.
- **License:** Python Software Foundation License Version 2 (`PSF-2.0`).
- **Source:** Official PSF-signed python.org distribution (<https://www.python.org/>).

### 2.4 SQLite `3.53.4`

- **Verified runtime:** SQLite `3.53.4` (`sqlite3.dll` and `_sqlite3.pyd` bundled with the official PSF-signed CPython `3.15.2` Windows x64 build; `docs/decisions/ADR-001-stack.md`, `docs/decisions/ADR-004-sqlite-persistence.md`).
- **License:** Public Domain (<https://www.sqlite.org/copyright.html>).

### 2.5 REFI-QDA `1.0` (`Project.xsd`) Attribution and Test-Only Status

- **Specification / Schema:** REFI-QDA 1.0 XML Schema (`urn:QDA-XML:project:1.0`), published by the Rotterdam Exchange Format Initiative (<https://www.qdasoftware.org/>).
- **Verified runtime & provenance status (`D5`):**
  - Inspection of `src/aspicioqda/interchange/refi_export.py` confirms that AspicioQDA's `.qdpx` exporter serializes `project.qde` using Python 3.15 standard library modules only (`io`, `re`, `zipfile`, `xml.sax.saxutils`) and does **not** load, open, parse, or reference `Project.xsd` at runtime.
  - Inspection of `docs/research-baseline/PROVENANCE.md` confirms it documents only synthetic Unicode fixtures (Stage 2a) and the generated large corpus (Stage 6a); open question **`OQ-18`** (XSD redistribution clearance, `docs/roadmap/ROADMAP.md` `M6`) remains unresolved.
  - Consequently, `docs/research-baseline/Project.xsd` is kept strictly **test-only** (for offline schema validation tests added in `A12.2`) and is **not bundled** into the AspicioQDA `0.1.0` executable or distribution archive.

### 2.6 Rust Crates

- **`N/A` (none present).** AspicioQDA contains no Rust code and declares no Rust crates in `pyproject.toml` or `requirements/runtime.txt`. *(Development-only `ast_serialize==0.13.1` in `requirements/dev.txt`, pulled transitively by `mypy`, includes a `crates/LICENSE` notice in the development virtual environment; development tools are never shipped in runtime distributions.)*

---

## 3. Windows `onedir` Qt6 / PySide6 DLL Replacement Instructions

Per `docs/decisions/ADR-001-stack.md` and `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md` §3, Windows `0.1.0` distribution builds (`A14.2`, `AspicioQDA-0.1.0-win64.zip`) use PyInstaller **`onedir`** mode exclusively (never one-file mode or static Qt linking) so users can inspect and replace the dynamically linked LGPL-3.0 Qt6, PySide6, and shiboken6 libraries.

### Expected Binary Compatibility (ABI)

- **Operating System & Architecture:** Windows 64-bit (`x86_64` / `AMD64`)
- **Python ABI:** CPython `3.15.2` (MSC v.1951, `cp310-abi3`)
- **Qt / Binding Versions:** `Qt 6.12.0`, `PySide6-Essentials 6.12.0`, `shiboken6 6.12.0`
- **Installation Paths (`onedir`):**
  - `<install-dir>\_internal\PySide6\` (`Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`, `PySide6` `.pyd` bindings, and `plugins\platforms\`, `plugins\styles\`, `plugins\imageformats\`)
  - `<install-dir>\_internal\shiboken6\` (`shiboken6.abi3.dll` and `Shiboken.pyd`)

### Replacement Procedure

1. **Close AspicioQDA** completely so no `.dll` or `.pyd` file is locked by the OS.
2. **Obtain or build compatible unmodified binaries** from the official upstream Qt `6.12.0` / PySide6 `6.12.0` / shiboken6 `6.12.0` source targeting Windows x64 (MSVC v.1951 / `cp310-abi3`), or download an official compatible wheel of the matching version.
3. **Back up the existing directories** `<install-dir>\_internal\PySide6\` and `<install-dir>\_internal\shiboken6\` before modifying any file.
4. **Replace the dynamic libraries** (e.g., `Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`, Qt platform/style/imageformat plugin DLLs, or compatible `PySide6`/`shiboken6` binaries) inside `<install-dir>\_internal\PySide6\` and `<install-dir>\_internal\shiboken6\`, preserving the exact directory structure and filenames.
5. **Launch `AspicioQDA.exe`** and verify that the application starts, displays the Spanish user interface, opens a synthetic project, and renders documents normally.

AspicioQDA applies no integrity check or executable signature enforcement that prevents launching with user-replaced Qt6, PySide6, or shiboken6 shared libraries. Standalone `REPLACING_QT.md` sits inside `<install-dir>` (and inside the `Acerca de -> Licencias…` dialog), and replacement of `Qt6Core.dll`, `Qt6Gui.dll`, and `Qt6Widgets.dll` from the SHA-256-verified `PySide6-Essentials==6.12.0` wheel is verified in `A14.2`.

---

## 4. `LGPL_COMPLIANCE_CHECKLIST.md` §5 Release-Verification Status

`A14.1` and `A14.2` prepare repository license files, the `Acerca de -> Licencias` dialog, and the local Windows `0.1.0` `onedir` release candidate (`dist/AspicioQDA-0.1.0-win64.zip`). **No public binary distribution is permitted until ALL §5 release-verification items below (including §5.6–§5.9) are completed, verified, and signed off.**

| §5 Item | Requirement (`LGPL_COMPLIANCE_CHECKLIST.md`) | Status at `A14.2` | Scheduled Stage / Gate |
|---|---|---|---|
| **5.1** | Per-file release inventory (`dist-inventory.json`) generated from release candidate artifacts | **Verified locally** (`dist/dist-inventory.json`, 59 files, 0 unknown) | Completed in `A14.2`; re-verify per release tag |
| **5.2** | Versioned Qt module allowlist check passed (zero GPL-only or unreviewed Qt modules) | **Verified locally** (`packaging/qt_allowlist.json` `0.1.0-1`; 0 forbidden DLLs) | Completed in `A14.2` |
| **5.3** | Independent offline operation & socket/endpoint capture verified on release candidate | **Verified locally** (`S5`: 0 `Qt6Network`/TLS DLLs, 0 TCP/UDP sockets on live `.exe`; CPython stdlib `_socket`/`_ssl` inventoried as unused by `aspicioqda`) | Optional firewall-deny capture before public upload |
| **5.4** | `LICENSES/`, `THIRD_PARTY_NOTICES`, `Acerca de -> Licencias` UI screen, and `REPLACING_QT.md` present and matching inventory | **Verified locally** (`LICENSE`, `THIRD_PARTY_NOTICES.md`, `REPLACING_QT.md`, `LICENSES/*`, and `Archivo -> Acerca de -> Licencias`) | Completed in `A14.2` |
| **5.5** | Qt/PySide6 DLL replacement test passed on release candidate `onedir` artifact | **Verified locally** (`Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll` replaced from SHA-256-verified wheel; relaunch & clean exit 0) | Completed in `A14.2` |
| **5.6** | Corresponding Qt/PySide6 source mirror / 3-year written offer live and SHA-256-verified | **Pending** | Pre-distribution release gate |
| **5.7** | Installer/archive and repository/website texts reviewed for zero extra restrictions | **Pending** | Pre-distribution release gate |
| **5.8** | Legal review closed by a qualified person | **Pending** | Pre-distribution / institutional gate |
| **5.9** | Final release sign-off recorded in `docs/release/LICENCE_CHECK_0.1.0.md` | **Pending** | Pre-distribution release gate |
