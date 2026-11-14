# A9.3c3.4 evidence: native geometry and pixel-test corrections

Test-only increment. No production module, ADR, tool, conftest, helper or gate configuration changed. Machine: Windows 11,
Python 3.15.2, PySide6 (the project's venv), two monitors: primary `\\.\DISPLAY1` (1536 x 864 logical, device-pixel ratio
1.25, usable 1536 x 816) and `BenQ G610HDA` (1366 x 768, ratio 1.0, usable 1366 x 720). The mouse pointer sat on the BenQ
monitor for every run below (the condition that triggers the attribute-panel failure) and was never moved.

## 1. Verified baseline

- Branch `m1/a9`, HEAD `194f1801092c7582034b1443928c42e2e19ffa1f`, working tree clean.
- Untouched gate (`.venv\Scripts\python.exe -I tools\check.py`, before any edit): source scan, research baseline,
  ruff format, ruff check, mypy, import-linter (8 contracts) and both pytest steps PASS: 3030 passed, 5 skipped, 85
  deselected (7 min 51 s); large 85 passed (7 min 23 s). The known unexplained pytest termination did not occur.

## 2. Exact test functions changed

| File | Function |
|---|---|
| `tests/ui/test_ui_a76_geometry.py` | `test_applying_changing_and_clearing_a_filter_never_changes_the_geometry_and_a_late_target_stays_visible` (6 parameterizations) |
| `tests/ui/test_ui_attributes.py` | `test_the_attribute_panel_uses_the_full_width_at_1280_pixels_and_has_its_own_actions` |
| `tests/ui/test_ui_large_document.py` | `test_a_selected_quotation_is_painted_with_the_emphasis_colour` (group `large`) |

`emphasis_share`, `painted_emphasis`, `run_resize_sequence` and every other helper, fixture and test are untouched.

## 3. Original native failures (before any edit)

Native run (`ASPICIOQDA_UI_TEST_PLATFORM=windows`), pointer on the BenQ monitor:

1. a76 `[0.5-size1]` and `[0.999-size1]` (1100 x 520): `assert (1100, 508, 572) == (1100, 508, 571)` at the line after
   `go_to`.
2. attributes `full_width_at_1280`: `assert (True and 1006 >= 1200)` (the panel was 1006 px wide: the window was 1024 x 576).
3. large `painted_with_the_emphasis_colour`: `assert outside_count == 0` with `(0.0315, 12)`: 12 pixels.

Offscreen, all four passed before the edits (13 a76, attributes, large 74.8 s).

## 4. Confirmed assumptions that were invalid

- **a76.** The baseline `size_of(window)` was taken before any code was selected. Selecting the code (inside `go_to`, last
  step) fills the word-wrapped counts label of the code list; natively its height depends on whether the text is empty
  (17 -> 18 px per the A9.3c3.3 measurement) so the window minimum height moves 571 -> 572. The 1100 x 520 window is *at* its minimum height, so the
  window height follows it. Not an effect of the filter.
- **Attributes.** The test never said which screen holds the window. Qt creates the native window on the pointer's
  monitor (ratio 1.0) and re-associates it with the primary screen (ratio 1.25): a 1280 x 720 request became 1024 x 576
  (1280/1.25, 720/1.25). Probe (scratch, not committed), `QWidget` 1280 x 720, no placement, pointer on the BenQ monitor:
  twice `(1024, 576)` on `DISPLAY1`. With `create(); windowHandle().setScreen(s); move(s.availableGeometry().topLeft())`
  before `show()`: `BenQ` -> `(1280, 720)`, `DISPLAY1` -> `(1278, 714)` (fractional ratio rounding, 2 x 6 px; the cause of
  those 6 px was not investigated). Placement is deterministic and does not read the pointer.
- **Large document.** `viewport().grab()` is in device pixels, while the test sampled with logical coordinates. Natively
  on the primary screen (ratio 1.25, image 633 x 399, viewport 506 x 319) the original inside-share probe gave 0.0065
  (13 px): wrong region. (At ratio 1.0 the coordinates are right; there the failure is the colour classifier, section 9.)

