# A9.3e: exact Unicode clipboard fidelity of the context-reading surfaces: evidence

Status: **implemented; verified offscreen and on the native Windows clipboard (12/12 writer/reader process trials, section
E.2, completed successfully). Independent Codex audit verdict: ACCEPT WITH EXPLICIT LIMITATIONS** (zero acceptance-blocking
defects; two low findings, F1 stale status and F2 clipboard-clearing wording, corrected in the closure edit before the
commit). Synthetic data only; no real project was opened.

Explicit limitations that remain (not resolved by this increment):

1. Native Win32 behaviour after a refused selected copy was not independently measured (the refusal tests ran natively at
   the Qt level only).
2. The `mime.clear()` fallback (`mime_not_exact`) has no independent native clipboard-transfer verification.
3. The intermittent `test_ui_a92f_retrieval_details.py` process abort (`0xC0000409`) and the storage handle anomaly
   (`test_repeated_sessions_leak_no_handles`) remain unresolved and unexplained.
4. No clean single-process full quality-gate run exists for the final tree (section D).
5. Interactive human key presses and a larger native loop were not run (sections E.2, G).

## A. Baseline

| Item | Value |
|---|---|
| Repository | `C:\Users\marco\Projects\AspicioQDA` |
| Branch / HEAD at start | `m1/a9` / `56b1322cebb30b4b602aa938993c9e82fdda6524` (matches the expected baseline) |
| Tree at start | clean (`git status` empty apart from ignored caches); no A9.3e work existed |
| Python | 3.15.2 (`.venv`) |
| PySide6 / shiboken6 | 6.12.0 / 6.12.0 |
| A9.3d | accepted 12/12 with limitations (`docs/evidence/a9-3d/A93D_ACCEPTANCE.md`); not touched |

**Defect.** Copying context text through Qt's stock implementation turns U+00A0 into U+0020 (and U+2028/U+2029 into LF)
in the plain-text representation. Reproduced offscreen with the stock `QPlainTextEdit` and a synthetic selection
`a NBSP b LS c PS d <astral> e`:

| Layer | Observation |
|---|---|
| Source string / stored text | untouched (never involved) |
| `QTextDocument.toRawText()` | exact: `61 a0 62 2028 63 2029 64 1f600 65` |
| `QTextCursor.selectedText()` | exact (same code points) |
| `createMimeDataFromSelection().text()` (`text/plain`) | **lossy**: `61 20 62 0a 63 0a 64 1f600 65` |
| `createMimeDataFromSelection().html()` | keeps U+00A0 |
| Formats | `text/plain`, `text/html`, `text/markdown`, `application/vnd.oasis.opendocument.text` |

Responsible layer: Qt's own MIME generation (`QTextEditMimeData`, which builds `text/plain` from
`QTextDocumentFragment::toPlainText`). Not the source, not display normalization, not UTF-16 indexing. Whether the
Windows `CF_UNICODETEXT` conversion adds anything of its own is **not yet measured** (needs the native probe, section E).

## B. Technical approach (option A2, as authorized)

Production change: `src/aspicioqda/ui/context_preview.py` only. `_TextArea` (the body of `ContextPreview`) gets
`bind_source`, `exact_selection` and a `createMimeDataFromSelection` override. The expanded dialog's `reader` **is** a
`ContextPreview`, so both surfaces share this one implementation (`context_dialog.py` is untouched).

* **Ownership.** The override calls `super().createMimeDataFromSelection()`; the returned `QMimeData` is Qt's own object
  (`shiboken6.ownedByPython` is `False` after the call and after returning it). It goes to the clipboard as Qt intended;
  no Python-owned MIME subclass, no kept reference.
* **Finding that shaped the code.** Qt fills the formats of that object *lazily*: the first read (`text()`, `html()`,
  `data()`; not `formats()`) runs a setup that overwrites `text/plain` and the rich formats. A `setText` made before that
  first read is silently lost. The override therefore reads `mime.text()` once, then calls `setText(exact)`, then verifies
  `mime.text() == exact`. HTML, Markdown and ODF stay Qt's.
