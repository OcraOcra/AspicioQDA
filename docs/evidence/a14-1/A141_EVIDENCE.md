# AspicioQDA Increment A14.1 Evidence Record

Status: **IMPLEMENTED AND VERIFIED LOCALLY — uncommitted on `OcraOcra/a14-1` over `f16a33d` (`D6 = A`), ready for independent read-only audit (`Aspicio-Auditor`).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `<worktree-root>` (`OcraOcra/a14-1`) |
| Branch | `OcraOcra/a14-1` |
| Base commit (`git rev-parse --short HEAD`) | `f16a33d` (`f16a33d82d4c4a6abb91a9af813d5dedb43f3d1a`, unchanged; zero commits created) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Virtual environment & import resolution | Isolated offline Python `3.15.2` `.venv` bootstrapped from CPython `3.15.2` + `<local-wheelhouse>` with hash-pinned `requirements/runtime.txt` and `requirements/dev.txt`, plus offline editable install (`pip install --no-index --no-build-isolation --no-deps -e .`); `aspicioqda.__file__` resolves to `<worktree-root>/src/aspicioqda/__init__.py` (`0.1.0`, `pip check` clean) |
| Runtime versions | CPython `3.15.2 (tags/v3.15.2:5e58eaa, Oct 25 2026, 17:27:03) [MSC v.1951 64 bit (AMD64)]`, SQLite `3.53.4`, Qt `6.12.0`, `PySide6-Essentials==6.12.0`, `shiboken6==6.12.0`, `regex==2026.9.29` |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations) |
| Guardrails respected | Zero commits, pushes, PRs, or public releases (`D6 = A`); zero PyInstaller installation, `.spec` files, or packaging scripts; zero new runtime/dev dependencies; zero edits to `src/aspicioqda/ui/`, `tests/`, accepted ADRs (`docs/decisions/ADR-*.md`), `docs/research-baseline/**` (`MANIFEST.sha256` 100% identical), or historical `docs/evidence/**` / `docs/handoffs/**` |

## 2. Authorized Files Inspected

- `git log dcfa4a0..f16a33d --stat` and A13 evidence records (`docs/evidence/a13-1/A131_EVIDENCE.md`, `docs/evidence/a13-2/A132_EVIDENCE.md`, `docs/evidence/a13-3/A133_EVIDENCE.md`)
- `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`
- `docs/decisions/ADR-001-stack.md`
- `requirements/runtime.txt`, `requirements/dev.txt`
- `docs/research-baseline/PROVENANCE.md`
- `tools/check.py`
- `src/aspicioqda/interchange/refi_export.py` (solely to verify runtime usage of `Project.xsd`)
- Active docs/configuration updated: `CLAUDE.md`, `docs/roadmap/ROADMAP.md`, `docs/product/MVP_SCOPE.md`, `docs/development/PROJECT_HANDOFF.md`, `pyproject.toml`
- Installed `.venv` `.dist-info` metadata via `importlib.metadata` for `PySide6-Essentials`, `shiboken6`, `regex`, and `aspicioqda` (`0.1.0`)

## 3. `Project.xsd` Runtime Usage & `OQ-18` Finding (`D5 = A`)

- **Runtime inspection (`src/aspicioqda/interchange/refi_export.py`):** Verified that `.qdpx` / `project.qde` export uses Python `3.15` standard library modules only (`io`, `re`, `zipfile`, `xml.sax.saxutils`) and does **not** load, open, parse, or reference `Project.xsd` at runtime.
- **Provenance & `OQ-18` inspection (`docs/research-baseline/PROVENANCE.md`, `docs/roadmap/ROADMAP.md`):** `PROVENANCE.md` documents only Stage 2a synthetic Unicode fixtures and the Stage 6a generated large corpus; it contains no provenance or redistribution clearance for `Project.xsd`, and `OQ-18` (XSD redistribution) remains open in `ROADMAP.md` (`M6`).
- **Decision applied:** `docs/research-baseline/Project.xsd` remains strictly **test-only** (for offline schema validation tests from `A12.2`) and is **never bundled** into the packaged executable or Windows `0.1.0` `onedir` distribution. Recorded consistently in `THIRD_PARTY_NOTICES.md`, `docs/development/PROJECT_HANDOFF.md`, and `docs/roadmap/ROADMAP.md`.

## 4. Verified `.dist-info` License Strings & Runtime Audit (`D1 = A`, `D4 = A`)

