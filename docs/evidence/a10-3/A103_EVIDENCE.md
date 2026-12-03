# AspicioQDA Increment A10.3 Evidence Record

Status: **ACCEPTED WITH EXPLICIT LIMITATIONS — independently audited clean (`Aspicio-Auditor`: APPROVE) and formally accepted by owner on 2026-12-03 after `5/5 PASS` manual native Windows desktop QA.**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a10-3` |
| Branch | `OcraOcra/a10-3` (branched directly from `OcraOcra/a10-2`) |
| Base commit (`git rev-parse --short HEAD`) | `0c2232c` |
| Working tree at start (`git status --short`) | Clean (empty) |
| Committed HEAD at completion | `0c2232c` (zero commits created; all A10.3 changes left uncommitted for independent audit) |
| Runtime | Python 3.15.1 (`.venv`, isolated mode `-I`, offline install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`), PySide6-Essentials 6.12.0, SQLite 3.53.4 |
| Strict UI-only scope | Zero changes to `domain/`, `text/`, `storage/`, `app/`, `interchange/`, `tools/`, `pyproject.toml`, `tests/app/golden/`, `tests/ui/conftest.py`, `DATA_MODEL.md`, `PROJECT_HANDOFF.md`, `ROADMAP.md`, or ADRs |

## 2. Summary of Changes and Invariants

Increment `A10.3` completes Milestone `A10` (Search & KWIC) at the UI layer by adding the non-closable central **Búsqueda** tab, asynchronous worker integration, 5-column KWIC table, session-only scope filter reuse, and verified jump-to-document-offset navigation.

### 2.1 Asynchronous `SessionWorker` & Content-Free Spanish Messages (`src/aspicioqda/ui/worker.py`, `src/aspicioqda/ui/messages.py`)
- Added frozen, slotted `LoadSearchResults(query: SearchQuery, criteria: RetrievalFilter, limit: int = DEFAULT_SEARCH_LIMIT, offset: int = 0)` to `Request` and `_DETAIL_TOKEN_REQUESTS` (preserving exact `ErrorInfo` equality for all pre-existing requests).
- Dispatched `LoadSearchResults` to `app.search.search_documents(...)` as a non-exclusive read (not in `MainWindow.CHANGES`).
- Added pure-ASCII (`\uXXXX`-escaped) Spanish UI constants and content-free formatters in `messages.py`:
  - `SEARCH_TAB_TITLE = "Búsqueda"`, `SEARCH_MENU_ITEM = "Buscar en documentos…"`, `SEARCH_TIP`, control labels, 5 KWIC column headers (`Documento`, `Contexto izquierdo`, `Coincidencia`, `Contexto derecho`, `Posición`), and empty/loading/no-hits/stale/validation/error messages.
  - `BUSY["LoadSearchResults"] = "Buscando en documentos…"` verified natively within the pre-A7 `BUSY["LoadCodeRetrieval"]` pixel width budget (`<= 181 px`).
  - Zero query strings, document names, matched text, or KWIC snippets appear in `request_log`, `status_label`, `busy_indicator`, `banner`, `summary_label`, `state_label`, or `ErrorInfo` (PRIVACY_SECURITY P3).