* **Source.** `ContextPreview` binds the exact string it filled the document with (`before + quotation + after`, or the
  fixed message sentence) after its existing exactness check, and clears the binding first on every state change.
* **Positions.** The selection's UTF-16 cursor positions are converted with the existing `text.positions.PositionMap`
  (`to_cp`), which rejects a position inside a surrogate pair or out of range; nothing is rounded, clamped or normalized.
  Slice: `source[first:last]`. The map is built **lazily at the first copy** (building it hashes the source, and the
  expanded dialog must not hash while opening; see section D, first gate run).
* **Consistency checks before slicing:** a bound source, a non-empty selection, and
  `document.toRawText() == expected_raw_text(source)`.
* **Failure.** Any failed check returns `None` (the clipboard is cleared by Qt, never stale and never Qt's converted
  text) and records a content-free token in `copy_refusal`: `no_source`, `empty_selection`,
  `display_differs_from_source`, `SurrogateInteriorError`/`PositionOutOfRangeError`, `mime_unavailable`. If Qt's object
  cannot be made exact it is emptied with `clear()` and returned (token `mime_not_exact`). No dialog, no log of text.
* Qt itself ignores Copy with no selection, so an existing clipboard is left alone in that case (stock behavior).

## C. Lifetime gate (offscreen, disposable harness outside the repository)

Each trial is its own process (`python -I -B -X faulthandler`, 60 s timeout, stdout/stderr/exit captured; no orphan
process). Scenarios: **L1** copy and exit; **L2** copy, close and `deleteLater` the dialog, process events, exit;
**L3** two copies with different synthetic sources (NBSP, astral, ZWJ, regional indicators, NFD), exit. Extra **LF**:
a refused copy over a pre-set stale clipboard, then exit.

| Run | Trials | Exit 0, empty stderr | Failed / timeout | Exact `text/plain` |
|---|---|---|---|---|
| Stock control L1/L2/L3 | 90 | 90 | 0 | 0 of 150 copies (diagnostic: lossy by design) |
| **A2 prototype L1/L2/L3** | **90** | **90** | **0** | 150 of 150 (and 30 of 30 after dialog destruction) |
| A2 prototype LF (fail closed) | 30 | 30 | 0 | clipboard empty after refusal in 30 of 30 |
| **Production widgets** (`ContextDialog.reader.body` + `ContextPreview`), L1/L2/L3/LF | **120** | **120** | **0** | all copies exact; all refusals fail closed |

**Gate: PASSED** (0 crashes in 90 required A2 trials; 120 more against the production code after it was written).
Superseded record, kept on purpose: a first A2 prototype (`lifetime_trials_v1_superseded.jsonl`, 210 trials, all exit 0)
set `text/plain` before Qt's lazy setup, so its copies were *not* exact; this is how the finding in section B was made.
Files: `lifetime_trials_a2_final.jsonl`, `lifetime_trials_production_widgets.jsonl`, harness/driver sources as `*.py.txt`.
Limitation: offscreen only; the native lifetime check is part of the pending probe.

## D. Automated tests

New: `tests/ui/test_ui_a93e_exact_copy.py` (**50 tests**). It covers the Unicode corpus (ASCII, Spanish, NBSP, U+2028,
U+2029, NFC, NFD, astral, emoji modifier, ZWJ, regional indicators, mixed scripts, spaces/tabs, LF, whole-source,
200 000-code-point text, boundaries) in **both** surfaces with code-point lists, equality and SHA-256 (UTF-16LE); UTF-16
positions before/after/inside astral characters, backwards selections, 400 seeded random selections against an oracle
independent of `PositionMap`, grapheme interiors; Ctrl+C, Ctrl+Insert, context-menu Copy and `copy()` on both
surfaces; repeated copies, rebinding, cleared selection, dialog close/destroy; byte-for-byte HTML/Markdown/ODF
preservation and the exact set of formats; fail-closed cases including an emptied MIME and a stale clipboard;
CRLF, lone CR and U+FDD0 (the existing exactness check shows the failure sentence, so no research text is copyable);
content-free tokens; and the lazy-map tests added after the regression below (no hashing while showing a context,
no stale map after rebinding or a message state, a document changed after binding is refused).
Clipboard-writing tests run only offscreen (private process clipboard) unless `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1`.

