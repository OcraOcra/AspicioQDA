# AspicioQDA Increment A12.3 Evidence Record

Status: **ACCEPTED WITH EXPLICIT LIMITATIONS — accepted and closed locally on `OcraOcra/a12-3` (implementation commit `dcfa4a0`; independently audited clean by `Aspicio-Auditor`: `APPROVE`, 0 blocking findings, 0 non-blocking findings; formally accepted by owner on 2026-12-07 after `8/8 PASS` manual native Windows desktop QA, closing Milestone `A12` / `M6 — Export`).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a12-3` |
| Branch | `OcraOcra/a12-3` (branched from `OcraOcra/a12-2`) |
| Base commit (`git rev-parse --short HEAD`) | `d6f377e` (unchanged; zero commits made) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline wheelhouse install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`), PySide6-Essentials 6.12.0, SQLite 3.53.4 |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations) |
| Strict scope compliance | Modified or created files **ONLY** under `src/aspicioqda/ui/`, `tests/ui/`, and `docs/evidence/a12-3/A123_EVIDENCE.md`. Zero changes to `CLAUDE.md`, `pyproject.toml`, `requirements/*`, `docs/research-baseline/*`, `src/aspicioqda/domain/*`, `src/aspicioqda/text/*`, `src/aspicioqda/storage/*`, `src/aspicioqda/app/*`, `src/aspicioqda/interchange/*`, `tests/app/golden/a9_1a_baseline.json`, and `tools/a91a_golden.py`. Zero new dependencies, zero `tempfile`, zero network imports, pure-ASCII Python source, only `QtCore`/`QtGui`/`QtWidgets` in `src/aspicioqda/ui/` (`QtTest` in `tests/ui/`), all 8 `import-linter` contracts kept, strict `mypy` clean |

## 2. Summary of Changes and Preserved Invariants

### 2.1 Asynchronous Export Requests (`src/aspicioqda/ui/worker.py`)
- Added frozen, slotted dataclasses `ExportMemos`, `ExportSearchResults`, `ExportComparison`, and `ExportRefiQda` to `Request`, `_DETAIL_TOKEN_REQUESTS`, and `_handle`, dispatching directly to:
  - `interchange.memo_export.export_memos_markdown`
  - `interchange.search_export.export_search_results`
  - `interchange.comparative_export.export_comparative_retrieval`
  - `interchange.refi_export.export_refi_qda`
- Added optional `codepoint: int | None = None` on `ErrorInfo` populated exclusively for `_DETAIL_TOKEN_REQUESTS` when `AppError.detail` contains an integer `"codepoint"` (`D10` XML 1.0 disallowed character reporting), preserving byte-exact `ErrorInfo` equality on all pre-existing requests.

### 2.2 Pure-ASCII Spanish Messages & Content-Free Formatters (`src/aspicioqda/ui/messages.py`)
- Added `FORMAT_NAMES["xlsx"] = "XLSX"` and updated `EXPORT_ERRORS["INVALID_FILE_NAME"]` plus format-aware suffix error formatters for `.md`, `.xlsx`/`.csv`/`.md`, and `.qdpx`.
- Added shared honest XLSX notices across all 5 tabular/XLSX completion formatters (`export_completed_text`, `retrieval_export_completed_text`, `codebook_completed_text`, `search_export_completed_text`, `comparative_export_completed_text`):
  - `D8` truncation warning (`truncated_cells > 0`): reports exact truncated cell count, mentions `celdas_truncadas`, and directs researchers to Markdown, plain text, or REFI-QDA (`.qdpx`) for untruncated verbatim text.
  - `D9` formula protection (`protected_cells > 0`): distinguishes XLSX `quotePrefix` protection (`celdas_protegidas` without mutating stored text) from CSV leading-apostrophe protection.