### 2.2 Central `SearchPanel` Widget (`src/aspicioqda/ui/search_panel.py`)
- Implemented `SearchPanel(QWidget)` (`objectName="searchPanel"`) with a compact zero-minimum-width layout (`minimumSizeHint() == QSize(120, 120)`), zero internal `QSplitter`, and zero internal `QToolBar`:
  - **Query row:** `query_edit` (`QLineEdit`, `objectName="searchQuery"`, `returnPressed` triggers search), `search_button`, `clear_button`, and `scope_button` with menu (`Alcance…`, `Quitar alcance`).
  - **Options & summary row:** `ignore_diacritics_check` (default checked), `case_sensitive_check` (default unchecked), `whole_word_check` (default unchecked), and `summary_label` (`ElidedLabel`).
  - **KWIC table:** `results_table` (`QTableWidget`, `objectName="searchResults"`, 5 read-only columns, `NoEditTriggers`, `SelectRows`, `SingleSelection`, `tabKeyNavigation=False` for clean keyboard traversal, `ActionsContextMenu` with `Ir al texto`, `itemActivated` on Enter/double-click). Left context is right-aligned; match is bold with subtle warm highlight tint (`MATCH_TINT`); single-line sanitization replaces `\r`/`\n`/`\u2028`/`\u2029` for table readability while keeping each `SearchHit` DTO verbatim in `HIT_ROLE`.
  - **Footer row:** `go_to_button` (`Ir al texto`), `load_more_button` (`Cargar más…`, visible and enabled only when `truncated=True`), and `state_label` (`ElidedLabel`).

### 2.3 Central Tab Integration, Freshness, Scope Filter & Jump-to-Offset (`src/aspicioqda/ui/main_window.py`)
- Added `self.search_panel` as non-closable central tab at **index `3`** (`0=Documento`, `1=Citas codificadas`, `2=Memos`, `3=Búsqueda`) with `show_search_tab(*, focus_query=False)` and `is_search_tab_active()`.
- Added `self.action_show_search` with window shortcuts `Ctrl+Shift+F` and `Ctrl+F` (`Qt.ShortcutContext.WindowShortcut`, zero shortcut collisions), exposed via `self.search_menu` and compact `self.search_menu_button` on the existing second toolbar row (`memos_bar`, matching `ref_button` height, zero added toolbar breaks).
- **Zero startup overhead & strict freshness:** `OpenProject` dispatches zero search or scope-options requests. `_search_seq` and `_search_options_seq` enforce strict latest-request-wins (stale replies return `False` and log `"discarded"`). Inline validation refuses empty, whitespace-only, oversized (`> 500` CP), and `folds_empty` (combining-mark-only under `Ignorar tildes`) queries before dispatch with content-free Spanish feedback.
- **Session-only scope filter & reconciliation:** Reuses `RetrievalFilterDialog` independently of the `Documentos` and `Citas codificadas` filters, restores modal focus per `A9.3c.3.2` (`Escape`/`Cancelar`/`Aplicar`), and reconciles `_search_criteria` on document/group/attribute mutations (dispatching zero requests when scope is empty).
- **Pagination:** `Cargar más…` dispatches `LoadSearchResults(active_query, active_criteria, limit=DEFAULT_SEARCH_LIMIT, offset=len(loaded_hits))` and appends verified rows under `_search_seq`.
- **Jump-to-document-offset (`_navigate_to_search_hit` / `_apply_range_target`):** Clears `_target`, sets `_range_target = (hit.document_id, hit.anchor)`, switches to tab `0` (`Documento`), loads the document (even if excluded by the `Documentos` navigator filter, surfacing it as `— Fuera del filtro`), verifies `binding.faithful`, `binding.revision_id == anchor.revision_id`, and `binding.text_sha256 == anchor.text_sha256` (failing closed with `messages.SEARCH_HIT_STALE` on any mismatch), converts via `binding.position_map.range_to_u16(anchor)`, scrolls `shown.end` then `shown.start` into view, selects `[shown.start, shown.end)` with `KeepAnchor`, renders temporary `HIGHLIGHT_SEARCH` tint alongside quotation highlights in `_render_highlights()`, and focuses `self.text_view` for immediate one-click **Crear cita** or **Crear cita y aplicar código**. Clears `_search_highlight` and `_range_target` on document change or project close.
- **Deterministic keyboard tab order:** Chained all `search_panel` controls via `QWidget.setTabOrder` with `results_table.setTabKeyNavigation(False)` so Tab traversal never traps or loops and preserves all existing tabs' focus chains.

## 3. Verification Commands and Raw Results

All commands executed through `.venv\Scripts\python.exe -I` (Python 3.15.1) with `TMPDIR`, `TEMP`, and `TMP` set to `C:\Users\marco\AppData\Local\Temp`.

