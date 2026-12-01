# Stage A9.6 Evidence: Single Coded-Quotation Retrieval Tab in the Centre Area

Status: **ACCEPT WITH EXPLICIT LIMITATIONS (formal owner acceptance and native Windows manual QA completed 2026-12-01).**
Date: 2026-12-01.

## 1. Verified Baseline (Before Edits)

| Item | Value |
|---|---|
| Branch | `m1/a9` |
| HEAD | `5af004e5bbf9458dfd94ccd0251c8d2a2ce81193` (`docs(evidence): approve A9 closing checklist`) |
| Working tree before edits | Clean |
| Scope | Authorized increment A9.6 (`docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` §6 item 1): move coded-quotation retrieval into a **single retrieval tab in the centre area alongside the document viewer** (closing C9, re-checking C10 and C11), preserving single-submitter/single-FIFO-worker ordering (A9.5) and all existing retrieval capabilities. |

No schema change, no migration, no new dependency, no ADR or MVP-scope edit, and no commit was performed.

## 2. Summary of Changes

| File | Change |
|---|---|
| `src/aspicioqda/ui/messages.py` | Added ASCII-escaped constants `DOCUMENT_TAB_TITLE` (`Documento`), `RETRIEVAL_TAB_TITLE` (`Citas codificadas`), `CENTER_TABS_ACCESSIBLE` (`\u00c1rea central`), and `SHOW_RETRIEVAL_TAB` (`Ver citas codificadas`). |
| `src/aspicioqda/ui/main_window.py` | Replaced the right-column retrieval section with `self.center_tabs` (`QTabWidget`, `objectName="centerTabs"`, `tabsClosable=False`) at index 1 of the inner `QSplitter`, hosting tab 0 (`self.text_view`, `Documento`) and tab 1 (`self.retrieval_panel`, `objectName="retrievalPanel"`, `Citas codificadas`). Right column (`self.right_panel`, `objectName="rightPanel"`) now holds `Citas del documento` (`document_quotations`) and `C\u00f3digos` (`codes`). Added `show_document_tab()`, `show_retrieval_tab(focus_list=False)` (enforces `indexOf(self.retrieval_panel) == 1`, never creates a second retrieval tab), `is_retrieval_tab_active()`, `action_show_retrieval_tab` on the code tree context menu, `codes.itemActivated` -> `show_retrieval_tab(focus_list=True)`, tab switches in `_project_opened`/`_project_closed`/`_document_selected`/`open_group_document`/`_navigate`/`view_quotation_context`, and deterministic focus-chain configuration (`center_tabs.setFocusPolicy(NoFocus)`, `center_tabs.tabBar().setFocusPolicy(TabFocus)`, `text_view.setTabChangesFocus(True)`, `QWidget.setTabOrder(...)`). |
| `tests/ui/test_ui_a96_retrieval_tab.py` | New 10-test suite covering centre tab structure (C9), single-retrieval-tab enforcement + strict latest-request-wins (`_retrieval_seq`), one-click tab switching & workflow preservation, all existing retrieval capabilities (filter dialog, named summary, details, context preview, expanded context + exact Unicode copy, retrieval export), keyboard-only navigation (C10), geometry/minimum-hint invariants across `(1024, 576)`, `(1100, 520)`, `(1280, 720)`, and content-free logs/messages (C11). |
| `tests/ui/test_ui_a76_geometry.py` | Updated `hint_set` right-column lookup to `window.codes.parentWidget()` and replaced the obsolete `navigator <= right column` height assumption (which held only when the right column hosted three lists instead of two) while keeping strict zero-width-pressure checks and `window.minimumSizeHint().height() <= 572`. |
| `tests/ui/test_ui_a92c1_retrieval_filter.py` | Updated `test_the_retrieval_heading_adds_no_minimum_or_preferred_width_and_no_height` to activate `show_retrieval_tab()` before measuring `retrieval_panel` and `heading`. |
| `tests/ui/test_ui_a92e_retrieval_compact.py` | Activated `show_retrieval_tab()` after `env.open()` in the two layout-measurement tests so `coded_counts` and `coded_quotations` are laid out and visible when measured. |
| `tests/ui/test_ui_a93c2b1_context_stack.py` | Updated `geometry(window)` right-column lookup to `window.codes.parentWidget()`. |
| `tests/ui/test_ui_a93c2b2_live_context.py` | Activated `show_retrieval_tab()` in `Env.open()` and `Env.focus_list()` so keyboard/mouse context tests target a visible `coded_quotations` list. |
| `tests/ui/test_ui_a93c3_journey.py` | Activated `show_retrieval_tab()` in `click_row()`, before step 12 after `Key_Return` jumped to the document tab, and before clicking `preview.back_button` after double-click navigation in the mouse journey. |
| `tools/gui_geometry_a92d.py` | Updated `measure()` right-column lookup to `window.codes.parentWidget()`. |