- Added privacy-aware (`PRIVACY_SECURITY.md` P6) save dialog titles, completion banners, and content-free error formatters for Memo Markdown (`ExportMemos`), KWIC Search (`ExportSearchResults`, including `search_changed` and explicit hit-cap `truncated` notice), Comparative retrieval (`ExportComparison`, including `comparison_changed` and explicit multi-group overlap notice), and REFI-QDA `.qdpx` (`ExportRefiQda`, including `D10` `UnsupportedContent` / `xml_disallowed_char` naming structural entity, field, and hex codepoint only).
- Added strictly content-free `refi_export_report_text(summary)` for `RefiExportReportDialog`: archive size/SHA-256, exported entity counts, `non_nfc_documents` count + UUIDs, `split_cluster_quotations` & `undetermined_cluster_quotations` counts + UUIDs, `original_bytes_differ_from_canonical`, `docx_originals_omitted`, historical skipped counts, and omitted `groups`/`group_memberships`/`attributes`/`attribute_values` counts (`D7`).
- Added 4 `BUSY` strings verified strictly within the native Windows `LoadCodeRetrieval` budget (`181 px`):
  - `BUSY["ExportMemos"] = "Exportando memos\u2026"` (`121 px`)
  - `BUSY["ExportSearchResults"] = "Exportando b\u00fasqueda\u2026"` (`135 px`)
  - `BUSY["ExportComparison"] = "Exportando comparaci\u00f3n\u2026"` (`153 px`)
  - `BUSY["ExportRefiQda"] = "Exportando REFI-QDA\u2026"` (`135 px`; shortened from the draft `"Exportando paquete REFI-QDA\u2026"` after native measurement showed `186 px > 181 px`)

### 2.3 Panel Controls & Modal Read-Only `RefiExportReportDialog`
- **`src/aspicioqda/ui/memos_panel.py`:** Added compact `Exportar` `QToolButton` (`InstantPopup` menu: `Exportar memo…`, `Exportar todos los memos…`) inside `memosListHeader` (`_compact_row`, `QSizePolicy(Ignored, Fixed)`). Single-memo enabled only when `mode == "loaded"` and not busy; all-memos enabled when project open and not busy.
- **`src/aspicioqda/ui/search_panel.py`:** Added compact `Exportar…` `QToolButton` inside `searchFooterRow` (`_compact_row`), enabled only when valid non-empty search results are shown and no exclusive change is pending.
- **`src/aspicioqda/ui/comparison_panel.py`:** Added compact `Exportar…` `QToolButton` inside `comparisonHeaderRow` (`_compact_row`), enabled only when a valid non-empty comparison (`union_distinct_quotations > 0`) is shown and no exclusive change is pending.
- **`src/aspicioqda/ui/refi_report_dialog.py`:** Created modal read-only `RefiExportReportDialog(QDialog)` following `_RetrievalDetailsDialog` + `A9.3c.3.2` modal focus restoration (`QPlainTextEdit` read-only with `setTabChangesFocus(True)`, `Cerrar` default button, `Escape` close, `dismiss()` on project close, zero `QSplitter`).

### 2.4 `MainWindow` Integration (`src/aspicioqda/ui/main_window.py`)
- Expanded `EXPORT_FILTER_BY_FORMAT` / `EXPORT_FILTERS` (`D3`) to include `Excel (*.xlsx)` across `Exportar resultados…`, `Exportar citas mostradas…`, and `Exportar libro de códigos…`, plus `TABULAR_EXPORT_FILTERS` (`.xlsx`, `.csv`, `.md`), `MEMO_EXPORT_FILTERS` (`.md`), and `REFI_EXPORT_FILTERS` (`.qdpx`).
- Added `ExportMemos`, `ExportSearchResults`, `ExportComparison`, and `ExportRefiQda` to exclusive `CHANGES`.
- Added one compact `Exportar` `QToolButton` (`exportMenuButton`, `InstantPopup` menu `exportMenu`) on `memos_bar` (height matched to `ref_button`; zero extra `QToolBar`, zero extra `addToolBarBreak()`) hosting `Exportar paquete REFI-QDA (.qdpx)…`, `Exportar resultados…`, `Exportar libro de códigos…`, and `Exportar todos los memos…` — keeping `action_export_retrieval` strictly out of all `QToolBar`s and last in both `retrieval_filter_button.menu()` and `coded_quotations.actions()`.
- Wired export actions in `memos_menu`, `search_menu`, and `comparison_menu`, plus deterministic `QWidget.setTabOrder` chains including all 3 new panel export buttons with zero focus traps and zero new global shortcuts.
- Implemented unsaved-memo guard (`_guard_unsaved_memo` with `Guardar`/`Descartar`/`Cancelar`) before memo export destination dialogs, post-dialog staleness guards + `search_changed` / `comparison_changed` refresh for KWIC and comparative exports (using hardened `shown_search(results)` and `shown_comparison(result)`), and automatic modal `RefiExportReportDialog` presentation on non-zero warnings/omissions with `A9.3c.3.2` focus restoration and clean project-close dismissal.

