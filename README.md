![AspicioQDA logo](assets/logo.svg)

# AspicioQDA

**AspicioQDA** (provisional name) is an independent, local-first, fully offline, Spanish-first Windows desktop application for qualitative data analysis (QDA) of text corpora.

- **Version:** `0.1.0` (pre-packaging release preparation; Windows `0.1.0` `onedir` bundle scheduled in `A14.2`)
- **License:** [`GPL-3.0-or-later`](LICENSE)
- **Author:** Marco Javier Artavia Pacheco
- **Repository:** <https://github.com/OcraOcra/AspicioQDA>

> **Independence notice:** AspicioQDA is an independent software project. It is not derived from ATLAS.ti, LucemQDA, or QualCoder, and implies no institutional affiliation or vendor endorsement (see `CLAUDE.md`).

---

## 1. Key Capabilities Implemented (`0.1.0`)

- **Project lifecycle & integrity (`A1` core):** Create, open, and reopen single-file SQLite projects (schema v3), explicit consent-based forward migrations (`1 -> 2 -> 3`, `2 -> 3`), versioned integrity checks, verified online backups, advisory locking, and crash recovery *(in-app backup restore UI remains pending)*.
- **Verbatim corpus import (`A2`):** Import UTF-8 `.txt` and `.md` documents preserving exact original bytes (ADR-007) and exact text without silent Unicode normalization (ADR-003).
- **Document viewer, quotations & hierarchical codebook (`A4`–`A6` core):** Read-only exact-Unicode viewer, `[start, end)` code-point quotation anchors bound to immutable revision IDs and SHA-256 text hashes, split-grapheme-cluster detection and flagging, distinguishable overlapping and nested quotations, hierarchical codebook with cycle refusal, quotation comments, and remove-coding actions.
- **Organization (`A7`):** Document groups and typed document attributes (`text`, `number`, `date`, `boolean`) with document-navigator filtering.
- **Analytic memos (`A8` / M4):** Verbatim memos linked bidirectionally to documents, codes, and quotations, with ID-based evidence navigation (`Ctrl+M`).
- **Retrieval, KWIC search & comparative analysis (`A9`–`A11` / M5):** Five non-closable central tabs (`Documento`, `Citas codificadas`, `Memos`, `Búsqueda`, `Comparación`), scoped code/subcode retrieval with exact context expansion and exact Unicode clipboard copy, NFD+`Mn` accent-insensitive KWIC search (`Ctrl+Shift+F` / `Ctrl+F`) with fail-closed jump-to-offset, and `2..20`-slice comparative retrieval (`Ctrl+Shift+R`) without silent overlap deduplication.
- **Deterministic exports (`A12` / M6):** Pure-stdlib XLSX (with formula-injection `quotePrefix` protection and clean UTF-16 length handling), CSV, Markdown, plain text, and deterministic REFI-QDA 1.0 `.qdpx` text-subset export with content-free `RefiExportReportDialog`.
- **Accessibility, High Contrast & High-DPI (`A13`):** Native 6-menu `QMenuBar`, Tab-trap-free keyboard navigation and unified modal focus restoration, UIA accessible semantics and content-free live announcements, Windows High Contrast theme reactivity with color-independent cues, and `PassThrough` High-DPI scaling (`100%`–`200%`), signed off with manual Windows 11 desktop QA (High Contrast, 200% DPI, Windows Narrator UIA).

---

## 2. Explicit Scope Boundaries & Deferrals

Authoritative product scope and roadmap live in [`docs/product/MVP_SCOPE.md`](docs/product/MVP_SCOPE.md) and [`docs/roadmap/ROADMAP.md`](docs/roadmap/ROADMAP.md).

- **Deferred out of `0.1.0` / mandatory Tier A MVP:**
  - **`A3` (`.docx` text extraction):** Deferred on `2026-12-07` to Tier B / post-MVP.
  - **`tr()` UI string translatability / i18n (`A13`):** Deferred on `2026-12-14` to post-`0.1.0` / `1.1` (current UI is Spanish-first).
  - **Linux `AppImage` packaging:** Deferred on `2026-12-14` to `1.1` (`0.1.0` targets Windows x64 `onedir` in `A14.2`).
- **Remaining open Tier A / optional items:**
  - In-app backup restore UI (`A1`), delete-document / delete-quotation / delete-code UI commands (`A5`/`A6`), `Ctrl+K` / `Ctrl+Q` shortcuts (`D5`), packaging & LGPL release verification (`A14.2`), and end-to-end journeys J1–J3 (`A15`).
  - `M7` REFI-QDA `.qdpx` import remains Tier C (high-priority optional).
- **Explicitly excluded from MVP (`docs/product/MVP_SCOPE.md` §5):** Text editing after coding, media/PDF anchors, networks/co-occurrence/Boolean queries, cloud sync or collaboration, AI/LLM features, plugins, statistics, and **encryption at rest** (explicitly omitted in MVP; see `docs/architecture/PRIVACY_SECURITY.md`).

---

## 3. Privacy & Local Security Guarantees

Per [`docs/architecture/PRIVACY_SECURITY.md`](docs/architecture/PRIVACY_SECURITY.md):

- **P1 (Strictly offline):** Zero network code, zero telemetry, zero automatic updates; network and AI modules are banned statically via `import-linter`.
- **P2 (Single-file local persistence):** One self-contained SQLite file per project, with verified local backups in explicit project folders.
- **P3 (Content-free logs & announcements):** Diagnostic logs, error details, and screen-reader live announcements record IDs, counts, and status tokens — never corpus passages, document names, or attribute values.
- **P4 (No system temporary files for research content):** `tempfile` is forbidden in `src/aspicioqda/` and exports publish atomically inside user-chosen destinations.

---

## 4. Stack, Development Setup & Packaging Status

- **Validated runtime:** Python `3.15.2` (`>=3.15,<3.16`), SQLite `3.53.4`, `PySide6-Essentials==6.12.0` / `shiboken6==6.12.0` (`Qt 6.12.0`, `QtCore`/`QtGui`/`QtWidgets` only), `regex==2026.9.29`.
- **Run from source (Windows):**

  ```powershell
  .venv\Scripts\python.exe -m aspicioqda.ui
  ```

- **Full quality gate:** `.venv\Scripts\python.exe -I tools\check.py` (source scan, immutable research-baseline SHA-256 verification, `ruff format --check`, `ruff check`, `mypy --strict`, 8 `import-linter` contracts, non-large pytest suite, and `@pytest.mark.large` suite). See [CONTRIBUTING.md](CONTRIBUTING.md) for offline setup.
- **Windows `0.1.0` packaging status:** Windows `onedir` packaging (`AspicioQDA-0.1.0-win64.zip`, pinned PyInstaller kept strictly outside runtime dependencies) and the `Acerca de -> Licencias` UI dialog are scheduled in **`A14.2`**. **No public binary distribution is permitted before [`docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`](docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md) §5 is complete and signed off.**

---

## 5. License, Third-Party Notices & Citation

- **License:** GNU General Public License v3.0 or later ([`LICENSE`](LICENSE), `GPL-3.0-or-later`), Copyright (C) 2026 Marco Javier Artavia Pacheco.
- **Third-Party Notices & Qt DLL Replacement Instructions:** See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
- **Citation:** See [`CITATION.cff`](CITATION.cff).
