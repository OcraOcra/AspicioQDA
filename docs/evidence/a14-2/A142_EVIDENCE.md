# A14.2 Evidence Record — `Acerca de -> Licencias` UI, Windows `0.1.0` `onedir` Packaging & Cold Smoke Test

- **Date:** `2026-12-14` / `2026-12-15` (UTC)
- **Worktree:** `<worktree-root>`
- **Branch:** `OcraOcra/a14-2`
- **Base Commit (`HEAD`):** `a7713f5` (all A14.2 changes intentionally left **uncommitted** for independent read-only audit and owner acceptance)
- **Validated Runtime Stack:** CPython `3.15.2`, SQLite `3.53.4`, `PySide6-Essentials==6.12.0`, `shiboken6==6.12.0`, `regex==2026.9.29`
- **Packaging Toolchain (isolated `.venv-build` only):** `PyInstaller==6.22.3` (`pyinstaller-hooks-contrib==2026.11`, `altgraph==0.17.5`, `packaging==26.4`, `pefile==2024.8.26`, `pywin32-ctypes==0.2.3`, `setuptools==84.2.1`)

---

## 1. Guardrails & Unchanged Baselines

- **Schema v3 preserved:** Zero migrations or edits in `src/aspicioqda/storage/`.
- **Core layers untouched:** Zero edits in `src/aspicioqda/domain/`, `src/aspicioqda/text/`, `src/aspicioqda/storage/`, `src/aspicioqda/app/`, and `src/aspicioqda/interchange/`.
- **Research baseline untouched:** `docs/research-baseline/**` and `docs/research-baseline/MANIFEST.sha256` verified intact (`manifest complete; every hash matches`).
- **Dependency isolation (`D2=A`):** Zero runtime dependencies added to `pyproject.toml` `[project].dependencies` or `requirements/runtime.txt`; zero contamination of `requirements/dev.txt`. PyInstaller and its transitive closure live strictly in `requirements/packaging.txt` and `.venv-build/` (ignored by `.gitignore`).
- **Git cleanliness (`S6`):** `build/`, `dist/`, `.venv/`, and `.venv-build/` are excluded via `.gitignore` and absent from `git status --porcelain=v1 -uall`.

---

## 2. Changed & Added Files (Uncommitted over `a7713f5`)

### Modified
- `.gitignore` — Added `.venv-build/` ignore rule.
- `THIRD_PARTY_NOTICES.md` — Updated §2.1, §3, and §4 to record `A14.2` inventory (`dist-inventory.json`), `LICENSES/`, `REPLACING_QT.md`, CPython stdlib `_socket`/`_ssl` inventory, verified DLL replacement, and §5.1–§5.5 local verification status (keeping §5.6–§5.9 pending pre-distribution/legal gates).
- `src/aspicioqda/ui/messages.py` — Added pure-ASCII Spanish constants for `Acerca de -> Licencias…` menu and `LicensesDialog`.
- `src/aspicioqda/ui/main_window.py` — Added `self.menu_about` submenu inside `self.menu_file`, `self.action_licenses`, `open_licenses_dialog()`, and `_dismiss_licenses_dialog()` on window shutdown.

### Added
- `src/aspicioqda/ui/licenses_dialog.py` — Accessible, High-Contrast-safe modal `LicensesDialog` (4 read-only `QPlainTextEdit` tabs, `setTabChangesFocus(True)`, `fit_dialog_to_screen`, bundled file loading for source checkout and frozen `onedir` via `Path(sys.executable).resolve().parent` / `sys._MEIPASS` with safe built-in fallbacks, zero `setStyleSheet()`, zero `tr()`, zero system temp files, zero network I/O).
- `tests/ui/test_ui_a142_licenses_dialog.py` — Focused UI tests for menu placement, geometry invariants, content, frozen/fallback lookup, Tab walk, High Contrast safety, modal focus restoration, and High-DPI viewport fit.
- `requirements/packaging.txt` — Exact version pins and SHA-256 hashes for `PyInstaller==6.22.3` and its 6 build-time dependencies.
- `packaging/entry_windows.py` — Frozen GUI entry point matching `python -m aspicioqda.ui`.
- `packaging/version_info.txt` — Windows PE `VSVersionInfo` (`0.1.0.0`, `Marco Javier Artavia Pacheco`, `GPL-3.0-or-later`, zero institutional affiliation).
- `packaging/qt_allowlist.json` — Versioned Qt `6.12.0` / PySide6 `6.12.0` / shiboken6 `6.12.0` allowlist (`allowlist_version: 0.1.0-1`) and forbidden-artifact patterns.
- `packaging/aspicioqda.spec` — PyInstaller `onedir` specification (`console=False`, `upx=False`, strict binary/data allowlist filter).
- `packaging/REPLACING_QT.md` — Standalone LGPL-3.0 Qt6/PySide6/shiboken6 binary replacement instructions shipped inside `dist/AspicioQDA/`.
- `packaging/LICENSES/` — `GPL-3.0-or-later.txt`, `LGPL-3.0-only.txt`, `PSF-2.0.txt`, `REGEX-Apache-2.0-CNRI.txt`, `SQLITE-Public-Domain.txt`, `QT6-THIRD-PARTY-COMPONENTS.txt`.
- `tools/build_windows.py` — Pure-ASCII, `mypy --strict`, `ruff`-clean, network-free, temp-file-free build, audit, `dist-inventory.json`, deterministic ZIP, and SHA-256 manifest script.
- `docs/evidence/a14-2/A142_EVIDENCE.md` — This evidence document.