## 3. Verification Commands and Observed Results

All commands executed through `.venv\Scripts\python.exe -I` (Python 3.15.2) with `TMPDIR`, `TEMP`, and `TMP` set to `C:\Users\marco\AppData\Local\Temp`.

### 3.1 Native Windows Geometry & `BUSY` Pixel-Width Measurement
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -c "import os; os.environ['QT_QPA_PLATFORM']='windows'; from PySide6.QtGui import QFontMetrics; from PySide6.QtWidgets import QApplication, QSplitter, QToolBar; from aspicioqda.ui import messages; from aspicioqda.ui.main_window import MainWindow; app=QApplication([]); w=MainWindow(); w.show(); app.processEvents(); fm=QFontMetrics(w.busy_indicator.font()); limit=fm.horizontalAdvance(messages.BUSY['LoadCodeRetrieval']); print('SPLITTERS=', len(w.centralWidget().findChildren(QSplitter)), 'TOOLBARS=', len(w.findChildren(QToolBar))); print('LIMIT_PX=', limit); [print(f'BUSY[{k}]={fm.horizontalAdvance(messages.BUSY[k])}px') for k in ('ExportMemos','ExportSearchResults','ExportComparison','ExportRefiQda')]; [(w.center_tabs.setCurrentIndex(i), app.processEvents(), print(f'TAB_{i}={w.center_tabs.tabText(i)} MIN={w.minimumSizeHint().width()}x{w.minimumSizeHint().height()}')) for i in range(w.center_tabs.count())]; w.close(); assert w.worker.isFinished()"
```
Observed output:
```text
SPLITTERS= 2 TOOLBARS= 4
LIMIT_PX= 181
BUSY[ExportMemos]=121px
BUSY[ExportSearchResults]=135px
BUSY[ExportComparison]=153px
BUSY[ExportRefiQda]=135px
TAB_0=Documento MIN=479x545
TAB_1=Citas codificadas MIN=479x545
TAB_2=Memos MIN=479x545
TAB_3=Búsqueda MIN=479x545
TAB_4=Comparación MIN=479x545
```

### 3.2 Focused Native Windows A12.3 UI Suite
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a123_exports.py -v
```
Result: **Exit code 0 — `10 passed in 16.37s`** (covering all 7 export entry points, privacy-aware dialog titles, strict privacy sentinels, unsaved-memo guard, post-dialog staleness + `search_changed`/`comparison_changed` refresh, XLSX `D8` truncation & `D9` formula protection, `RefiExportReportDialog` clean skip vs warnings + `Escape` + `A9.3c.3.2` modal focus restoration + project-close dismissal, `D10` XML 1.0 disallowed-char error formatting, native `479 x 545` geometry across all 5 tabs, 2 splitters, 4 toolbars, `BUSY <= 181 px`, and deterministic `setTabOrder`).