## 5. What each changed assertion does

**a76** (`test_..._never_changes_the_geometry_...`): before `base = size_of(window)` the test selects the code
(`window.codes.select_code(built.code)`), pumps until the coded list is populated, runs three event rounds, measures,
runs three more and asserts the two measurements are equal (the populated baseline is stable without any filter). Every
original comparison remains: `size_of(window) == base` after each of the four filter states, after the late-target
navigation, after clearing, plus `assert_visible`. A first attempt without the extra event rounds failed natively
(`572 != 571`: the re-layout after the selection is a posted event); the stability assertion is what exposed it.

**Attributes**: the window is placed on the screen that can host 1280 x 720 (integer ratio preferred, then primary)
before `show()`. The realized size is read back; when the screen hosts the request and has an integer ratio the test
asserts `realized == requested` (the 1280 scenario provably exists), otherwise it asserts the realized size is not larger
than requested. Absolute thresholds became relations to the realized size that equal the originals at 1280 x 720:
panel width `>= realized_w - 80` (1200), each table `>= panel_w // 2 - 100` (500), `central.height() > realized_h - 420`
(300). New, stricter: the panel's real container is checked (`panel.parentWidget() is window.bottom_stack`,
`panel.width() == stack.width() >= central.width() - 24`; measured 1262 = 1280 - 18 on both platforms), so a panel that
does not use the area it is given fails at any window size.

**Large document**: logical rectangles are mapped with `image.devicePixelRatio()`. The original inside check
(`emphasis_share`, loose orange band, `>= 0.8`) is kept unchanged on mapped coordinates. The loose-band outside check
(`outside_count == 0`) is replaced by an exact-colour check (zero tolerance on the count, section 9): the emphasis colour
is `HIGHLIGHT_SELECTED` (the production constant, alpha 170) blended over the viewport background, read from the image's
last pixel column (white offscreen, `#f3f3f3` natively); a pixel counts if each channel is within 1 level (rounding of the
blend). It is applied to the inside box (share `>= 0.8` kept), to 25 logical px after the end (`== 0`, replaces the
original) and, new, to 25 logical px before the start (`== 0`). A sanity assertion rejects a non-light background so the
calibration cannot capture orange.

## 6. Measurements before and after

a76 `size_of` = (window width, viewport width, window height) after selecting the code:

| Platform | 1024 x 576 | 1100 x 520 | 1280 x 720 |
|---|---|---|---|
| native, before (baseline measured before the selection) | (1024, 432, 576) | (1100, 508, **571** -> 572) | passes |
| native, after (baseline populated) | (1024, 432, 576) | (1100, 508, 572) | passes |
| offscreen, before and after | (1024, 434, 576) | (1100, 510, 571) | (1280, 690, 720) |

Attributes (requested 1280 x 720), natively: before `panel 1006` (window 1024 x 576, pointer on BenQ); after placed on BenQ:
realized (1280, 720), central 1280, stack = panel 1262, tables 622 / 622, central height 668. Offscreen: realized (1280, 720),
central 1280, stack = panel 1262, tables 584 / 660, central height 666.

Large document, three quotations per run (`loose` = original `emphasis_share` share; `exact` = exact-colour share, `>= 0.8`
required; every `beyond` and `before` count was 0):

| Configuration | image | loose shares | exact shares | expected colour |
|---|---|---|---|---|
| native, BenQ, ratio 1.0 | 508 x 325 | 0.910, 0.920, 0.931 | 0.863, 0.846, 0.895 | (251, 174, 81) |
| native, primary, ratio 1.25 | 633 x 399 | 0.924, 0.937, 0.959 | 0.880, 0.885, 0.923 | (251, 174, 81) |
| offscreen, ratio 1.0 | 510 x 335 | 1.0 x3 | 1.0 x3 | (255, 178, 85) |
| offscreen, `QT_SCALE_FACTOR=1.25` | 638 x 419 | 1.0 x3 | 1.0 x3 | (255, 178, 85) |