| Component | Version | Verified `.dist-info` / Runtime Metadata | Packaging / Notes |
|---|---|---|---|
| **`aspicioqda`** | `0.1.0` | `License-Expression: GPL-3.0-or-later`; `License-File: ['LICENSE', 'THIRD_PARTY_NOTICES.md']`; `Author: Marco Javier Artavia Pacheco`; `Project-URL: Repository, https://github.com/OcraOcra/AspicioQDA` | ORCID and institutional affiliation strictly omitted (`CLAUDE.md` L9, `D4 = A`) |
| **`PySide6-Essentials`** | `6.12.0` | `pyside6_essentials-6.12.0.dist-info`: `Name: PySide6_Essentials`; `License: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`; `License-File: LicenseRef-Qt-Commercial.txt`; `Author-email: Qt for Python Team <pyside@qt-project.org>` | Used under `LGPL-3.0-only` (Qt `6.12.0`); `QtCore`/`QtGui`/`QtWidgets` only (`QtTest` tests-only); GPL-only & network/TLS Qt modules excluded |
| **`shiboken6`** | `6.12.0` | `shiboken6-6.12.0.dist-info`: `Name: shiboken6`; `License: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`; `License-File: LicenseRef-Qt-Commercial.txt`; `Author-email: Qt for Python Team <pyside@qt-project.org>` | Used under `LGPL-3.0-only`; dynamically linked in Windows `onedir` (`A14.2`) |
| **`regex`** | `2026.9.29` | `regex-2026.9.29.dist-info`: `Name: regex`; `License-Expression: Apache-2.0 AND CNRI-Python`; `License-File: LICENSE.txt`; `Author-email: Matthew Barnett <regex@mrabarnett.plus.com>`; `Homepage: https://github.com/mrabarnett/mrab-regex` | Derived from CPython 2.6/3.1 `re` (copyright Secret Labs AB, CNRI Python 1.6); additions/alterations Apache-2.0; `text/graphemes.py` only |
| **CPython runtime & stdlib** | `3.15.2` | `PSF-2.0` | Official PSF-signed CPython `3.15.2` Windows x64 runtime |
| **SQLite** | `3.53.4` | `Public Domain` | Embedded `sqlite3.dll` / `_sqlite3.pyd` shipped with CPython `3.15.2` |
| **REFI-QDA 1.0 `Project.xsd`** | `1.0` | Rotterdam Exchange Format Initiative (`urn:QDA-XML:project:1.0`) | **Test-only** (`OQ-18` open); **not bundled** at runtime |
| **Rust crates** | `N/A` | **`N/A` (none present)** | Zero Rust crates in `pyproject.toml` or `requirements/runtime.txt` *(dev-only `mypy` transitive `ast_serialize==0.13.1` is never shipped)* |

- **`LICENSE`:** Generated by prepending AspicioQDA copyright (`Copyright (C) 2026 Marco Javier Artavia Pacheco`), `SPDX-License-Identifier: GPL-3.0-or-later`, and FSF GPL-3.0-or-later grant directly to the byte-verbatim 674-line GNU GPL v3.0 text (verified SHA-256 `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986`; total 693 lines, LF line endings, zero trailing whitespace).
- **Public release files created:** `LICENSE`, `THIRD_PARTY_NOTICES.md`, `CITATION.cff` (`cff-version: 1.2.0`, `version: "0.1.0"`, `date-released: "2026-12-14"`, `license: GPL-3.0-or-later`, author `Marco Javier Artavia Pacheco`, no ORCID, no affiliation), `CONTRIBUTING.md`, and `README.md`.

## 5. A13 Closure, Scope Amendments & `LGPL_COMPLIANCE_CHECKLIST.md` §5 Status (`D1`, `D2`, `D5`)