## 3. Checklist Items & Architectural Invariants Verified

| Item | Verification | Result |
|---|---|---|
| **C9** (retrieval as a tab over the centre area) | `center_tabs` (`QTabWidget`) sits in the centre slot of the inner `QSplitter` with non-closable tabs `Documento` (index 0) and `Citas codificadas` (index 1); `retrieval_panel` holds heading/filter/subcodes/counts/list; `right_panel` holds only document quotations and codes. Selecting a code loads retrieval in the background without hiding the document during coding; activating a code (Enter, double-click, or `Ver citas codificadas`) or clicking the tab opens `Citas codificadas`; selecting a document, `open_group_document`, or navigating to a quotation switches to `Documento`. | PASS (offscreen + native Windows) |
| **Single retrieval tab & A9.5 ordering** | `show_retrieval_tab()` asserts `indexOf(self.retrieval_panel) == 1` and only activates the existing tab; repeated code activations, filter applications, context preview, and close/reopen keep `center_tabs.count() == 2` and a single `codedQuotations` instance. Held `LoadCodeRetrieval` replies confirm strict latest-request-wins (`_retrieval_seq`) discards stale replies. | PASS (offscreen + native Windows) |
| **Existing retrieval capabilities** | Filter dialog, A9.5 named summary, A9.2f retrieval details, A9.3 context preview, **Ampliar contexto**, A9.3e exact Unicode `createMimeDataFromSelection()` (NFD, astral emoji, NBSP), and A9.4 CSV/Markdown export verified inside the centre retrieval tab. | PASS (offscreen + native Windows) |
| **C10** (keyboard-only operation) | Automated tests verified a full `Tab` walk from `codes` through `qt_tabwidget_tabbar` and `documentText` to `attributes` on `Documento` (`center_tabs` has `NoFocus`, `tabBar()` has `TabFocus`, `text_view` has `tabChangesFocus=True`), tab-bar Left/Right arrows, `Ctrl+Tab`/`Ctrl+Shift+Tab`, and on `Citas codificadas` verified `Enter` on `codes` -> `coded_quotations` and `Alt+Enter` -> `preview.body` -> `Shift+Tab` -> `coded_quotations` -> `Tab` -> `preview.body` -> `Escape` -> `coded_quotations`. Manual native Windows QA also confirmed keyboard-only traversal across both tabs without focus loops. | PASS (offscreen + native Windows + manual QA) |
| **C11** (content-free logs and messages) | Sentinel document title, quotation body, and code label did not appear in `window.request_log`, `status_label`, `busy_indicator`, or `banner` across retrieval, context preview, and retrieval export. | PASS (offscreen + native Windows) |

## 4. Native Windows Geometry Measurements

Measured natively (`windows` Qt platform, `MainWindow` without project):

| Requested size | Active tab | Actual window (w x h) | `minimumSizeHint()` (w x h) | Centre widget width (px) | `right_panel` width (px) |
|---|---|---|---|---|---|
| `(1024, 576)` | `Documento` | `1024 x 576` | `479 x 545` | `442` | `274` |
| `(1024, 576)` | `Citas codificadas` | `1024 x 576` | `479 x 545` | `442` | `274` |
| `(1100, 520)` | `Documento` | `1100 x 545` | `479 x 545` | `518` | `274` |
| `(1100, 520)` | `Citas codificadas` | `1100 x 545` | `479 x 545` | `518` | `274` |
| `(1280, 720)` | `Documento` | `1280 x 720` | `479 x 545` | `698` | `274` |
| `(1280, 720)` | `Citas codificadas` | `1280 x 720` | `479 x 545` | `698` | `274` |

Observations:
- Switching between `Documento` and `Citas codificadas` changes zero window, minimum-hint, or splitter dimensions.
- Moving retrieval out of the 274 px right column into the centre tab gives the retrieval panel 442 px (at 1024 x 576) to 698 px (at 1280 x 720) of width and lowers the window's native minimum height from 572 px (`A92D_CLOSEOUT.md`) to 545 px.

## 5. Checks Run After Final Code/Test Edits

All commands ran through `.venv\Scripts\python.exe -I` on the final tree:

