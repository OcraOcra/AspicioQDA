# AspicioQDA Increment A11.3 Evidence Record

Status: **Implemented and verified — uncommitted on `OcraOcra/a11-3` awaiting independent audit and owner acceptance.**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a11-3` |
| Branch | `OcraOcra/a11-3` (branched from `OcraOcra/a11-2`) |
| Base commit (`git rev-parse --short HEAD`) | `a33ccc3` |
| Committed HEAD at completion | `a33ccc3` (zero commits created; all A11.3 changes left uncommitted for independent audit) |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline wheelhouse install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`), PySide6-Essentials 6.12.0, SQLite 3.53.4 |
| Strict UI-only scope | Zero changes to `src/aspicioqda/domain/`, `src/aspicioqda/app/`, `src/aspicioqda/storage/`, `src/aspicioqda/interchange/`, `src/aspicioqda/text/`, `tools/`, `pyproject.toml`, `MVP_SCOPE.md`, `DATA_MODEL.md`, or ADRs |

## 2. Summary of Changes and Invariants (`D1`–`D6`)

Increment `A11.3` implements the Comparative Retrieval UI over the `A11.1` domain model (`domain/comparative.py`) and `A11.2` single-read application service (`app/comparative.py`):

### 2.1 Asynchronous Worker & Pure-ASCII Spanish Messages (`src/aspicioqda/ui/worker.py`, `src/aspicioqda/ui/messages.py`)
- Added frozen, slotted `LoadComparativeRetrieval(query: ComparativeQuery)` to `Request` and `_DETAIL_TOKEN_REQUESTS` (non-exclusive read request; dispatches to `app.comparative.retrieve_comparative`).
- Added pure-ASCII (`\uXXXX`-escaped) Spanish UI labels and content-free error/status formatters in `messages.py`:
  - `COMPARISON_TAB_TITLE = "Comparación"`, `COMPARISON_BUTTON = "Comparar"`, `COMPARISON_CODE_ACTION = "Comparar código…"`.
  - `BUSY["LoadComparativeRetrieval"] = "Comparando citas…"` (measured at **114 px** natively vs. 181 px pre-A7 `LoadCodeRetrieval` limit).
  - Calm formatters for comparative query summary, slice heading and counts, explicit multi-group overlap notice (`overlapping_documents > 0`), empty states, and content-free comparative error translation (`comparison_error_text`).

### 2.2 Pure-UI Configuration Dialog (`src/aspicioqda/ui/comparison_dialog.py`)
- Pure UI `ComparisonDialog(QDialog)` with zero SQLite/IO imports and zero raw HTML.
- Enforces `MIN_COMPARISON_SLICES = 2` and `MAX_COMPARISON_SLICES = 20` with live inline validation and refusal on `accept()`.
- Pure slice comparison (`D3`): zero nested `RetrievalFilter`.
- `D4` semantics: `GroupComparison` lists only real user-defined document groups (explicitly excludes any synthetic `"Sin grupo"`); `AttributeComparison` explicitly offers `Sin valor` (`AttributeSliceSpec(value=None)`) alongside concrete canonical values using `sorted_by_name`, `ambiguous_values`, `messages.attribute_value_display`, and `codepoints_text`.
- Supports target code preselection (`Comparar código…`), `Incluir subcódigos`, and explicit slice ordering (`Subir` / `Bajar`).

