# Contributing to AspicioQDA

Thank you for your interest in contributing to **AspicioQDA** (provisional name). Before opening an issue or preparing a patch, please read `CLAUDE.md` and `docs/development/PROJECT_HANDOFF.md` carefully. `CLAUDE.md` is the supreme engineering authority in this repository.

---

## 1. Independence and Clean-Room Rules

- AspicioQDA is an **independent, original project**. It is not LucemQDA, not QualCoder-derived, and not an ATLAS.ti fork.
- **Never** access, copy, translate, or reference LucemQDA or QualCoder code, assets, or designs.
- **Never** copy ATLAS.ti code, binaries, strings, icons, screenshots, or internal schemas.
- **Never** imply institutional affiliation or endorsement (see `CLAUDE.md`).

---

## 2. Hard Invariants (Enforced by the Quality Gate)

Every change must preserve the core architectural, privacy, and Unicode contracts:

1. **Offline only (`docs/architecture/PRIVACY_SECURITY.md`):** Zero network I/O, zero telemetry, zero automatic updates. Standard library and third-party network modules (`socket`, `ssl`, `urllib`, `http`, `ftplib`, `smtplib`, `xmlrpc`, `requests`, `httpx`, `urllib3`, `aiohttp`) and AI/LLM frameworks are forbidden by `import-linter`.
2. **No system temporary files for research content (`PRIVACY_SECURITY.md` P4):** `tempfile` is banned in `src/aspicioqda/` by Ruff (`TID251`) and `tools/check.py`.
3. **Layer boundaries (`docs/architecture/ARCHITECTURE.md` §2, `pyproject.toml`):**
   - `ui -> interchange -> app -> (text | storage) -> domain`
   - Qt imports (`PySide6.QtCore`, `PySide6.QtGui`, `PySide6.QtWidgets`; `QtTest` in `tests/` only) are allowed strictly in `src/aspicioqda/ui/`.
   - `sqlite3` is allowed strictly in `src/aspicioqda/storage/` (connections opened only in `storage/connection.py`).
   - `regex` is allowed strictly in `src/aspicioqda/text/graphemes.py`.
4. **Exact Unicode & quotation anchors (`docs/architecture/UNICODE_CONTRACT.md`, ADR-002/003):** Never silently normalize stored text. Quotation offsets are exact `[start, end)` Unicode code-point intervals bound to a revision ID and SHA-256 text hash. Non-representable conversions fail closed.
5. **Single writer & transactional commands (`docs/architecture/DATA_MODEL.md`, ADR-004):** All mutations run inside an application command using explicit SQLite transactions (`BEGIN IMMEDIATE`). `Connection.commit()`, `Connection.rollback()`, `executescript()`, `load_extension`, and `writable_schema` are forbidden in `src/`.
6. **Language policy:**
   - Code, identifiers, docstrings, comments, tests, documentation, evidence records, and commit messages are written strictly in **English**.
   - User-facing UI copy is **Spanish-first**.
   - Python source files under `src/`, `tests/`, and `tools/` must stay **pure ASCII** (write non-ASCII characters as `\uXXXX` / `\UXXXXXXXX` escapes; only `§` in document references is excepted by `tools/check.py`).
7. **Synthetic data only:** Never place, open, or test against real qualitative research data in the repository. Research-baseline fixtures live exclusively under `docs/research-baseline/` and are **immutable** (verified against `docs/research-baseline/MANIFEST.sha256` on every quality-gate run).

---

## 3. Local Development Setup (Windows, Python 3.15.2)

AspicioQDA requires **Python 3.15** (`>=3.15,<3.16`; validated runtime `3.15.2` with SQLite `3.53.4`).

1. Create an isolated virtual environment:

   ```powershell
   py -3.15 -m venv .venv
   ```

2. Install exact hash-pinned runtime and development dependencies offline from a local wheelhouse:

   ```powershell
   .venv\Scripts\python.exe -I -m pip install --require-hashes --only-binary=:all: --no-index --find-links <local-wheelhouse> -r requirements\runtime.txt -r requirements\dev.txt
   ```

3. Install the repository package in editable mode without network access:

   ```powershell
   .venv\Scripts\python.exe -I -m pip install --no-index --no-build-isolation --no-deps -e .
   ```

4. Launch the desktop UI with synthetic test data:

   ```powershell
   .venv\Scripts\python.exe -m aspicioqda.ui
   ```

---

## 4. Verification & Quality Gate

Run all checks using the repository `.venv` in isolated mode (`-I`):

- **Full quality gate (8/8 checks — source scan, research baseline SHA-256 manifest, `ruff format --check`, `ruff check`, `mypy --strict`, `import-linter` 8 contracts, `pytest -m "not large"`, `pytest -m large`):**

  ```powershell
  .venv\Scripts\python.exe -I tools\check.py
  ```

- **Focused pytest run:**

  ```powershell
  .venv\Scripts\python.exe -I -m pytest <path>
  ```

- **Native Windows UI tests** (start a **fresh** pytest process; default tests run headless `offscreen`):

  ```powershell
  $env:ASPICIOQDA_UI_TEST_PLATFORM = 'windows'
  .venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a133_high_dpi.py -v
  ```

---

## 5. Governance & Authorization Gates

Per `CLAUDE.md` and `docs/development/PROJECT_HANDOFF.md` §7:

- **Explicit maintainer authorization is required before:** adding or updating dependencies (must state license and prove zero network I/O), modifying accepted ADRs (`docs/decisions/ADR-*.md`) or `docs/product/MVP_SCOPE.md`, introducing schema migrations, restructuring or publishing the repository, or adding any network feature.
- **Uncommitted increment review:** Implementation increments are prepared uncommitted with an evidence record under `docs/evidence/<stage>/` for independent audit before any commit is authorized.
- **Historical immutability:** `docs/research-baseline/**` is strictly immutable; historical `docs/evidence/**` records are append-only.

---

## 6. Licensing of Contributions

AspicioQDA is licensed under **`GPL-3.0-or-later`** (see [LICENSE](LICENSE)). By submitting a contribution, you agree that your work will be distributed under `GPL-3.0-or-later` and respects third-party notice obligations in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
