# Stage 6a evidence: large-document viewer validation

Status: **validation incomplete — one product defect found and not fixed** (section 2). Stage 6a was approved as an
evidence-first increment: nothing under `src/aspicioqda/` was changed, no schema, ADR, ROADMAP or import limit was
touched. Synthetic data only; no external research workspace was read. Written 2026-11-05 on branch `m1/stage-6a`
(from `3373735`). Measured findings and interpretations are kept apart; "not measured" means exactly that.

**Superseded by section 13:** the defect was corrected afterwards and the gate is green; the wording of sections 0 to 12 is kept
as the record of the finding.

## 0. Read this first
**Update (section 13): the defect described in section 2 was corrected afterwards with a one-line UI change, and the gate
is green.** Sections 0 to 12 keep the pre-fix wording and numbers as they were found; where they say "not fixed", "open",
"4 fail" or "exit status 1", read section 13 for the current state. The benchmark JSONs are pre-fix.

| | |
|---|---|
| **Functional correctness** | 28 of 32 large-project tests pass. **4 fail, deterministically (3 of 3 runs, identical messages): the first navigation from a coded result to a quotation in the large document, once the target lies at or beyond half of the document, leaves the target outside the viewport** (section 2). Everything else asked for in Stage 6a (exact Unicode selection, 5,000 highlight ranges, nested/overlapping quotations, in-document navigation, huge paragraph, reopen, shutdown) passed. |
| **Gate** | See section 9: the new `large` step fails because of the defect above. The work is **not committed**. |
| **ADR-001 highlighting** | The viewer uses one `ExtraSelection` per quotation, not block-scoped highlighting. Measured costs are in section 6; the deviation is **not** declared acceptable and ADR-001 is not amended. |
| **Not validated** | Display scaling, RTL/bidi, IME, Narrator, real mouse drag-and-drop, native (non-offscreen) execution of the correctness tests (section 8). |

## 1. Baseline and environment (measured)
- Branch `m1/stage-5`, HEAD `3373735cef7d370c276f70d9baf0a2ff0aff218d`, clean tree; new local branch `m1/stage-6a` created
  from it. Python 3.15.2 (MSC v.1951), SQLite 3.53.4, PySide6-Essentials 6.12.0 (Qt 6.12.0), regex 2026.9.29.
- Baseline gate before any change: 7/7 steps passed, **1387 passed, 2 skipped** (the two symbolic-link privilege skips),
  8 import contracts kept, pytest 79 s.
- Machine for every timing: 11th Gen Intel Core i7-1165G7 @ 2.80 GHz (8 logical CPUs), 23.7 GB RAM, Windows 11
  10.0.26300, native Qt platform `windows`, screen 1536x864, device pixel ratio 1.25, logical DPI 96. The correctness
  tests run on the `offscreen` platform (as the existing UI tests do); the benchmark runs natively.