| Check | Command | Result |
|---|---|---|
| Source scan & research baseline | `check._scan_sources()` + `check._baseline_problems()` | PASS (`source_scan: 0 []`, `baseline: 0 []`) |
| Formatter | `.venv\Scripts\python.exe -I -m ruff format --check .` | PASS (282 files already formatted) |
| Linter | `.venv\Scripts\python.exe -I -m ruff check .` | PASS |
| Type checker | `.venv\Scripts\python.exe -I -m mypy --config-file pyproject.toml` | PASS (205 source files, 0 issues) |
| Import contracts | `importlinter.cli.lint_imports(config_filename='pyproject.toml', no_cache=True, no_logo=True)` | PASS (8 kept, 0 broken) |
| Retrieval app & meta tests | `.venv\Scripts\python.exe -I -m pytest tests\app\test_app_retrieval.py tests\app\test_app_retrieval_filters.py tests\app\test_app_retrieval_export.py tests\app\test_app_quotation_context.py tests\meta -q --tb=short` | PASS (**231 passed**) |
| Full non-large UI suite (offscreen) | `.venv\Scripts\python.exe -I -m pytest tests\ui -m "not large" -q --tb=short` | PASS (**932 passed, 3 skipped [native-only], 43 deselected [`large`]**) |
| Focused A9.6 suite (offscreen, post-mypy-cast edit) | `.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a96_retrieval_tab.py -v --tb=short` | PASS (**10 passed** in 2.16 s) |
| Focused A9.6 suite (native Windows, fresh process) | `$env:ASPICIOQDA_UI_TEST_PLATFORM = 'windows'; .venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a96_retrieval_tab.py -v --tb=short` | PASS (**10 passed** in 6.65 s) |

Note on test ordering/currency: `tests\ui -m "not large"` (932 passed) ran immediately before adding explicit `CodePoint(...)` and `assert ... is not None` type-narrowing assertions to `tests/ui/test_ui_a96_retrieval_tab.py`; after that final edit to `tests/ui/test_ui_a96_retrieval_tab.py`, `source scan`, `ruff format --check`, `ruff check`, `mypy`, `import-linter`, and `tests/ui/test_ui_a96_retrieval_tab.py` (both offscreen and native Windows) all ran and passed. No production file (`src/`) was modified after `tests\ui -m "not large"` passed.

## 6. Not Run / Known Limitations

- The unrestricted full gate `tools/check.py` (specifically `pytest -m large` and `tests/unit` / `tests/storage` / `tests/regression`) and a whole-directory native `tests/ui` run (`ASPICIOQDA_UI_TEST_PLATFORM=windows`) were **not** run in this increment; per `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` §6, they belong to C12 closure after C6.
- `tools/gui_smoke_a92d.py` and `tools/gui_geometry_a92d.py` were not executed natively; `tools/gui_geometry_a92d.py` was updated only for the `right = window.codes.parentWidget()` lookup and still reads `retrieval_panel` metrics through `coded_quotations` / `coded_counts` / `retrieval_filter_summary`.
- Search (A10) is outside A9; `center_tabs` (`QTabWidget`) provides the centre tab host ready for an A10 search tab without altering the single-retrieval-tab invariant.
- Cross-cutting display/assistive-technology items (Narrator/NVDA, 200 % DPI scaling, high contrast, physical keypad Enter) remain carried forward under `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` §2.

## 7. Formal Owner Acceptance (2026-12-01)

- **Native Windows manual QA:** Owner executed all 7 walkthrough scenarios on native Windows (covering C9 single centre tab, one-click switching, coding without losing document view, filter dialog + named summary + details + context preview + **Ampliar contexto** + exact Unicode copy + retrieval export, C10 keyboard-only operation, C11 content-free status/messages, resizing at 1280 x 720 and 1024 x 576, and the C8 J1.5 GUI walkthrough).
- **C8 byte-integrity check:** Synthetic walkthrough project SHA-256 measured identical before first open and after close: `45A2C813AE24D99ABE764A238ED1F4689519D17155430C487C8DEEBA2085704A`.
- **Verdict:** **ACCEPT WITH EXPLICIT LIMITATIONS** (owner acceptance, 2026-12-01, following independent audit).
- **Explicit limitations accepted:** Section 6 items above (C12 unrestricted full gate + whole-directory native `tests/ui` run deferred to A9 closure; `gui_smoke_a92d.py` / `gui_geometry_a92d.py` not re-run natively; carried-forward A13/A14 accessibility/DPI items; single-submitter / single-FIFO-worker ordering assumption preserved).
- **Remaining in A9:** Only **C6** (automated test for Enter / double-click on a historical-revision row) and **C12** (unrestricted full quality gate + whole-directory native `tests/ui` run) remain open in `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md`.
