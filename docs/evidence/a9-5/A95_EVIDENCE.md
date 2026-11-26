# A9.5 named retrieval filter summary

## Initial implementation record

Implemented on branch `m1/a9`, based on `3c5f3123aa60dac9b192d11a00ed708a3827f531`. Initial porcelain status reported the untracked `.claude/` and Git warned about access to the user ignore file. The directory was left untouched. Independent audit, owner acceptance and an increment identifier are pending.

## Observations from synthetic tests

- A selected group appears as **Filtro activo: grupo «Norte»**. A document and group appear as **Filtro activo: documento «Dos» (+1)**. The complete description groups the selected alternatives. Details retain the full retrieval counts.
- The first filter chooser can be overtaken by a metadata change while waiting for options or while open. Held replies and a group rename exercise both paths. A cancelled first selection requests no follow-up retrieval. An accepted first selection after the rename resolves the new name.
- The details tests cover an unselected document twin, localized dates, decimal numbers and booleans, NFC and NFD, NBSP, quoted text, multiline text, markup-like input and missing values. The selected text is checked against literal strings. Opening details preserves the exportable snapshot object.
- The app oracle campaign exercised 420 combinations. The existing export tests exercised refresh eligibility and snapshot comparisons.

## Verification on Windows

PowerShell, project virtual environment, synthetic projects and the Qt offscreen platform. The final combined run passed **399 tests in 140.89 seconds**.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -m pytest -q tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
```

The compact and details geometry subset ran separately during development with `QT_SCALE_FACTOR` set to 1, 1.25 and 2. Each run of `pytest -q tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py -k "width or geometry"` passed 10 tests. These checks compare size hints, control widths and before/after geometry using the existing fixtures, including 1024 × 576, 1100 × 520 and 1280 × 720.

Ruff format and lint checks passed on the eight changed Python files. Mypy passed on 67 source files. The full quality gate and native desktop harness were not run. Physical keyboard use, native focus and screen-reader announcements, real monitor scaling and mixed-DPI placement still require human verification. A94-05 remains a separate accepted limitation.


## First independent audit and remediation

The first independent audit returned **REJECT** after the 399-test implementation run. The auditor reported five acceptance blockers, three documentation and presentation findings, and one pre-existing chooser issue. The results below record the implementer's fixes. Independent re-audit and owner acceptance are pending. A9.4 is the last formally accepted functional increment.

| Finding | Implementation response and regression evidence |
|---|---|
| A95-01 | A current reference refusal invalidates cached presentation options and supersedes earlier options reads. Criteria remain available for correction. An already requested chooser gets fresh options if its own read was superseded. The test deletes a group using the application command on the worker's existing writer and delivers the real refusal. Clearing the code and replaying held options cannot restore the name. The test also verifies a valid named filter with no selected code and checks that refusal alone initiates no refresh. |
| A95-02 | Quoted payloads reversibly escape guillemets, backslashes, controls and line boundaries. NBSP is rendered as `\u00A0` so Qt details preserve the distinction from a space. Literal oracles cover the two colliding group selections and mixed document, group, attribute and value payloads. |
| A95-03 | Options catalog checks cover document, group and attribute names and an attribute's values, including selected values with zero occurrences. Exact document twins keep the shortest unique ID prefix. NFC/NFD single-selection checks cover the heading, tooltip, accessible description and details. The document cases check different quotation IDs through real retrieval. |
| A95-04 | The window matches a visible popup against the previous summary tooltip. It replaces obsolete text immediately before Qt's delayed dismissal. Real offscreen Qt checks cover pending, real reference refusal and a different widget's tooltip. |
| A95-05 | The accessible name again holds the full criterion count sentence required by A9.2e. Verified names appear in the accessible description, which clears on invalidation. The prior literal accessible-name check is restored. |
| A95-06 | Documents, groups, attributes and text alternatives follow the chooser's Spanish collation with stable ties. The Ábaco/Zulu check covers the heading and full order. |
| A95-07 | This stage record preserves the original 399-test result. The handoff records implementation status, the first audit and pending independent re-audit separately from formal acceptance. |
| A95-08 | Architecture and source both describe when metadata supersedes a first chooser request and when accepting a stale first selection refreshes options. Cancelling an open first chooser requires no extra read. |
| A95-09 | Separate nonblocking debt. The pre-existing chooser tooltip may interpret markup-like names. A9.5 escapes HTML before handing it to the summary tooltip, and details receive plain text. A crafted value regression exercises both paths. |

Before production fixes, the new tests returned exit **1** with **8 failed and 1 passed**. They reproduced the stale name after code clearing, delimiter collision, missing group, attribute and value cues, Spanish ordering mismatch, stale text in a visible popup and reduced accessible name. The document NFC/NFD test passed. An earlier attempt stopped at collection on a test import typo with exit **1**. The first post-fix run reported three fixture or expectation mismatches with exit **1**. After those were corrected, the targeted audit, reference-policy, compact and details run passed **67 tests** with exit **0**.

## AC1–AC10 traceability

| Criterion | Implementer evidence | Outstanding verification |
|---|---|---|
| AC1 | Literal collision and mixed payload oracles. Single-selected document, group, attribute and value twins. Selected-only descriptions and exact document identity prefixes. | Independent adversarial re-audit. |
| AC2 | Application SQL oracle, 420-combination campaign, window count and row assertions. | Independent re-audit. |
| AC3 | Same-writer refusal, delayed options, visible popup and a cloned project with reused IDs. | Native Qt popup behavior. |
| AC4 | Rename, deletion, membership, value, options failure, first-chooser and superseded reply tests. Refusal with no automatic refresh. | Independent re-audit. |
| AC5 | Literal NFC/NFD, NBSP, line breaks, guillemets and backslashes. Exact canonical input and localized typed display. | Native screen-reader pronunciation. |
| AC6 | Compact geometry at synthetic sizes, fallback and details access. | Real monitor DPI and Windows native fitting. |
| AC7 | Restored accessible count string, verified descriptions, keyboard route and focus restoration tests. | Physical keyboard and Narrator or NVDA. |
| AC8 | A9.4 app and window tests. Details preserve exportable snapshot identity. | Independent re-audit. |
| AC9 | Chooser, retrieval lifecycle, context and navigation suites. | Native desktop smoke. |
| AC10 | Review of the diff and verification of all eight import contracts. | Independent scope review. |

A94-05 is separate debt. The chooser's ambiguity policy covers compatibility forms, invisible characters and display equality. Coverage of visually similar glyphs is limited. Tooltip retirement matches the previous summary tooltip text. An unrelated popup displaying byte-identical text is indistinguishable by this guard.


## Remediation verification

The final focused suite passed **411 tests in 198.70 seconds**, exit **0**. The standalone A9.4 export suite passed **75 tests in 43.32 seconds**, exit **0**. The geometry subset passed **10 tests at each scale**, with **41 deselected** and exit **0** at each scale. No Qt process abort occurred. The final commands were:

```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
foreach ($scale in '1','1.25','2') {
    $env:QT_SCALE_FACTOR = $scale
    .\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py -k 'width or geometry' --tb=short
}
```

Ruff format and lint on nine changed Python files, strict mypy on 204 files, import-linter with eight contracts kept, and `git diff --check` each exited **0**.

```powershell
$changedPython = @(git diff --name-only -- '*.py') + 'tests/ui/test_ui_a95_retrieval_summary.py'
.\.venv\Scripts\python.exe -I -B -m ruff format --check $changedPython
.\.venv\Scripts\python.exe -I -B -m ruff check $changedPython
.\.venv\Scripts\python.exe -I -B -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -I -B -c 'import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))' pyproject.toml
git diff --check
```

The preceding focused run also passed 411 tests before a Qt test call was changed to the typed index API. Strict mypy had reported three instances of that call against the Qt stub, with exit **1**. The final mypy and focused results above include the correction.

Native desktop smoke, real-monitor geometry, mixed DPI, physical keyboard checks, Narrator/NVDA, clipboard verification, large-project suites and the full quality gate were outside this run. Independent re-audit remains pending.


## Second independent audit and focused remediation

The second independent audit returned **REJECT**. It reproduced three blockers. Qt converted U+FDD0 and U+FDD1 to an identical break in the details widget. The mixed-script and variation-selector fixtures looked identical in the auditor's font despite different quotation IDs. Fresh chooser options that excluded a selected group left stale rows and an enabled export action after Cancel. The auditor also confirmed the identical-text tooltip ownership limitation and identified a missing historical accessible-name assertion.

| Finding | Second remediation and verification |
|---|---|
| A95-01 | Retained refusal invalidation and no automatic options read. Existing same-writer tests still cover code clearing with and without an explicitly requested chooser. |
| A95-02 | Quoted criteria now escape the noncharacter range U+FDD0–U+FDEF, noncharacters at each plane's end, and U+FFFC before crossing into Qt. Existing reversible escapes cover backslashes, guillemets, CR, LF, other controls, NBSP and Unicode line and paragraph separators. Python and actual QPlainTextEdit regressions assert literal spellings. Real groups named `A\uFDD0B` and `A\uFDD1B` return different quotation IDs and distinct text and pixels. |
| A95-03 | The display escapes non-Latin letters and variation selectors, including supplementary and Mongolian selectors. Complete details add the full stable IDs of selected documents, groups and attribute definitions. They add no IDs to text alternatives, which keep reversible spellings and catalog-aware cues, including zero-occurrence alternatives. Real worker cases exercise Latin/Cyrillic and variation-selector group pairs and assert independent quotation IDs, literal accessible text and different offscreen widget images. Ordinary Spanish names remain readable. The policy does not establish glyph-level coverage for every font or Unicode confusable. |
| A95-04 | Low severity residual retained. The popup guard uses the previous summary tooltip text. QToolTip exposes the current text and visibility, with no public owner getter. A separate widget showing byte-identical text can still be affected. The verified stale-text replacement is retained. |
| A95-05 | Restored the historical literal multi-kind accessible-name assertion `Filtro de citas activo: 3 documentos, 1 grupo` alongside the newer tooltip and description checks. |
| A95-06 | Retained chooser collation and its existing ordering regression. |
| A95-07 | This record appends the second verdict and remediation to the original implementation and first remediation. |
| A95-08 | The established metadata-change synchronization and first-chooser race contracts remain covered. Architecture now also describes invalidation on a contradictory current chooser reply. |
| A95-09 | The legacy chooser markup behavior remains separate debt. A9.5 continues to render escaped tooltip markup and plain details. |
| A95-10 | A current chooser reply checks applied document, group and attribute IDs against complete catalogs and applies the existing canonical-type validator. A contradiction invalidates rows, counts, pending retrieval replies and the export snapshot before opening the chooser. The criteria are retained in failed state. Cancel submits no retrieval. A valid replacement yields fresh results. The actual same-writer group deletion regression also replays superseded options. A valid options read leaves the snapshot intact. Synthetic option cases cover missing documents, attributes and incompatible types. The chooser keeps incompatible conditions checkable for explicit correction. A selected canonical value with zero occurrences remains valid. |

The targeted pre-fix probes returned **7 failed, 6 passed, 12 deselected**, exit **1**. They covered the actual widget's FDD0/FDD1 collapse, the absence of visible identity cues, the retained rows before Cancel, and negative controls.

### Updated acceptance traceability

| Criterion | Second-remediation evidence |
|---|---|
| AC1 | Exact escaped labels and stable IDs for names, with widget text and pixel checks for the audited pairs. |
| AC2 | Existing SQL oracle, ordering, filtered membership and quotation count assertions. |
| AC3 | Contradictory current options clear authority, while superseded and earlier-generation replies stay rejected. |
| AC4 | Real same-writer deletion before options delivery, valid replacement, missing-ID and canonical-type checks, and zero-occurrence negative control. |
| AC5 | Literal Python and Qt checks for noncharacters, line boundaries, escape prefixes, NFC/NFD, NBSP and quoted delimiters. No stored-value changes. |
| AC6 | One-line heading assertions and compact layout and details geometry checks. IDs appear in the complete dialog. |
| AC7 | Literal multi-kind accessible name, verified description, keyboard route and focus restoration. |
| AC8 | Export is already disabled when a contradictory chooser opens. Existing export tests exercise write-time revalidation and data integrity. |
| AC9 | Existing filter, reference policy, lifecycle, navigation and context regressions. |
| AC10 | No new dependencies, schema, worker request shape, export format or storage path. Ruff, strict mypy and layer checks cover the changed implementation. |

Native desktop smoke, physical keyboard, screen-reader announcements and real monitor DPI remain unverified for A9.5. The full quality gate and large-project suite were outside the focused run. Independent re-audit and owner acceptance are pending. A9.4 remains the last formally accepted functional increment.


### Second-remediation verification

PowerShell with the repository's isolated Python 3.15 venv and synthetic projects. Targeted tests passed **83** in 29.79 seconds. The combined suite passed **427** in 160.63 seconds. The standalone A9.4 suites passed **75** in 35.01 seconds. Each of the three geometry scales passed **10**, with **41 deselected**. All these commands exited **0**. No Qt process abort occurred.

```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k 'visible_identities or display_escapes or options_first or zero_occurrence' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
foreach ($scale in '1','1.25','2') {
    $env:QT_SCALE_FACTOR = $scale
    .\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py -k 'width or geometry' --tb=short
}
```

The first command above records the pre-fix probe and was the only test command with exit **1**. Ruff format and lint on nine Python files, strict mypy on 204 files, all eight import contracts and whitespace checks exited **0**.

```powershell
$changedPython = @(git diff --name-only -- '*.py') + 'tests/ui/test_ui_a95_retrieval_summary.py'
.\.venv\Scripts\python.exe -I -B -m ruff format --check $changedPython
.\.venv\Scripts\python.exe -I -B -m ruff check $changedPython
.\.venv\Scripts\python.exe -I -B -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -I -B -c 'import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))' pyproject.toml
git diff --check
```


## Third independent audit and focused remediation

The third independent audit returned **REJECT** after the 427-test run. It reproduced a same-attribute visual collision between `Paz` and `Pa\u034Fz` in Segoe UI, with different quotation IDs and equal counts. It also reproduced two current-options contradictions that left a positive result export-enabled. A selected group had no members in the new read, or a selected attribute value had no occurrences and missing values were excluded. A9.4's write-time check had refused export. The audit also confirmed that code clearing erased a known invalid-reference indication and that the synthetic incompatible-type chooser omitted a checked condition when a replacement was checked.

| Finding | Third-remediation behavior and regression evidence |
|---|---|
| A95-03 | Complete details and the accessible description append every original code point to each text alternative in order. The ordinary heading and tooltip use the existing readable form. The real worker assigns `Paz` and `Pa\u034Fz` to different documents. Tests assert exact stored values from the options read, distinct fixture quotation IDs, and the literal sequences `[U+0050 U+0061 U+007A]` and `[U+0050 U+0061 U+034F U+007A]`. A real details widget reports each witness in `toPlainText()` and brings the matching cursor into its viewport. Other tests cover NFC/NFD, Cyrillic, selectors, noncharacters, literal escapes, long values, multiple alternatives and literal `Sin valor` alongside the missing condition. |
| A95-10 | The options snapshot can prove impossibility from the union of selected groups being empty or from a selected attribute having no matching alternative. Attribute counts must account for every document, and an allowed missing value with positive count defeats the proof. A positive panel contradicted by current options loses its rows, counts and export snapshot before the chooser opens and shows `Citas no disponibles`. The valid filter stays applied. Cancel submits no retrieval. Reapplying the same filter can fetch a legitimate empty result. Real same-writer tests cover both contradictions and alternatives that can still match. They also deliver a superseded reply, and exercise project replacement, failed reads and an already-empty result. A synthetic incomplete inventory cannot prove emptiness. |
| Known invalid reference with no code | Failure is tied to the applied criteria when a current worker refusal or options reply identifies an invalid filter reference. Selecting or clearing a code cannot erase it. A corrected selection recovers verified no-code labels and fresh rows when a code is selected. The filter's session reset clears the failure. |
| Synthetic incompatible type | Attribute types are immutable through normal application commands. With contradictory synthetic options, the chooser retains the checked obsolete condition and shows an instruction if a new alternative is also checked. Apply is disabled until one side is unchecked. Dialog acceptance and criteria construction enforce the same rule. |
| A95-04 | The identical-text tooltip owner limitation remains nonblocking. Stale summary text is still retired promptly. |

The typed renderings remain one-to-one over their validated canonical domains. Dates reorder fixed-width fields, numbers replace the only permitted decimal separator, and booleans have distinct labels. Missing is a separate choice. The exact witness establishes identity on the tested Qt surfaces. It does not establish universal rendering fidelity across fonts.

Pre-fix probes returned **5 failed, 5 passed, 26 deselected**, exit **1**. All confirmed failures were reproduced. The initial post-fix targeted run returned **90 passed, 1 failed**, exit **1**, on an offscreen pixel capture. The test now brings the exact criterion into its viewport before capturing. A later expanded run returned **96 passed, 2 failed**, exit **1**, because the correction assertions expected direct-only results with subcodes still enabled. The recovery test now explicitly sets direct-only before checking its two quotation IDs. Ruff initially flagged the deliberately confusable Cyrillic source literal with exit **1**. The fixture now spells the character by code point.

### Third-remediation traceability

| Criteria | Verification |
|---|---|
| AC1, AC5 | Literal exact witness checks across headings, accessible descriptions and Qt details. Stable IDs still distinguish names. Real worker selections prove independent quotation identity. |
| AC2, AC4 | The membership and count oracle remains in the combined suite. Positive, zero-occurrence, alternative, missing and incomplete-inventory cases exercise the new proof. |
| AC3, AC8 | Contradictory options retire rows and export eligibility before Cancel. Superseded and cross-project replies are rejected. Existing A9.4 write-time revalidation and data-integrity coverage is retained. |
| AC6, AC7 | Compact and details tests cover sizing, keyboard access and visible witnesses. Criterion count names remain exact. Native accessibility announcements remain unverified. |
| AC9, AC10 | Reference policy, chooser, context, navigation, imports and strict typing remain covered. |

A9.4 remains the last formally accepted functional increment. Independent re-audit is pending. Native Windows smoke, real monitor DPI, physical keyboard, Narrator/NVDA and the unrestricted full gate remain outside this run.


### Third-remediation verification

The final targeted suite passed **98 tests** in 43.13 seconds. The final combined suite passed **442 tests** in 166.29 seconds. The standalone A9.4 export suites passed **75 tests** in 34.43 seconds. Each exited **0**. No Qt process abort occurred. All tests used synthetic projects and the established Qt offscreen platform.

```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k 'exact_identity or retire_positive or refuses_incompatible or cannot_resurrect' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
```

The first command captures the pre-fix failures. Final Ruff format and lint on ten Python files, strict mypy on 204 files, import-linter with eight contracts kept, and the whitespace check each exited **0**.

```powershell
$changedPython = @(git diff --name-only -- '*.py') + 'tests/ui/test_ui_a95_retrieval_summary.py'
.\.venv\Scripts\python.exe -I -B -m ruff format --check $changedPython
.\.venv\Scripts\python.exe -I -B -m ruff check $changedPython
.\.venv\Scripts\python.exe -I -B -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -I -B -c 'import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))' pyproject.toml
git diff --check
```


## Fourth independent audit and focused remediation

The fourth independent audit returned **REJECT** with one confirmed blocker, A95-10. The auditor confirmed the previous Unicode identity fixes, deleted-reference invalidation, no-code failure handling, incompatible-attribute chooser handling and the core A9.4 export safeguards.

The audited project had 16 documents, a selected group containing one document and a selected code with no codings. The ready panel and export snapshot showed zero quotations and *Documentos en el filtro: 1 de 16*. A real worker membership change removed the group's last member. Current options proved zero scope, yet the old count and export eligibility survived the chooser and Cancel. Applying the same filter asked for no retrieval. An independently fresh retrieval reported zero documents and zero quotations.

The `_retrieval_options_loaded` guard gated the authoritative proof on `_coded`. Quotation rows can be absent when documents still pass the filter. The guard now also checks for a positive `ShownRetrieval.counts.documents_in_scope`. Either positive displayed signal must still be contradicted by the existing `rules_out_documents()` proof. The old row guard remains for refreshes that leave rows visible after dropping the snapshot. The existing unavailable path clears the old rows, counts and snapshot before opening the chooser. The criteria remain valid, Cancel submits nothing, and reapplying the same criteria retrieves the new empty scope.

The regression creates 16 synthetic documents and uses the real worker `SetGroupMembers` and `SetDocumentAttributes` commands in separate cases. Both start with zero quotations and scope 1. They verify snapshot identity on a compatible options refresh, invalidation inside the chooser, no resurrection after Cancel, and explicit recovery to scope 0. Another compatible read preserves that fresh zero-scope snapshot and submits no retrieval. The existing suites cover positive quotation rows, group and attribute OR alternatives, missing values, failed and superseded options, previous projects, valid and invalid no-code states, and A9.4 write-time stale-export refusal.

The fourth audit observed one focused run with 97 passes and one viewport-image assertion failure, alongside passing exact Qt text checks and a passing 442-test combined run. The whole-viewport image comparison depended on offscreen paint state and font without a rendering control. The specific cause of the intermittent equal samples was not established. The test now checks exact independently expected escaped text and stable IDs in the actual Qt document, the accessible description, distinct worker-selected quotation IDs, and a cursor brought to the exact text inside the viewport. It no longer asserts whole-viewport pixel inequality. Unicode presentation and the exact value-witness checks are unchanged.

A95-04 remains a nonblocking tooltip ownership limitation for identical popup text. Independent re-audit is pending. A9.4 remains the latest formally accepted functional increment.

### Fourth-remediation verification

The first pre-fix attempt exited **1** with two fixture timeouts because the reused open helper expected three documents. After correcting setup, both regressions reached the chooser and failed at `ready` versus `unavailable`. That run exited **1** with **2 failed, 43 deselected**. The post-fix targeted run exited **0** with **15 passed, 30 deselected**. Ruff format and lint on ten Python files, strict mypy on 204 files and all eight import contracts exited **0**.


The established focused suite passed **100 tests** in 48.30 seconds. The standalone A9.4 app and UI export suite passed **75 tests** in 36.21 seconds. Both exited **0**.

```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k authoritative_zero_scope --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k 'authoritative or previous or late_options or cannot_resurrect or empty_retrieval or visible_identities' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
```

The first pytest command ran twice before production changes. Its first run timed out during fixture setup. Its second reproduced the intended assertion failures. The static checks used these commands:

```powershell
.\.venv\Scripts\python.exe -I -B -m ruff format src/aspicioqda/ui/main_window.py tests/ui/test_ui_a95_retrieval_summary.py
$changedPython = @(git diff --name-only -- '*.py') + 'tests/ui/test_ui_a95_retrieval_summary.py'
.\.venv\Scripts\python.exe -I -B -m ruff format --check $changedPython
.\.venv\Scripts\python.exe -I -B -m ruff check $changedPython
.\.venv\Scripts\python.exe -I -B -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -I -B -c 'import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))' pyproject.toml
git diff --check
```

The combined suite passed **444 tests** in 189.27 seconds with exit **0**. The final whitespace check exited **0**. No Qt process abort occurred. Native desktop and screen-reader checks, large-project tests and the full quality gate were outside this run.


## Fifth independent audit and focused remediation

The fifth independent audit returned **REJECT**. It independently verified the fourth-remediation fix for a displayed zero-quotation snapshot with positive document scope. The remaining counterexample reversed reply delivery while preserving real worker execution order. The newest of overlapping pre-mutation retrievals found one in-scope document for an uncoded code. The worker then removed the group's last member and read options showing zero members. Delivering the old retrieval first lets the options invalidate the displayed snapshot. Delivering the authoritative options first had left the older read pending. After Cancel, that read's success still passed the retrieval sequence check and re-enabled export with the old scope. Ordinary FIFO reply delivery did not reproduce that counterexample.

The window now captures the panel's retrieval sequence when it queues the options request. The worker executes those submissions serially. An accepted options reply that proves zero scope can therefore supersede a still-current pending retrieval with that sequence, even when there are no displayed rows or snapshot. The existing clear path advances the sequence and moves the result to unavailable while keeping the valid criteria and options. Old successes and errors are discarded on delivery. Cancel queues no retrieval. An earlier still-pending read may be superseded even if it would also have returned zero, since its outcome has not been applied. A compatible options reply carries no such proof and does not supersede it.

A read queued after those options keeps its own sequence. If its refresh retained old rows, the zero-scope reply clears those rows and counts while leaving the later read pending. If the later result is already applied, the earlier options cannot use zero scope to retire that newer result. The existing options sequence and project generation still gate the options reply. No worker cancellation, query or export-contract change was needed.

Seven real-worker tests cover the old-first and options-first delivery orders, overlapping successes, a worker-produced error after an injected pre-mutation failure, compatible options during an earlier pending read, and zero-scope options queued before a later read. They check scope counts, request IDs, sequence changes, state and export eligibility before and after Cancel and an explicit retry. The retained-row tests also check a later positive result delivered before the earlier options after membership is restored. The prior reference policy, synchronization, and combined tests cover missing or viable alternatives, failed and superseded options, project changes, known-invalid no-code states, and A9.4 write-time checks.

The original five-case pre-fix probe exited **1** with **2 failed, 3 passed, 45 deselected**. The old-first case and compatible/later-read controls passed. The options-first success and error cases failed inside the chooser because the panel stayed pending. The final focused delivery-order probe exited **0** with **7 passed, 45 deselected**. Ruff format and lint, strict mypy on 204 files and all eight import contracts exited **0**.

Independent re-audit is pending. The A95-04 identical-text tooltip limitation remains nonblocking. A9.4 is still the latest formally accepted functional increment.


### Fifth-remediation verification commands

```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k 'supersede_pending_pre_mutation or preserve_pending_retrieval' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k 'supersede_pending_pre_mutation or preserve_pending_retrieval or later_read_with_retained_rows' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -m ruff format src/aspicioqda/ui/main_window.py tests/ui/test_ui_a95_retrieval_summary.py
$changedPython = @(git diff --name-only -- '*.py') + 'tests/ui/test_ui_a95_retrieval_summary.py'
.\.venv\Scripts\python.exe -I -B -m ruff format --check $changedPython
.\.venv\Scripts\python.exe -I -B -m ruff check $changedPython
.\.venv\Scripts\python.exe -I -B -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -I -B -c 'import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))' pyproject.toml
git diff --check
```

The first pytest command is the pre-fix probe. The standalone A9.4 suite passed **75 tests** in 34.62 seconds with exit **0**.

The focused A9.5 and A9.2 suites passed **154 tests** in 78.28 seconds. The combined focused suite passed **451 tests** in 174.73 seconds. Both exited **0**. The final whitespace check exited **0**. No Qt process abort occurred. Native desktop and screen-reader checks, large-project tests and the unrestricted full quality gate were outside this run.

## Sixth independent audit and focused remediation

The sixth independent audit returned **REJECT**. It confirmed that stale pending successes and errors are now discarded, then reproduced two failures involving data retained during a refresh. In the first case an uncoded selection kept its old scope of 2 of 3 documents after later options proved zero scope. In the second case earlier zero-member options erased two legitimate quotation rows and their scope of 2 of 3, which came from a retrieval executed after membership was restored. Both probes used real worker replies with controlled callback delivery.

### Provenance invariants established before implementation

1. The displayed rows and counts belong to the last successful retrieval installed in the panel. Record its retrieval sequence and, for filtered results, its document scope from the worker result. A same-selection refresh can keep this record and the display while retiring the A9.4 export snapshot.
2. Track the outstanding current retrieval separately. Submission replaces that pending identity. Success installs the display provenance and consumes the pending identity. Failure or a normal clear removes both. A clear prompted by options may retire the display while preserving a later pending read.
3. The options request captures the retrieval sequence at submission. The GUI submits to one worker queue, which executes requests serially in FIFO order. A retrieval sequence at or below that cutoff precedes the options read. A higher sequence follows it. The options sequence and project generation govern acceptance of the options callback. Callback delivery order does not establish the execution order.
4. Within a project generation, selecting another code, toggling subcodes, applying or clearing criteria, or beginning metadata reconciliation retires the current display and invalidates earlier retrievals. Project close and open reset the window's retrieval provenance. Retrieval callbacks still require the current generation, sequence, code, subcode toggle and criteria.
5. Accepted proof is assessed separately against the display and the pending read. Zero scope contradicts positive displayed document scope even when there are no quotation rows. A covered pending read is superseded. Earlier options cannot retire a newer result or supersede a later read. The selected criteria and A9.4 export rules continue to apply.

### Correction and held-reply regressions

The sixth-audit code retired `_retrieval_shown` on refresh, then used that snapshot, the current retrieval sequence and the presence of rows to decide whether options contradicted the retained result. This lost the producer sequence and the scope of a retained count. The fifth-round test for a positive result delivered before old options covered the ready panel. The sixth audit exposed the next refresh, when the same result was still visible and its snapshot had been retired.

In `main_window.py:726`, the frozen `_RetrievalDisplay` records the producer sequence and filtered document scope. Both successful loaders install it and finish the pending read. `_reload_coded` (line 1953) starts a new pending sequence without changing the retained display provenance. `_clear_coded` (line 1999) clears the rows, count text, tooltip, accessible name and snapshot together with the display marker. It advances the sequence and drops the pending marker unless the options clear preserves a later read. `_reset_retrieval_filter` (line 2123) resets both markers. The project generation and the existing retrieval callback checks remain in force.

`_request_retrieval_options` (line 2316) uses the existing retrieval sequence as a FIFO cutoff. `_check_retrieval_against_options` (line 2350) compares the two retrieval identities to that cutoff independently. It uses worker-reported positive document scope and the existing catalog proof to retire old display data. Invalid references use the same ordering for display and pending invalidation, and the established invalid-filter state still applies without a code. With a later pending read, clearing contradicted display data leaves the panel pending. With a covered pending read or a contradicted display and no later read, zero-scope proof leaves the panel unavailable; Cancel leaves applied criteria in place and submits no retrieval.

| Regression | Before the correction | After the correction |
|---|---|---|
| A, retained count without rows (`test_ui_a95_retrieval_summary.py:904`) | Count still showed 2 of 3 after zero-scope options and Cancel, while the later read was held. | Count text and accessible information are cleared immediately. The later read completes with a fresh ready 0 of 3 snapshot and the valid empty-scope filter still applied. Cancel submits no retrieval. |
| B, later positive result retained by another refresh (`test_ui_a95_retrieval_summary.py:994`) | Earlier zero-member options removed the two independently expected quotation IDs and their count. | The two IDs and accessible 2 of 3 count survive. Export stays disabled during the refresh and the later read completes. The original options-first and later-ready cases still pass. |
| C–E, options-first success and error, old success first, overlapping mixed callbacks (`test_ui_a95_retrieval_summary.py:817`) | Existing fifth-round freshness controls passed. | The old success already shown is retired when the newer proof arrives. With options delivered first, covered successes and errors are logged as discarded in delivery order, including the reordered overlapping success and error. |

The probe used actual worker requests and synthetic projects. It asserted request-ID ordering before selectively delivering callbacks. Before the fix it exited **1** with **2 failed, 7 passed, 45 deselected** in 5.30 seconds. After it exited **0** with **9 passed, 45 deselected** in 5.24 seconds. The initial sandboxed launch exited **1** before collection because access to the Python installation outside the workspace was denied. The same command ran with escalation.

### Verification commands

```powershell
$env:ASPICIOQDA_UI_TEST_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py -k 'retire_retained_count or later_read_with_retained_rows or supersede_pending_pre_mutation or preserve_pending_retrieval' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -X faulthandler -m pytest -q tests/ui/test_ui_a95_retrieval_summary.py tests/ui/test_ui_a92b_retrieval_filter_dialog.py tests/ui/test_ui_a92c1_retrieval_filter.py tests/ui/test_ui_a92c2_retrieval_sync.py tests/ui/test_ui_a92d_reference_policy.py tests/ui/test_ui_a92e_retrieval_compact.py tests/ui/test_ui_a92f_retrieval_details.py tests/ui/test_ui_a93c2b2_live_context.py tests/ui/test_ui_coding_navigation.py tests/ui/test_ui_navigation_visibility.py tests/app/test_app_retrieval_filters.py tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py -m 'not large' --tb=short
.\.venv\Scripts\python.exe -I -B -m ruff format src/aspicioqda/ui/main_window.py tests/ui/test_ui_a95_retrieval_summary.py
.\.venv\Scripts\python.exe -I -B -m ruff format --check .
.\.venv\Scripts\python.exe -I -B -m ruff check .
.\.venv\Scripts\python.exe -I -B -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -I -B -c 'import sys; from importlinter.cli import lint_imports; sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))' pyproject.toml
git diff --check
```

The sixth-round focused A9.5 and A9.2 suites passed **156 tests** in 95.01 seconds, exit **0**. The controls cover compatible pending reads, incomplete inventories, group and attribute OR alternatives, allowed missing values, valid empty results at positive and zero document scope, failed and superseded options, earlier generations and reused IDs, valid and invalid no-code filters, explicit retry, code and toggle changes, Apply and Cancel, exact Unicode identifiers and values, and the Qt count and criteria accessibility properties.

The standalone A9.4 app and UI export suites passed **75 tests** in 41.12 seconds, exit **0**. The export predicate, modal snapshot identity check, worker transaction and write-time comparison are unchanged. Only an applied retrieval creates a snapshot. A ready empty snapshot enables the existing action, which reports that there are no quotations and offers no destination. A pending refresh or an unavailable result disables it.

Ruff formatting of the two edited Python files exited **0** and reformatted only the test file. The repository-wide Ruff format check found **276 files formatted** and Ruff lint passed, both exit **0**. Strict mypy checked **204 source files** and import-linter kept **8 contracts**, both exit **0**.

The existing combined focused suite passed **453 tests** in 215.76 seconds, exit **0**, including the two new reproductions. All pytest runs used Qt offscreen and synthetic projects. No Qt process abort occurred. `git diff --check` exited **0**. Supplementary `git diff --no-index --check -- /dev/null <file>` checks on this untracked evidence and the untracked A9.5 test file each exited **1** for the new file and emitted no whitespace diagnostics.

The initial and final Git checks found `m1/a9` at `3c5f3123aa60dac9b192d11a00ed708a3827f531`, an empty index and the existing 12 tracked modifications. The two A9.5 files are untracked. The sandboxed status also listed `.claude/settings.local.json` because Git could not read the user-level ignore file. The final status with access to that file omitted the ignored path. Its SHA-256 matched the initial value. This round edited only `main_window.py`, the A9.5 test file and this evidence. No Git publication or history operation was performed.

The provenance comparison depends on serial GUI submission to the single FIFO worker. It validates only what the options catalog can conclusively prove. Native desktop, screen-reader announcements, large-project performance and the unrestricted full gate were outside this round. The previously recorded A95-04 identical-text tooltip limitation still applies. A9.4 remains the latest formally accepted functional increment. A9.5 awaits focused independent re-audit and A9 remains open.

## Seventh independent audit

The seventh independent audit returned **ACCEPT WITH EXPLICIT LIMITATIONS** after the sixth remediation. The six earlier **REJECT** verdicts and their remediation records remain above.

The auditor independently verified retained display provenance and request ordering, including both counterexamples in [the sixth remediation's held-reply regressions](#correction-and-held-reply-regressions). Authoritative later options retire a stale positive document-scope count even when no quotation rows are retained. Earlier options preserve legitimate quotation rows and their document-scope count when a later retrieval produced them. The auditor also verified that superseded success and error replies are discarded, newer legitimate retrievals are preserved, and project generations stay isolated. The review covered Unicode identity and accessible details regressions, A9.4 export integrity and the bounded architectural scope.

The independent execution totals reported for closure were **453 combined focused tests passed**, **75 standalone A9.4 export tests passed**, and **9 repository provenance regressions passed**. Static typing, lint, formatting and all **8 import contracts** passed. The standalone and focused counts report their respective runs and overlap. The [sixth-remediation verification](#verification-commands) records the implementer's earlier runs.

## Formal owner acceptance (2026-11-25)

**The final owner decision for A9.5 is ACCEPT WITH EXPLICIT LIMITATIONS.**

The project owner gave this decision on 2026-11-25 after reviewing the seventh audit outcome and personally completing the seven checks below in AspicioQDA on native Windows with the synthetic A9.3d project. The date records the acceptance decision. The observations are the owner's report from the manual walkthrough.

### Owner-executed native Windows checks

| Check | Owner-confirmed result | Owner observations |
|---|---|---|
| M01 — Single-group filter identification | **PASS** | Created `Norte` with two synthetic documents and applied the group filter. Observed 12 of 15 quotations and 2 of 4 documents in scope. The tooltip showed `Filtro de citas activo: 1 grupo` and identified `Norte`. |
| M02 — Combined filter criteria | **PASS** | Applied document `Entrevista A (texto Unicode sintetico)`, group `Norte` and text attribute `Sector` = `Educación`. Observed 11 of 15 quotations, 11 codings and 1 of 4 documents in scope. The compact summary was present, the tooltip identified all three criteria, and full details provided stable IDs and the exact Unicode code-point witness for `Educación`, including U+00F3. The details stated that the criteria combine conjunctively. |
| M03 — Keyboard navigation and retrieval details | **PASS** | Used keyboard controls to open and navigate the retrieval details and confirmed operation with Tab and Escape. Focus returned to the original quotation-list control. The owner reported these operations without a keystroke log. |
| M04 — Filter-dialog cancellation | **PASS** | Temporarily selected `Salud` in place of `Educación` and cancelled. The original applied criteria, including `Educación`, remained in effect, along with 11 of 15 quotations and 1 of 4 documents in scope. |
| M05 — Valid retrieval without matching quotations | **PASS** | Tested a recovery with no matching quotations, then created and filtered by the empty group `Vacío A95`. Observed 0 of 15 quotations, 0 codings and 0 of 4 documents in scope, with the normal `Ninguna cita cumple el filtro` message. The tooltip identified the group. The full retrieval-details dialog identified it and showed the exact scope, `0 de 4`. The compact zero-quotation panel showed the message without that scope count. |
| M06 — Project closure and filter isolation | **PASS** | Closed and reopened the synthetic project. The session-only filter cleared and the unfiltered 15 quotations and 15 codings returned. `Norte` and `Vacío A95` persisted as project data. |
| M07 — Native display and accessibility | **PASS** | Resized the window and checked a compact heading with abbreviated text. The owner confirmed that the full tooltip contained all three applied criteria and that retrieval details remained legible and accessible, with names, stable IDs and Unicode witnesses. The counts remained 11 of 15 quotations and 1 of 4 documents in scope. The owner enabled Windows Narrator and confirmed that it read all necessary information correctly during this check. |

### Accepted limitations and verification gaps

1. **A95-04.** A visible Qt tooltip belonging to another widget can be transiently affected if its text is byte-identical to the previous summary tooltip. Prior independent audits classified this as nonblocking.
2. **Assistive technology.** The owner's native Windows Narrator check passed for the A9.5 retrieval details. NVDA and broader assistive-technology combinations remain unverified.
3. **Display configurations.** The owner checked native Windows resizing and legibility. Real-monitor mixed-DPI and multi-monitor placement remain unverified.
4. **Large-project performance.** Independent verification remains outstanding for A9.5.
5. **Unrestricted quality gate.** The A9.5 acceptance sequence did not execute the unrestricted full quality gate.
6. **Provenance ordering.** The proof relies on the existing single GUI submitter and single FIFO worker. Future architectural changes introducing concurrent execution require revisiting the proof.

The pre-existing limitations remain documented in their original contexts. A94-05 concerns wording that may linger after a stale-result refusal and refresh. A95-09 records the legacy chooser tooltip's handling of markup-like names as separate nonblocking debt. [A9.4 evidence, section K.3](../a9-4/A94_EVIDENCE.md#k3-residual-limitation-of-a94-05-accepted-nonblocking) · [First audit and remediation](#first-independent-audit-and-remediation)

### Acceptance scope and repository state

This decision covers A9.5's named retrieval-filter summary, complete and accessible criterion details, and the associated retrieval-display provenance and synchronization safeguards reviewed in the seventh audit. **A9 as a whole remains open.**

The accepted A9.5 implementation, tests and documentation are uncommitted. The committed HEAD remains `3c5f3123aa60dac9b192d11a00ed708a3827f531`, which predates A9.5. A local commit requires separate owner authorization after documentation review.