---

## 3. UI LGPL Gate (`Acerca de -> Licencias`) & Native Windows Geometry

- **Menu Placement:** Inside existing `&Archivo` menu (`self.menu_file`), separated by a divider, as submenu `Acerca de` (`self.menu_about`) -> `Licencias…` (`self.action_licenses`). Enabled both when no project is open and while a project is open (`not self._closing`).
- **Native Windows Geometry (`QT_QPA_PLATFORM=windows`):**
  - Top-level `QMenuBar` menus: **`6`** (`&Archivo`, `&Citas`, `Có&digos`, `&Organizar`, `A&nálisis`, `&Exportar`)
  - `menuBar().minimumSizeHint()`: **`(78, 32)`**
  - `menuBar().sizeHint()`: **`(472, 32)`** (`<= 479 px`)
  - `MainWindow.minimumSizeHint()` across all 5 central tabs (`tab[0]`–`tab[4]`): **`(473, 484)`** (`<= 479 x 495` and `<= 479 x 545`)
  - Global `window.actions()` shortcuts: **`["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]`** (`4` unchanged)
  - `QToolBar`s / `QSplitter`s / central tabs: **`4`** toolbars (`22` actions), **`2`** splitters, **`5`** non-closable tabs
  - `BUSY` widths: `LoadCodeRetrieval = 181 px`, `LoadSearchResults = 158 px`, `LoadComparativeRetrieval = 114 px`, `ExportMemos = 121 px`, `ExportSearchResults = 135 px`, `ExportComparison = 153 px`, `ExportRefiQda = 135 px` (all `<= 181 px`).
- **Native Windows UI Test Run (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process):**
  - Command: `.venv\Scripts\python.exe -I -m pytest tests/ui/test_ui_a142_licenses_dialog.py tests/ui/test_ui_a131_keyboard_focus.py tests/ui/test_ui_a132_accessibility_contrast.py tests/ui/test_ui_a133_high_dpi.py tests/ui/test_ui_a123_exports.py`
  - Result: **`33 passed in 30.03s`** (`test_ui_a142_licenses_dialog.py`: 4, `test_ui_a131_keyboard_focus.py`: 8, `test_ui_a132_accessibility_contrast.py`: 6, `test_ui_a133_high_dpi.py`: 5, `test_ui_a123_exports.py`: 10).

---

## 4. Windows `0.1.0` `onedir` Build & Bundle Inventory

