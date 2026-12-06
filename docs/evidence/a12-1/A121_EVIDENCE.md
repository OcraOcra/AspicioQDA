# AspicioQDA Increment A12.1 Evidence Record

Status: **Independently audited (`Aspicio-Auditor`: `APPROVE WITH NON-BLOCKING FINDINGS`), all 3 non-blocking findings remediated, re-verified `8/8 PASS`, and committed locally on `OcraOcra/a12-1` (no push).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a12-1` |
| Branch | `OcraOcra/a12-1` (branched from `OcraOcra/a11-3`) |
| Base commit (`git rev-parse --short HEAD` prior to A12.1 commit) | `dfecb05` |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Local commit authorized after audit & remediation | Single isolated local commit on `OcraOcra/a12-1` directly over `dfecb05` (`feat(export): add stdlib XLSX writer, tabular exports, and Memo Markdown export (A12.1)`); never pushed |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`) / SQLite 3.53.4 / `unicodedata` 17.0.0 |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations, zero write transactions) |
| Strict boundary compliance | Zero changes to `CLAUDE.md`, `pyproject.toml`, `requirements/*`, `src/aspicioqda/domain/*`, `src/aspicioqda/storage/*`, `src/aspicioqda/text/*`, `src/aspicioqda/ui/*`, `tests/app/golden/a9_1a_baseline.json`, and `tools/a91a_golden.py`; zero third-party dependencies added; zero `ATLASti_Recon` access; zero REFI-QDA `.qdpx` work (deferred to `A12.2`); pure ASCII Python source; zero system temp files (`TID251`) |

## 2. Implemented Scope and Architecture