Mutation checks (the tests must fail on a wrong implementation): stock behavior, 26 failed; setText before Qt's lazy
setup, 22 failed; stale map kept across `bind_source`, 4 failed.

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -B -m pytest tests/ui/test_ui_a93e_exact_copy.py` (offscreen) | **50 passed** |
| all A9.3 UI suites incl. the new one, offscreen (`-I -B -X faulthandler`) | **398 passed, 3 skipped** (2 focus tests that only the native platform restores, 1 native-geometry test), exit 0, 107 s; files: a93c1, a93c2a, a93c2b1, a93c2b2, a93c2b3, a93c32, a93c3_geometry, a93c3_journey, a93e |
| `ASPICIOQDA_UI_TEST_PLATFORM=windows` on `test_ui_a93e_exact_copy.py` + `test_ui_a93c2a_context_preview.py` (native Qt platform, **no clipboard written**) | **116 passed, 12 skipped** (the 12 clipboard-writing tests), exit 0; Windows clipboard sequence number 2156 before and after, 8 formats before and after |
| `ruff format --check`, `ruff check`, `mypy` (strict), `lint-imports` | clean on the final tree: 213 files formatted, all checks passed, 199 source files, 8 contracts kept |

### Full quality gate (`.venv\Scripts\python.exe -I tools\check.py`), both runs preserved in `gate_logs/`

| Run | Source scan, baseline manifest, ruff, mypy, import-linter | pytest (not large) | pytest large | Exit |
|---|---|---|---|---|
| 1 (`quality_gate_run1_FAILED.log`) | PASS | **FAIL**: 2 failed, 3074 passed, 5 skipped, 85 deselected, 718.7 s | PASS 85 passed, 667.2 s | 1 |
| 2 (`quality_gate_run2_FAILED_abrupt_exit.log`) | PASS | **FAIL**: process ended abruptly at about 57 % in `test_ui_a92f_retrieval_details.py`, no summary line; the files after it in that process did not run | PASS 85 passed, 560.9 s | 1 |

**Run 1, failure 1: a confirmed A9.3e regression (fixed).** `test_ui_a93c2b3_expanded_context.py::
test_opening_the_dialog_issues_no_request_no_read_and_changes_nothing` forbids hashing while the dialog opens. My first
version built the `PositionMap` (which calls `sha256_text`) inside `bind_source`. Fix: build it lazily at the first copy
(`context_preview.py`, before run 2). The dialog test passes (66 passed in isolation), and a regression test now pins it.

**Run 1, failure 2: `tests/storage/test_project_lock.py::test_repeated_sessions_leak_no_handles`** (`219 <= 217`
handles). Not caused by A9.3e as far as the evidence shows, but not dismissed as "flaky because it passes alone":
(1) pytest orders `tests/storage` **before** `tests/ui`, so no UI code, and none of the new code, had run in that process;
(2) it passed in run 2, in 3 of 3 isolated runs and in `tests/app` + `tests/storage` (1486 passed); (3) `tests/storage`
alone (no Qt import) failed in 1 of 3 bounded runs, on a **different** test
(`test_locking.py::test_concurrent_threads_yield_exactly_one_owner[3]`), the other two clean (922 passed, 2 skipped).
So the storage tests show intermittent, process/OS-timing dependent failures in this environment independent of this
increment. The root cause of the 2-handle excess is **not established**.

**Run 2: abrupt exit.** Bounded investigation (records: `gate_logs/investigation_runs.jsonl`, `gate_logs/investigation_ab_a92f_baseline_vs_current.jsonl`):
the same file alone, 5 runs: 3 clean, **2 exited `0xC0000409`** (`STATUS_STACK_BUFFER_OVERRUN`, a fast-fail that leaves no
`faulthandler` output). The whole UI range up to that file, 3 runs: all clean (222 passed each). A/B with a pristine
export of `HEAD` (`git archive`, verified to import its own `src`) against the working tree, 10 runs each: **baseline 1
crash, working tree 0**, the baseline crash in
`test_geometry_is_unchanged_by_opening_and_closing_the_details[size2]` with the same exit code. Earlier project notes
record the same symptom in the same file at two older commits (A9.3c2b1, A9.3c2b3). Conclusion: a **pre-existing,
intermittent native abort in `test_ui_a92f_retrieval_details.py`** that reproduces without A9.3e code; its root cause is
unknown. The combined crash counts (working tree 2 of 15, baseline 1 of 10) cannot show any difference between the two.
After the regression fix there is therefore **no complete green main-pytest run of the final tree in one process**; the
evidence is: run 2's executed portion passed up to the abort, the files after it were covered by the targeted runs, and
the large group passed in both runs. This is a limitation, not a PASS of the full gate.

## E. Clipboard evidence

Offscreen (in-process clipboard), production widgets, both surfaces, all four copy paths: `mime.text()` equals the source
slice exactly. Sample hashes (SHA-256 of UTF-16LE):

| Sample | SHA-256 |
|---|---|
| `a NBSP b NBSP NBSP c` (source and A2 result) | `74d94393256806ff9461c3d53669e6d2528a159146cfb3e8f18a29700e074505` |
| same text as stock Qt copies it (NBSP as space) | `6dcbeae9e2d776c9931cbabd66aed32011aa25fc302e1c49dcf3342e7b7d519b` |
| `a LS b PS c LF d NBSP e` | `ca7e3b8f636ff84cac08a3dfb2db5bd1a5d7cfaace00857a4d55c41be864ecc5` |
| NBSP, LS, PS, LF, astral, ZWJ family, NFD, flags, NFC | `cea20bc8b02f63a72fb18d417f1ce10344a0852bebc88d158b49a2a343c0a3b7` |

Formats after A2: `text/html`, `text/markdown`, `application/vnd.oasis.opendocument.text`, `text/plain` (same set as stock;
the order differs because `text/plain` is replaced last). HTML, Markdown and ODF are byte-identical to stock; the HTML
keeps U+00A0.

### E.2 Native Windows clipboard (run after the user's explicit authorization to replace the clipboard)

The user authorized replacing the clipboard contents (including any non-text formats) for this verification. The clipboard
held 8 formats before the run; it was replaced and is not restored. One run, no retries.

Probe `tests/ui/a93e_native_clipboard_probe.py run 1` with `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1`, repository interpreter,
12 trials (6 synthetic cases x 2 surfaces: overview `ContextPreview` and the dialog's reader). Each trial is a native
`QT_QPA_PLATFORM=windows` writer process (select all, the widget's own `copy()`, normal exit) followed by a separate reader
process that reads `CF_UNICODETEXT` with the Win32 API after the writer has exited. Record:
`native_probe_run1.jsonl` (13 lines: 12 trials + summary), SHA-256 `52ff5d62da585f9e066ffdfbb1d1bb980b8cc67815d0f2ae7ec3f84f8816293d`.
Exit status 0, about 15 s.

| Result | Observed |
|---|---|
| Trials passed | **12 of 12, 0 failures** |
| Writer exit status | 0 in all 12; stderr empty in all 12 |
| `CF_UNICODETEXT` equals the source with each LF as CRLF | yes in all 12 (SHA-256 equal to the expected value) |
| Reversible to the source by CRLF to LF | yes in all 12 (the synthetic sources contain no CR) |
| Persistence after the writer exited | yes (read by a separate process) |
| NBSP (U+00A0) | kept: `0x61 0xa0 0x62 0xa0 0xa0 0x63`, not U+0020 |
| U+2028 and U+2029 | kept: `... 0x2028 ... 0x2029 ...`, not LF |
| astral, ZWJ family, NFD (`e` + U+0301) and NFC (U+00E9) | kept exactly, with the original code points and order |
| LF | `0xd 0xa` (expected platform translation) |
| `copy_refusal` printed by the writers | none (copy not refused) |
| Formats on the clipboard after A2 | `DataObject`, `HTML Format`, `text/markdown`, `application/vnd.oasis.opendocument.text`, `CF_13` (`CF_UNICODETEXT`), `CF_1`, `Ole Private Data`, `CF_16`, `CF_7`; identical list in all 12 trials |

Code points were printed by the probe only for the synthetic text. The stock behavior (NBSP as space) is established
offscreen and not re-measured natively, since that would have needed a second clipboard replacement.

Native pytest, same authorization: `ASPICIOQDA_UI_TEST_PLATFORM=windows`, `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1`,
`pytest tests/ui/test_ui_a93e_exact_copy.py` gave **50 passed, 0 skipped**, exit 0, 4 s (the 12 tests that were skipped
before now ran). Log: `native_clipboard_tests_run1.log`, SHA-256
`5551bb399996cb301e6bd6b1043af213612d90b1bf30900f8a9287e9a377c669`. These tests check the clipboard through Qt
(`QClipboard`), not through the Win32 API, so the Win32 evidence is the probe above. The fail-closed tests (clipboard
cleared by a refusal, emptied MIME) therefore ran natively at the Qt level; the Win32 state after a refusal was not read.

Still not verified natively: the interactive key paths (Ctrl+C, Ctrl+Insert, context menu) were exercised through Qt
event delivery in the native-platform tests, not by a human typing; and no repeated 10-trial stability loop beyond the 12
process trials above was run (not retried by design).

## F. Scope and integrity

* Modified: `src/aspicioqda/ui/context_preview.py` (+89/-3). Added: `tests/ui/test_ui_a93e_exact_copy.py`,
  `tests/ui/a93e_native_clipboard_probe.py`, `docs/evidence/a9-3e/` (this file, trial records, logs).
* Not modified: `context_dialog.py`, `text_bridge.py`, storage, schemas, `docs/evidence/a9-3d/**` (hashes compared with
  the start), dependencies, lockfiles, CI, packaging. No dependency added (`PositionMap`, `RevisionId`, `new_id`,
  `Utf16Unit` are existing project modules). No commit, push, branch or worktree.
* The new tests create no project and no SQLite file (synthetic DTOs only), so there is no database to compare; the
  existing integration suites that do create synthetic projects pass. No real research project was opened.
* New Python and Markdown files are LF, no BOM, ASCII-only Python. The archived trial records and gate logs are raw
  captures kept byte-exact (Windows line endings; `.gitattributes` stores bytes as they are). SHA-256 of the records:

  | File | SHA-256 |
  |---|---|
  | `gate_logs/quality_gate_run1_FAILED.log` | `8b78483188610ca60b80a1637322e6c184970cf6636270fe32541f52d6056b3a` |
  | `gate_logs/quality_gate_run2_FAILED_abrupt_exit.log` | `a64e48a51e6936730d1a4304e80d417a7f8081102ddae5bbc1e5347ecc35e4e3` |
  | `gate_logs/investigation_runs.jsonl` | `bfcd702ee4d46da623afa96a34392a0507b38015f3819245bbc5386ede597ada` |
  | `gate_logs/investigation_ab_a92f_baseline_vs_current.jsonl` | `b39fda39b9e656183e2c16810af5d9c2ea68327bc8b4de5f7436c8ce3bd8fa43` |
  | `lifetime_trials_a2_final.jsonl` | `523afff6382b634ed849799850370f0652088a6842f0bbd7a7a37320b2a622d4` |
  | `lifetime_trials_production_widgets.jsonl` | `c3be6bd25597804bf5f0f4b0645f1f771bcf91e6e8356d141ffa1dc3812e99fa` |
  | `lifetime_trials_v1_superseded.jsonl` | `f87443cb14145b6fb4c3af8c12f503da7f59f34c315c5570a18362c3aa6f3b92` |
* Added after the native run: `native_probe_run1.jsonl` and `native_clipboard_tests_run1.log` (hashes in E.2; raw captures,
  Windows line endings). No production, test or other file was changed by the native run.
* Remaining limitations: the pre-existing a92f abort and the storage intermittency are
  open and unexplained; the first copy after showing a context builds the `PositionMap` (one hash and one scan of the shown
  text); measured only on the 200 000-code-point test text, where it is not noticeable.

## G. Acceptance

| Criterion | Status | Evidence and limitation | Remaining |
|---|---|---|---|
| AC1 exact source fidelity | **PASS (offscreen)** | 50 tests, code points, SHA-256, both surfaces, 4 copy paths; mutants fail | native clipboard (AC2) |
| AC2 native Windows fidelity | **PASS** | real `CF_UNICODETEXT`, 12/12 writer/reader process trials, exact code points (NBSP, U+2028/2029, astral, ZWJ, NFD/NFC), LF as CRLF only, persists after writer exit; 50 native tests pass (E.2) | none for the synthetic corpus |
| AC3 fail closed | **PASS (offscreen + native Qt level)** | refusals clear the clipboard, never stale or lossy; 30 + 30 process trials; native-platform tests of the refusals pass; tokens content-free | Win32 state after a refusal not read |
| AC4 MIME compatibility | **PASS** | same formats; HTML/Markdown/ODF byte-identical to stock offscreen; real clipboard carries `HTML Format`, `text/markdown`, ODF plus `CF_UNICODETEXT` | none |
| AC5 interaction consistency | **PASS (offscreen + native platform via Qt events)** | Ctrl+C, Ctrl+Insert, context menu, `copy()` on both surfaces; native probe used `copy()` on both surfaces | manual human key presses not done |
| AC6 lifecycle stability | **PASS (limited sample)** | 90/90 prototype + 120/120 production offscreen trials; 12/12 native writer processes exited 0 with empty stderr | no larger native loop (not retried by design) |
| AC7 data and project integrity | **PASS (limited)** | no DB or source touched; a9-3d unchanged; no stray artifacts | none |
| AC8 regression and dependency discipline | **PARTIAL** | no new dependency, scope kept; A9.3 suites and all static checks pass, but the full gate has no clean single-process run of the final tree (pre-existing a92f abort; storage intermittency) | targeted verification below |

A9.3e is **not finally accepted by me**: AC1-AC7 are satisfied within the limits stated; AC8 stays PARTIAL because there
is no clean single-process green run of the full gate on the final tree (pre-existing abort and storage intermittency,
section D). Acceptance is for the independent audit and the user.

Closure note: the independent Codex audit afterwards returned **ACCEPT WITH EXPLICIT LIMITATIONS** (see the limitations
list at the top of this file). The criteria table above is unchanged; AC8 remains PARTIAL.

## H. Pending verification and auditor priorities

1. Native clipboard verification: **done** (E.2). It replaced the user's clipboard (authorized). Not repeated.
2. Audit the reliance on Qt's lazy MIME setup (`mime.text()` before `setText`, verified by the read-back guard) and the
   `None` return (clipboard cleared) and the `mime.clear()` return.
3. Check that the exactness oracle in the tests is independent of `PositionMap` and that no test asserts on a value it
   also produced.
4. Decide how to treat the pre-existing a92f `0xC0000409` abort and the storage intermittency (outside this increment).
