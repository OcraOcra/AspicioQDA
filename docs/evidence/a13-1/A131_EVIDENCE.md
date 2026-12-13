# AspicioQDA Increment A13.1 Evidence Record

Status: **IMPLEMENTED AND VERIFIED LOCALLY — uncommitted on `OcraOcra/a13-1` over `39b6119`, ready for independent read-only audit (`Aspicio-Auditor`).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a13-1` |
| Branch | `OcraOcra/a13-1` (branched from `39b6119` / `m1/a12`) |
| Base commit (`git rev-parse --short HEAD`) | `39b6119` (unchanged; zero commits made) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, strictly offline local venv cloned from sibling `a12-3\.venv` with editable `.pth` pointing strictly to `C:\Users\marco\orca\workspaces\AspicioQDA\a13-1\src`), PySide6-Essentials / shiboken6 6.12.0, SQLite 3.53.4, `regex` 2026.9.29 |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations) |
| Locked owner decisions implemented | `D1(A)` (Accessibility/High-Contrast/High-DPI scope, zero `tr()` wrapping), `D2(B)` (native `QMenuBar` with unique ASCII `Alt` mnemonics / `F10`), `D3(A)` (zero new global `window.actions()` shortcuts), `D4(A)` (`ExactTextEdit.setTabChangesFocus(True)`), `D5(A)` (`Ampliar contexto` kept icon-only), `D6(B)` (coordinated left-pane list minimum height reduction) |
| Strict scope compliance | Modified or created files **ONLY** under `src/aspicioqda/ui/`, `tests/ui/`, and `docs/evidence/a13-1/A131_EVIDENCE.md`. Zero edits to `domain/`, `text/`, `storage/`, `app/`, `interchange/`, `pyproject.toml`, `requirements/`, `tools/`, `CLAUDE.md`, `docs/research-baseline/`, schema v3, or `a91a_golden` DTOs. Zero new dependencies, zero `tempfile` in `src/`, zero network imports, pure-ASCII Python source (`\uXXXX` escapes), only `QtCore`/`QtGui`/`QtWidgets` in `src/aspicioqda/ui/` (`+ QtTest` in `tests/ui/`), all 8 `import-linter` contracts kept, strict `mypy` clean |

## 2. Summary of Changes and Preserved Invariants

### 2.1 Native `QMenuBar`, Toolbar Overflow Labels & Shortcuts (`D2(B)`, `D3(A)`)
- **`src/aspicioqda/ui/messages.py`:** Added pure-ASCII Spanish constants for the native menu bar (`MENU_BAR_ACCESSIBLE`, `MENU_FILE`, `MENU_QUOTATIONS`, `MENU_CODES`, `MENU_ORGANIZE`, `MENU_ANALYSIS`, `MENU_EXPORT`), tab-bar scroll button accessible names (`TAB_SCROLL_LEFT_ACCESSIBLE`, `TAB_SCROLL_RIGHT_ACCESSIBLE`), and `toolbar_overflow_accessible(toolbar_title)`. Left all `BUSY` strings untouched so the native `<= 181 px` budget holds.
- **`src/aspicioqda/ui/main_window.py` (`_build_menu_bar`, `_label_toolbar_overflow`):**
  - Populated `self.menuBar()` (`mainMenuBar`) with 6 compact Spanish top-level menus using unique ASCII `Alt` mnemonics (`&Archivo` [`A`], `&Citas` [`C`], `Có&digos` [`D`], `&Organizar` [`O`], `A&nálisis` [`N`], `&Exportar` [`E`]), measuring `78 x 32 px` (`minimumSizeHint`) and `472 x 32 px` (`sizeHint`) natively on Windows (`<= 479 px`).
  - Reused the **exact existing `QAction` objects** for all 22 previously `NoFocus` toolbar actions (`Proyecto`, `Códigos`, `Grupos`, and `Comentario de la cita`) plus panel/attribute/memo/search/comparison/export actions so enabled/disabled states and slots remain 100% synchronized with zero duplicate callbacks.
  - Preserved contractual exclusivity: `action_export_retrieval` stays exclusively in `retrieval_filter_button.menu()` and `coded_quotations.actions()` (never in `export_menu`, `QMenuBar`, or `QToolBar`), and `action_view_context` stays exclusively on `coded_quotations` (`Alt+Enter` `WidgetShortcut`).
  - Preserved `D3(A)`: zero new global shortcuts on `window.actions()` (strictly `["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]`).
  - Preserved all 4 existing `QToolBar`s (`len(QToolBar) == 4`) and assigned Spanish `accessibleName` and `toolTip` to every toolbar's `qt_toolbar_ext_button` overflow button.

### 2.2 Coordinated Left-Pane Minimum Height Reduction & Reading Height (`D6(B)`)
- **`src/aspicioqda/ui/main_window.py`:**
  - Set `setMinimumHeight(36)` on `self.documents`, `self.groups`, and `self.group_members` and tightened `left_layout` (`setContentsMargins(6, 4, 6, 4)`, `setSpacing(3)`), leaving `attribute_panel.setMinimumHeight(110)` intact.
  - With the `32 px` native Windows `QMenuBar` present, native `MainWindow.minimumSizeHint()` across all 5 central tabs dropped from `479 x 545` to **`473 x 484`** (`<= 479 x 495` and strictly `<= 479 x 545`), reclaiming `61 px` vertically for `1920x1080 @ 200%` DPI and `1024x576 @ 100%` displays.
  - Adjusted the vertical splitter's initial bottom height in `rows.setSizes([10000, 150])` (from `180` to `150`, still `40 px` above `attribute_panel`'s `110 px` minimum) to offset the `32 px` native Windows `QMenuBar` and preserve document reading height (`test_ui_large_document.py`'s `viewport().height() > 425` at `1400 x 800`).

### 2.3 Context-Menu Parity (`UX_WORKFLOWS.md:18`)
- **`src/aspicioqda/ui/main_window.py`:** Added `self.action_remove_coding` to `self.document_quotations` context menu alongside `self.action_quotation_comment` and `self.action_quotation_memos`. Verified `self.documents.actions()` and `self.coded_quotations.actions()` remain untouched.

### 2.4 Tab-Trap Elimination & Focus Chains
- **`src/aspicioqda/ui/main_window.py`:**
  - Added `table.setTabKeyNavigation(False)` inside `_attribute_table()` (covering `attributes` and `doc_attribute_table`), allowing single-Tab exit regardless of row count.
  - Configured `center_tabs.tabBar()` `ScrollLeftButton` and `ScrollRightButton` with `Qt.FocusPolicy.NoFocus` and Spanish accessible names/tooltips.
  - Set `Qt.FocusPolicy.StrongFocus` on `filter_button`, `retrieval_filter_button`, `_button_row` buttons (`attributeActions`/`documentAttributeActions`), and `memos_bar` menu buttons (`memos_menu_button`, `search_menu_button`, `comparison_menu_button`, `export_menu_button`).
  - Hardened `_center_tab_changed` via `_focus_active_center_tab` so switching central tabs never leaves keyboard focus stranded on an invisible widget from the previous tab, while preserving `tabBar` arrow-key switching, the `A9.6` Tab chain (`codes -> tabBar -> documentText -> attributes` within 8 Tabs), and `coded_quotations <-> context_preview.body`.
- **`src/aspicioqda/ui/code_tree.py`:** Enabled `CodeEditDialog.description.setTabChangesFocus(True)`.
- **`src/aspicioqda/ui/group_dialogs.py`:** Enabled `GroupFormDialog.description_edit.setTabChangesFocus(True)`.
- **`src/aspicioqda/ui/attribute_dialogs.py`:** Enabled `AttributeFormDialog.description_edit.setTabChangesFocus(True)`, `ExactTextEdit.setTabChangesFocus(True)` (`D4(A)`), and `scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)` on `DocumentAttributesDialog`.
- **`src/aspicioqda/ui/comparison_dialog.py`:** Added explicit `QWidget.setTabOrder` chain (`code_combo -> include_subcodes_check -> groups_radio -> attribute_radio -> attribute_combo -> slices_list -> move_up_button -> move_down_button -> accept_button -> cancel_button`).
- **`src/aspicioqda/ui/filter_dialog.py`:** Completed `setTabOrder` chain (`tree -> apply_button -> cancel_button -> clear_button`) for both `DocumentFilterDialog` and subclass `RetrievalFilterDialog`.

### 2.5 Unified Modal Focus Restoration (`A9.3c3.2` Preserved)
- **`src/aspicioqda/ui/main_window.py` (`_run_modal_prompt`, `_restore_focus_widget`):**
  - Added `_run_modal_prompt(prompt, *, invoker=None, require_project=True)` and updated `_restore_focus_widget` to check visibility, enabled state, and non-`NoFocus` policy using `Qt.FocusReason.OtherFocusReason` (preserving `A9.3c3.2` incidental-focus protection on `self.documents`).
  - Wired `_run_modal_prompt` across all previously unrestored modal prompt call sites (`new_project`, `open_project`, `_offer_migration`, `import_document`, `_create_code`, `edit_code`, `move_code`, `add_author`, `remove_coding`, `new_group`, `edit_group`, `edit_group_members`, `delete_group`, `new_attribute`, `edit_attribute`, `delete_attribute`, `edit_document_attributes`, `_choose_filter`, `_choose_retrieval_filter`, `export_results`, `export_codebook`, `export_shown_retrieval`, `export_current_memo`, `export_all_memos`, `export_search_results`, `export_comparison`, plus `export_refi_qda` destination prompt and `closeEvent` unsaved-memo cancel).

## 3. Verification Commands and Observed Results

All commands executed through `.venv\Scripts\python.exe -I` (Python 3.15.2, verified importing `C:\Users\marco\orca\workspaces\AspicioQDA\a13-1\src\aspicioqda\__init__.py`) with `TMPDIR`, `TEMP`, and `TMP` set to `C:\Users\marco\AppData\Local\Temp`.

### 3.1 Native Windows Geometry, `QMenuBar` Width & `BUSY` Pixel-Width Measurement
Observed output on native Windows (`QT_QPA_PLATFORM=windows`, PySide6 6.12.0):
```text
SPLITTERS=2 TOOLBARS=4
MENUBAR_MENUS=6 MENUBAR_MIN=78x32 MENUBAR_HINT=472x32
SHORTCUTS=['Ctrl+F', 'Ctrl+M', 'Ctrl+Shift+F', 'Ctrl+Shift+R']
BUSY_LIMIT_PX=181 MAX_READ_PX=181 MAX_EXPORT_A12_PX=153
TAB_0=Documento MIN=473x484
TAB_1=Citas codificadas MIN=473x484
TAB_2=Memos MIN=473x484
TAB_3=Búsqueda MIN=473x484
TAB_4=Comparación MIN=473x484
```
Note: All 5 central tabs share identical native minimum size **`473 x 484`** (`<= 479 x 495`, strictly `<= 479 x 545`), `menuBar()` `minimumSizeHint` is `78 x 32` and `sizeHint` is `472 x 32` (`<= 479`), and `test_ui_large_document.py::test_a_target_is_visible_in_a_larger_window_and_the_viewport_width_is_stable[0.75|0.999]` passed natively (`viewport().height() > 425` at `1400 x 800`).

### 3.2 Full Quality Gate (`tools/check.py`, offscreen)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I tools\check.py
```
Result: **Exit code 0 — 8/8 PASS** (wall time `21m57s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `343 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 252 source files` |
| `import-linter` | **PASS** | `Analyzed 128 files, 805 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3800 passed, 5 skipped, 97 deselected in 611.26s (0:10:11)` |
| `pytest large` (`-m large`) | **PASS** | `97 passed, 3805 deselected in 699.29s (0:11:39)` |

### 3.3 Focused Native Windows UI Suites (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a131_keyboard_focus.py tests\ui\test_ui_a7_geometry.py tests\ui\test_ui_a76_geometry.py tests\ui\test_ui_a93c3_geometry.py tests\ui\test_ui_a93c32_modal_focus.py tests\ui\test_ui_a96_retrieval_tab.py tests\ui\test_ui_a83_memos.py tests\ui\test_ui_a103_search.py tests\ui\test_ui_a113_comparison.py tests\ui\test_ui_a123_exports.py -q
```
Result: **Exit code 0 — `114 passed in 97.04s (0:01:37)`** (including 8/8 in `tests/ui/test_ui_a131_keyboard_focus.py`, plus all geometry, modal-focus, retrieval-tab, memos, search, comparison, and export regression suites).

### 3.4 Whole-Directory Native Windows UI Suite (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui -q --tb=short
```
Result: **Exit code 0 — `1020 passed, 12 skipped, 0 failed in 545.36s (0:09:05)`**:
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py`.
- Zero failures across all 1,020 native Windows UI tests, including `tests/ui/test_ui_a131_keyboard_focus.py`, `tests/ui/test_ui_large_document.py`, and `tests/ui/test_ui_a93c2b3_expanded_context.py`.

## 4. Complete File Inventory (Uncommitted on `OcraOcra/a13-1` over `39b6119`)

### Modified Tracked Files (7)
- `src/aspicioqda/ui/attribute_dialogs.py`
- `src/aspicioqda/ui/code_tree.py`
- `src/aspicioqda/ui/comparison_dialog.py`
- `src/aspicioqda/ui/filter_dialog.py`
- `src/aspicioqda/ui/group_dialogs.py`
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/messages.py`

### Created Untracked Files (2)
- `tests/ui/test_ui_a131_keyboard_focus.py`
- `docs/evidence/a13-1/A131_EVIDENCE.md`

## 5. Explicit Non-Goals & Carried-Forward Scope
- Deferred shortcuts `Ctrl+K`/`Ctrl+Q` (`D5` / A5–A6), navigation history `Alt+Left`/`Alt+Right`, and Qt `tr()` internationalization (`D1(A)`) remain intentionally outside `A13.1`.
- UIA widget accessible names/`setBuddy` wiring, content-free `QAccessibleAnnouncementEvent` announcements (`D7(A)`), and Windows High Contrast / color-independent rendering are scheduled for increment `A13.2`.
- `app.py` High-DPI rounding policy (`PassThrough`), multi-DPI dialog screen-clamping, `FontChange`/`StyleChange` reactivity, and owner manual Windows 11 desktop QA (Narrator/NVDA, High Contrast, 200% DPI) are scheduled for increment `A13.3`.
- `Ampliar contexto` remains icon-only (`D5(A)`).

## 6. Independent Audit Sign-Off

- **Independent read-only audit (`Aspicio-Auditor`):** **`Verdict: APPROVE WITH NON-BLOCKING FINDINGS`** (0 blocking findings; 1 benign evidence-only non-blocking finding: `ruff format --check .` reported `343 files already formatted` on the final tree including `A131_EVIDENCE.md` vs. `342` recorded prior to creating the evidence file).
- **Independent native Windows verification by auditor:** Focused native Windows suite passed (`142 passed`).
- **Remediation:** Updated the `ruff format` count in Section 3.2 (`342 -> 343`) and re-verified `source scan`, `research baseline`, `ruff format --check .` (`343 files already formatted`), `ruff check .`, and `git diff --check` with zero edits to the 8 audited Python files prior to the isolated local commit on `OcraOcra/a13-1`.