### 3.1 Focused Offscreen UI Verification
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I -m pytest tests/ui/test_ui_a103_search.py tests/ui/test_ui_a96_retrieval_tab.py tests/ui/test_ui_a83_memos.py tests/ui/test_ui_a7_geometry.py tests/ui/test_ui_a76_geometry.py tests/ui/test_ui_a93c3_journey.py -q --tb=short
```
Result: **Exit code 0 — `79 passed in 53.68s`**.

### 3.2 Native Windows Minimum Geometry Measurement & Focused Native Pass
```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -c "from PySide6.QtWidgets import QApplication; from aspicioqda.ui.main_window import MainWindow; app=QApplication([]); w=MainWindow(); w.show(); app.processEvents(); h=w.minimumSizeHint(); print(f'NATIVE_MIN={h.width()}x{h.height()}'); w.close(); assert w.worker.isFinished()"
.venv\Scripts\python.exe -I -m pytest tests/ui/test_ui_a103_search.py tests/ui/test_ui_a7_geometry.py -q --tb=short
```
Observed output:
- **`NATIVE_MIN=479x545`** (identical to the `A8.3` / `A9.6` native baseline).
- **Exit code 0 — `18 passed in 25.79s`**.

### 3.3 Full Native Windows UI Verification Pass (`ASPICIOQDA_UI_TEST_PLATFORM=windows`)
Executed in a fresh process from `C:\Users\marco\orca\workspaces\AspicioQDA\a10-3`:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests/ui -q --tb=short
```
Result: **Exit code 0 — `992 passed, 12 skipped in 552.51s (0:09:12)`**.
- All native-only Windows geometry (`479 x 545`, constrained usable screen), `BUSY["LoadSearchResults"]` width budget, and `A9.3c.3.2` modal focus restoration checks passed.
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py` (`lines 389, 419, 435, 447, 539`).

### 3.4 Full Quality Gate (`tools/check.py`, `ASPICIOQDA_UI_TEST_PLATFORM` unset)
Executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a10-3`:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I tools\check.py
```
Exit code: **0** (**8/8 PASS**):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `308 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 225 source files` |
| `import-linter` | **PASS** | `Analyzed 111 files, 638 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `collected 3630 items / 88 deselected / 3542 selected` — **PASS** |
| `pytest large` (`-m large`) | **PASS** | `88 passed, 3542 deselected in 474.12s (0:07:54)` |

Raw summary output:
```text
== summary
PASS  source scan
PASS  research baseline
PASS  ruff format
PASS  ruff check
PASS  mypy
PASS  import-linter
PASS  pytest
PASS  pytest large
```

## 4. File Inventory (`git status --short -uall`)