### 3.3 Whole-Directory Native Windows UI Suite (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui -q --tb=short
```
Result: **Exit code 1 — `1011 passed, 12 skipped, 1 failed in 702.78s (0:11:42)`**:
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py`.
- Zero regressions across all 1,011 passing UI tests (including all 10 `test_ui_a123_exports.py` tests, all updated 4-format export tests, all native geometry tests, and all `A9.3c.3.2` modal focus restoration tests).
- Single failure is the documented pre-existing Win32 clipboard environment condition (`OpenClipboard(0)` `ERROR_ACCESS_DENIED`, `GetLastError() == 5`, recorded in `PROJECT_HANDOFF.md` §6 and `A113_EVIDENCE.md` §3.4):
  - `tests/ui/test_ui_a93c2b3_expanded_context.py::test_the_text_has_the_focus_and_the_keyboard_reads_selects_and_copies_it` (`assert '' == full`).
  - The same test passed cleanly offscreen in the `tools/check.py` full gate (`3792 passed`).

### 3.4 Full Quality Gate (`tools/check.py`, offscreen, outside sandbox for NTFS junction/hardlink storage tests)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I tools\check.py
```
Result: **Exit code 0 — 8/8 PASS** (wall time `20m26s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `340 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 251 source files` |
| `import-linter` | **PASS** | `Analyzed 128 files, 805 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3792 passed, 5 skipped, 97 deselected in 610.41s (0:10:10)` |
| `pytest large` (`-m large`) | **PASS** | `97 passed, 3797 deselected in 610.27s (0:10:10)` |

## 4. Complete File Inventory (Uncommitted on `OcraOcra/a12-3` over `d6f377e`)