- **Build Command:** `.venv-build\Scripts\python.exe -I tools\build_windows.py`
- **PyInstaller Version:** `6.22.3` (`contrib hooks: 2026.11`, Python `3.15.2`, `upx=False`, `console=False`, PE subsystem `2` = `IMAGE_SUBSYSTEM_WINDOWS_GUI`)
- **Bundle Directory (`dist/AspicioQDA/`):** `59` files, `69,517,165` bytes (`66.30 MiB`)
- **Per-File Inventory (`dist/dist-inventory.json`):**
  - SHA-256: `6d5b4290f55352ff37d58818552cbb27f489ac3c8dc9667a4bf6ff22d7e050a1`
  - Unknown/unclassified files: **`0`**
  - License distribution across the 59 files: `LGPL-3.0-only` (18), `PSF-2.0` (17), `LicenseRef-Microsoft-MSVC-Runtime` (8), `GPL-3.0-or-later` (5), `LicenseRef-Public-Domain` (3), `Apache-2.0` (2), `Apache-2.0 AND CNRI-Python` (2), `LicenseRef-Microsoft-Windows-Runtime` (2), `PSF-2.0 AND BSD-3-Clause` (1), `MIT` (1).
  - Explicitly excluded and verified absent (`0` matches): `Project.xsd`, `Qt6Network.dll`, `QtNetwork`, `tls/`, `networkinformation/`, `Qt6Lottie*`, `Qt6Quick*`, `Qt6Qml*`, `Qt6Svg*`, `Qt6Pdf*`, `Qt6Sql*`, `Qt6WebEngine*`, `Qt6Test*`, `Qt6DBus*`, `Qt6OpenGL*`, `LicenseRef-Qt-Commercial.txt`, `pytest`, `mypy`, `ruff`, `importlinter`, `hypothesis`, `setuptools`, `pip`, `tests/`.
  - Python stdlib `_socket.pyd`, `_ssl.pyd`, and `libssl-3.dll` are retained inside `_internal/` by PyInstaller's CPython stdlib analysis and explicitly inventoried; `aspicioqda` itself never imports `socket`, `ssl`, `urllib`, or `http` (`import-linter`: `8 kept, 0 broken`).
- **Deterministic Archive (`dist/AspicioQDA-0.1.0-win64.zip`):**
  - Size: **`29,901,118` bytes**
  - SHA-256: **`b7a3c7e32599bfe1b2a2d9758d4b9fa9e779d3b8dbfa002de889eef14727b43e`**
  - Per-file SHA-256 manifest: `dist/AspicioQDA-0.1.0-win64.sha256`
- Linux `AppImage` packaging remains explicitly deferred to `1.1`.

---

## 5. `LGPL_COMPLIANCE_CHECKLIST.md` §5 Status & DLL-Replacement Proof

| §5 Item | Verification Requirement | `A14.2` Status | Notes / Evidence |
|---|---|---|---|
| **5.1** | Per-file inventory (`dist-inventory.json`) generated from release candidate | **Verified locally** | `59` files, `0` unknown (`6d5b4290...`) |
| **5.2** | Explicit versioned Qt allowlist check passed | **Verified locally** | `packaging/qt_allowlist.json` (`0.1.0-1`); `0` forbidden DLLs |
| **5.3** | Independent offline operation & socket/endpoint capture verified | **Verified locally** | `0` `Qt6Network`/TLS DLLs, `0` TCP/UDP sockets during `S1`–`S5`; optional firewall-deny run before public upload |
| **5.4** | `LICENSES/`, `THIRD_PARTY_NOTICES`, `Acerca de -> Licencias`, `REPLACING_QT.md` present and matching inventory | **Verified locally** | All present in `dist/AspicioQDA/` and verified live in `LicensesDialog` |
| **5.5** | Qt/PySide6 DLL replacement test passed on release candidate `onedir` artifact | **Verified locally** | See replacement proof below |
| **5.6** | Corresponding Qt/PySide6 source mirror / 3-year written offer live & SHA-256-verified | **Pending** | Pre-distribution release gate |
| **5.7** | Installer/archive & repository/website texts reviewed for zero extra restrictions | **Pending** | Pre-distribution release gate |
| **5.8** | Legal review closed by a qualified person | **Pending** | Pre-distribution / institutional gate |
| **5.9** | Final release sign-off recorded in `docs/release/LICENCE_CHECK_0.1.0.md` | **Pending** | Pre-distribution release gate |