Modified tracked files (5):
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/messages.py`
- `src/aspicioqda/ui/worker.py`
- `tests/ui/test_ui_a83_memos.py` (updated `center_tabs.count() == 3` to `4` and asserted index `3` is `window.search_panel` / `messages.SEARCH_TAB_TITLE`)
- `tests/ui/test_ui_a96_retrieval_tab.py` (updated 3 `center_tabs.count() == 3` assertions to `4` and asserted index `3` is `window.search_panel` / `messages.SEARCH_TAB_TITLE`)

New untracked files (3):
- `docs/evidence/a10-3/A103_EVIDENCE.md`
- `src/aspicioqda/ui/search_panel.py`
- `tests/ui/test_ui_a103_search.py`

Total: **8 files** (all uncommitted; zero untracked temp artifacts).

## 5. Known Limitations and Out-of-Scope Items

- **Assistive technology & display scaling:** Automated offscreen and native Windows tests cover keyboard shortcuts (`Ctrl+Shift+F`, `Ctrl+F`, `Enter`), deterministic tab traversal with no focus traps, accessible names/descriptions, and native Windows minimum geometry (`479 x 545`). Live manual screen-reader checks (Narrator/NVDA), high-contrast themes, and 200% DPI scaling remain carried forward to cross-cutting `A13`/`A14` verification.
- **KWIC export:** Deferred to `A12` / Milestone `M6`.
- **Direct quotation creation from a search hit without jumping to the document:** Deferred to Tier C (analysts jump to the exact selected passage in one action and create/code the quotation immediately with **Crear cita** or **Crear cita y aplicar código**).
- **Documentation synchronization:** Updating `PROJECT_HANDOFF.md`, `ROADMAP.md`, `MVP_SCOPE.md`, and `UX_WORKFLOWS.md` is deferred to a separate authorized closeout step after independent audit and owner acceptance.

## 6. Morning Desktop QA Checklist (Native Windows Owner Walkthrough)

Launch via `.venv\Scripts\python.exe -I -m aspicioqda.ui`:
1. **Shortcuts & tab placement:** Press `Ctrl+Shift+F` and `Ctrl+F` with no project open and after opening a project; verify non-closable **Búsqueda** tab opens at index `3` (`Documento`, `Citas codificadas`, `Memos`, `Búsqueda`), focuses the search box, and does not shift window size or splitters.
2. **J3 Spanish search & toggles:** Search `"soberania"` to verify accent- and case-insensitive matches (`soberanía`, `SOBERANÍA`), toggle **Ignorar tildes**, **Distinguir mayúsculas**, and **Palabra completa**, and check 5-column KWIC alignment (right-aligned left context, bold tinted match, exact code-point position).
3. **Inline validation & empty states:** Submit empty/blank text and a combining-mark-only query (`\u0301`) with **Ignorar tildes** checked; confirm calm Spanish feedback without freezing or stale rows.
4. **Scope filter (`Alcance…` / `Quitar alcance`):** Restrict search by document, group, or attribute; verify independence from the **Documentos** and **Citas codificadas** filters and clean focus return on `Escape`/`Cancelar`/`Aplicar`.
5. **Jump-to-offset & one-click coding:** Press `Enter`, double-click, or click **Ir al texto** on a hit (including a hit late in a long document or in a document hidden by the **Documentos** filter); verify exact selection, viewport visibility, blue temporary highlight tint, and immediate one-click **Crear cita** / **Crear cita y aplicar código**.
6. **Pagination (`Cargar más…`):** On a query with >500 hits, verify **Cargar más…** appends the next page and hides once all hits are loaded.

## 7. Independent Audit and Formal Owner Acceptance (2026-12-03)

- **Independent read-only audit (`Aspicio-Auditor`):** **`APPROVE`** (zero findings) on `A10.3`, following **`APPROVE`** on `A10.1` (`bf1e0a5`) and `A10.2` (`0c2232c`). Implementation was committed locally on branch `OcraOcra/a10-3` at `6c53fec` (`6c53fec7417513d94e8631859b07fc33c2dabd4c`, "feat(ui): add central Search & KWIC tab, jump-to-offset, and Windows QA (A10.3)").
- **Owner manual native Windows desktop QA (2026-12-03, `.venv\Scripts\python.exe -I -m aspicioqda.ui`):** **`5/5 PASS`**:
  1. `Ctrl+Shift+F` / `Ctrl+F` opening the non-closable central **Búsqueda** tab (index `3`) with zero layout shift.
  2. Accent and `ñ` Unicode folding.
  3. 5-column KWIC table and **`Alcance…`** scope filter.
  4. Exact jump-to-offset in the document viewer with immediate one-click quotation creation.
  5. **`Cargar más…`** pagination across 2,063 matches.
- **Formal acceptance decision:** On 2026-12-03, the owner formally accepted increment `A10.3` and closed **Milestone `A10` (Search & KWIC)** with the explicit limitations recorded in §5, authorizing a single local closeout commit on `OcraOcra/a10-3` updating `docs/evidence/a10-3/A103_EVIDENCE.md` and `docs/development/PROJECT_HANDOFF.md` (local-only; no `git push` or remote pull request).