The primary-screen native run used a scratch plugin that placed the shared window with `setScreen` (it is not in the test).
Native placement on each monitor and the scale-factor run are the only ways the ratio 1.25 case was exercised.

## 7. No acceptance condition was weakened

- a76: nothing removed. One measurement moved from "before code selection" to "after", which is the state in which the
  rest of the test already ran. The final comparisons (`== base`) are exact and unchanged; mutation checks in section 10.
- Attributes: the 1280 scenario is asserted to exist (`realized == requested`) wherever the environment supports it,
  which includes both this machine's BenQ monitor and offscreen. All original numbers are reproduced at 1280. The
  stricter container check is new. On an environment that cannot host 1280 the test falls back to relative thresholds
  instead of failing for a reason that is not the panel.
- Large document: inside threshold stays 0.8 (not lowered); the outside check stays zero-tolerance and gained a second
  side; a stricter inside check (exact colour, `>= 0.8`) was added. No count tolerance, no skip.

## 8. Remaining 1 px product geometry variation (not fixed, by instruction)

Natively the window minimum height is 571 before and 572 after the first code selection (the word-wrapped
`codedCounts` label; the A9.3c3.3 investigation measured its height 17 -> 18 px natively and 14 -> 12 px offscreen, where
this run measured the window minimum as 571 in both states). Known minor product behaviour; the test no longer
depends on it. Not an A9.3 regression (the A9.3c3.3 investigation found it already failing at its birth commit ab8bc04).

## 9. Pixel-boundary investigation (the unexplained edge pixels)

Reproduced natively at ratio 1.0 (pointer on BenQ): 12 pixels (the A9.3c3.3 report said nine; both runs of this increment
gave 12) in the 24 x 18 box after the end of the quotation, all colour `#f3b26c`, at offsets
(0,13) (3,8) (6,7..13) (10,8) (22,8) (22,12). At ratio 1.25 (primary screen, old coordinates): 7 such pixels (`#f3b26c`)
in a 24 x 18 box, offsets (4,0..3) (6,17) (11,15) (19,17) plus `#b2f3f3`. Findings:

1. **Colour.** The real emphasis colour natively is `#fbae51` (251, 174, 81) = `HIGHLIGHT_SELECTED` over the native
   background `#f3f3f3` (neither the application nor a stylesheet sets it, `palette().base()` says white, so the native style paints it; the
   style as the source is inferred, not verified). `#f3b26c` is a different
   colour: R equals the background, B is far lower, a colour fringe. Offscreen the emphasis colour is `#ffb255` and
   there are zero such pixels.
2. **Location.** Every one of the 12 pixels has 2 to 4 of its 8 neighbours dark (glyph pixels, sum < 300): they sit on glyph
   stems and edges (the (6,7..13) column is one vertical stem).
3. **Independent of the highlight.** Re-rendering the same region with the quotation unselected (current row -1) gives a
   pixel-for-pixel identical outside box: 0 differing pixels (both ratio 1.0 and 1.25). The highlight did not paint them.
4. **Cause.** ClearType (LCD sub-pixel) anti-aliasing of the glyphs outside the quotation. The original `emphasis_share`
   classifies "orange" as `r >= 240, 120 <= g <= 200, b <= 120`, a band these fringe pixels satisfy. Not a coordinate
   error (same count at ratio 1.0 where coordinates were right), not layout, not leakage.
5. **Resolution without a tolerance on the count.** The test matches the actual emphasis colour (within 1 level per
   channel, rounding only) instead of a band. The fringe colour differs by (8, 4, 27) levels, so it is never matched. A genuine leak
   paints the exact colour over flat background and is caught by the same check (section 10: 227 to 280 pixels, three orders
   above the 0 allowed). No edge tolerance was introduced; `outside == 0` holds with the strictest count.

