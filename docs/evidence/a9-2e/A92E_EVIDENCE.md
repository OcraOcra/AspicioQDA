# A9.2e: compact retrieval panel and native Windows UX correction

Status: **done; A9.2 stays complete, A9 as a whole is NOT complete.** Branch `m1/a9`, built on `7d1372c96585d772db7c935868249d6e32de23a3` (A9.2d);
written 2026-11-10. Scope is A9.2e only: a presentation correction of the "Citas codificadas" panel found by A9.2d. **No retrieval, worker, domain, schema,
migration, dependency, ADR or MVP-scope change; no new request, no new setting, no context preview, no centre-area tabs, no highlighting change.** Synthetic data only.
Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| branch, full HEAD, working tree | `m1/a9`, `7d1372c96585d772db7c935868249d6e32de23a3`, clean |
| `.venv\Scripts\python.exe -I tools\check.py` on the untouched tree, run to completion **before any repository file was edited** | exit 0, 8 of 8 PASS: pytest **2487 passed, 2 skipped, 72 deselected**; large **72 passed**; import-linter **8 contracts kept, 0 broken**; mypy, ruff format, ruff check, source scan, research baseline pass |
| Environment | Windows 11 (10.0.26300), Python 3.15.2, PySide6 6.12.0 (Qt 6.12.0), Qt platform `windows`, Segoe UI 9.75 pt. Two monitors: the primary is 1536 x 864 at 125 % |

## 2. The A9.2d issue, reproduced natively (before any production change)
`tools/gui_geometry_a92d.py` (extended first, see section 8) measured the unchanged A9.2d tree. Identical synthetic project and UI states for every size; the right column is **274 px** wide (heading row 256 x 18) at all four sizes.

* **The title is cut even with no filter.** *Citas codificad…* in every state, filtered or not. Cause (measured, not assumed): `ElidedLabel(natural=True)` asks for `horizontalAdvance(text)`, which truncates the fractional advance (95.22 px, so it asked for 95 px); `elidedText` then compares the real 95.22 px with 95 and elides the last letter. The A9.2c1 remark that the title "fits at the real font" was wrong by one pixel.
* **The summary is cut in the middle of its phrase.** *Filtro activo: 1 …* (and *Filtro activo: er…* when failed): the row leaves 94 px for it after the title (95), the button (55) and two gaps; the words that matter (*error*, *actualizando*) are the ones cut.
* **The counts wrap to 2 to 4 lines and, at 1024 x 576, are clipped.** The filtered sentence needs 72 px at 256 px wide (4 lines) but the label was given 48 px, so its last line was cut off (*… Documentos en el filtro: 1*, the rest missing; screenshot `before-1024x576-filtered-banner.png`).
* **The list is already small.** 58 / 52 px (subcodes off / on) at 1024 x 576 and 1100 x 520, 84 / 78 px at 1280 x 720; the filtered states took it to 48 px (66 to 72 px at 1280 x 720).

Why a layout alternative was not enough: the column is 274 px (an inherited splitter size, not a choice of A9.2); the sentence is about 140 characters (about 750 px of text). No arrangement of the existing widgets in 256 px shows it whole on one or two lines.

## 3. The correction (and what was considered)
**Chosen: one-line painted presentation while a filter is active; the whole sentences are unchanged.** In `ui/main_window.py` (module-level, 2 small classes) and `ui/messages.py` (3 strings, 2 functions):

| Element | Without a filter | With a filter |
|---|---|---|
| Heading title | whole title (width asked for is now rounded **up**, plus 1 px) | same |
| Heading summary (`retrieval_filter_summary`) | empty | `text()` is still *Filtro activo: 3 documentos, 1 grupo* (and the *actualizando…* / *error* sentences). **Painted:** the whole sentence if it fits the width, else the state alone: **Filtro activo**, **Actualizando…**, **Filtro con error**; elided on the right only if even that does not fit |
| Counts (`coded_counts`) | the Stage 6b wrapped text, **exactly as before** (same string, same wrapping, same hints) | `text()` is still the whole A9.2c1 sentence. **Painted:** one line of constant height: *Citas: 2 de 14 · Documentos: 1 de 6*; without results *Ninguna cita cumple el filtro (0 de 14)*; a category code appends *categoría: no se aplica directamente* |