### Modified Tracked Files (12)
- `src/aspicioqda/ui/comparison_panel.py`
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/memos_panel.py`
- `src/aspicioqda/ui/messages.py`
- `src/aspicioqda/ui/search_panel.py`
- `src/aspicioqda/ui/worker.py`
- `tests/ui/conftest.py`
- `tests/ui/test_ui_a113_comparison.py`
- `tests/ui/test_ui_a94_retrieval_export.py`
- `tests/ui/test_ui_codebook_export.py`
- `tests/ui/test_ui_coding_navigation.py`
- `tests/ui/test_ui_export.py`

### Created Untracked Files (3)
- `src/aspicioqda/ui/refi_report_dialog.py`
- `tests/ui/test_ui_a123_exports.py`
- `docs/evidence/a12-3/A123_EVIDENCE.md`

## 5. Known Limitations / Verification Notes
- Live manual screen-reader checks (Narrator/NVDA), high-contrast themes, and 200% DPI scaling across the new export menus and `RefiExportReportDialog` remain carried forward to cross-cutting `A13`/`A14` verification.
- Automated whole-directory native Windows `tests/ui` encountered the pre-existing host Win32 clipboard lock (`OpenClipboard GetLastError=5`) on `tests/ui/test_ui_a93c2b3_expanded_context.py::test_the_text_has_the_focus_and_the_keyboard_reads_selects_and_copies_it` (unrelated to `A12.3`; passed offscreen in `tools/check.py`).
- REFI-QDA 1.0 `.qdpx` export intentionally excludes document groups (`<Sets>`) and typed document attributes (`<Variables>`) per owner decision `D7` (reporting exact omitted counts in `RefiExportReport` / `RefiExportReportDialog`) and omits standalone `.qdc` export per `D4` (the full `<CodeBook>` is exported inside `.qdpx`).

## 6. Owner Acceptance & Manual Windows Desktop QA Sign-Off (2026-12-07)

- **Independent read-only audit (`Aspicio-Auditor`):** **`Verdict: APPROVE (0 blocking findings, 0 non-blocking findings)`** on `A12.3` (`dcfa4a0`), following independent read-only audits on `A12.1` (`2ee2ffe`, all 3 non-blocking findings remediated and re-verified `8/8 PASS`) and `A12.2` (`d6f377e`).
- **Local linear milestone stack on `OcraOcra/a12-3` descending from `dfecb05` (A11 closeout):**
  - `dfecb05` (`dfecb05645169761452724538d884383546e33bb`) — A11 closeout (`docs(a11): record Windows desktop QA sign-off and close A11`).
  - `2ee2ffe` (`2ee2ffeae5ab439713156edf87bed43ab926e746`) — `A12.1`: pure-stdlib deterministic XLSX writer, tabular exports, Memo Markdown export, KWIC & comparative exports (`feat(export): add stdlib XLSX writer, tabular exports, and Memo Markdown export (A12.1)`).
  - `d6f377e` (`d6f377e6dabc96fbe0dc162a978195d3600cd01f`) — `A12.2`: REFI-QDA 1.0 `.qdpx` export, `RefiExportReport`, structural + offline local `Project.xsd` 1.0 validation (`feat(export): add REFI-QDA 1.0 .qdpx export, RefiExportReport, and XSD validation (A12.2)`).
  - `dcfa4a0` (`dcfa4a07160974d7f6286a205eae84a9f5040a61`) — `A12.3`: Export UI integration, `RefiExportReportDialog`, native Windows verification, and evidence (`feat(ui): integrate A12 exports, RefiExportReportDialog, and native Windows QA (A12.3)`).
  - Followed by this authorized local closeout commit on `OcraOcra/a12-3` (local-only; no `git push` or remote pull request).
- **Owner manual native Windows desktop QA (2026-12-07, `.venv\Scripts\python.exe -I -m aspicioqda.ui`):** **`8/8 PASS`**:
  1. Minimum main window `479x545` with all 5 central tabs intact (`Documento`, `Citas codificadas`, `Memos`, `Búsqueda`, `Comparación`; alongside project/document navigation panels).
  2. `.xlsx` tabular exports (codebook / `Libro de códigos`, coded quotations / `Citas`, filtered retrieval / `Citas mostradas`, KWIC search / `Búsqueda KWIC`, and comparative retrieval / `Comparación`) opening cleanly without spreadsheet repair warnings and protecting leading formula characters (`quotePrefix` / `celdas_protegidas` in `.xlsx`; leading `'` in `.csv`).
  3. Memo Markdown export with clean structured metadata header, unsaved-editor guard (`Guardar`/`Descartar`/`Cancelar` prompt before export), and strictly delimited bounded context.
  4. KWIC Search export preserving active query, scope, filter, context mode, and exact current tabular results.
  5. Comparative export (`.xlsx`) preserving matrix/counts, empty slices, and multi-group overlap transparency notice.
  6. REFI-QDA 1.0 `.qdpx` export (`Exportar -> Exportar paquete REFI-QDA (.qdpx)…`) and content-free, honest `RefiExportReportDialog` (accurately showing included vs. omitted/flagged items, validating cleanly offline against local `Project.xsd` 1.0).
  7. Overwrite/existing-target protection and read-only target protection showing clean non-crashing error dialogs without leaving empty or corrupt output files.
  8. Milestone stack verification on `OcraOcra/a12-3`: `dfecb05` (A11 closeout) → `2ee2ffe` (`A12.1`) → `d6f377e` (`A12.2`) → `dcfa4a0` (`A12.3`) → closeout commit.
- **Formal acceptance and concurrent scope decision (2026-12-07):**
  - On `2026-12-07`, the owner formally accepted increment `A12.3` and closed **Milestone `A12` (`M6 — Export`)** with the explicit limitations recorded in §5, authorizing a single local closeout commit on `OcraOcra/a12-3` (local-only; no `git push` or remote pull request).
  - Concurrently on `2026-12-07`, the owner explicitly authorized moving **`A3` (`.docx` text extraction / ingestion)** out of mandatory **Tier A** MVP scope to **Tier B / post-MVP** for a future public release open to external collaboration, recorded in `docs/product/MVP_SCOPE.md`, `docs/roadmap/ROADMAP.md`, and `docs/development/PROJECT_HANDOFF.md`.
