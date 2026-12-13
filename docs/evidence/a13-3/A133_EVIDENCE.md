# AspicioQDA Increment A13.3 Evidence Record

Status: **IMPLEMENTED AND VERIFIED LOCALLY — uncommitted on `OcraOcra/a13-3` over `e077592`, ready for independent read-only audit (`Aspicio-Auditor`) and subsequent owner manual Windows 11 desktop QA.**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a13-3` |
| Branch | `OcraOcra/a13-3` (branched from `OcraOcra/a13-2` / `e077592`) |
| Base commit (`git rev-parse --short HEAD`) | `e077592` (unchanged; zero commits made) |
| Working tree at start (`git status --short`) | Clean (empty) |
| Runtime | Python `3.15.2` (`.venv`, isolated mode `-I`, strictly offline local venv cloned from sibling `a13-2\.venv` with editable `.pth` pointing strictly to `C:\Users\marco\orca\workspaces\AspicioQDA\a13-3\src`), PySide6 `6.12.0`, shiboken6 `6.12.0`, SQLite `3.53.4`, `regex` `2026.9.29` |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations) |
| Locked owner decisions preserved | `D1(A)` (no `tr()` wrapping), `D2(B)` (native `QMenuBar` with 6 Spanish menus), `D3(A)` (exact global shortcuts `["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]`), `D4(A)` (`ExactTextEdit.setTabChangesFocus(True)`), `D5(A)` (`ContextPreview.expand_button` kept icon-only with `text() == ""`), `D6(B)` (coordinated left-pane height budget `<= 479 x 490` natively), `D7(A)` (verbatim `banner` announcements matching visual banner, never logging to `request_log` or disk) |
| Strict scope compliance | Modified or created files **ONLY** under `src/aspicioqda/ui/`, `tests/ui/`, and `docs/evidence/a13-3/A133_EVIDENCE.md`. Zero edits to `domain/`, `text/`, `storage/`, `app/`, `interchange/`, `pyproject.toml`, `requirements/`, `tools/`, `CLAUDE.md`, `docs/research-baseline/`, `docs/development/PROJECT_HANDOFF.md`, schema v3, or `tests/app/golden/a9_1a_baseline.json`. Zero new dependencies, zero `tempfile`, zero network imports, zero `setStyleSheet()`, pure-ASCII Python source (`\uXXXX` escapes), only `PySide6.{QtCore,QtGui,QtWidgets}` in `src/aspicioqda/ui/` (`+ QtTest` in `tests/ui/`), strict `mypy` clean (`0` issues), 8/8 `import-linter` contracts kept |

## 2. Summary of Changes and Preserved Invariants

### 2.1 High-DPI Policy & Shared Screen-Clamping Utilities
- **`src/aspicioqda/ui/layout_utils.py`:** Generalized the `ContextDialog` screen-fitting pattern into strictly typed reusable helpers:
  - `usable_screen_area(widget, *, fallback=FALLBACK_SCREEN_AREA)`: resolves the active `QScreen` (preferring an unshown child dialog's parent screen when present, falling back to `widget.screen()`, `parent.screen()`, `QGuiApplication.primaryScreen()`, or `1280 x 720`).
  - `keep_inside_area(window, area)`: repositions windows/dialogs including frame geometry inside `area`.
  - `scaled_px(metrics, base_px, *, reference_line_spacing=16)`: scales pixel dimensions proportionally to `metrics.lineSpacing()` without shrinking below `base_px`.
  - `fit_window_to_screen(window, preferred, *, area=None)` + one-shot `_WindowFitFilter`: clamps `MainWindow`'s preferred `1200 x 750` startup size to `availableGeometry()` accounting for live native frame borders on first show (`extra_w`, `extra_h`) while respecting `minimumSizeHint()` and centering inside the screen (removing the filter immediately after first show so subsequent user resizes and `G1` geometry tests remain untouched).
  - `fit_dialog_to_screen(dialog, preferred, minimum=None, *, area=None, share=0.90)` + `_ScreenFitFilter`: clamps dialog initial and minimum sizes to `90%` of `availableGeometry()`, accounts for `layout.minimumHeightForWidth(width)` and live native window frame borders on show, syncs `windowHandle().setScreen(...)` to the parent screen across multi-monitor setups, and avoids Python/C++ reference cycles in `QObject.eventFilter` (`_ScreenFitFilter` and `_WindowFitFilter` hold zero back-references to the watched widget so shiboken6 cyclic GC destruction never raises `AttributeError`).
- **`src/aspicioqda/ui/app.py`:** Added `QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)` guarded by `if QApplication.instance() is None:` before `QApplication(argv)`, and replaced bare `window.resize(1200, 750)` with `fit_window_to_screen(window, PREFERRED_WINDOW_SIZE)`.

### 2.2 Responsive Modal Dialogs Across 100%–200% Display Scaling
- **`src/aspicioqda/ui/filter_dialog.py`:** Lowered `DocumentFilterDialog` / `RetrievalFilterDialog` tree minimum height `280 -> 160` (preserving `minimumWidth() == 360` and scrolling cleanly) and applied `fit_dialog_to_screen(..., QSize(540, 560), minimum=QSize(380, 260))`; added `ElidedLabel` `FontChange`/`ApplicationFontChange`/`StyleChange` height refresh (`set_auto_height()` opt-out for synchronized heading rows).
- **`src/aspicioqda/ui/attribute_dialogs.py`:** Replaced hardcoded `DocumentAttributesDialog.setMinimumSize(780, 520)` with screen-clamped `fit_dialog_to_screen(..., QSize(780, 520), minimum=QSize(460, 320))`, replaced fixed `title.setFixedWidth(230)` with responsive `min(230, max(140, area.width() // 4))`, wrapped the prompt label, scaled `ExactTextEdit` height dynamically via `max(56, fontMetrics().lineSpacing() * 3 + 12)` on `FontChange`/`StyleChange`, and clamped `AttributeFormDialog` via `fit_dialog_to_screen`.
- **`src/aspicioqda/ui/comparison_dialog.py`:** Lowered `slices_list` minimum height `200 -> 120`, wrapped the form controls in a frameless `QScrollArea` (`NoFocus`, `HorizontalScrollBarAlwaysOff`, preserving exact `QWidget.setTabOrder`) with validation and `QDialogButtonBox` pinned at the bottom, computed `preferred_width = max(520, inner.minimumSizeHint().width() + 28)`, and clamped via `fit_dialog_to_screen`.
- **`src/aspicioqda/ui/memo_dialogs.py`, `src/aspicioqda/ui/refi_report_dialog.py`, `src/aspicioqda/ui/group_dialogs.py`, `src/aspicioqda/ui/code_tree.py`, `src/aspicioqda/ui/main_window.py` (`_RetrievalDetailsDialog`), `src/aspicioqda/ui/context_dialog.py`:** Applied `fit_dialog_to_screen` consistently across all remaining modal dialogs, scaled `QuotationCommentDialog.snippet_view` `maximumHeight` to `max(90, fontMetrics().lineSpacing() * 5)` on `FontChange`/`StyleChange`, and shared `usable_screen_area` / `keep_inside_area` with `ContextDialog` while preserving all closed A9.3c3.2 geometry tests.

### 2.3 Dynamic `FontChange`/`StyleChange` Reactivity in Main Window & Panels
- **`src/aspicioqda/ui/main_window.py`:** Added `_FixedHintLabel` for `attribute_hint` and `doc_attribute_hint`, `_sync_retrieval_heading_height()` (keeping `heading`, `retrieval_filter_summary`, and `retrieval_filter_button` aligned on font changes), `_sync_memos_bar_button_heights()`, `_sync_banner_icon()` scaling up to `32 px`, font-metric-scaled `doc_attribute_table` column `0` (`scaled_px(..., 250)`), and `_refresh_font_metrics()` triggered from `MainWindow.changeEvent` on `FontChange`/`ApplicationFontChange`/`StyleChange`.
- **`src/aspicioqda/ui/context_preview.py`:** Scaled `_TextArea` `sizeHint()` / `minimumSizeHint()` with font `lineSpacing()`, dynamically resized `expand_button` square size and `iconSize` (`<= side - 6`, preserving `expand_button.text() == ""` per `D5(A)`), and added `FontChange`/`ApplicationFontChange` handling in `changeEvent`.
- **`src/aspicioqda/ui/search_panel.py` & `src/aspicioqda/ui/comparison_panel.py`:** Scaled `SearchPanel.results_table` initial columns `0` and `2` via `scaled_px(..., 120)` and `_SliceCard` side-by-side minimum width / stacked minimum height (`max(150, lineSpacing * 8)`) on init and `FontChange`/`ApplicationFontChange`/`StyleChange`, preserving `minimumSizeHint() == 120 x 120` on both panels.

### 2.4 Multi-Viewport Probe & Automated A13.3 Verification Suite
- **`tests/ui/screen_probe_a133.py`:** Subprocess multi-screen and native-scale probe (following `screen_probe_a93c3.py`) measuring `PassThrough` rounding policy, `MainWindow` structural/tab invariants, `BUSY` width budget, and frame + button containment across screens/scale factors.
- **`tests/ui/test_ui_a133_high_dpi.py`:** Added 5 tests covering:
  1. `layout_utils` viewport clamping (`1920x1080`, `1536x816`, `1280x720`, `1366x768`, `1024x576`, `960x500`, `960x470`, plus secondary monitor `(1920, 0, 960, 500)`) across `MainWindow` and all 16 modal dialog instances (15 dialog classes), plus cyclic-GC teardown safety for `_ScreenFitFilter`.
  2. Offscreen 7-screen configured `QScreen` subprocess matrix (`1920x1080 @ 100%`, `1536x864 @ 125%`, `1280x720 @ 150%`, `960x500 @ 200%`, `1280x720 @ 200%`, `1366x768 @ 100%`, `1024x576 @ 100%`): `MainWindow` (`window_inside_available == True`, 5 identical tab minimum hints) and all 16 dialog instances (`inside_available == True`, `buttons_inside == True`).
  3. Dynamic `FontChange` reactivity (`1.5x` and `2.0x`) across `MainWindow`, `ElidedLabel`, `_FixedHintLabel`, retrieval heading, `memos_bar` buttons, `banner_icon`, `doc_attribute_table`, `ContextPreview`, `SearchPanel`, `ComparisonPanel` (`stacked` cards), `DocumentAttributesDialog` (`ExactTextEdit`), and `QuotationCommentDialog` (`snippet_view`).
  4. Multi-DPR `theme.code_swatch` (`1.0, 1.25, 1.5, 2.0`, `@1x` & `@2x` pixmaps for `#000000`, `#ffffff`, `#2b7de9`, `None`) and `app.main([])` screen-fitted startup.
  5. Native Windows multi-scale verification (`QT_SCALE_FACTOR=1, 1.25, 1.5, 2`).

## 3. Verification Commands and Observed Results

All commands executed through `.venv\Scripts\python.exe -I` (Python `3.15.2`, importing `C:\Users\marco\orca\workspaces\AspicioQDA\a13-3\src\aspicioqda\__init__.py`) with `TMPDIR`, `TEMP`, `TMP` set to `C:\Users\marco\AppData\Local\Temp`.

### 3.1 Native Windows Multi-Scale Measurements (`QT_SCALE_FACTOR = 1, 1.25, 1.5, 2`)
Measured natively on Windows (`QT_QPA_PLATFORM=windows`, host display `125%` scaling, PySide6 `6.12.0`, `rounding_policy = PassThrough`) via `tests/ui/screen_probe_a133.py`:

- **Shared `MainWindow` invariants across all 4 scale factors:** `splitters = 2`, `toolbars = 4`, `menubar_menus = 6`, `shortcuts = ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]`, `expand_button_text = ""`, `busy_limit_px = 181`, `max_busy_px = 181`, `tab_min_hints = [473, 484]` across all 5 central tabs (`0..4`).

| `QT_SCALE_FACTOR` | Effective DPR | `availableGeometry` (logical px) | `MainWindow` client / frame | `window_inside_available` | 6 Critical Modal Dialogs (`DocumentAttributesDialog`, `ComparisonDialog`, `DocumentFilterDialog`, `RetrievalFilterDialog`, `ContextDialog`, `RefiExportReportDialog`) |
|---|---|---|---|---|---|
| `1` | `1.25` | `[0, 0, 1536, 816]` | `1200 x 750` / `[168, 18, 1200, 780]` | **True** | **6/6 PASS** (`inside_available=True`, `buttons_inside=True`; `DocumentAttributesDialog` `title_widths=[230]*4`) |
| `1.25` | `1.5625` | `[0, 0, 1229, 653]` | `1200 x 629` / `[14, 0, 1200, 653]` | **True** | **6/6 PASS** (`inside_available=True`, `buttons_inside=True`; `DocumentAttributesDialog` `title_widths=[230]*4`) |
| `1.5` | `1.875` | `[0, 0, 1024, 544]` | `1024 x 524` / `[0, 0, 1024, 544]` | **True** | **6/6 PASS** (`inside_available=True`, `buttons_inside=True`; dialogs clamped cleanly at `489 px` client / `509 px` frame) |
| `2` | `2.5` | `[0, 0, 768, 408]` | `768 x 484` / `[0, 0, 768, 499]` | **False** *(clamped at `484 px` `minHint + 15 px` frame > `408 px` at `250%` DPR; `1920x1080 @ 200%` `960x500` offscreen probe fits `960x500` with `window_inside_available=True`)* | **6/6 PASS** (`inside_available=True`, `buttons_inside=True`; clamped cleanly inside `382 px` frame / `367 px` client; `DocumentAttributesDialog` responsive `title_widths=[192]*4`) |

### 3.2 Full Quality Gate (`tools/check.py`, offscreen)
Command (unsandboxed with `TMPDIR`, `TEMP`, `TMP` = `C:\Users\marco\AppData\Local\Temp`):
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I tools\check.py
```
Result: **Exit code 0 — 8/8 PASS** (wall time `19m49s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `350 files already formatted` *(pre-evidence; `351` on final tree with `A133_EVIDENCE.md`)* |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 258 source files` |
| `import-linter` | **PASS** | `Analyzed 131 files, 850 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3810 passed, 6 skipped, 97 deselected in 568.56s (0:09:28)` |
| `pytest large` (`-m large`) | **PASS** | `97 passed, 3816 deselected in 615.31s (0:10:15)` |

### 3.3 Focused Native Windows UI Suites (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Standalone native Windows A13.3 suite:
```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a133_high_dpi.py -v
```
Result: **Exit code 0 — `5 passed in 5.95s`**.

Focused 13-file native Windows UI regression suite:
```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a133_high_dpi.py tests\ui\test_ui_a132_accessibility_contrast.py tests\ui\test_ui_a131_keyboard_focus.py tests\ui\test_ui_a7_geometry.py tests\ui\test_ui_a76_geometry.py tests\ui\test_ui_a93c3_geometry.py tests\ui\test_ui_a93c32_modal_focus.py tests\ui\test_ui_a96_retrieval_tab.py tests\ui\test_ui_a83_memos.py tests\ui\test_ui_a103_search.py tests\ui\test_ui_a113_comparison.py tests\ui\test_ui_a123_exports.py tests\ui\test_ui_large_document.py -q --tb=short
```
Result: **Exit code 0 — `153 passed in 258.55s (0:04:18)`**.

### 3.4 Whole-Directory Native Windows UI Suite (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Command (unsandboxed with `TMPDIR`, `TEMP`, `TMP` = `C:\Users\marco\AppData\Local\Temp`):
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui -q --tb=short
```
Result: **Exit code 0 — `1031 passed, 12 skipped, 0 failed in 580.07s (0:09:40)`**:
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py`.
- Zero failures across all 1,031 native Windows UI tests (1,043 collected total).

### 3.5 Post-Evidence Static & Git Verification
Executed AFTER writing `docs/evidence/a13-3/A133_EVIDENCE.md`:
- `.venv\Scripts\python.exe -I -m ruff format --check .`: **`351 files already formatted`** (Exit code `0`)
- `.venv\Scripts\python.exe -I -m ruff check .`: **`All checks passed!`** (Exit code `0`)
- `Test-Path pytest-of-marco`: **`False`**
- `git rev-parse --short HEAD`: **`e077592`**
- `git diff --check`: empty output (Exit code `0`)
- `git status --short`: lists strictly the 17 uncommitted A13.3 files below.

## 4. Complete File Inventory (Uncommitted on `OcraOcra/a13-3` over `e077592`)

### Modified Tracked Files (13)
- `src/aspicioqda/ui/app.py`
- `src/aspicioqda/ui/attribute_dialogs.py`
- `src/aspicioqda/ui/code_tree.py`
- `src/aspicioqda/ui/comparison_dialog.py`
- `src/aspicioqda/ui/comparison_panel.py`
- `src/aspicioqda/ui/context_dialog.py`
- `src/aspicioqda/ui/context_preview.py`
- `src/aspicioqda/ui/filter_dialog.py`
- `src/aspicioqda/ui/group_dialogs.py`
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/memo_dialogs.py`
- `src/aspicioqda/ui/refi_report_dialog.py`
- `src/aspicioqda/ui/search_panel.py`

### Created Untracked Files (4)
- `src/aspicioqda/ui/layout_utils.py`
- `tests/ui/screen_probe_a133.py`
- `tests/ui/test_ui_a133_high_dpi.py`
- `docs/evidence/a13-3/A133_EVIDENCE.md`

## 5. Manual Windows 11 Desktop QA Checklist (Pending Owner Execution After Audit & Local Commit)

To be completed by the project owner launching `.venv\Scripts\python.exe -I -m aspicioqda.ui` with synthetic project data only:

| Check | Area | Status | Notes |
|---|---|---|---|
| **QA-1** | Keyboard-only E2E walkthrough (`QMenuBar` `Alt`/`F10`, all 5 central tabs, 4 modal `QPlainTextEdit` forms, `DocumentAttributesDialog`, `ComparisonDialog`, `Exportar`, `Escape` focus return, zero Tab traps) | Pending owner execution | — |
| **QA-2** | Windows Narrator pass across all main-window panes, live content-free banners, `DocumentAttributesDialog` rows, and `text_view` reading (recording empirical `ADR-001` / `QTBUG-130489` blank-line behavior) | Pending owner execution | — |
| **QA-3** | NVDA pass (if installed by owner per `M0_SPIKES.md` S3) across panes, `text_view`, KWIC table, and live announcements | Pending owner execution / Optional | — |
| **QA-4** | Windows High Contrast themes (**Night Sky** dark HC and **Desert** light HC): live switching without restart, `text_view` highlights, KWIC match cells, bordered swatches (`#000000`, `#ffffff`, `sin color`), banner icons, focus rectangles | Pending owner execution | — |
| **QA-5** | Windows Display Scaling (`100%`, `125%`, `150%`, `200%`): startup window fit inside desktop work area, menu/toolbar keyboard access when overflowed, all modal dialogs unclipped with visible action buttons, zero clipped single-line labels | Pending owner execution | — |