The painted text is chosen at paint time (`_fitted_text`): the whole sentence when it fits, the abridgement otherwise, elided only as a last resort. Nothing is stored, requested or counted differently.
The counts label never asks for width (its hints are 0 wide) and never asks for more than one line, so it cannot widen the column or the window.

**Alternatives considered and rejected**
| Alternative | Why not |
|---|---|
| Put the criteria summary on its own row | adds a row (18 px and a 6 px gap) in exactly the states that lack height, and the widest sentence (*4 documentos, 2 grupos, 2 atributos*, 280 px) still does not fit 256 px |
| Two-line counts (quotations / documents) | 18 px less recovery than one line, and two lines in a list that is 52 to 58 px high is the problem being solved |
| Elide the existing sentence on one line | cuts after about 40 characters: *Citas con filtro: 2 de 14 sin filtro (dir…*; the documents-in-scope figure is the first to disappear and nothing marks which figures are lost |
| Widen the right column / change the splitter defaults | a layout redesign; it would take width from the document text, the A9.2c1 regression that the geometry tests exist to prevent |
| A "details" dialog, expander, or a new pane | a new interaction and UX terminology; out of A9.2e's scope |
| Change `ElidedLabel` (`ui/filter_dialog.py`) | not an authorised file; the two small subclasses in `main_window.py` do the job and leave the navigator's label alone |
| Abridge the unfiltered counts too | A9.2e requires the unfiltered text to stay exactly as it is; with the subcodes on it is 2 lines in the existing layout and was not part of the defect |

## 4. Information accessibility
No figure is removed anywhere; the abridgement is a *presentation*.
* `coded_counts.text()` **is** the whole sentence in every state; with a filter its tooltip **and accessible name** are that same sentence (all of: *Citas con filtro: N de M sin filtro*, *directas*, *solo por subcódigos*, *Codificaciones coincidentes*, *Documentos en el filtro: X de Y*, the category note). Without a filter the label is the plain wrapped label it always was (no extra name).
* `retrieval_filter_summary.text()` is the whole *Filtro activo: …* line; its tooltip **and accessible name** are *Filtro de citas activo: …* / the failure sentence, exactly as A9.2c1.
* Tooltips are only the visual convenience; the accessible names carry the same text. Assistive technology reads `accessibleName`, never the painted abridgement.
* The empty result (*Ninguna cita cumple el filtro (0 de 14)*, state ready, no banner) and the failure (*Filtro con error*, empty counts, empty list, error banner ending *no se muestran citas sin filtrar*) remain distinct, in the abridged text as in the whole.
* The criteria are still listed exactly by the dialog (**Filtros > Filtrar citas…**); the clear action is the same menu entry (**Quitar filtros de citas**). Spanish terms are those already in `messages.py`.
* Limit: a sighted keyboard-only person cannot reach a tooltip (Qt shows none on focus); the whole sentence is then available only through assistive technology or the mouse. A manual screen-reader review was **not** done (section 9).

## 5. Native geometry (Windows), before and after
Command (both trees, same tool, same synthetic project): `.venv\Scripts\python.exe -I tools\gui_geometry_a92d.py --scratch <new folder> --out <report.json> --shots <folder>`; 3 repeats x 3 arms x 4 sizes (36 runs; identical in every repeat, **0 changes classed C**) plus the new *states* run (7 UI states per size, each with a realistic 99-character banner **visible** and again cleared). The tool now places every window on the primary monitor: a first full run landed the 1280 x 720 window on the smaller second monitor and was clamped to 1024 x 576 (both trees alike); it was discarded and repeated, so no number below comes from it. "Before" is the production code of `7d1372c`, "after" this change.

**Unchanged by the correction (identical before and after, every size, banner visible and cleared):**
| size | window | right column | heading row | right min hint | window min hint | window preferred, unfiltered | outer / inner splitter | text viewport |
|---|---|---|---|---|---|---|---|---|
| 1024x576 | 1024 x 576 | 274 | 256 x 18 | 155 x 330 | 473 x 573 | 1798 x 1121 | [330, 113] / [274, 448, 274] | 432 |
| 1100x520 | 1100 x 573 (minimum height; 520 asked) | 274 | 256 x 18 | 155 x 330 | 473 x 573 | 1798 x 1121 | [330, 110] / [274, 524, 274] | 508 |
| 1280x720 | 1280 x 720 | 274 | 256 x 18 | 155 x 330 | 473 x 573 | 1798 x 1121 | [407, 180] / [274, 704, 274] | 688 |
| default | 1024 x 576 | 274 | 256 x 18 | 155 x 330 | 473 x 573 | 1798 x 1121 | [330, 113] / [274, 448, 274] | 432 |

Across all 36 arm runs, every step, both measurement points, 24 metrics (window, hints, preferred sizes, splitters, viewport, navigator, right column, heading row, banner, list, counts): **the only metrics that differ from A9.2d are the counts label height, the right column's and the window's preferred height (all lower) and the quotation list height (all higher): 120 changes each, 0 in the other direction, 0 anywhere else.** No width, minimum hint, splitter, viewport or heading dimension changed.

**Count lines, counts height and quotation-list height, A9.2d -> A9.2e (banner cleared; the banner-visible list heights are identical except where noted):**
| state | 1024 x 576 and default: lines / counts px / **list px** | 1100 x 520: lines / counts px / **list px** | 1280 x 720: lines / counts px / **list px** |
|---|---|---|---|
| unfiltered, subcodes off | 1 / 18 / 58 -> same | 1 / 18 / 58 -> same (57 -> 58 with the banner, 1 px of the known rounding) | 1 / 18 / 84 -> same |
| unfiltered, subcodes on | 2 / 36 / 52 -> same | same | 2 / 36 / 78 -> same |
| **filtered, subcodes on** | 4 -> **1** / 48 -> **18** / 48 -> **58** | 4 -> 1 / 48 -> 18 / 48 -> 58 | 4 -> 1 / 72 -> 18 / 66 -> **84** |
| **filtered, subcodes off** | 3 -> 1 / 48 -> 18 / 48 -> 58 | same | 3 -> 1 / 54 -> 18 / 72 -> 84 |
| **filtered, no results** | 4 -> 1 / 48 -> 18 / 48 -> 58 | same | 4 -> 1 / 72 -> 18 / 66 -> 84 |
| filtered, failed retrieval | 0 / 18 / 58 -> same | same | 0 / 18 / 84 -> same |
| filter cleared, subcodes on | 2 / 36 / 52 -> same | same | 2 / 36 / 78 -> same |

The right column's preferred height in the filtered states falls from 768 to 786 px to the unfiltered 732 px; the title reads `Citas codificadas` in all 28 cells (it read `Citas codificad…` in all 28 before); the heading summary reads `Filtro activo` / `Filtro con error` instead of `Filtro activo: 1 …` / `Filtro activo: er…`.
Recovered list height in the problematic states: **+10 px at 1024 x 576 and 1100 x 520 (48 -> 58), +12 to +18 px at 1280 x 720 (66 / 72 -> 84)**; the list is now as tall as in the unfiltered, subcodes-off state, and the counts that were clipped at 1024 x 576 are complete.
The recovery is not larger because the same column also holds the document-quotation list and the code tree, which share the freed height; the remaining 52 to 58 px list at 1024 x 576 is inherited layout (section 10).

**Acceptance against the A9.2e criteria.**
| Criterion | Result |
|---|---|
| no new minimum-width or preferred-width regression | none: every width and minimum hint equals A9.2d (above); the counts label's own hints are 0 wide |
| no regression in the document-text viewport | 432 / 508 / 688 / 432 px, equal to A9.2d |
| no reduction of usable list height | 0 of 28 states (and of 120 arm steps) has a lower list; 0 regressions in the arm comparison |
| demonstrable recovery in the filtered states | +10 / +10 / +18 px (subcodes on); the counts no longer clipped |
| no new multi-line expansion | the filtered counts and the summary are 1 line each; the unfiltered counts keep their (unchanged) 1 to 2 lines |
| independent-filter behaviour unchanged | the A9.2c1 / c2 / d tests and the native smoke scenario 10 pass unchanged (section 6) |
| banner not cleared to hide a failure | every state is measured with the banner visible first (99 characters, 18 px high, 1006 / 1082 / 1262 px wide) and again cleared; the list results are the same in both |

Screenshots (native, synthetic data, 1024 x 576 and 1280 x 720 logical size at 125 % scaling), in `docs/evidence/a9-2e/screenshots/` and inspected:
`before-1024x576-filtered-banner.png` (title and summary cut, counts clipped after *Documentos en el filtro: 1*), `after-1024x576-filtered-banner.png` (the same state with the banner visible: whole title, *Filtro activo*, one count line, the list shows three lines of its first quotation),
`before-1280x720-filtered.png` / `after-1280x720-filtered.png`, `after-1024x576-no-results.png` (*Ninguna cita cumple el filtro (0 de 14)*, empty list, no error), `after-1024x576-failed.png` (*Filtro con error*, empty counts, empty list).
The banner shown in the 1024 x 576 pictures is the measurement's fixed removal notice, not the real failure banner (that one is checked by the smoke).

## 6. Functional regressions
**Unit tests** (`tests/ui/test_ui_a92e_retrieval_compact.py`, 16 tests, offscreen, synthetic data; fonts differ offscreen, so they check relations and exact texts, never pixels):
unfiltered counts are the Stage 6b wrapped text exactly (text, wrapping, no extra name); filtered counts: `text()` equals the A9.2c1 sentence, tooltip = accessible name = that sentence, every figure present in the accessible name, one line, height independent of width; abridged texts for results, no results and category; the empty result and the failed retrieval stay distinguishable; clearing restores the wrapped unfiltered text; the title's hint is rounded up and the title is whole at that width and can still shrink (minimum width 0); the summary paints the whole sentence when it fits, the state alone when not, an elided prefix at the extreme, and never changes what it holds; one distinct abridgement per state; the window keeps the whole sentence in every state; at 1024 x 576, 1100 x 520 and 1280 x 720 a filter never adds height, never lowers the list, never changes the window size, the viewport, any minimum hint, the preferred width or the heading row; a far longer text never widens anything.
A seeded defect (the filtered counts shown wrapped again, as in A9.2d, injected at run time) makes **8 of the 16** fail.

**Existing tests, unchanged and not edited:** the whole A9.2c1 (including its geometry tests, which assert that no minimum hint, width, preferred width or viewport moves), A9.2c2, A9.2d reference-policy, Stage 6b retrieval and code-tree integrity UI suites pass (151 and 123 tests in the targeted runs); the A9.1 goldens, the A9.1c / A9.1d SQL-oracle suites and the large tests are in the final gate (section 7) and were not touched.

**Native smoke** (`tools/gui_smoke_a92d.py`, extended with scenario *16 compact presentation*, 15 checks; existing scenarios and expectations untouched): **240 of 240 checks passed**, platform `windows`. It exercises the real window, worker and real dialogs, with an independent SQL oracle: the filtered counts and rows still equal the oracle at every step; the title is whole at the real column width; the painted counts equal the oracle's abridged figures at the real width; tooltip = accessible name = the whole detail; *Filtro activo* is painted whole; the list is at least as tall as without the filter; the empty result and the failure (worker failure injected at run time) read differently and the failure never shows unfiltered quotations; clearing restores exactly the wrapped unfiltered counts; the navigator filter, exact quotation navigation (scenario 10), stale-reply rejection (scenario 11), closing and reopening, and the **table digests and `check_full` of both project files (no project data written)** all pass as before.
Seeded defects, all three exit 1 as they must: `stale-guard` 227 of 228, `options-guard` 226 of 228 (both as in A9.2d), and the new `wrapped-counts` 224 of 228 (the four A9.2e checks fail).

## 7. Final quality gate
`.venv\Scripts\python.exe -I tools\check.py`, run on the final tree (production, tests, tools and the screenshots; the only change after it is this section's wording): **exit 0, 8 of 8 PASS.**

| Check | Result |
|---|---|
| source scan, research baseline | PASS |
| ruff format, ruff check | PASS |
| mypy (strict) | PASS, 180 source files |
| import-linter | PASS, 8 contracts kept, 0 broken |
| pytest | **2503 passed, 2 skipped** (2487 + 16 new), the same 2 environmental skips (`test_location.py:285` and `test_locking.py:392`: creating symbolic links needs a privilege this account does not have) |
| pytest large | **72 passed** |

Not run by `check.py`: the two native tools (they need a visible desktop). They were run as described in sections 5 and 6 on the final tree (smoke 240 of 240; geometry states identical to the full comparison).
The A9.1 goldens and SQL-oracle suites are unchanged files and pass in this gate. (The A9.1d large test prints stored-file digests that differ from run to run; they are not asserted.)

## 8. Changed files
| File | Change |
|---|---|
| `src/aspicioqda/ui/main_window.py` | `_AbridgedLabel` (an `ElidedLabel` that paints an abridgement when the whole text does not fit and rounds its natural width up), `_CountsLabel` (wrapped without a filter, one line with one), `_fitted_text`; the heading, summary and the three counts call sites use them; docstring paragraph |
| `src/aspicioqda/ui/messages.py` | `RETRIEVAL_FILTER_ACTIVE_SHORT`, `RETRIEVAL_FILTER_UPDATING_SHORT`, `RETRIEVAL_FILTER_FAILED_BRIEF`, `retrieval_filter_summary_abridged`, `filtered_retrieval_counts_abridged`. No existing string or function changed |
| `tests/ui/test_ui_a92e_retrieval_compact.py` | new, 16 tests |
| `tools/gui_geometry_a92d.py` | the A9.2d arms and classification are untouched; added the *states* run, extra metrics (right column, heading, count lines, hints), `--shots`, `--states-only`, windows pinned to the primary monitor |
| `tools/gui_smoke_a92d.py` | scenario 16, the `wrapped-counts` seeded defect, window pinned to the primary monitor |
| `docs/evidence/a9-2e/A92E_EVIDENCE.md` and `screenshots/` | this file; 6 screenshots of synthetic data (about 330 KB) |

Not touched: every other source file, every existing test and golden, `ui/filter_dialog.py`, the worker, the domain, storage, schema, ADRs, `MVP_SCOPE.md`, `UX_WORKFLOWS.md`.
The source files stay ASCII (`\uXXXX` escapes) and LF, as the repository's convention requires; a first edit that wrote literal characters and one that mangled the escapes were both repaired before the gate.

## 9. Limitations and open issues
1. **The abridgements lose detail on screen by design.** The direct / subcode-only split, the matching codings and the criteria counts are in the tooltip and accessible name, not on the painted line. A person who relies on seeing them must use the mouse (tooltip) or assistive technology. The alternative that shows them (more rows) is exactly what takes the list's height.
2. **Painted text differs from `text()` while a filter is active.** A deliberate pattern, kept in two small classes and pinned by tests; any future test or tool that reads the painted text must call `shown_text()` (the native tools do).
3. **The filtered panel can now be shorter than the unfiltered one with the subcodes on** (18 px against 36 px of counts): the unfiltered presentation was left exactly as it was, by requirement.
4. **Keyboard-only sighted use** cannot see tooltips (section 4). **No manual screen-reader, focus-order or high-contrast review** was done; a scripted check is not one.
5. **Native checks ran on one machine** (Windows 11, 125 % scaling, Segoe UI 9.75 pt, primary monitor). Other fonts or scalings change the pixel numbers; the relations (one line, no added width, list not lower) are what the unit tests and the tools assert. At very narrow columns the abridged texts elide (tested), never wrap.
6. **G1** (the A7.5 shrink-then-grow finding), the 1 px rounding of the minimum height on a group rename and the offscreen-only window growth are pre-existing and untouched.
7. The two native tools are not part of `tools\check.py` (they need a visible desktop); `check.py` lints, formats and type-checks them.

## 10. Remaining layout risks for A9.3 (context preview)
* **The list is still small.** 52 to 58 px at 1024 x 576 / 1100 x 520 and 78 to 84 px at 1280 x 720: about three lines of one quotation. The three stacked lists of the right column (document quotations, codes, coded quotations) share about 330 px; A9.2e recovered 10 to 18 px for the filtered states only. A preview **inside** this column has no room at the supported minimum sizes.
* **The 274 px column is an inherited default** (outer splitter), identical at all sizes; every abridgement here depends on it. A wider or resizable right column, or moving retrieval to the centre area (the UX requirement that A9.2 deferred), is a layout decision for the user, not made here.
* The preview must be a **new read request** with its own sequence and the project-generation rule, as A9.2d section 13 says; the geometry tool and the smoke are the acceptance harness (extend the states with the preview visible, banner visible).
* Any new row in the right column adds to `right min hint` (330 px) and to the window's preferred height; both must be re-measured with the tool's states.
* The A9.2d open decision on `REFERENCE_NOT_FOUND` from a filtered retrieval (does the retrieval refresh the options) is unaffected and still open.