### 2.3 Central Panel & Slice Cards (`src/aspicioqda/ui/comparison_panel.py`)
- `ComparisonPanel(QWidget)` (`minimumSizeHint() == QSize(120, 120)`, `QSizePolicy(Ignored, Expanding)`), zero internal `QSplitter`, zero internal `QToolBar`, zero raw HTML.
- Compact 2-row header (`summary_label` + `Configurar…` / `Limpiar`; `overlap_label` + 1-click `Lado a lado` / `Uno tras otro` toggle).
- Scrollable `QScrollArea` of `_SliceCard` widgets switching between `QBoxLayout.Direction.LeftToRight` (`Lado a lado`, default) and `QBoxLayout.Direction.TopToBottom` (`Uno tras otro`) purely in memory with zero worker or SQLite re-query.
- Dynamic `QWidget.setTabOrder` across slice lists and `scroll_area.setFocusPolicy(NoFocus)` for loop-free keyboard traversal.
- Each `_SliceCard` supports Enter / double-click / `Ir a la cita` (ID-based jump) and `Alt+Enter` / `Alt+Return` (`Qt.ShortcutContext.WidgetShortcut`) / `Ver contexto de la cita`.

### 2.4 `MainWindow` Integration & Decoupled `ContextDialog` (`src/aspicioqda/ui/main_window.py`)
- Mounted `self.comparison_panel` as the **5th non-closable central tab** at index `4` (`0=Documento`, `1=Citas codificadas`, `2=Memos`, `3=Búsqueda`, `4=Comparación`).
- Added `action_show_comparison` (`Ctrl+Shift+R`, `Qt.ShortcutContext.WindowShortcut`, zero collisions), compact `comparison_menu_button` (`"Comparar"`) on `memos_bar` (zero added `QToolBar` or toolbar break), and `Comparar código…` on `self.codes` context menu.
- Zero startup requests: lazy options loading via `LoadFilterOptions` only when configuring or reconciling an active comparison.
- Live invalidation & reconciliation: reconciles `GroupComparison` via `query.restricted_to_groups(known_groups)`, checks `query.references_attribute(...)` and target code existence, refreshes live on renames/membership/value/coding mutations, and clears `ComparisonPanel` cleanly with zero unfiltered fallback when `< 2` slices remain or target code/attribute is deleted.
- `D6` decoupled context: `Ver contexto de la cita` dispatches `LoadQuotationContext(view.quotation_id, anchor)` directly via `SessionWorker` and opens modal `ContextDialog` (`self._comparison_context_dialog`) with `can_navigate` enabled only for the current revision and `A9.3c.3.2` modal focus restoration back to the launching `_SliceCard` list, leaving `A9.3` `ContextPreview` untouched.
- Wired `Prompts.configure_comparison` / `QtPrompts.configure_comparison` and `FakePrompts.configure_comparison` (`tests/ui/conftest.py`).

## 3. Verification Commands and Observed Results

All commands executed through `.venv\Scripts\python.exe -I` (Python 3.15.2) with `TMPDIR`, `TEMP`, and `TMP` set to `C:\Users\marco\AppData\Local\Temp`.

### 3.1 Native Windows Geometry & Busy-Width Measurement
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -c "import os; os.environ['QT_QPA_PLATFORM']='windows'; from PySide6.QtGui import QFontMetrics; from PySide6.QtWidgets import QApplication, QSplitter; from aspicioqda.ui import messages; from aspicioqda.ui.main_window import MainWindow; app=QApplication([]); w=MainWindow(); w.show(); app.processEvents(); fm=QFontMetrics(w.busy_indicator.font()); print('SPLITTERS=', len(w.centralWidget().findChildren(QSplitter))); print('BUSY_COMP_PX=', fm.horizontalAdvance(messages.BUSY['LoadComparativeRetrieval']), 'LIMIT_PX=', fm.horizontalAdvance(messages.BUSY['LoadCodeRetrieval'])); [ (w.center_tabs.setCurrentIndex(i), app.processEvents(), print(f'TAB_{i}={w.center_tabs.tabText(i)} MIN={w.minimumSizeHint().width()}x{w.minimumSizeHint().height()}')) for i in range(w.center_tabs.count()) ]; w.close(); assert w.worker.isFinished()"
```
Observed output:
```text
SPLITTERS= 2
BUSY_COMP_PX= 114 LIMIT_PX= 181
TAB_0=Documento MIN=479x545
TAB_1=Citas codificadas MIN=479x545
TAB_2=Memos MIN=479x545
TAB_3=Búsqueda MIN=479x545
TAB_4=Comparación MIN=479x545
```

### 3.2 Focused Native Windows A11.3 UI Suite
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a113_comparison.py -q --tb=short
```
Result: **Exit code 0 — `10 passed in 6.35s`** (covering native `479 x 545` across all 5 tabs, 2 splitters, `BUSY["LoadComparativeRetrieval"]` width <= 181 px, `ComparisonDialog` bounds/D4/disambiguation, `LoadComparativeRetrieval`, overlap notice, in-memory layout toggle, `ContextDialog` + `A9.3c.3.2` modal focus restoration, live reconciliation/invalidation, strict latest-wins, close/reopen reset, keyboard traversal, and privacy sentinels).