- **A13 closure recorded (`2026-12-14`):** Updated `docs/development/PROJECT_HANDOFF.md` (§§1, 3, 4.1, 5.1, 5.2, 5.6, 6, 8, 10), `docs/roadmap/ROADMAP.md`, and `docs/product/MVP_SCOPE.md` to record **Milestone `A13` formally closed at `f16a33d`** (stack `39b6119` -> `e300dbb` `A13.1` -> `e077592` `A13.2` -> `f16a33d` `A13.3`) with independent audits and owner manual Windows 11 desktop QA sign-off (**High Contrast**, **200% DPI**, **Windows Narrator UIA verification PASS**).
- **Owner scope amendments (`2026-12-14`) & `A14.2` packaging context:** Recorded in `MVP_SCOPE.md`, `ROADMAP.md`, and `PROJECT_HANDOFF.md` that **`tr()` UI string translatability / i18n (`MVP_SCOPE.md` A13)** and **Linux `AppImage` packaging** are deferred to **post-`0.1.0` / `1.1`**, while Windows `0.1.0` packaging (`A14.2`) is authorized for **`onedir`** (`AspicioQDA-0.1.0-win64.zip`) with pinned `PyInstaller` strictly outside runtime dependencies (`requirements/packaging.txt` / isolated build venv).
- **`LGPL_COMPLIANCE_CHECKLIST.md` §5 status:** All 9 §5 release-verification items remain open prior to public binary distribution and are tracked explicitly in `THIRD_PARTY_NOTICES.md` §4:
  - `A14.1` delivered repository `LICENSE` and `THIRD_PARTY_NOTICES.md` (including Qt6 third-party notices and Windows `onedir` `<install-dir>\_internal\PySide6\` / `_internal\shiboken6\` DLL-replacement instructions).
  - **`A14.2`** schedules `Acerca de -> Licencias` UI screen, Windows `onedir` `dist-inventory.json`, versioned Qt module allowlist check, `LICENSES/` + `REPLACING_QT.md`, Qt/PySide6 DLL-replacement test, and independent offline socket verification.
  - Corresponding source mirror / 3-year offer, distribution text review, qualified legal review, and `docs/release/LICENCE_CHECK_0.1.0.md` remain mandatory pre-distribution release gates.

## 6. Path Sanitization & Read-Only Append-Only Inventory (`D3 = A`)

### 6.1 Sanitized Active Docs & Configuration (0 Remaining Machine-Local Paths)

| File & Line | Replacement Applied |
|---|---|
| `CLAUDE.md:7` | `<external-research-workspace>/ATLASti_Recon` |
| `docs/product/MVP_SCOPE.md:4` | `<external-research-workspace>/ATLASti_Recon/06_specs/REQUIREMENTS_V0.1.md` |
| `docs/roadmap/ROADMAP.md:23` | `<external-spikes-workspace>/m0b/LGPL_LICENCE_AUDIT.md` |
| `docs/roadmap/ROADMAP.md:27` | `<external-research-workspace>/ATLASti_Recon/00_admin/legal-review.md` |
| `requirements/runtime.txt:5` | `--find-links <local-wheelhouse>` |
| `requirements/dev.txt:5` | `--find-links <local-wheelhouse>` |

Post-edit automated scan across `CLAUDE.md`, `docs/roadmap/ROADMAP.md`, `docs/product/MVP_SCOPE.md`, `docs/development/PROJECT_HANDOFF.md`, `pyproject.toml`, `requirements/runtime.txt`, `requirements/dev.txt`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `CITATION.cff`, `CONTRIBUTING.md`, `README.md`, and `docs/evidence/a14-1/A141_EVIDENCE.md`: **0** remaining machine-local paths or local usernames (excluding the approved public author metadata `Marco Javier Artavia Pacheco` and `https://github.com/OcraOcra/AspicioQDA`, plus public branch identifiers `OcraOcra/*`).

### 6.2 Untouched Append-Only & Immutable Files Logged for Future Public-Export Scrub

Read-only scan results (zero edits made to any file below):

- **`docs/evidence/**` (24 files, 213 lines):**
  - `docs/evidence/a8-1/A81_EVIDENCE.md`: 13 lines
  - `docs/evidence/a8-2/A82_EVIDENCE.md`: 11 lines
  - `docs/evidence/a8-3/A83_EVIDENCE.md`: 12 lines
  - `docs/evidence/a9-3d/A93D_ACCEPTANCE.md`: 1 line
  - `docs/evidence/a9-3e/A93E_EVIDENCE.md`: 1 line
  - `docs/evidence/a9-3e/gate_logs/investigation_ab_a92f_baseline_vs_current.jsonl`: 20 lines
  - `docs/evidence/a9-3e/gate_logs/quality_gate_run1_FAILED.log`: 12 lines
  - `docs/evidence/a9-3e/gate_logs/quality_gate_run2_FAILED_abrupt_exit.log`: 2 lines
  - `docs/evidence/a9-3e/lifetime_driver.py.txt`: 1 line
  - `docs/evidence/a9-3e/lifetime_driver_production.py.txt`: 2 lines
  - `docs/evidence/a9-3e/lifetime_harness_production.py.txt`: 1 line
  - `docs/evidence/a9-4/A94_EVIDENCE.md`: 1 line
  - `docs/evidence/a10-1/A101_EVIDENCE.md`: 9 lines
  - `docs/evidence/a10-2/A102_EVIDENCE.md`: 12 lines
  - `docs/evidence/a10-3/A103_EVIDENCE.md`: 14 lines
  - `docs/evidence/a11-1/A111_EVIDENCE.md`: 12 lines
  - `docs/evidence/a11-2/A112_EVIDENCE.md`: 9 lines
  - `docs/evidence/a11-3/A113_EVIDENCE.md`: 15 lines
  - `docs/evidence/a12-1/A121_EVIDENCE.md`: 6 lines
  - `docs/evidence/a12-2/A122_EVIDENCE.md`: 8 lines
  - `docs/evidence/a12-3/A123_EVIDENCE.md`: 15 lines
  - `docs/evidence/a13-1/A131_EVIDENCE.md`: 12 lines
  - `docs/evidence/a13-2/A132_EVIDENCE.md`: 12 lines
  - `docs/evidence/a13-3/A133_EVIDENCE.md`: 12 lines
- **`docs/handoffs/**` (0 files, 0 lines):** `docs/handoffs/STAGE5_TO_STAGE6.md` has 0 hits.
- **`docs/research-baseline/**` provenance (immutable; 2 files, 10 lines):**
  - `docs/research-baseline/PROVENANCE.md`: 6 lines
  - `docs/research-baseline/harness/PROVENANCE.md`: 4 lines
- **Out-of-scope untouched docs noted for owner awareness (2 files, 8 lines):**
  - `docs/decisions/ADR-001-stack.md`: 7 lines (accepted ADR referencing `AspicioQDA_spikes` and `%LOCALAPPDATA%`; untouched per `CLAUDE.md` / `AGENTS.md`)
  - `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`: 1 line (`AspicioQDA_spikes/m0b/LGPL_LICENCE_AUDIT.md`; outside D3=A edited target list)

## 7. Complete File Inventory (Uncommitted on `OcraOcra/a14-1` over `f16a33d`)

### Modified Tracked Files (7)
- `CLAUDE.md`
- `pyproject.toml`
- `requirements/runtime.txt`
- `requirements/dev.txt`
- `docs/development/PROJECT_HANDOFF.md`
- `docs/product/MVP_SCOPE.md`
- `docs/roadmap/ROADMAP.md`

### Created Untracked Files (6)
- `LICENSE`
- `THIRD_PARTY_NOTICES.md`
- `CITATION.cff`
- `CONTRIBUTING.md`
- `README.md`
- `docs/evidence/a14-1/A141_EVIDENCE.md`

## 8. Quality Gate Verification (`tools/check.py` 8/8 PASS)

Command executed unsandboxed (`TMPDIR`, `TEMP`, `TMP` set to user `%LOCALAPPDATA%\Temp`, `ASPICIOQDA_UI_TEST_PLATFORM` unset) both prior to writing this evidence file (Run #1, exit `0`, `8/8 PASS`) and **after** writing `docs/evidence/a14-1/A141_EVIDENCE.md` (Run #2, final tree verification):

```powershell
.venv\Scripts\python.exe -I tools\check.py
```

Result on final post-evidence tree: **Exit code 0 — 8/8 PASS**:

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `355 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 258 source files` |
| `import-linter` | **PASS** | `Analyzed 131 files, 850 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3810 passed, 6 skipped, 97 deselected` |
| `pytest large` (`-m large`) | **PASS** | `97 passed, 3816 deselected` |

*(Pre-evidence Run #1 produced matching results prior to creating this evidence file: `354 files already formatted`, `258` mypy source files, `131` import-linter files / `850` dependencies / `8 kept, 0 broken`, `3810 passed, 6 skipped, 97 deselected` in `609.13s`, `97 passed, 3816 deselected` in `691.69s`, total `21m47s`. The 6 skipped non-large tests are the standard offscreen/privilege guards: 2 Windows symlink privilege skips, 2 `A9.3c3.2` native focus skips, and 2 native-only geometry/DPI skips in `test_ui_a93c3_geometry.py` and `test_ui_a133_high_dpi.py`.)*