## 2. Functional correctness failure: cross-document navigation to a late quotation (OPEN DEFECT)
**What happens (measured).** From the short document, a coded result of the large document is activated ("Ir a la
cita", double-click or Enter). The right document is loaded, the right stored range is selected and highlighted
(`textCursor().position()` equals the independent UTF-16 oracle), **but the view is not scrolled to it**: the target is
above or below the viewport. Navigating to the same quotation a second time, or selecting it in the "Citas del
documento" list after the document has settled, shows it correctly.

**Minimal reproduction (kept in the test suite, strict, not skipped, not xfail).**
```
.venv\Scripts\python.exe -I -m pytest -m large tests/ui/test_ui_large_document.py -k cross_document_navigation_is_inside
```
Results, identical in 3 of 3 runs (offscreen, viewport 844x425 px):
| Target at | Result | Detail from the assertion message |
|---|---|---|
| 0.05 of the document | pass | |
| 0.25 | pass | |
| 0.5 | **fail** | cursor rect top 434 (viewport height 425), first visible block 6238, target block 6250: just below the bottom edge |
| 0.75 | **fail** | cursor rect top -532, first visible block 12465, target block 9389: 3,076 blocks above the view |
| 0.95 | **fail** | cursor rect top -532, first visible block 12462, target block 11906 |
| 0.999 | **fail** | cursor rect top -490, first visible block 12461, target block 12433 |

An exploratory script (not in the repository; 1100x520 window) gave the same shape on both platforms: offscreen 0.75
and 0.95 off-screen; native Windows 0.75 partly cut off (top 433 in a 425 px viewport) and 0.95 off-screen (top -486,
first visible block 12473, target block 11873). The plain list path (document list, then quotation list) was
visible in all 7 positions on both platforms.

**Interpretation (not verified by a source change).** `main_window._apply_target` places the cursor and calls
`ensureCursorVisible()` in the same event-loop turn in which `setPlainText` replaced the text. At that moment the
vertical scroll range is Qt's pre-layout estimate (about the block count, 12,5xx), while after layout it is about
17,8xx. Scrolling to a target whose real line index lies beyond the estimate stops near the end of the estimate (first
visible block about 12,46x in every failing case), whatever the target. This fits the measured scroll-bar maxima and
the ADR-001 "lazy-layout scroll consistency" concern; it is a hypothesis.

**Not changed.** Per the Stage 6a rules no production file was touched. A corrective increment needs separate
authorization; the smallest options are to position the view again once layout has settled, or to force layout of the
document before `_apply_target`. Neither was tried.

## 3. Generated corpus (measured)
Generator: `tools/large_corpus.py` (standard library only; counter-based SHA-256 random numbers; seed 20261106).
Everything is pinned in `PINNED` and re-verified in a fresh process by `tests/meta/test_large_corpus.py`.
| | main corpus | one-paragraph corpus |
|---|---|---|
| code points | 1,900,309 | 1,000,052 |
| UTF-16 units | 1,905,898 | 1,003,471 |
| UTF-8 bytes | 2,007,635 (limit 8,388,608) | 1,063,683 |
| limits | < 4,000,000 code points | same |
| SHA-256 (UTF-8 text) | `622710d009f6fc21a0b202f17c140ab8145b52167b7b0232fb61edfbfb38b4c5` | `e90c1c6760c9d4364c2716e4dfaad97c11cbd651fdf9cfeebcf6fe8ee985d1e7` |
| plan SHA-256 | `e1b337307ca04c3ca13561ffc20d9c76d57e82e021216cf456f9372ef5740fb8` | `03e9043cdc2d8b7d1cda80c14394a61bb848ed30da013cf289a38b7e0ca21f89` |
| astral characters | 5,589 | 3,419 |
| line breaks (LF) | 12,471 | 0 |
| special tokens | astral 2,087; ZWJ 635; flags 537; skin tone 412; stacked marks 585; NFD words 2,884; TAB 317; NBSP 488; U+2028 109; U+2029 48 | astral 1,231; ZWJ 389; flags 347; skin tone 256; stacked 360; NFD 1,710; TAB 189; NBSP 278 (no U+2028/2029) |
| quotation plan | 5,000 (4,475 coded; 164 start and 166 end boundaries inside clusters) | 400 (360 coded; 16 + 16) |

- Plan shapes (main): plain 632; overlap chains 3 x 415; nested outer/middle/inner 3 x 298 with an identical twin of the
  inner one 298; shared start 2 x 222 and shared end 2 x 222; adjacent 2 x 165; ends right after / starts at an astral
  character 202 + 202; starts / ends inside a cluster 147 + 147; 15 embedded baseline ranges.
- Baseline fixtures `Interview_D_unicode` and `F12_Interview_Q_graphemes` are embedded three times each (offsets 308 /
  488, 950,145 / 950,325, 1,900,009 / 1,900,189 = near the start, middle and end) after their documented SHA-256 values in
  `docs/research-baseline/harness/quotations.json` were checked; D1, D2, S1, S2, S3 are shifted by the offset. The
  documented split flags (S1 and S2 split, the rest not) hold for all three placements.
- `split_start` / `split_end` expectations come from the generator's cluster log; the application's pinned segmenter
  agrees on all 5,400 plan entries (no mismatch).
- Not stored in Git: the texts are generated at run time. Hash-pinned; the dependence on the Python/Unicode version is
  limited to `str.capitalize` and the decomposition of a few Latin letters (see PROVENANCE.md).

## 4. Fixture construction (measured; setup cost, not viewer performance)
`tools/large_project.py`, used by `tests/conftest.py` (once per pytest session) and by the benchmark. Three documents
(main, one-paragraph, short), a codebook of 26 codes in three levels (2 roots, 6 middles, 18 leaves), 5,404
quotations and 5,890 codings; the closed project file is 11.5 MiB (12,038,144 bytes).
- Imports use the real `import_text_document` (mandatory pre-import backup included). Codes use `create_code`.
- **Deviation, stated plainly:** `create_quotation` costs about **0.95 s per call** on the 1.9 M code point document
  (five consecutive calls: 0.93 to 1.02 s), so 5,400 calls would take about 90 minutes. A sample of 30 quotations of the main
  document (all 15 baseline ranges and the first split, astral, identical and nested ones), 3 of the paragraph and
  all 4 of the short document go through the real `create_quotation` / `apply_code`; the other ~5,370 quotations and
  their codings are written with `repo.insert_quotation` / `repo.insert_coding`, in transactions of 250, which are the
  functions the commands use and which re-check every reference, digest, range and snapshot; SQLite enforces all
  constraints. Only the per-call grapheme report is skipped; the segmenter is compared with the plan in the tests.
- Build time, five full builds (pytest sessions and benchmark): 66 to 75 s in total. Phases of one build: codes
  0.14 s; import main 0.24 s; 30 real commands 30 s; ~4,970 batched quotations with codings 24 s; paragraph import 4.6 s
  (of which the pre-import backup dominates) and its quotations about 3 s; short document 4.8 s (again mostly its pre-import
  backup).
- The tests open private copies of the closed project (copying a closed project is supported).

## 5. Exact tests run (32 large + 12 generator tests; 3 of 3 runs identical)
Run 1, 2 and 3 each: `tests/meta/test_large_corpus.py` 12 passed; `-m large tests/app/test_app_large_document.py
tests/ui/test_ui_large_document.py` 28 passed, 4 failed (the section 2 cases, same messages).

| Stage 6a item | Test(s) | Result |
|---|---|---|
| 1 displayed document equals the stored revision | UI `…displayed_document_is_exactly_the_stored_revision`: faithful, raw text equals the canonical text with LF as U+2029, UTF-16 length equals the encoder count, block count, read-only, unmodified | pass |
| 2 stored hash equals the independent corpus | App `…stored_revisions_equal_the_generated_corpora` (all three documents: text, hash, length, LF, no BOM, original bytes = text), UI hash check | pass |
| 3 exact cp to UTF-16 at begin/middle/end | App `…positions_are_exact_against_the_encoder…`: > 10,000 boundaries (all 10,000 plan boundaries, text start/middle/end, astral positions) compared with `lc.utf16_positions` (the encoder), both directions | pass |
| 4 selections after thousands of astral characters | same test (> 1,000 plan quotations start after at least 2,000 astral characters) and UI `…bridge_converts_real_selections_exactly…` (real `QTextCursor` selections incl. one after 2,500 astral characters) and `…creating_quotations_through_the_window…` | pass |
| 5 surrogate interiors refused | App: every one of the 5,589 astral interiors raises `SurrogateInteriorError`, the next boundary is exact; UI: three interiors refused through the bridge (a stub cursor, as the existing bridge test does, because Qt does not place a real cursor there) | pass |
| 6 split clusters preserved | App: reports of the 30 real commands equal the plan (flags and cluster bounds); all 5,000 stored quotations compared with the segmenter and the plan; baseline S1 and S2 flagged, S3 not; UI: a split range created through the window is stored exactly with a warning banner | pass |
| 7 nested / overlapping / identical / shared boundary | App `…nested_identical_overlapping_and_shared_boundary…`: 298 nested+identical groups, 222 shared groups, 415 overlap chains, 165 adjacent pairs, ranges and codings from the stored data | pass |
| 8 all 5,000 highlight ranges | UI `…all_5000_highlight_ranges…`: the multiset of the 5,000 `ExtraSelection` (start, end) pairs equals the oracle multiset; none emphasized with no selection; after a selection exactly one, drawn last | pass (**ranges only**) |
| 8b painted pixels | UI `…painted_with_the_emphasis_colour`: three single-line quotations; >= 80 % of the background pixels inside have the emphasis colour and none just beyond the end | pass (offscreen, 3 quotations only) |
| 9 / 10 navigation to first, #2,500, #4,000, last and repeated jumps | UI `…navigation_reaches_early_middle_late_and_last…`: 24 jumps in mixed order; start and end inside the viewport every time; the highlighted range is the stored one; first visible block and cursor row are one value per (target, approach direction); block order matches position order; scroll-bar maximum never decreases | pass |
| 11 huge single paragraph | UI `…huge_single_paragraph…`: one block, faithful, 400 highlight ranges, first / middle / last targets visible 8 times, one row per (target, direction) | pass |
| 12 cross-document navigation | UI `…coded_results_navigate_between_the_short_and_the_large_documents` (right document, range, highlight) | pass |
| 12b … and the target is visible | UI `…cross_document_navigation_is_inside_the_viewport[0.05…0.999]` | **4 fail** (section 2) |
| 13 reopen, byte-identical exports | App `…reopening_gives_byte_identical_exports…`: coded-quotation export in md, csv and txt and the codebook csv before close and after reopen are byte-identical; the full integrity check is clean; CSV has one row per coding (5,890) and no BOM; UI `…closing_and_reopening…` shows the same document (hash, 5,000 quotations) | pass |
| 14 shutdown during a large load | UI `…closing_the_window_during_a_large_load…`: the load is held on the worker, the worker thread differs from the GUI thread, a 10 ms GUI timer fires >= 10 times in 0.4 s while the worker holds, the window closes, the load finishes, the reply is discarded, the worker has ended, the lock is free | pass |
| 15 nothing left behind | App `…closing_leaves_no_journal…` and the UI shutdown test: no `-journal`, `-wal`, `-shm`, `.partial` or recovery marker; project reopens with 5,000 quotations (a `.lock` file and the backups folder remain, as designed) | pass |

## 6. Performance and responsiveness (measured; observations, not thresholds)
`tools/viewer_benchmark.py`, native window 1400x800, five comparable runs per invocation, medians. The tool ran twice
(second invocation: `viewer-benchmark.json`; first: `viewer-benchmark-first-invocation.json`, the same code except for
the added open/close timing); the table shows both so that **measurement uncertainty is visible: the same metric moved
by up to about 1.6x between invocations** (scroll frames), by about 15 % for open and load times. Run 1 is the cold run
(its values are in the JSON); for the load totals it is within about 3 % of the warm median, but the first full paint
after a load is 4 to 5 times slower cold (55 to 100 ms against 12 to 19 ms).

| Metric (ms unless noted) | invocation 1 | invocation 2 (JSON) |
|---|---|---|
| open project, first open of a copy (includes lock, integrity check, protective backup) | 8,751 | 10,054 |
| ... of which `ProjectSession.open` on the worker | 8,467 | 9,708 |
| re-open with a reusable verified backup (cycles 2 to 10 of the cycle test) | not measured | 545 (median) |
| longest GUI stall while opening | 46 | 46 |
| load main document, total | 1,997 | 2,235 |
| worker: read revision / read quotations with codings | 182 / 591 | 226 / 660 |
| GUI: display (setPlainText + fidelity check + PositionMap) | 169 | 171 |
| GUI: quotation-list fill including the highlight build | 757 | 775 |
| GUI: highlight build alone (5,000 `ExtraSelection`) | 715 | 743 |
| GUI: whole document-loaded handler | 909 | 937 |
| **longest GUI-thread stall while loading the main document** | **905** | **945** |
| first full viewport paint after load | 18.6 (cold 99.5) | 12.2 (cold 55.2) |
| selection change, handler median / highlight rebuild median | 125 / 120 | 138 / 135 |
| selection change, handler maximum (longest stall) | 824 | 830 |
| jump to quotation #4,000: handler / until painted / stall | 111 / 165 / 106 | 113 / 140 / 109 |
| scroll, forced viewport paint per frame, with the 5,000 highlights: median / max | 15.0 / 23.1 | 9.5 / 12.7 |
| scroll, the same without highlights: median / max | 10.1 / 15.5 | 6.9 / 9.1 |
| one-paragraph document: load total / GUI stall | 1,800 / 854 | 2,012 / 933 |
| ... display (setPlainText etc.) / highlight build (400) | 741 / 103 | 732 / 151 |
| ... first paint after load | 143 | 102 |
| ... jump to first / middle / last until painted | 327 / 380 / 390 | 374 / 409 / 421 |
| ... scroll frame with highlights: median / max | 120 / 168 | 110 / 158 |
| close project | 250 | 292 |
| isolated: setPlainText 1.9 M cp / fidelity check / PositionMap (one measurement, invocation 2) | not measured | 121 / 26 / 39 |

Observations (what the numbers show, without a verdict):
- Opening a copy that has no backup took 8.8 to 10.1 s, of which `ProjectSession.open` was almost all; reopening an
  unchanged project (backup reused) took about 0.5 s. The extra cost of the first open is therefore the protective backup
  (ADR-004 D8-1): about 8 to 9.5 s for an 11.5 MiB project (difference of the two medians); its share of integrity check versus backup was not measured
  separately.
- Loading the 1.9 M code point document blocks the GUI thread for about 0.9 to 1.0 s (the document-loaded handler),
  of which the 5,000-highlight build is about 0.74 s. The worker-side reads (0.2 s revision, 0.6 s quotations with
  codings) do not block it (the shutdown test shows the GUI timer running while the worker is held).
- Each selection change rebuilds all highlights: median 120 to 140 ms for 5,000. The largest handler time (about 0.83
  s) is about 6 times the median; it was not attributed to a specific step.
- Scrolling with the highlights costs about 2.7 ms (invocation 2) to 4.9 ms (invocation 1) more per forced full paint
  than without them (+39 % / +49 %); both medians were below 16 ms in both invocations. Scrolling through the one-paragraph
  document costs about 110 to 120 ms per forced paint, roughly 11 to 12 times the multi-paragraph document with its
  highlights (it was measured only with its own 400 highlights).
- Creating one quotation through the real command on the 1.9 M code point document takes about 0.95 s on the worker;
  creating five through the window (each followed by reloading 5,000 quotations) took about 13.9 s in the offscreen
  test (about 2.8 s each). The cause was not profiled; the command builds the grapheme boundaries of the whole text
  on every call (source reading, not a profile).

## 7. Memory (measured; whole-process figures from `GetProcessMemoryInfo` after `gc.collect()`)
| MiB, private bytes, median of 5 | invocation 1 | invocation 2 |
|---|---|---|
| before the project is opened (window shown) | 99.7 | 92.8 |
| project open, nothing displayed | 102.9 | 96.4 |
| main document loaded (working set 203.6 / 196.6) | 164.0 | 156.7 |
| after switching to the short document | 107.9 | 100.0 |
| one-paragraph document loaded | 117.6 | 110.8 |
| after closing the project | 105.3 | 98.6 |
- Loading the main document added about 60 MiB; switching away returned to within about 5 MiB of the opened-project
  level, so the displayed document's memory is released. The one-paragraph document added about 10 to 11 MiB.
- Ten open / load / close cycles in one window (invocation 2): 119.0, 119.2, 117.9, 115.7, 124.9, 117.6, 124.2, 126.3,
  117.5, 118.0 MiB; least-squares slope +0.24 MiB per cycle, range 10.6 MiB. Invocation 1: 131.3 to 138.0 (first to
  last +6.6 MiB). No monotonic growth was seen in ten cycles; this is not proof of absence of a leak.
- A separate `tracemalloc` pass (slow, not a timing): Python heap 13.9 MiB after the load, peak 27.3 MiB; the memory
  is dominated by Qt and the native text layout (not separable without instrumenting Qt: not measured).

## 8. Known limitations, unmeasured cases, remaining manual tests
- **Offscreen vs native.** The 32 correctness tests ran on the `offscreen` platform; only the benchmark and the
  exploratory navigation checks ran natively. Native execution of the full correctness suite was not run.
- **Highlights.** The 5,000-highlight check verifies the stored ranges of the `ExtraSelection` objects; only 3 painted
  quotations were checked by pixels. It is not a claim that all 5,000 were seen painted on screen.
- Bridge: a real cursor cannot be placed inside a surrogate pair, so those refusals use a stub cursor (same technique as
  `test_ui_bridge.py`).
- **Tracked hardening obligations, not done (ADR-001 item 4):** display scaling 1.0 to 2.0 (only the machine's 1.25 was
  recorded), RTL/bidirectional text, IME, real-mouse selection and drag-and-drop on the large document, Narrator or
  other assistive technology on the large document, highlight contrast.
- Not measured: other machines, power, GPU/compositor time, perceived smoothness, the split of the first-open time
  between integrity check and backup, Qt-only memory, any block-scoped highlighter.
- Manual checks still needed from a person (handoff section 10 remains open): real file dialogs, Excel/LibreOffice opening
  the CSV exports, keyboard-only pass, journeys J1 to J3.

## 9. ADR-001 highlighting discrepancy (not decided)
ADR-001 (Accepted) says "the document view uses block-scoped highlighting" and that per-segment `ExtraSelection` took
2,044 ms against 776 ms block-scoped (M0 measurement). The viewer (`main_window._render_highlights`) builds **one
`ExtraSelection` per quotation** and rebuilds all of them on every quotation selection change. This difference has no
recorded approval.

Measured with 5,000 quotations on the 1.9 M code point document (section 6): building them costs about 0.72 to 0.74 s of
GUI stall at load; each selection change rebuilds them in about 0.12 to 0.14 s; the extra paint cost while scrolling
is about 3 to 5 ms per forced frame; the Python heap for the whole load peaked at 27 MiB and the highlights' own memory was not isolated; the
ranges of all 5,000 selections equal the stored positions, so no correctness problem was found in the highlights
themselves (the navigation defect of section 2 is independent of them).

Comparison with M0: the M0 figures (2,044 ms and 776 ms) are quoted from ADR-001; the M0 result files were not
available here (they are in a workspace this stage may not read). Dataset (different generated transcript and
quotation set; segments rather than quotations), method (what "open + decorate" included), runtime (Python 3.14.7 then,
3.15.2 now) and machine (not recorded in the ADR) differ, so the numbers are **not comparable** and no conclusion is
drawn from their similarity.

Smallest corrective options supported by these measurements (for your decision; none implemented):
1. **Documentation only:** amend ADR-001 to accept per-quotation `ExtraSelection` at this scale, recording the
   sub-second costs above. Smallest; needs your decision because it changes an accepted ADR.
2. If the roughly 0.8 s stall at load and 0.13 s per selection are judged too slow: first keep the base selections and
   change only the emphasized one on a selection change (the 5,000-selection rebuild is repeated although one
   emphasis changes). How much of the 120 to 140 ms is cursor creation versus `setExtraSelections` was **not** measured;
   measure that before choosing.
3. A real block-scoped highlighter is the largest change and is not supported as necessary by anything measured here.

## 10. Full quality gate (pre-fix; the green post-fix gate is in section 13.3)
`.venv\Scripts\python.exe -I tools\check.py`, run on the final tree (4 min 25 s). **Exit status 1.**
| Step | Result |
|---|---|
| source scan, research baseline (manifest incl. the updated `PROVENANCE.md` line), ruff format, ruff check, mypy (strict, now also the 5 new tool/test modules), import-linter (8 contracts kept, 0 broken) | PASS |
| `pytest` (`-m "not large"`) | PASS: **1399 passed, 2 skipped** (the same two symbolic-link privilege skips), 32 deselected. 1,387 earlier tests + 12 new generator tests |
| `pytest large` (`-m large`, the new explicit step) | **FAIL: 28 passed, 4 failed** (the section 2 cases) |

Nothing was skipped, deselected without its own step, marked expected-to-fail or weakened to obtain a result. The only
failing tests are the four strict visibility checks; there is no green gate, so **nothing was committed**.

## 11. Files and how to repeat
- Added: `tools/large_corpus.py`, `tools/large_project.py`, `tools/viewer_benchmark.py`, `tests/conftest.py`,
  `tests/meta/test_large_corpus.py`, `tests/app/test_app_large_document.py`, `tests/ui/test_ui_large_document.py`,
  this file, `viewer-benchmark.json` and `viewer-benchmark-first-invocation.json`.
- Edited: `pyproject.toml` (registers the `large` marker), `tools/check.py` (new explicit step `pytest large`; the
  ordinary `pytest` step selects `-m "not large"`), `docs/research-baseline/PROVENANCE.md` (new dated section only) and
  its line in `docs/research-baseline/MANIFEST.sha256`.
- Repeat: `.venv\Scripts\python.exe -I -m pytest -m large tests/app/test_app_large_document.py tests/ui/test_ui_large_document.py`
  (about 2.5 minutes, one fixture build); `.venv\Scripts\python.exe -I tools\large_corpus.py --verify`;
  `.venv\Scripts\python.exe -I tools\viewer_benchmark.py --scratch <new folder outside the repo> --out <report.json>`
  (about 5 minutes; opens a visible window).

## 12. Recommended next action (written before the correction; item 1 is done, see section 13)
1. Authorize a **separate corrective increment** for the cross-document navigation defect (section 2) with the 4 failing
   cases as its acceptance test. Until then Stage 6a stays uncommitted.
2. Decide the ADR-001 question (section 9) from the measured costs: amend the ADR, or ask for the small measurement
   in option 2.
3. Stage 6b (hierarchical retrieval) can proceed independently once these are settled; the large project builder is
   reusable for its scale check.

## 13. Corrective increment (post-fix, 2026-11-05)
Authorized by the user after the Opus corrective review (decisions D1 to D4). Everything above this section describes the
**pre-fix** state and is kept as measured; the benchmark JSONs are pre-fix and were not regenerated or altered. Results
below that were obtained after the correction are marked **post-fix**.

### 13.1 Defect reproduced again, then mechanism confirmed
- Before any change, the four strict cases failed again: `4 failed, 2 passed` (0.05 and 0.25 pass; 0.5, 0.75, 0.95 and 0.999
  fail; for 0.999: cursor rect top -490, viewport height 425, first visible block 12461, target block 12433).
- **Mechanism (measured in an in-memory offscreen probe, not in the product code):**
  - With the default "scroll bar as needed" policy the bar is hidden while the short document is shown (viewport width 842)
    and becomes visible during the **next** event processing (width 828). That narrows the viewport, re-wraps the document
    and resets Qt's per-block line counts to estimates. The scroll value navigation had just computed is a line number from
    the old layout; Qt clamps it and the top block jumps to about 12,46x.
  - Installing the 5,000 `ExtraSelection` ranges synchronously lays out almost every block (line count 12,534 to 17,805
    in the probe), which is why late targets get a line number far above the range left after the re-wrap. The highlights
    amplify the effect; the trigger is the width change. Without highlights only the smaller bottom-edge clipping was seen.
  - With `ScrollBarAlwaysOn` all of 0.5, 0.75, 0.95 and 0.999 were inside the viewport after settling. Flushing queued
    events before navigating also fixed them, which confirms the trigger; that variant was rejected as a fix because it
    depends on an internal Qt queued update.
  - What remains inferred: the exact Qt-internal call chain.
- Correction to section 9: the trigger is independent of the highlights, but the highlights cause the large jump.

### 13.2 The correction (post-fix)
`src/aspicioqda/ui/main_window.py`: `self.text_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)`
right after the text view is created, with a comment and an update of the module docstring. Nothing else in production
code changed: no timer, retry, extra worker request, new callback, change to the navigation state machine or to the
highlights. The document pane now always shows a vertical scroll bar (disabled for short texts); this visible change was
approved as decision D1.

### 13.3 Results
| Check | Result |
|---|---|
| The four original strict cases (0.5, 0.75, 0.95, 0.999), unchanged | **pass** (offscreen, first run after the fix: `6 passed` for all six fractions) |
| `-m large` group, three consecutive runs after the first full set of new tests (offscreen) | 44 passed, 44 passed, 44 passed (193 s, 220 s, 193 s) |
| `-m large` group, three consecutive runs on the final tree (offscreen) | 44 passed, 44 passed, 44 passed (217 s, 217 s, 214 s); no skips, no xfails |
| Native Windows, large UI navigation set (16 tests incl. the six original cross-document cases) | 16 passed (150 s) |
| Native Windows, fast regression file | 5 passed |
| Full gate `tools\check.py` (third run, final tree) | all 8 steps PASS: 1404 passed, 2 skipped (the same two symbolic-link skips), 44 deselected; `pytest large`: 44 passed; 8 import contracts kept |

The first two gate runs after the code changes failed only the source scan (a rule of this project: no literal
non-ASCII characters in source); two literals in the new fast test were replaced by escapes. The third run is green.
The three "final tree" large runs preceded that escape-only edit of a normal-group test file; the gate's own `pytest large`
step ran on the final tree (a fourth consecutive pass).

### 13.4 New tests
- `tests/ui/test_ui_navigation_visibility.py` (normal group, about 5 s; 1,000-paragraph project built through commands):
  a policy guard (scroll bar policy and visibility, a mechanism check, not a reproduction) and four fractions
  (0.5, 0.75, 0.9, 0.999) checking the exact UTF-16 cursor position, that the target lines are inside the viewport and that
  the viewport width is the same before and after the document switch.
- `tests/ui/test_ui_large_document.py` (appended; the original 623 lines are unchanged except two import lines):
  painted emphasis after cross-document navigation (0.75, 0.999); navigation from the huge single paragraph (0.75, 0.95);
  a 1400x800 window (0.75, 0.999); a late then an early target activated at once (latest wins; one load serves both);
  switching documents while the large load is held (earlier request abandoned, the held reply discarded); closing the
  project while it is held; closing the window while it is held (reply discarded, no stale cursor, lock free, no journal
  or partial files). All check the stored range, the encoder-based UTF-16 position (including the astral characters
  before the target), exactly one emphasized highlight and the viewport width.
- `tests/ui/conftest.py`: `ASPICIOQDA_UI_TEST_PLATFORM` (`offscreen` default, `windows` opt-in; any other value is an error).

### 13.5 Fast regression: what the old policy really failed on
With the old policy temporarily restored (then restored again, byte-identical) the five fast tests failed for different
reasons, which must not be read as five navigation regressions:
| Test | Failing assertion with the old policy | Kind |
|---|---|---|
| policy guard | the policy is not `ScrollBarAlwaysOn` | policy assertion only |
| 0.5 | target line cut by the bottom edge: cursor rect top 420, height 14, viewport height 425 (first visible block 494) | **real off-screen navigation** (marginal) |
| 0.75 | same shape (first visible block 744) | **real off-screen navigation** (marginal) |
| 0.9 | target inside the viewport; viewport width 844 against 858 before | width-stability assertion only |
| 0.999 | same | width-stability assertion only |
An earlier attempt had a scroll-bar-visible precondition on the short document, so all four fractions failed on that
assertion before navigation ran; it was removed because it made the test say nothing about navigation. The moderate
document reproduces the real navigation failure only at 0.5 and 0.75, only by a few pixels; the 28 large tests remain
the authoritative reproduction (0.5 to 0.999, off-screen by up to thousands of blocks).

### 13.6 Native Windows (not the default; opt-in)
`ASPICIOQDA_UI_TEST_PLATFORM=windows` in a fresh process (platform `windows`, device pixel ratio 1.25, screen 1536x864,
visible windows). The first native attempt: the six original cross-document cases passed, and six **new** painted-emphasis
tests failed only on their "no emphasis colour just beyond the quotation's end" check (3 or 11 pixels). A pixel dump of one
case showed three isolated pixels of colour (243,178,108), not a solid run, next to glyph edges; the likely cause is
ClearType colour fringes on native text (an inference, not verified by switching ClearType off). The check now counts only
emphasis pixels that have emphasis pixels on both horizontal sides; visibility, position and "inside is painted" assertions
are unchanged. After that: 16 passed in the large UI navigation set and 5 passed in the fast file, natively. The scroll
bar being present while the short document is shown is asserted natively (`go_from`, and the policy guard). This is a
scripted check; it is not manual accessibility, screen-reader, IME, bidi or display-scaling testing, and only the
navigation-related tests (not the whole UI suite) were run natively.

### 13.7 Fixture equivalence (test-only exemption, decision D3)
The large fixture creates about 30 + 3 + 4 quotations through `commands.create_quotation` / `apply_code` and the remaining
about 5,370 through `repo.insert_quotation` / `repo.insert_coding` in transactions of 250. Approved **only inside this
synthetic fixture**; no public command was added and no production contract changed. The batch step is now one function,
`insert_planned_batch` in `tools/large_project.py`, marked as test-fixture only. New tests in
`tests/app/test_app_large_document.py`:
- the same planned range stored once through the real commands and once through that function: document, revision id,
  text digest, code-point range, snapshot, comment, author references, timestamp form and the coding relation are equal
  apart from generated ids and timestamps; the digest is checked against an independent hash of the generated text; the
  coded code is codable; the normal integrity checker (`check_full`) reports a clean, complete project;
- the batch function still refuses a coding to an unknown code, a shifted snapshot and a wrong digest, and a refused
  batch is atomic (the quotation inserted before the refusal is rolled back).
Differences that remain, none affecting stored integrity: 250 rows per transaction, a shared timestamp within a batch, and
no per-call grapheme report (compared with the segmenter in the existing tests).

### 13.8 Post-fix measurements
No post-fix benchmark was run. The viewer benchmark JSONs and the numbers in sections 6 and 7 are **pre-fix**. The change
adds no work to loading, highlighting or selection, but that is an expectation, not a measurement.

### 13.9 Still not validated, and the open ADR-001 question
- Not validated: display scaling other than 1.25 (the one scale used), RTL/bidi, IME, Narrator or other assistive
  technology, real mouse drag-and-drop on the large document, other machines, the whole UI suite natively.
- **ADR-001 is unchanged and its highlighting deviation is unresolved.** The viewer still uses one `ExtraSelection` per
  quotation although the accepted ADR says block-scoped highlighting. The current implementation is **not** approved by
  this increment. The measured stalls (about 0.9 to 1.0 s at load, 120 to 140 ms per selection change, section 6) and
  the memory observations (section 7) stand. One more fact for the decision: installing the per-quotation selections
  forces layout of almost the whole document and they are rebuilt more than once per cross-document navigation. The
  recommended next evidence step is a separate comparative experiment (current, current with cached ranges and an
  emphasis-only update, block-scoped, visible-blocks-only) on the same corpus and machine.
- Other risks: `create_quotation` takes about 1 s on the 1.9 M code point document (it segments the whole text on every
  call), and the first open of a project without a backup took 8 to 10 s (section 6).