Native and offscreen compared: offscreen 0 band pixels outside in all three quotations; native 12 loose-band, 0 exact.

## 10. Focused tests and mutation checks

All commands ran in fresh processes. "Native" = `ASPICIOQDA_UI_TEST_PLATFORM=windows`, pointer on BenQ, never moved.

| Check | Result |
|---|---|
| a76 file after, native, 3 runs | 13 passed each |
| a76 file after, offscreen | 13 passed |
| attributes test after, native and offscreen | passed |
| large pixel test after: native/BenQ 1.0, native/primary 1.25 (placed), offscreen 1.0, offscreen 1.25 | 4 x passed |
| resize-after-open sequence test, native, 6 runs | 6 passed (see 11) |
| a76 + attributes files together, native and offscreen | 47 passed each |
| whole `test_ui_large_document.py` (group `large`), native, unplaced | 28 passed (3 min 21 s) |
| Mutation: filter summary taller when a filter is active (+600 px) | a76: all 6 parameterizations fail, native and offscreen (e.g. `(1024, 432, 1141) == (1024, 432, 576)`) |
| Mutation: filter summary minimum width 1800 when active | all 6 fail, native and offscreen (`(2126, 42, 576)`) |
| Mutation: attribute panel `setMaximumWidth(900)` | fails native and offscreen: `(900, 1262, 1280)` |
| Mutation: selected highlight extended 3 characters right | large pixel test fails native (227 px) and offscreen (280 px) |
| Mutation: selected highlight extended 3 characters left | fails native (229 px) and offscreen (280 px) |
| Original coordinate mapping (not a mutation run: the unchanged test code) | at ratio 1.25 natively: inside share 0.0065 (section 4) |

The a76 mutation first tried with a label height of +60 and with text that is non-empty even without a filter changed
nothing: the first has no effect because the right column's minimum height is larger (the property the test group states),
the second because the baseline already contained the mutation. The runs above condition the mutation on active-filter
text and use a height that does exceed the right column.

The mutations were injected by scratch pytest plugins in the scratchpad (monkeypatching `ElidedLabel.set_content`,
`MainWindow.show`, `QPlainTextEdit.setExtraSelections`); no production file was edited.

## 11. Not corrected: the sporadic resize-sequence failure

`test_the_resize_after_open_sequence_behaves_the_same_with_and_without_an_active_filter` was reported to fail about 1 run
in 3 on the "created" size. It passed 6 of 6 native runs here, with the pointer on the second monitor. The same
confirmed cause (pointer-dependent monitor) was not reproduced for it, so it is left untouched and unexplained.

## 12. Full gate

The first final gate run failed `ruff check` only (B023: closures in the pixel test's loop captured `ratio`, `alpha`,
`image`, `top`, `height`, `expected`; B905: `zip` without `strict`); pytest (3030 passed, 5 skipped) and large (85 passed)
passed in it. Fixed by binding the values as default parameters and `strict=True` (no behaviour change), then the large
pixel test was re-run natively and offscreen (both passed) and the whole gate re-run:

source scan, research baseline, ruff format, ruff check, mypy, import-linter (8 kept, 0 broken), pytest (3030 passed,
5 skipped, 85 deselected, 7 min 32 s) and pytest large (85 passed, 7 min 12 s): all PASS, exit 0. The test counts equal
the baseline's (no test added, removed or skipped). The known unexplained pytest termination did not occur in any gate run.

## 13. Remaining A9.3d requirements (from the A9.3c3 acceptance record; unchanged by this increment)

- Manual physical Menu key, Narrator and 200 % scaling checks.
- Decision on the icon-only "Ampliar contexto" control (a visible label costs +53 px and breaks the 60 px allowance of the
  A9.3c2a test).
- Header compaction; main window minimum height 572 against the 544 px usable at 1024 x 576 (unfixed product behaviour).
- Separate and not touched here: the native a92f geometry test failure (473 -> 545 px minimum width) recorded in the
  A9.3c3 acceptance evidence, if it still reproduces.