### LGPL DLL-Replacement Proof (`5.5`)
- Unpacked `dist/AspicioQDA-0.1.0-win64.zip` outside the repository and copied it to `%LOCALAPPDATA%\Temp\aspicioqda-010-smoke\AspicioQDA-dll-swap\`.
- Backed up `_internal\PySide6\{Qt6Core.dll, Qt6Gui.dll, Qt6Widgets.dll}` and replaced them with fresh binaries extracted from the SHA-256-verified wheel `<local-wheelhouse>\pyside6_essentials-6.12.0-cp310-abi3-win_amd64.whl` (`sha256:c9a95102aa23c1f86516a30d5a9be37552d324eee7e567eb7508973f1218cb42`):
  - `Qt6Core.dll`: SHA-256 `f57ed38afd95d0306cca9d88d997f639f70c7628a4f1f064eae291d579487121`, replaced timestamp `2026-12-15T00:19:11.6170675Z`
  - `Qt6Gui.dll`: SHA-256 `abd20026e190e8cc69667d1bea042db05cd353cc05e7da74b063c20b7da3f6cd`, replaced timestamp `2026-12-15T00:19:11.7946111Z`
  - `Qt6Widgets.dll`: SHA-256 `2f62cbe2869fff4e20df7369c2786e1ec7ec290d5a63d1371b7f70cf06909c3f`, replaced timestamp `2026-12-15T00:19:11.9272470Z`
- Launched `AspicioQDA-dll-swap\AspicioQDA.exe` (`PID 22152`) with `VIRTUAL_ENV`, `PYTHONPATH`, `PYTHONHOME`, `QT_QPA_PLATFORM`, and `ASPICIOQDA_UI_TEST_PLATFORM` cleared:
  - Confirmed `MainWindow` opened (`Responding=True`), loaded all three replaced DLLs strictly from `...\AspicioQDA-dll-swap\_internal\PySide6\`, and exited cleanly via `WM_CLOSE` (`EXIT_CODE=0`).

---

## 6. Clean-Folder Cold Smoke Test (`S1`–`S6`) on Final `0.1.0` Bundle

Extracted `dist/AspicioQDA-0.1.0-win64.zip` (`b7a3c7e3...`) into clean folder `%LOCALAPPDATA%\Temp\aspicioqda-010-smoke\AspicioQDA\` outside the repository and `.venv`, with `VIRTUAL_ENV`, `PYTHONPATH`, and `PYTHONHOME` cleared.

### Automated / Scripted Frozen-Binary Checks (`AspicioQDA.exe`, `PID 11444`)
- **`S1` Cold launch — PASS:** `AspicioQDA.exe` launched with PE subsystem `2` (zero console window), `MainWindow` responded cleanly, and all `15` loaded Qt6/PySide6/shiboken6 modules resolved strictly under `...\aspicioqda-010-smoke\AspicioQDA\_internal\`.
- **`S2` Core workflow, `Acerca de -> Licencias…`, & schema v3 reopen — PASS:**
  - Opened `Archivo -> Acerca de -> Licencias…` (`Acerca de AspicioQDA — Licencias`): all 4 tabs populated (`Acerca de y componentes`, `Licencia (GPL-3.0)`, `Avisos de terceros`, `Reemplazar Qt (LGPL-3.0)`) and displayed `0.1.0`, `GPL-3.0-or-later`, `PySide6-Essentials==6.12.0`, `LGPL-3.0-only`, `regex==2026.9.29`, and `SQLite 3.53.4`.
  - Opened synthetic schema-v3 project (`smoke_010.aspicio`, UTF-8 `.txt` and `.md`, Spanish diacritics + emoji/ZWJ `U+1F469 U+1F3FD U+200D U+1F52C` + `=1+1` literal text, hierarchical codes, quotations, quotation comment, 2 document groups, linked memo): verified verbatim rendering in `documentText`, `Citas codificadas` count `3`, `Memo Smoke` visible, `Búsqueda` KWIC query `"campo"` -> `1 coincidencia`, `Comparación` tab reachable, and clean `Cerrar proyecto` -> reopen schema-v3 fidelity (`Proyecto abierto: Proyecto Smoke 010`).
- **`S3` REFI-QDA `.qdpx` export & XSD validation — PASS:** Triggered `Exportar -> Exportar paquete REFI-QDA (.qdpx)…` live in `AspicioQDA.exe`, dismissed modal `Informe de exportación REFI-QDA (.qdpx)` dialog, verified `smoke_010.qdpx` (`1,597` bytes, `3` entries, `2` UTF-8 sources preserving ZWJ emoji), and validated `project.qde` offline with `.NET XmlSchemaSet` against `docs/research-baseline/Project.xsd` (`0` schema errors).
- **`S4` `.xlsx` formula guard — PASS:** Triggered `Exportar -> Exportar resultados…` (`smoke_010.xlsx`) live in `AspicioQDA.exe` and verified `xl/worksheets/sheet2.xml` cell `J3` retains literal `'=1+1 fórmula literal'` with style `quotePrefix="1"`.
- **`S5` Privacy & offline checks — PASS:** `0` `Qt6Network`/TLS/venv modules loaded, `0` TCP/UDP sockets (`Get-NetTCPConnection`/`Get-NetUDPEndpoint`), clean `WM_CLOSE` exit (`EXIT_CODE=0`), zero corpus text in console output, and `%TEMP%` clean of `_MEI*` or extracted project/corpus artifacts (smoke directory deleted afterwards).
- **`S6` Clean git tree — PASS:** `HEAD` remains `a7713f5` (`OcraOcra/a14-2`, uncommitted) with zero `build/`, `dist/`, `.venv/`, or `.venv-build/` tracked or untracked.

### Manual Interactive Desktop QA Recommended for Owner Sign-Off
While the automated UIA/Win32 runs above verified live execution of `AspicioQDA.exe`, final visual/desktop sign-off by the owner covers:
1. Interactive Explorer double-click launch of unpacked `AspicioQDA.exe` confirming zero console flash and crisp taskbar/window icon rendering.
2. Visual inspection of `Archivo -> Acerca de -> Licencias…` across High Contrast and 100%–200% Windows DPI scaling and optional firewall-blocked manual smoke verification (§5.3) prior to public distribution.

---

## 7. Full Quality Gate (`.venv\Scripts\python.exe -I tools\check.py`)

Pre-evidence and post-evidence runs on the final uncommitted workspace (`ASPICIOQDA_UI_TEST_PLATFORM` unset):
- `PASS  source scan` — `no forbidden patterns`
- `PASS  research baseline` — `manifest complete; every hash matches`
- `PASS  ruff format` — `361 files already formatted` (post-evidence final tree; `360` pre-evidence)
- `PASS  ruff check` — `All checks passed!`
- `PASS  mypy` — `Success: no issues found in 261 source files`
- `PASS  import-linter` — `Analyzed 132 files, 860 dependencies. Contracts: 8 kept, 0 broken.`
- `PASS  pytest` — `3814 passed, 6 skipped, 97 deselected`
- `PASS  pytest large` — `97 passed, 3820 deselected`

---

## 8. Independent Audit, `NB-1` Remediation, Owner Acceptance & Milestone `A14` Closure (`2026-12-14`)

- **Independent read-only audit (`Aspicio-Auditor`):** Returned **`Verdict: APPROVE WITH NON-BLOCKING FINDINGS`** (`0` blocking findings; `1` non-blocking finding **`NB-1`** flagging 4 machine-local paths in `docs/evidence/a14-2/A142_EVIDENCE.md`).
- **`NB-1` remediation & verification:** Sanitized all 4 flagged paths in `docs/evidence/a14-2/A142_EVIDENCE.md` to neutral placeholders (`<worktree-root>`, `%LOCALAPPDATA%\Temp\aspicioqda-010-smoke\...`, `<local-wheelhouse>\...`) without modifying code, tests, packaging config, or `dist/`. Verified `PATH_SCAN_HITS = 0` across all 20 modified/untracked files and clean static checks (`_scan_sources() == []`, `_baseline_problems() == []`, `ruff format --check .` `361 files already formatted`, `ruff check .` `All checks passed!`, `git diff --check` exit 0).
- **Owner acceptance & formal Milestone `A14` closure (`2026-12-14`):** The owner accepted the `NB-1` remediation without re-running `Aspicio-Auditor`, authorized this strictly local-only final commit for `A14.2` on `OcraOcra/a14-2` (descending from `A14.1` `a7713f5`; zero `git push`, zero remote PRs), and formally closed **Milestone `A14`** (`A14.1` + `A14.2`) as **ACCEPT WITH EXPLICIT LIMITATIONS**.
- **Explicit carried-forward limitations & pre-distribution gates:**
  - `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md` §5.6–§5.9 remain mandatory **pre-public-distribution** gates (only §5.1–§5.5 are verified locally for this uncommitted/local-commit increment).
  - Optional interactive Windows desktop visual QA by the owner on unpacked `AspicioQDA.exe` (Explorer double-click launch, visual inspection of `Archivo -> Acerca de -> Licencias…` under High Contrast and 100%–200% DPI scaling, and optional firewall-blocked run) is recommended prior to any public binary distribution.
  - `docs/research-baseline/Project.xsd` stays test-only (`OQ-18` open in `PROVENANCE.md` / `ROADMAP.md`, omitted from the `0.1.0` bundle); `tr()` i18n and Linux `AppImage` packaging remain deferred to post-`0.1.0` / `1.1`.
  - Native Windows `tests/ui` ran on the focused 5-file regression/feature slice (`33/33 PASS`); whole-directory native Windows `tests/ui` was not re-run in `A14.2`.
