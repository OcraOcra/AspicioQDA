# A9 Closeout Record (`A9-close`)

Status: **ACCEPTED WITH EXPLICIT LIMITATIONS — MILESTONE A9 FORMALLY CLOSED (2026-12-01).**
Date: 2026-12-01.

---

## 1. Verified Baseline & Scope

| Item | Value |
|---|---|
| Branch | `m1/a9` |
| Committed HEAD at start | `0b26eeb8d92249c363941254478756e406e2342e` (`feat(ui): move coded-quotation retrieval to single centre tab (A9.6)`) |
| Working tree at start | Clean (`git status --porcelain=v1` empty) |
| Scope | Closing increment `A9-close` per `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` §6 items 2, 4, and 5: close **C6** (automated UI test for `Enter` and double-click on a historical-revision row), close **C12** (unrestricted full quality gate `tools/check.py` + whole-directory native Windows `tests/ui` pass on the closing tree), update `A9_CLOSING_CHECKLIST.md`, and prepare this `A9_CLOSEOUT.md`. |
| Explicitly untouched | No production file (`src/`), ADR, schema, migration, or dependency was modified. `docs/development/PROJECT_HANDOFF.md`, `docs/product/MVP_SCOPE.md`, `docs/product/UX_WORKFLOWS.md`, `docs/architecture/ARCHITECTURE.md`, and `docs/roadmap/ROADMAP.md` were **not** modified and remain pending separate owner authorization after acceptance. |

Files added or modified in the uncommitted working tree:
- `tests/ui/test_ui_a93c3_journey.py` (added C6 historical-revision Enter + double-click test)
- `tests/ui/test_ui_a95_retrieval_summary.py` (test-harness fix for native Windows `QToolTip` fade-in timing and inactive retrieval tab; zero production changes, zero weakened assertions)
- `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` (marked C6 and C12 as `MET`)
- `docs/evidence/a9-close/A9_CLOSEOUT.md` (this closeout record)

---

## 2. A9.1–A9.6 Acceptance Summary

| Stage / Increment | Commit(s) | Scope | Recorded Status / Verdict | Evidence |
|---|---|---|---|---|
| **A9.1** (a to d) | `3d4604d`, `9fb2c53`, `4ed02bd`, `ead83b6` | Pure `RetrievalFilter`, `matching_document_ids`, `retrieve_filtered`, independent SQL oracle (420 seeded + 300-doc large worlds) | Implemented & verified; "A9.1 is complete at the domain and application layers" | `docs/evidence/a9-1d/A91D_CLOSEOUT.md` |
| **A9.2** (a to d) | `4a1098a`, `e1ae8f9`, `218dcf8`, `4a99bdf`, `7d1372c` | Worker filter options & filtered retrieval, filter dialog, panel sync, native Windows smoke (225 checks) & geometry | Implemented & verified; "A9.2 is complete; A9 as a whole is NOT complete" | `docs/evidence/a9-2d/A92D_CLOSEOUT.md` |
| **A9.2e, A9.2f** | `27a6e01`, `a16c113` | Compact retrieval heading/panel; keyboard-accessible retrieval details | Implemented & verified | `docs/evidence/a9-2e/A92E_EVIDENCE.md`, `docs/evidence/a9-2f/A92F_EVIDENCE.md` |
| **A9.3** (a to c3.4, closed by d) | `2ae2486`..`4cbe833`, closure `56b1322` | Exact bounded Unicode context window, revision-safe context query, worker request, preview & bottom stack, **Ampliar contexto**, navigation | **ACCEPT WITH EXPLICIT LIMITATIONS** (A9.3 only; 12/12 human-reported functional items PASS; decisions A–E) | `docs/evidence/a9-3d/A93D_ACCEPTANCE.md` |
| **A9.3e** | `e5a4004` | Exact Unicode clipboard fidelity on context-reading surfaces (12/12 native Win32 trials) | **ACCEPT WITH EXPLICIT LIMITATIONS** (independent Codex audit) | `docs/evidence/a9-3e/A93E_EVIDENCE.md` |
| **A9.4** | `78e26e1` | Export of the shown (optionally filtered) retrieval (CSV, Markdown, text) | **ACCEPT WITH EXPLICIT LIMITATIONS** (second independent Codex audit + owner acceptance) | `docs/evidence/a9-4/A94_EVIDENCE.md` (§J, §K) |
| **A9.5** | `71a34ab` (escape fix `145c17e`) | Named retrieval-filter summary, accessible criterion details, provenance & metadata invalidation | **ACCEPT WITH EXPLICIT LIMITATIONS** (seventh independent audit + owner acceptance 2026-11-25 after M01–M07 native Windows checks & Narrator check) | `docs/evidence/a9-5/A95_EVIDENCE.md` |
| **A9.6** | `0b26eeb` | Single coded-quotation retrieval tab in centre area (`center_tabs`) alongside document viewer | **ACCEPT WITH EXPLICIT LIMITATIONS** (independent audit + owner acceptance 2026-12-01 after 7 native Windows QA scenarios + C8 J1.5 walkthrough) | `docs/evidence/a9-6/A96_EVIDENCE.md` |