### 2.1 Pure-Stdlib Deterministic XLSX Writer (`src/aspicioqda/interchange/xlsx_writer.py`) — D1, D8, D9
- Builds OOXML ECMA-376 SpreadsheetML packages 100% in memory using Python 3.15 stdlib (`io`, `re`, `zipfile`, `xml.sax.saxutils`).
- Deterministic archive member order (`[Content_Types].xml`, `_rels/.rels`, `xl/workbook.xml`, `xl/_rels/workbook.xml.rels`, `xl/styles.xml`, `xl/worksheets/sheet1.xml`..`sheetN.xml`), fixed `ZipInfo` metadata (`date_time=(1980, 1, 1, 0, 0, 0)`, `compress_type=ZIP_DEFLATED`, `external_attr=0o644 << 16`, `create_system=3`), and zero `docProps/` wall-clock timestamps so pre-close and post-reopen `.xlsx` exports are **byte-identical**.
- Explicit cell styles in `xl/styles.xml`: header bold (`s="1"`), wrapped inline text (`s="2"`), formula-protected inline text with `quotePrefix="1"` (`s="3"`, **without mutating the underlying XML string payload**, recorded in `celdas_protegidas` and counted in `protected_cells`), and numeric integers (`t="n" s="4"`).
- Frozen top row (`ySplit="1"`, `state="frozen"`) and `<autoFilter>` on tabular data sheets; inline strings `<c r="..." t="inlineStr"><is><t xml:space="preserve">...</t></is></c>` preserve leading/trailing whitespace, NBSP, TAB, LF, and CR (`&#13;`) verbatim.
- Clean UTF-16 cell truncation (`MAX_EXCEL_CELL_UTF16 = 32_767`): truncates overlong string cells cleanly at a code-point boundary without ever splitting a surrogate pair, records truncated column names in `celdas_truncadas`, counts `truncated_cells`, and emits `TRUNCATION_NOTICE` on `Resumen` when `truncated_cells > 0`.
- Shared `finalize_workbook_with_summary(summary_rows, data_sheets)` helper probes `Resumen` first so any formula-protected or UTF-16-truncated user metadata on `Resumen` itself (`project_name`, `project_description`, `code_name`, `attribute_name`, `query.text`) is included in the printed protection count, truncation count, `celdas_truncadas`, and `TRUNCATION_NOTICE` in strict parity with `XlsxWorkbookResult`.
- Reversible ECMA-376 `ST_Xstring` escaping (`escape_xstring` / `unescape_xstring`): lookahead escaping of pre-existing `_xHHHH_` sequences (including overlapping sequences like `_x005F_x0001_`) to `_x005F_xHHHH_`, escaping of XML-1.0 disallowed code points (`U+0000..U+0008`, `U+000B`, `U+000C`, `U+000E..U+001F`, `U+FFFE`, `U+FFFF`) as `_xHHHH_`, and exact `escaped_controls` counting.
- Sheet name sanitization (`[]*?/:\`, edge single quotes, max 31 characters, case-insensitive deduplication).

### 2.2 Unified `ExportFormat` (`D3`) and XLSX Tabular Exports
- Added `ExportFormat.XLSX = "xlsx"` and `TEXT_EXPORT_FORMATS = (ExportFormat.MARKDOWN, ExportFormat.CSV, ExportFormat.TEXT)` in `src/aspicioqda/interchange/coded_quotations.py`, plus backward-compatible `truncated_cells: int = 0` on `ExportSummary`, `RetrievalExportSummary`, and `CodebookSummary`.
- Wired `ExportFormat.XLSX` via atomic raw-bytes `app.exports.write_export` across:
  1. **Coded quotations (`src/aspicioqda/interchange/coded_quotations.py`):** `Resumen` + `Citas codificadas` (exact 21 `CSV_COLUMNS`, 1 row per coding; empty -> `NothingToExport`).
  2. **Shown/filtered retrieval (`src/aspicioqda/interchange/retrieval_export.py`):** `Resumen` + `Citas mostradas` (exact 28 `RETRIEVAL_CSV_COLUMNS`, 1 row per matching coding) + `Criterios de filtro` (6 columns with explicit informational row when unfiltered; preserves full-DTO staleness refusal and `NothingRetrieved`).
  3. **Codebook (`src/aspicioqda/interchange/codebook.py`):** `Resumen` (with `NOT_REFI`, `ORDER_NOTE`, `DIRECT_NOTE`, and 4 counts) + `Libro de códigos` (exact 17 `CODEBOOK_COLUMNS`; preserves damaged-hierarchy refusal and `EmptyCodebook`).
- **`C4` compatibility:** Updated UTF-8 text-only `for fmt in ExportFormat:` loops in 6 pre-existing test files (`tests/ui/test_ui_export.py`, `tests/ui/test_ui_codebook_export.py`, `tests/ui/test_ui_a94_retrieval_export.py`, `tests/ui/test_ui_coding_navigation.py`, `tests/app/test_app_retrieval_export.py`, and `tests/app/test_app_coding_removal.py`) to iterate `TEXT_EXPORT_FORMATS`, keeping `src/aspicioqda/ui/` 100% untouched in `A12.1` while non-text-decoding loops (`test_app_exports.py`, `test_app_codebook_export.py`, `test_app_retrieval_export.py`) also exercise `ExportFormat.XLSX`.

### 2.3 Memos with Linked Evidence Markdown Export (`D5`)
- `src/aspicioqda/app/memo_export.py` (`memo_export_snapshot`): single `store.read()` transaction supporting single-memo (`memo_id=<MemoId>`, refusing unknown with `ValidationError(REFERENCE_NOT_FOUND, entity="memo")`) and all-memos (`memo_id=None`, deterministic `(created_at, memo_id)` order). Batch-loads linked documents (current revision metadata), linked codes (full hierarchy validated fail-closed via `app.hierarchy.validated_children` for exact root-to-code paths), and linked quotations (verifying `revision.document_id`, `revision.text_sha256 == anchor.text_sha256`, `anchor.end <= revision.cp_length`, and `revision.text[start:end] == text_snapshot`, labeling historical revisions via `is_current_revision`, sorting applied codes by `(code_name, code_id, coding_id)`, and computing verified bounded context via `text.context.context_window_verified`).
- `src/aspicioqda/interchange/memo_export.py` (`export_memos_markdown`, `render_memos_markdown`): deterministic UTF-8 (no BOM, LF) Markdown with zero user text in headings, fenced memo bodies distinguishing empty bodies from literal `"(sin texto)"`, evidence strictly ordered **Documents -> Quotations -> Codes**, historical revisions labeled `Revisión anterior (n.º N)`, quotation snapshots fenced separately from bounded context, and honest `no disponible` / `sin determinar` reporting when segmentation hits `LOCATE_CAP`. Empty project -> `NothingToExportMemos` (writes nothing).

### 2.4 KWIC / Search Results Export (`D2`)
- Factored `search_documents_in(read, cache, query, ...)` cleanly out of `src/aspicioqda/app/search.py` without changing `search_documents` signature or behavior.
- `src/aspicioqda/app/search_export.py` (`ShownSearch`, `shown_search`, `search_export_snapshot`, `MAX_SEARCH_EXPORT_HITS = 50_000`): single `store.read()` transaction verifying `total_hits`, `documents_searched`, `documents_total`, `documents_with_hits`, and exact `document_counts` (document IDs, names, order, and per-document hit counts) derived directly from `SearchResults` without extra queries, refusing any stale corpus/scope/rename with `ValidationError(CONSTRAINT_VIOLATION, field="search_export", reason="search_changed")`, and reporting exact `total_hits`, `exported_hits`, and `truncated = (exported_hits < total_hits)`.
- `src/aspicioqda/interchange/search_export.py` (`export_search_results`): supports `.xlsx` (`Resumen`, `Coincidencias KWIC`, plus `Criterios de filtro` when scoped), `.csv` (exact 22 `SEARCH_CSV_COLUMNS`, RFC 4180 CRLF, UTF-8 no BOM, formula guard), and `.md` (full header + per-document fenced hit sections), preserving verbatim Unicode (`\n`, `U+2028`, `U+2029`, NFD, astral, ZWJ). Empty -> `NothingToExportSearch`.

### 2.5 Comparative Retrieval Export (`D2`)
- `src/aspicioqda/app/comparative_export.py` (`ShownComparison`, `shown_comparison`, `comparative_export_snapshot`): single `store.read()` calling `retrieve_comparative_in(read, shown.query)`, verifying full dataclass equality against `shown.result` (mismatch -> `ValidationError(CONSTRAINT_VIOLATION, field="comparative_export", reason="comparison_changed")`), and verifying every exported quotation's revision hash and exact text slice (fail-closed `IntegrityError`). Preserves user slice order `1..K`, empty slices, explicit `Sin valor`, and zero silent deduplication across overlapping group slices.
- `src/aspicioqda/interchange/comparative_export.py` (`export_comparative_retrieval`): supports `.xlsx` (`Resumen`, `Segmentos` 11 columns, `Citas por segmento` 31 columns), `.csv` (exact 31 `COMPARATIVE_CSV_COLUMNS`, RFC 4180 CRLF, UTF-8 no BOM, formula guard), and `.md` (comparative header + overlap notice + summary table of all `K` slices + `## Segmento i de K` with `Sin citas en este segmento.` for empty slices). Keeps 28-digit canonical numeric attribute values as `inlineStr` in XLSX to avoid IEEE-754 rounding. Empty (`union_distinct_quotations == 0`) -> `NothingToExportComparison`.

## 3. Audit Remediation Summary (`Aspicio-Auditor`: `APPROVE WITH NON-BLOCKING FINDINGS`)

All 3 non-blocking findings reported by `Aspicio-Auditor` were resolved and verified before committing:

1. **`Resumen` self-reported protection / truncation parity:** Added `finalize_workbook_with_summary` in `src/aspicioqda/interchange/xlsx_writer.py` and routed all 5 XLSX exporters (`coded_quotations.py`, `codebook.py`, `retrieval_export.py`, `search_export.py`, `comparative_export.py`) through it so formula-protected and UTF-16-truncated metadata cells on `Resumen` itself are counted alongside data sheets and always trigger `TRUNCATION_NOTICE`. Verified by `test_finalize_workbook_with_summary_counts_resumen_own_protection_and_truncation` (`tests/unit/test_xlsx_writer.py`) and `test_resumen_self_reported_protection_and_truncation_parity_across_all_xlsx_exporters` (`tests/app/test_app_xlsx_exports.py`).
2. **Hardened `ShownSearch` staleness verification:** Expanded `ShownSearch` and `shown_search(results)` in `src/aspicioqda/app/search_export.py` to capture and verify `total_hits`, `documents_searched`, `documents_total`, `documents_with_hits`, and `document_counts: tuple[DocumentHitCount, ...]` (IDs, names, order, and per-document hit counts) directly from `SearchResults` with zero extra queries. Verified by `test_search_export_refuses_same_hit_count_document_swap_and_document_rename` (`tests/app/test_app_search_export.py`) covering same-hit-count document swap, matched-document rename, and unmatched-document addition.
3. **Test docstring & evidence accuracy:** Updated `test_search_export_truncation_honesty_at_max_hits` docstring (`tests/app/test_app_search_export.py`) to accurately state that the `50,000` cap is verified deterministically via monkeypatch while `tests/app/test_app_exports_large.py` exercises `3,674` real hits on the ~2.9 M code-point synthetic corpus, and reconciled this evidence file with exact post-remediation `tools/check.py` metrics (`334` formatted files, `3762 passed / 5 skipped`, `96 large passed`).

## 4. Verification Results

### 4.1 Focused A12.1 Tests (Post-Remediation)
- New unit and application tests (`tests/unit/test_xlsx_writer.py`, `tests/app/test_app_xlsx_exports.py`, `tests/app/test_app_memo_export.py`, `tests/app/test_app_search_export.py`, `tests/app/test_app_comparative_export.py`): **33 passed in 14.11s** (exit code 0).
- Pre-existing export & UI suites (`test_app_exports.py`, `test_app_codebook_export.py`, `test_app_retrieval_export.py`, `test_ui_export.py`, `test_ui_codebook_export.py`, `test_ui_a94_retrieval_export.py`, `test_ui_coding_navigation.py`): **141 passed in 58.66s** (exit code 0).
- Pre-existing coding-removal export test (`test_app_coding_removal.py`): **12 passed in 3.34s** (exit code 0).

### 4.2 Large-Project Export Verification and Empirical Timings (`@pytest.mark.large`)
Executed `tests/app/test_app_exports_large.py` against a private copy of the ~2.9 M code-point Stage 6a large synthetic project (`1 passed in 133.27s`, including one-time fixture setup):

| Export | Scope / Volume | Measured Wall-Clock Time |
|---|---|---:|
| Coded quotations XLSX (`citas.xlsx`) | 5,890 codings | `992.1 ms` |
| Codebook XLSX (`libro.xlsx`) | 26 codes | `14.2 ms` |
| Shown retrieval XLSX (`recuperacion.xlsx`) | 2,951 matching codings (with subcodes) | `942.4 ms` |
| Memos Markdown (`memos.md`) | 2 memos, 1 doc link, 5 quotation links (verified context on ~1.9 M CP doc), 1 code link | `142.2 ms` |
| KWIC Search XLSX (`kwic.xlsx`) | 3,674 hits (`linguistica`, accent/case-insensitive across ~2.9 M CP) | `8,429.5 ms` |
| KWIC Search CSV (`kwic.csv`) | 3,674 hits | `8,115.3 ms` |
| KWIC Search Markdown (`kwic.md`) | 3,674 hits | `8,152.6 ms` |
| Comparative XLSX (`comp.xlsx`) | 3,181 coding rows across 2 overlapping groups (`overlap_docs=1`) | `1,120.7 ms` |
| Comparative CSV (`comp.csv`) | 3,181 coding rows | `739.9 ms` |
| Comparative Markdown (`comp.md`) | 3,181 coding rows | `744.9 ms` |

### 4.3 Full Quality Gate (`tools/check.py` — Post-Remediation)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a12-1` (outside the restricted Windows sandbox so all 16 NTFS junction/hardlink storage tests execute cleanly):
```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I tools\check.py
```

Exit code: **0** (**8/8 PASS**, total wall time `23m18s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `334 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 246 source files` |
| `import-linter` | **PASS** | `Analyzed 125 files, 760 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` | **PASS** | `3762 passed, 5 skipped, 96 deselected in 638.19s (0:10:38)` |
| `pytest large` | **PASS** | `96 passed, 3767 deselected in 753.30s (0:12:33)` |

Note: No file under `src/aspicioqda/ui/` was modified in `A12.1`; UI integration of XLSX, Memo Markdown, KWIC, and Comparative exports belongs to `A12.3`.

## 5. Final File Inventory (24 Files on `OcraOcra/a12-1` over `dfecb05`)

### Created Source Modules (7)
- `src/aspicioqda/interchange/xlsx_writer.py`
- `src/aspicioqda/app/memo_export.py`
- `src/aspicioqda/interchange/memo_export.py`
- `src/aspicioqda/app/search_export.py`
- `src/aspicioqda/interchange/search_export.py`
- `src/aspicioqda/app/comparative_export.py`
- `src/aspicioqda/interchange/comparative_export.py`

### Modified Source Modules (4)
- `src/aspicioqda/app/search.py` (`search_documents_in` extraction; `search_documents` signature/behavior unchanged)
- `src/aspicioqda/interchange/coded_quotations.py` (`ExportFormat.XLSX`, `TEXT_EXPORT_FORMATS`, `truncated_cells`, `base_xlsx_cells`, `render_xlsx`)
- `src/aspicioqda/interchange/retrieval_export.py` (`truncated_cells`, `build_filter_sheet`, `render_retrieval_xlsx`)
- `src/aspicioqda/interchange/codebook.py` (`truncated_cells`, `render_codebook_xlsx`)

### Created Test Modules (6)
- `tests/unit/test_xlsx_writer.py`
- `tests/app/test_app_xlsx_exports.py`
- `tests/app/test_app_memo_export.py`
- `tests/app/test_app_search_export.py`
- `tests/app/test_app_comparative_export.py`
- `tests/app/test_app_exports_large.py`

### Modified Test Modules (6 — `C4` UTF-8 text-format loops)
- `tests/app/test_app_coding_removal.py`
- `tests/app/test_app_retrieval_export.py`
- `tests/ui/test_ui_a94_retrieval_export.py`
- `tests/ui/test_ui_codebook_export.py`
- `tests/ui/test_ui_coding_navigation.py`
- `tests/ui/test_ui_export.py`

### Evidence (1)
- `docs/evidence/a12-1/A121_EVIDENCE.md`