### 3.3 Full Quality Gate (`tools/check.py`, offscreen, outside sandbox for NTFS junction tests)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
Remove-Item Env:ASPICIOQDA_UI_TEST_PLATFORM -ErrorAction SilentlyContinue
.venv\Scripts\python.exe -I tools\check.py
```
Result: **Exit code 0 — 8/8 PASS** (17m59s):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `319 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 233 source files` |
| `import-linter` | **PASS** | `Analyzed 115 files, 681 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3729 passed, 5 skipped, 95 deselected in 537.49s (0:08:57)` |
| `pytest large` (`-m large`) | **PASS** | `95 passed, 3734 deselected in 536.40s (0:08:56)` |

### 3.4 Whole-Directory Native Windows UI Suite (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, fresh process)
Command:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
$env:ASPICIOQDA_UI_TEST_PLATFORM='windows'
.venv\Scripts\python.exe -I -m pytest tests\ui -q --tb=short
```
Result: **Exit code 1 — `1001 passed, 12 skipped, 1 failed in 562.15s (0:09:22)`**:
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py`.
- All 10 tests in `tests/ui/test_ui_a113_comparison.py`, all native geometry tests (`test_ui_a7_geometry.py`, `test_ui_a76_geometry.py`, `test_ui_a93c3_geometry.py`, `test_ui_a96_retrieval_tab.py`, `test_ui_a83_memos.py`, `test_ui_a103_search.py`), and all `A9.3c.3.2` modal focus restoration tests (`test_ui_a93c32_modal_focus.py`) **PASSED**.
- **Single failure (external Win32 host clipboard condition, unrelated to A11.3):**
  - `tests/ui/test_ui_a93c2b3_expanded_context.py::test_the_text_has_the_focus_and_the_keyboard_reads_selects_and_copies_it` failed at `assert seen["clipboard"] == full` (`'' != full`).
  - Root-cause verification on the host OS:
    - Raw Qt clipboard probe: `QApplication([]).clipboard().setText('probe_a113')` read back `''`.
    - Direct Win32 API probe: `ctypes.windll.user32.OpenClipboard(0)` returned `0` with `GetLastError() == 5` (`ERROR_ACCESS_DENIED`), confirming OS-level Win32 clipboard lock/session denial (same documented `IU` environment condition recorded in `docs/development/PROJECT_HANDOFF.md` §6 and `docs/evidence/a9-close/A9_CLOSEOUT.md` §4.4).
    - The same test passed cleanly in the offscreen `tools/check.py` run (`3729 passed`).

## 4. File Inventory (`git status --short -uall`)

Modified tracked files (7):
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/messages.py`
- `src/aspicioqda/ui/worker.py`
- `tests/ui/conftest.py`
- `tests/ui/test_ui_a103_search.py`
- `tests/ui/test_ui_a83_memos.py`
- `tests/ui/test_ui_a96_retrieval_tab.py`

New untracked files (4):
- `src/aspicioqda/ui/comparison_dialog.py`
- `src/aspicioqda/ui/comparison_panel.py`
- `tests/ui/test_ui_a113_comparison.py`
- `docs/evidence/a11-3/A113_EVIDENCE.md`