---

## 3. Closing Checklist Completion (C1–C12)

Per `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` (approved 2026-12-01):

| # | Item | Evidence | Status |
|---|---|---|---|
| **C1** | Retrieval by code without subcodes | Stage 6b (`4acf8f1`); A9.2d native acceptance | **MET** |
| **C2** | Retrieval by code with subcodes, using a shared fail-closed hierarchy | Stage 6b / 6b.1 (`6347809`) | **MET** |
| **C3** | Filter by document, group and attribute, combined conjunctively | A9.1 (domain/app); A9.2 (UI); A9.5 owner checks M01, M02, M04–M06 | **MET** |
| **C4** | "Results equal an independent SQL oracle for random filter combinations" | A9.1c/d independent `sqlite3` oracle and large-project verification (owner decision 2026-12-01; GUI covered by C8) | **MET** |
| **C5** | Quotations in context (overview, **Ampliar contexto**, exact Unicode copy) | A9.3 (`56b1322`), A9.3e (`e5a4004`) | **MET** (with A9.3d's limitations) |
| **C6** | Jump to the document (current revision; historical revision refused visibly) | A9.3d R7, R8; `tests/ui/test_ui_a93c3_journey.py::test_enter_and_double_click_on_historical_revision_row_refuse_visibly_without_reanchoring` (offscreen + native Windows, §4.1 below) | **MET** |
| **C7** | Export of the shown (optionally filtered) retrieval | A9.4 (`78e26e1`); XLSX belongs to A12 | **MET** |
| **C8** | J1 step 5 through the GUI: parent code with subcodes, filtered by text attribute `sector` | Owner native Windows J1.5 walkthrough (2026-12-01; `docs/evidence/a9-6/A96_EVIDENCE.md` §7), identical SHA-256 before open & after close (`45A2C813AE24D99ABE764A238ED1F4689519D17155430C487C8DEEBA2085704A`) | **MET** |
| **C9** | Retrieval opens **as a tab over the centre area**, keeping document context one click away | A9.6 (`0b26eeb`, `docs/evidence/a9-6/A96_EVIDENCE.md`) | **MET** |
| **C10** | Keyboard-only operation of the A9 interactions | A9.3c3; A9.5 M03; A9.6 automated focus-chain tests + owner native Windows keyboard QA (2026-12-01) | **MET** |
| **C11** | Logs and messages hold no research content | Automated sentinel tests (A9.3c1, A9.3c2b2, A9.3c3, A9.4, A9.6) + owner native Windows QA + C6 banner check | **MET** |
| **C12** | Unrestricted full quality gate green on the closure tree | Clean `.venv\Scripts\python.exe -I tools\check.py` (8/8 PASS) + clean native Windows `tests\ui` (967 passed, 12 skipped) on the closing tree (§4.3–4.4 below) | **MET** |

---

## 4. Verification Results (C6 & C12) — Complete Chronological Record

All commands executed through `.venv\Scripts\python.exe -I` (Python 3.15.2, PySide6 6.12.0, Windows 11). In accordance with `docs/development/PROJECT_HANDOFF.md` §8, every run on the closing increment—including earlier failing runs and their preserved diagnostics—is recorded honestly below.

### 4.1 C6 — Historical-Revision Activation Test

Added `test_enter_and_double_click_on_historical_revision_row_refuse_visibly_without_reanchoring` to `tests/ui/test_ui_a93c3_journey.py`:
- Exercises both keyboard `Enter` (`Qt.Key.Key_Return`) and mouse double-click (`click_row(env, "old", double=True)`) on a historical-revision coded quotation row (`old_revision != new_revision`, `not is_current_revision`) in `Citas codificadas`.
- Asserts in both paths: `center_tabs` switches to `text_view` on the current revision (`_binding.revision_id == built.new_revision`), `w.banner.isVisible()`, `w.banner_kind == "warning"`, `w.banner.text() == messages.QUOTATION_NOT_SHOWN`, zero highlights (`highlighted_text(w) == []`, no re-anchoring), selection on the historical item without research text in the banner, byte-identical project files before/after, and read-only worker requests only.

Focused verification of `tests/ui/test_ui_a93c3_journey.py`:
- `ruff format --check`, `ruff check`, `mypy`: **PASS** (exit 0)
- Offscreen: `.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a93c3_journey.py -v --tb=short` -> **27 passed in 6.88s** (exit 0)
- Native Windows: `$env:ASPICIOQDA_UI_TEST_PLATFORM = 'windows'; .venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a93c3_journey.py -v --tb=short` -> **27 passed in 9.91s** (exit 0)

### 4.2 Test-Harness Remediation in `tests/ui/test_ui_a95_retrieval_summary.py`

During the first whole-directory native Windows `tests/ui` pass (Run 1, §4.4), 4 tests in `tests/ui/test_ui_a95_retrieval_summary.py` failed at `assert QToolTip.isVisible()` because:
1. `test_ui_a95_retrieval_summary.py` had never previously been executed under `ASPICIOQDA_UI_TEST_PLATFORM=windows` (`A95_EVIDENCE.md`, `A96_EVIDENCE.md`).
2. Under native Windows Qt, `QToolTip.showText` / `QHelpEvent(QEvent.Type.ToolTip)` populates `QToolTip.text()` immediately while `QToolTip.isVisible()` transitions to `True` asynchronously (~50 ms fade-in), and after A9.6 `retrieval_panel` sits on inactive centre tab 1 until `show_retrieval_tab()` is called.

Test-only harness fix applied in `tests/ui/test_ui_a95_retrieval_summary.py` (`show_summary_tooltip` and `test_refresh_does_not_dismiss_an_unrelated_visible_tooltip`): added `show_retrieval_tab()`, `activateWindow()`, `env.wait(widget.isVisible)`, `QApplication.processEvents()`, and `if not QToolTip.isVisible(): env.wait(QToolTip.isVisible)` before the unchanged `QToolTip.isVisible()` assertions. No production code (`src/`) was changed and no assertion was relaxed.

Focused verification of `tests/ui/test_ui_a95_retrieval_summary.py`:
- `ruff format --check`, `ruff check`, `mypy`: **PASS** (exit 0)
- Offscreen: `.venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a95_retrieval_summary.py -q --tb=short` -> **54 passed in 20.76s** (exit 0)
- Native Windows: `$env:ASPICIOQDA_UI_TEST_PLATFORM = 'windows'; .venv\Scripts\python.exe -I -m pytest tests\ui\test_ui_a95_retrieval_summary.py -q --tb=short` -> **54 passed in 25.81s** (exit 0)

### 4.3 Full Unrestricted Quality Gate (`tools/check.py`)

| Run | Tree State | Exit | Summary | Exact Counts & Timing |
|---|---|---|---|---|
| **Run 1** | After C6 edit, before `a95` harness fix | **0** | **8/8 PASS** | `source scan`, `research baseline`, `ruff format` (282 files), `ruff check`, `mypy` (205 files), `import-linter` (8 kept / 0 broken): PASS; `pytest -m "not large"`: **3229 passed, 5 skipped, 85 deselected in 501.73s (0:08:21)**; `pytest -m large`: **85 passed, 3234 deselected in 431.24s (0:07:11)** |
| **Run 2** | Closing tree (after `a95` harness fix) | **1** | **7/8 PASS, 1 FAIL** | `source scan`, `research baseline`, `ruff format`, `ruff check`, `mypy`, `import-linter`, and `pytest -m large` (**85 passed, 3234 deselected in 476.69s / 0:07:56**): PASS; `pytest -m "not large"`: **1 failed, 3228 passed, 5 skipped, 85 deselected in 586.62s (0:09:46)** — single failure in `tests/storage/test_project_lock.py::test_refused_openings_leak_no_handles` (`assert 220 <= 218`, the tracked `IU` Windows process handle-count anomaly from Handoff §6; passed **32 passed in 2.01s** when run in isolation) |
| **Run 3 (Final, owner-authorized re-run)** | **Final closing tree** | **0** | **8/8 PASS** | `source scan`: PASS; `research baseline`: PASS; `ruff format`: PASS (282 files); `ruff check`: PASS; `mypy`: PASS (205 source files); `import-linter`: PASS (8 kept, 0 broken); `pytest -m "not large"`: **3229 passed, 5 skipped, 85 deselected in 625.64s (0:10:25)**; `pytest -m large`: **85 passed, 3234 deselected in 472.05s (0:07:52)** |

Notes:
- The 5 expected skips in `pytest -m "not large"` are the 2 symlink-privilege skips (`test_location.py:285`, `test_locking.py:392`) and 3 native-only UI focus/geometry skips (`test_ui_a93c32_modal_focus.py:329,348`, `test_ui_a93c3_geometry.py:289`).
- Clean `pytest -m large` timings across Runs 1–3 (`431.24 s`, `476.69 s`, `472.05 s`, i.e., **7–8 minutes**) resolve the unexplained 10 h 04 m wall-clock baseline anomaly recorded in `A9_CLOSING_CHECKLIST.md` §4 (attributable to system sleep during that earlier run).
- Post-creation of this `A9_CLOSEOUT.md`, `ruff format --check .` evaluates **283 files** (`219 .py + 64 .md`).
- No intermittent `0xC0000409` Qt process abort occurred in any run.

### 4.4 Whole-Directory Native Windows UI Pass (`ASPICIOQDA_UI_TEST_PLATFORM=windows`)

Command: `$env:ASPICIOQDA_UI_TEST_PLATFORM = 'windows'; .venv\Scripts\python.exe -I -m pytest tests\ui -q --tb=short` (fresh process each run).

| Run | Tree State | Exit | Result | Notes |
|---|---|---|---|---|
| **Run 1** | After C6 edit, before `a95` harness fix | **1** | **963 passed, 4 failed, 12 skipped in 582.37s (0:09:42)** | All 4 failures were `QToolTip.isVisible() == False` in `tests/ui/test_ui_a95_retrieval_summary.py` (§4.2) |
| **Run 2** | Closing tree (after `a95` harness fix) | **1** | **966 passed, 1 failed, 12 skipped in 617.36s (0:10:17)** | All 54 tests in `test_ui_a95_retrieval_summary.py` and all 27 tests in `test_ui_a93c3_journey.py` passed; single failure in `tests/ui/test_ui_a93c2b3_expanded_context.py::test_the_text_has_the_focus_and_the_keyboard_reads_selects_and_copies_it` (`COM error 0x800401d0: OpenClipboard Failed` / `qt.qpa.mime: Unable to obtain clipboard.`) |
| **Run 3** | Closing tree (external clipboard lock still held) | **1** | **966 passed, 1 failed, 12 skipped in 614.10s (0:10:14)** | Same external Win32 `OpenClipboard Failed 0x800401d0` failure (also reproduced in isolation in `6.09s`) |
| **Run 4 (Final, after owner freed clipboard)** | **Final closing tree** | **0** | **967 passed, 12 skipped in 620.79s (0:10:20)** | Isolated pre-check passed (`1 passed, 65 deselected in 1.35s`), followed by full clean pass of all **967** native tests; the **12 skips** are the intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py` (`lines 389, 419, 435, 447, 539`) |

---

## 5. Carried-Forward Limitations & Approved Dispositions

1. **A9.3d accepted limitations & carried-forward `NOT VERIFIED` items** (`docs/evidence/a9-3d/A93D_ACCEPTANCE.md` §§5–7; `A9_CLOSING_CHECKLIST.md` §2):
   - Decision A: icon-only **Ampliar contexto** button (poor discoverability; visible label unscheduled).
   - Decision B: compact context overview headers (~1 line of text at 1024 x 576 and 1100 x 572).
   - Decision C: 1280 x 720 at 100 % scaling remains provisional; minimum window height improved from 572 px to 545 px natively in A9.6 (`docs/evidence/a9-6/A96_EVIDENCE.md` §4), still slightly above a 544 px usable height on a 1024 x 576 display.
   - Decision D: 1278 x 714 realized geometry for 1280 x 720 at 125 % (non-blocking, unresolved).
   - Decision E: historical intermittent Qt process abort (`0xC0000409`) tracked separately (did not recur across any C6/C12 run).
   - Carried-forward `NOT VERIFIED` items (assigned to A13/A14 cross-cutting verification): real 1024 x 576 display, 200 % DPI scaling, high contrast, mixed-DPI human inspection, NVDA / broader assistive technology (Narrator passed on A9.5 retrieval details), physical keypad `Enter`, which physical key opened the context menu, immediate `Escape` after window open, and understandability of the icon-only expand button.
2. **A9.3e** (`docs/evidence/a9-3e/A93E_EVIDENCE.md`): native Win32 clipboard state after a *refused* copy and the `mime.clear()` fallback (`mime_not_exact`) have no independent native Win32 transfer verification.
3. **A9.4** (`docs/evidence/a9-4/A94_EVIDENCE.md` §K.3, §K.5): non-blocking UI wording residual **A94-05** (stale-refusal "se están buscando de nuevo" banner text can remain after refresh succeeds; export eligibility is governed by the predicate); no native `QFileDialog` or large-project export timing/memory measurement; XLSX export belongs to A12.
4. **A9.5** (`docs/evidence/a9-5/A95_EVIDENCE.md`): non-blocking **A95-04** (a visible tooltip of another widget with byte-identical text to the previous summary tooltip can be affected); non-blocking legacy chooser markup debt **A95-09**; single-GUI-submitter / single-FIFO-worker ordering assumption (must be revisited if concurrent execution is introduced); independent large-project performance verification for A9.4/A9.5 carried forward.
5. **A9.6** (`docs/evidence/a9-6/A96_EVIDENCE.md` §6): `tools/gui_smoke_a92d.py` and `tools/gui_geometry_a92d.py` were not re-run natively after the A9.6 tab restructure; Search (**A10**) and Comparative retrieval (**A11**) remain outside A9 (`center_tabs` is ready to host an A10 search tab).
6. **Approved D5 disposition** (`A9_CLOSING_CHECKLIST.md` §5): `Ctrl+K`, `Ctrl+Q`, and `Ctrl+M` in `docs/product/UX_WORKFLOWS.md` §2 remain contractual but are **outside A9** (owned by A5/A6 and A8).
7. **Stack-level obligation outside A9**: ADR-001 Narrator readability gate for the document view (`docs/roadmap/M0_SPIKES.md` S3).
8. **Tracked Windows environmental anomalies observed during C12**: Windows process handle-count `+2` fluctuation (`test_refused_openings_leak_no_handles` in `tools/check.py` Run 2, passing in Runs 1 & 3 and 32/32 in isolation; same `IU` class as Handoff §6) and external Win32 `OpenClipboard` lock contention (`0x800401d0`, observed in native `tests/ui` Runs 2–3 while another process held the clipboard, passing cleanly in Run 4 once freed).

---

## 6. Independent Audit & Formal Owner Acceptance (2026-12-01)

- **Independent audit verdict:** **ACCEPT WITH EXPLICIT LIMITATIONS** (no blocking findings).
- **Formal owner acceptance (2026-12-01):** **ACCEPT WITH EXPLICIT LIMITATIONS**; milestone **A9 is formally closed** under the carried-forward limitations recorded in Section 5 above, with explicit authorization for the isolated local closing commit (`test(ui): add C6 historical-revision test and close A9`).
- Updating `docs/development/PROJECT_HANDOFF.md` (§§3–6, §9 D5), `docs/product/MVP_SCOPE.md`, `docs/product/UX_WORKFLOWS.md`, `docs/architecture/ARCHITECTURE.md`, and `docs/roadmap/ROADMAP.md` (`A9_CLOSING_CHECKLIST.md` §6 item 6) remains a separate authorized documentation increment.
