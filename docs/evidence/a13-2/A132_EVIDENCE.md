# AspicioQDA Increment A13.2 Evidence Record

Status: **IMPLEMENTED AND VERIFIED LOCALLY — uncommitted on `OcraOcra/a13-2` over `e300dbb`, ready for independent read-only audit (`Aspicio-Auditor`).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a13-2` |
| Branch | `OcraOcra/a13-2` (branched from `OcraOcra/a13-1` / `e300dbb`) |
| Base commit (`git rev-parse --short HEAD`) | `e300dbb` (unchanged; zero commits made) |
| Working tree at start (`git status --short`) | Clean (empty) |
| Runtime | Python `3.15.2` (`.venv`, isolated mode `-I`, strictly offline local venv cloned from sibling `a13-1\.venv` with editable `.pth` pointing strictly to `C:\Users\marco\orca\workspaces\AspicioQDA\a13-2\src`), PySide6 `6.12.0`, shiboken6 `6.12.0`, SQLite `3.53.4`, `regex` `2026.9.29` |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations) |
| Locked owner decisions preserved | `D1(A)` (no `tr()` wrapping), `D2(B)` (native `QMenuBar` with 6 Spanish menus), `D3(A)` (exact global shortcuts `["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]`), `D4(A)` (`ExactTextEdit.setTabChangesFocus(True)`), `D5(A)` (`ContextPreview.expand_button` kept icon-only), `D6(B)` (coordinated left-pane height budget `<= 479 x 490` natively), `D7(A)` (verbatim `banner` announcements matching visual banner, never logging to `request_log` or disk) |
| Strict scope compliance | Modified or created files **ONLY** under `src/aspicioqda/ui/`, `tests/ui/`, and `docs/evidence/a13-2/A132_EVIDENCE.md`. Zero edits to `domain/`, `text/`, `storage/`, `app/`, `interchange/`, `pyproject.toml`, `requirements/`, `tools/`, `CLAUDE.md`, `docs/research-baseline/`, schema v3, or `tests/app/golden/a9_1a_baseline.json`. Zero new dependencies, zero `tempfile`, zero network imports, zero `setStyleSheet()`, pure-ASCII Python source (`\uXXXX` escapes), only `PySide6.{QtCore,QtGui,QtWidgets}` in `src/aspicioqda/ui/` (`+ QtTest` in `tests/ui/`), strict `mypy` clean (`0` issues), 8/8 `import-linter` contracts kept |

## 2. Summary of Changes and Preserved Invariants

### 2.1 Screen Reader UIA Semantics & Non-Redundant Labels
- **`src/aspicioqda/ui/accessibility.py`:** Added `wire_label_buddy`, `ValidationAnnouncer`, `NONREDUNDANT_LABEL_PROPERTY`, `FALLBACK_NAME_PROPERTY`, and `_NonRedundantLabelAccessible` (registered once via `QAccessible.installFactory` through `ensure_accessible_factory()`), ensuring UIA `Name` is non-empty and `Description` is never duplicated identically to `Name` on `ElidedLabel` and `_CountsLabel` without mutating widget properties asserted by closed `A9.2e`, `A9.5`, and `A9.3c3.2` tests.
- **`src/aspicioqda/ui/messages.py`:** Added pure-ASCII Spanish UIA names, descriptions, and content-free announcement templates (`AUTHOR_ACCESSIBLE`, `DOCUMENTS_ACCESSIBLE`, `DOCUMENT_TEXT_ACCESSIBLE`, `DOCUMENT_TEXT_ACCESSIBLE_DESCRIPTION`, `DOCUMENT_QUOTATIONS_ACCESSIBLE`, `CODES_TREE_ACCESSIBLE`, `CENTER_TABS_ACCESSIBLE`, `EXPORT_MENU_ACCESSIBLE`, `CODED_COUNTS_ACCESSIBLE`, `BANNER_ACCESSIBLE`, `BANNER_SEVERITY_*`, dialog control labels, `active_tab_announcement`, `attribute_no_value_accessible`, and `comparison_results_announcement`) while leaving `BUSY` untouched (`<= 181 px`).
- **`src/aspicioqda/ui/main_window.py`:** Wired explicit Spanish `accessibleName` and `QLabel.setBuddy` across all 10 unnamed core widgets (`author_combo`, `documents`, `groups`, `group_members`, `text_view` with read-only `accessibleDescription`, `document_quotations`, `codes`, `coded_quotations`, `attributes`, `doc_attribute_table`), plus `_CountsLabel`, `_RetrievalDetailsDialog` (`title` + `close_button`), `banner`, and `_button_row` buttons.
- **Modal Dialogs & Filter Panels (`filter_dialog.py`, `code_tree.py`, `memo_dialogs.py`, `attribute_dialogs.py`, `group_dialogs.py`, `comparison_dialog.py`):** Added Spanish `accessibleName`, `setBuddy`, and live `accessibleDescription` across all 15 dialogs (including `DocumentAttributesDialog` `"<name> (<type>)"` value names, `"Sin valor para <name>"` checkboxes, and live `entry.editor.setAccessibleDescription` synchronization; `ElidedLabel` non-redundant UIA factory wiring).

### 2.2 Content-Free Live Announcements & Severity Banner (`D7(A)`, `PRIVACY_SECURITY P3`)
- **`src/aspicioqda/ui/accessibility.py`:** Implemented `announce(widget, message, *, assertive=False)` using `QAccessibleAnnouncementEvent`, `QAccessible.AnnouncementPoliteness.{Assertive,Polite}`, and `QAccessible.updateAccessibility`, plus an in-memory test spy context manager (`capture_announcements`) that never writes to `request_log` or disk.
- **`src/aspicioqda/ui/main_window.py`:** Added compact sibling severity indicator `self.banner_icon` next to `self.banner` (`SP_MessageBoxCritical` for `error`/`refusal`, `SP_MessageBoxWarning` for `warning`/`partial`, `SP_MessageBoxInformation` for `info`, hidden when empty/`none`, height bound to `fontMetrics().height()` without mutating `banner.text()`). Wired `accessibility.announce` in `_show()` (`Assertive` for `error`/`refusal`/`warning`/`partial`, `Polite` for `info`, plus deletion-reconciliation notices matching visual `banner` per `D7(A)` and `UX_WORKFLOWS.md:24-25`) and `_center_tab_changed()` (`"Pestaña activa: <tabText>"`).
- **Content-Free Panel & Dialog Validation Announcements:** `SearchPanel.show_results` and `ComparisonPanel.show_results` dispatch polite count-only announcements (zero query text, snippets, attribute values, or corpus text); modal dialogs use debounced content-free `ValidationAnnouncer` (plus `DocumentAttributesDialog` conversion banner announcement).

### 2.3 Windows High Contrast, Color Independence & Unified Swatches
- **`src/aspicioqda/ui/theme.py`:**
  - Implemented `is_high_contrast(widget=None)` with widget property override (`HIGH_CONTRAST_PROPERTY`), test override (`set_high_contrast_override` / `high_contrast_override`), PySide6 6.12 non-chaining `QGuiApplication.styleHints().accessibility().contrastPreference()`, Win32 `ctypes` `SystemParametersInfoW(0x0042)` (`SPI_GETHIGHCONTRAST`) checking `HCF_HIGHCONTRASTON` (`0x1`) under `sys.platform == "win32"`, and a calibrated HC `QPalette` heuristic covering simulated Windows 11 High Contrast themes (Night Sky, Aquatic, Dusk, Desert) without false positives on standard Light/Dark themes.
  - Added WCAG sRGB `relative_luminance` and `contrast_ratio` helpers, `highlight_format` (`quotation`, `selected`, `search`), and `match_cell_style`: standard mode preserves exact existing highlight/tint background colors (`HIGHLIGHT`, `HIGHLIGHT_SELECTED`, `HIGHLIGHT_SEARCH`, `MATCH_TINT`) and adds color-independent underline cues (`DotLine` / `SingleUnderline` / `DashUnderline`); High Contrast mode uses strictly system `QPalette` roles (`Highlight`/`HighlightedText`, contrasting `Link`/`WindowText` underline, `Bold`) achieving `>= 4.5:1` text contrast and `>= 3.0:1` UI indicator contrast.
  - Replaced all 3 duplicated `_swatch()` helpers (`code_tree.py`, `memos_panel.py`, `memo_dialogs.py`) with bordered, multi-DPR (`1x` + `2x`, `12x12` logical px) `theme.code_swatch(...)` rendering `WindowText` borders on solid swatches and border + diagonal slash for `color is None`.
- **Dynamic Palette & Style Reactivity:** `MainWindow` retains references to `styleHints()` / `accessibility()` across `contrastPreferenceChanged` (disconnected cleanly in `closeEvent`), handles `changeEvent` (`ApplicationPaletteChange`, `PaletteChange`, `StyleChange`), and uses `eventFilter` on `text_view` (and `SearchPanel.results_table`) to re-render highlights and KWIC cells after child palette propagation; `CodeTreeView`, `MemosPanel`, `MemoLinkDialog`, `TargetMemosDialog`, and icon-only `ContextPreview.expand_button` (`D5(A)`) refresh icons cleanly on palette/style changes.

### 2.4 Automated A13.2 Verification Suite
- **`tests/ui/test_ui_a132_accessibility_contrast.py`:** Added 6 end-to-end tests running both offscreen and natively on Windows covering:
  1. `MainWindow` UIA names, roles, `setBuddy` associations, and non-redundant labels.
  2. All 15 dialogs UIA semantics, `setBuddy`, unique `"Sin valor para <attr>"` checkboxes, and live validation descriptions.
  3. Live `QAccessibleAnnouncementEvent` dispatch (`Assertive`/`Polite`), banner severity icons, center tab switches, search/comparison results, and modal validation transitions.
  4. Strict P3 privacy sentinel verification across document open, quotation creation, coding, search, comparison, memo editing, and export error paths, plus `D7(A)` deletion-reconciliation banner verification.
  5. Simulated Windows 11 High Contrast themes (Night Sky, Aquatic, Dusk, Desert), WCAG `>= 4.5:1` / `>= 3.0:1` ratios, multi-DPR bordered swatches (`#000000`, `#ffffff`, `None`), color-independent underlines, and dynamic `PaletteChange` reactivity (including return to standard palette).
  6. Preserved A13.1/A13.2 invariants: `2` splitters, `4` toolbars, `6`-menu `QMenuBar`, exact global shortcuts, `<= 479 x 490` native `minimumSizeHint()` across all 5 tabs and active error banner, `BUSY <= 181 px`, and icon-only `ContextPreview.expand_button` (`D5(A)`).

## 3. Verification Commands and Observed Results

All commands executed through `.venv\Scripts\python.exe -I` (Python `3.15.2`, verified importing `C:\Users\marco\orca\workspaces\AspicioQDA\a13-2\src\aspicioqda\__init__.py`).

### 3.1 Native Windows Geometry, `QMenuBar`, `BUSY` & Active-Banner Measurement
Observed output on native Windows (`ASPICIOQDA_UI_TEST_PLATFORM='windows'`, `PLATFORM=windows`, PySide6 `6.12.0`):
```text
PLATFORM windows
SPLITTERS 2
TOOLBARS 4
MENUBAR_MENUS 6 ['&Archivo', '&Citas', 'Có&digos', '&Organizar', 'A&nálisis', '&Exportar']
MENUBAR_MIN (78, 32)
MENUBAR_HINT (472, 32)
SHORTCUTS ['Ctrl+F', 'Ctrl+M', 'Ctrl+Shift+F', 'Ctrl+Shift+R']
BUSY_LIMIT_PX 181
MAX_READ_PX (181, 'LoadCodeRetrieval')
MAX_EXPORT_A12_PX (153, 'ExportComparison')
TAB_0 Documento (473, 484)
TAB_1 Citas codificadas (473, 484)
TAB_2 Memos (473, 484)
TAB_3 Búsqueda (473, 484)
TAB_4 Comparación (473, 484)
BANNER_error (473, 485) icon_visible True
BANNER_warning (473, 485) icon_visible True
BANNER_info (473, 485) icon_visible True
```
Native Windows `minimumSizeHint()` stays at **`473 x 484`** across all 5 central tabs and **`473 x 485`** with active `error`/`warning`/`info` banners and `banner_icon` visible (`<= 479 x 490`, strictly `<= 479 x 545`), `menuBar()` `sizeHint` is `472 x 32` (`<= 479`), and `BUSY` stays within `181 px`.

### 3.2 Full Quality Gate (`tools/check.py`, offscreen)
Command (unsandboxed with `TMPDIR`, `TEMP`, `TMP` = `C:\Users\marco\AppData\Local\Temp`):
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I tools\check.py
```
Result: **Exit code 0 — 8/8 PASS** (wall time `20m2s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `346 files already formatted` *(pre-evidence; `347` on final tree with `A132_EVIDENCE.md`)* |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 255 source files` |
| `import-linter` | **PASS** | `Analyzed 130 files, 833 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3806 passed, 5 skipped, 97 deselected in 591.30s (0:09:51)` |
| `pytest large` (`-m large`) | **PASS** | `97 passed, 3811 deselected in 605.87s (0:10:05)` |

### 3.3 Focused Native Windows UI Suites (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Standalone native Windows A13.2 suite:
```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a132_accessibility_contrast.py -v
```
Result: **Exit code 0 — `6 passed in 4.37s`**.

Focused 12-file native Windows UI regression suite:
```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a132_accessibility_contrast.py tests\ui\test_ui_a131_keyboard_focus.py tests\ui\test_ui_a7_geometry.py tests\ui\test_ui_a76_geometry.py tests\ui\test_ui_a93c3_geometry.py tests\ui\test_ui_a93c32_modal_focus.py tests\ui\test_ui_a96_retrieval_tab.py tests\ui\test_ui_a83_memos.py tests\ui\test_ui_a103_search.py tests\ui\test_ui_a113_comparison.py tests\ui\test_ui_a123_exports.py tests\ui\test_ui_large_document.py -q
```
Result: **Exit code 0 — `148 passed in 265.94s (0:04:25)`**.

### 3.4 Whole-Directory Native Windows UI Suite (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Command (unsandboxed with `TMPDIR`, `TEMP`, `TMP` = `C:\Users\marco\AppData\Local\Temp` so native Win32 clipboard access in `test_ui_a93c2b3_expanded_context.py` is unblocked):
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui -q --tb=short
```
Result: **Exit code 0 — `1026 passed, 12 skipped, 0 failed in 629.27s (0:10:29)`**:
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py`.
- Zero failures across all 1,026 native Windows UI tests (1,038 collected total, including `test_ui_a132_accessibility_contrast.py`, `test_ui_a131_keyboard_focus.py`, `test_ui_large_document.py`, and `test_ui_a93c2b3_expanded_context.py`).

### 3.5 Post-Evidence Static & Git Verification
Executed AFTER writing `docs/evidence/a13-2/A132_EVIDENCE.md`:
- `.venv\Scripts\python.exe -I -m ruff format --check .`: **`347 files already formatted`** (Exit code `0`)
- `.venv\Scripts\python.exe -I -m ruff check .`: **`All checks passed!`** (Exit code `0`)
- `Test-Path pytest-of-marco`: **`False`**
- `git rev-parse --short HEAD`: **`e300dbb`**
- `git diff --check`: empty output (Exit code `0`)
- `git status --short`: lists strictly the 16 uncommitted A13.2 files below.

## 4. Complete File Inventory (Uncommitted on `OcraOcra/a13-2` over `e300dbb`)

### Modified Tracked Files (12)
- `src/aspicioqda/ui/attribute_dialogs.py`
- `src/aspicioqda/ui/code_tree.py`
- `src/aspicioqda/ui/comparison_dialog.py`
- `src/aspicioqda/ui/comparison_panel.py`
- `src/aspicioqda/ui/context_preview.py`
- `src/aspicioqda/ui/filter_dialog.py`
- `src/aspicioqda/ui/group_dialogs.py`
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/memo_dialogs.py`
- `src/aspicioqda/ui/memos_panel.py`
- `src/aspicioqda/ui/messages.py`
- `src/aspicioqda/ui/search_panel.py`

### Created Untracked Files (4)
- `src/aspicioqda/ui/accessibility.py`
- `src/aspicioqda/ui/theme.py`
- `tests/ui/test_ui_a132_accessibility_contrast.py`
- `docs/evidence/a13-2/A132_EVIDENCE.md`

## 5. Explicit Non-Goals & Carried-Forward Scope
- `app.py` High-DPI rounding policy (`PassThrough`), multi-DPI dialog screen-clamping (`fit_dialog_to_screen`), `FontChange` label resizing, and manual Windows 11 desktop QA (Narrator/NVDA, OS High Contrast, `200%` DPI) are deferred to increment `A13.3`.
- No `QStyleSheet` / `.qss`, no `tr()` / `QCoreApplication.translate()` (`D1(A)`), and no upstream Qt `QTBUG-130489` patching.
- `ContextPreview.expand_button` (`Ampliar contexto`) remains icon-only (`D5(A)`).
