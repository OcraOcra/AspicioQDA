# A7 closeout (Stage A7.5): integrated validation of document groups and typed attributes

Status of this document: evidence and handoff for the end of A7. It adds no product feature and changes no production
code: the A7.5 commit contains tests, synthetic tools and evidence only. Behaviour is specified in UX_WORKFLOWS,
ARCHITECTURE section 3 and DATA_MODEL; the per-increment evidence is in `docs/evidence/a7-2c`, `a7-3` and `a7-4`.

**Conclusion: A7 core complete, with documented requirement gaps.** Migration to schema v2, document groups and
memberships, and typed attribute definitions and values are implemented, tested end to end and verified natively. The
accepted UX statement that the **Documentos** navigator offers group and attribute filters is **not implemented**, and
retrieval filtered by document, group or attribute (A9) is deferred by scope. A7 is therefore not claimed complete in the
sense of every A7-related sentence of the accepted documents (section 2, C and D), and A9 is not started beyond retrieval
by code.

## 1. Baseline and the A7 commits

Verified before any change: branch `m1/a7`, HEAD `70814e4c7eb78276990f79d698ad0d47bfa4597f`, clean tree; the full gate
(`.venv\Scripts\python.exe -I tools\check.py`): 1932 passed, 2 environmental skips, 46 large passed, 8 import contracts
kept.

| Increment | Commit | Evidence |
|---|---|---|
| A7.1 version-aware integrity | `c1cc7ab` | tests only |
| A7.2a migration test infrastructure | `8cedbc9` | tests and tools |
| A7.2b schema v2 and canonical values | `1b77b9d` | DATA_MODEL section 2.3 |
| A7.2c consent-based migration | `c148f6c` | `docs/evidence/a7-2c/` |
| A7.3 groups and memberships | `d97db92` | `docs/evidence/a7-3/` |
| A7.4 typed attributes | `70814e4` | `docs/evidence/a7-4/` |
| A7.5 integration and closeout | this commit | `docs/evidence/a7-5/` |

Files added by A7.5 (no existing file is modified):

- tests: `tests/app/test_a7_integration.py` (29), `tests/ui/test_ui_a7_integration.py` (11),
  `tests/ui/test_ui_a7_geometry.py` (8), `tests/ui/test_ui_a7_large.py` (8, large group);
- tools: `tools/a7_benchmark.py`, `tools/gui_smoke_a7.py`, `tools/gui_geometry_probe.py`;
- evidence: this file, `a7-integrated-benchmark.json`, `gui-smoke-a7.json`, `gui-geometry-probe-run1.json`,
  `gui-geometry-probe-run2.json`, `a7-5-production-faults.json`, `screenshots/`.

## 2. Requirements to evidence matrix

Status words: **Implemented and tested**; **Implemented, insufficiently verified** (works, but a stated condition is not
covered by an automated or recorded check); **Partially implemented**; **Deferred** (an approved scope decision puts it in
a later stage); **Not implemented**. "Database can represent it" is never enough for the first word.

Sources: `MVP_SCOPE.md` (A7 row, section 4.2, section 6), `UX_WORKFLOWS.md` (sections 1, 3, 5), `ROADMAP.md` (M3),
`DATA_MODEL.md` (sections 2.3, 4, 5, 6) and `ARCHITECTURE.md` (section 3).

### A. Document groups and membership management

| Requirement (source) | Status | Evidence |
|---|---|---|
| Flat named groups of documents; a document in zero, one or several groups (MVP A7; FR-GRP-004 raised) | Implemented and tested | `tests/app/test_app_groups.py`, `tests/storage/test_repo_groups.py`, `tests/ui/test_ui_groups.py` (A7.3); integrated: `tests/app/test_a7_integration.py`, `tests/ui/test_ui_a7_integration.py` |
| Create, rename, edit description, delete (delete removes only memberships; confirmation reports the count) (DATA_MODEL section 4: "Delete group / attribute") | Implemented and tested | same; the cascade is verified inside the transaction; documents, revisions, quotations and codings compared with an independent SQL snapshot after every step (A7.5) |
| Set members (add and remove), list groups and members, open a member's document | Implemented and tested | A7.3 tests; A7.5 workflow; native smoke A7.3 and A7.5 |
| Name policy (1-128 code points, not whitespace-only, exact, unique; application rule, not a CHECK) | Implemented and tested | `domain/groups.py`, A7.3 app tests (NFC and NFD distinct) |
| Backup classification: none for create and add-only; verified backup for removal, rename, description change, delete, mixed | Implemented and tested | A7.3 tests; A7.5 `classified()` workflow checks and failed-backup tests in the integrated, migrated state |
| Stale views refused, atomic commands, rollback after injected faults, strict latest-request-wins in the window | Implemented and tested | A7.3 tests; A7.5 integrated stale, fault and concurrency tests |
| Group membership as a filter of the **document navigator** (UX section 1) | **Not implemented** (see C) | |

### B. Typed attribute definitions and values

| Requirement (source) | Status | Evidence |
|---|---|---|
| Project-level definitions with four types (text, number, date, boolean); create, rename, describe, delete (MVP A7; J1 step 2) | Implemented and tested | `tests/app/test_app_attributes.py`, `tests/storage/test_repo_attributes.py`, `tests/ui/test_ui_attributes.py` (A7.4); A7.5 workflow |
| The type is immutable, also while no value exists | Implemented and tested | A7.4 repository and app tests (the database alone would allow the change with no values) |
| At most one value per document and attribute; a missing value is the absence of a row, never `""` or `false` | Implemented and tested | A7.4; A7.5 fidelity tests through the real dialog, storage, display and reopening |
| Canonical values from the single validator (text 1-1000, exact decimal at most 28 digits, real dates 0001-9999, true/false); invalid input never partially written ("attribute validation", ROADMAP M3) | Implemented and tested | `domain/attribute_values.py` and `test_schema_v2.py` (agreement with the SQL CHECK on about 100,000 inputs), A7.4 and A7.5 tests |
| Several values saved in one transaction; clear with an explicit **Sin valor**; overwrite and clear take a verified backup | Implemented and tested | A7.4 and A7.5 |
| Locale display of numbers and dates (UX section 5: "dates, numbers and sorting follow the active locale") | Partially implemented | Display: decimal comma and dd/mm/aaaa in the lists, calendar editor for dates. Input: a decimal comma is a confirmed conversion; thousands separators, partial dates and other date formats are not accepted (documented limitation, not a defect) |
| Qt-sensitive text (no-break space, CRLF, U+2028/9, U+FFFC) | Implemented and tested, with a product limitation | A7.4 and A7.5: never rewritten; shown read-only and cannot be edited, only kept or cleared; typing or pasting those characters is refused |
| Edit values of many documents at once; filters by attribute | Not implemented | See C and D |

### C. Document navigator group and attribute filtering

| Requirement (source) | Status | Evidence |
|---|---|---|
| "**Documentos** (list with groups and attribute filters)" (UX_WORKFLOWS section 1, left navigator) | **Not implemented** | The **Documentos** list has no filter control. Groups and attributes are administered in their own panels (a group's members are listed; a document's attributes are listed). Nothing narrows the document list by group membership or attribute value. This is the one A7-related statement of the accepted UX that the code does not satisfy. It is not a database limitation: the memberships and values are stored and indexed; the missing piece is a query and a UI. |

### D. A9 retrieval filters by document, group and attribute

| Requirement (source) | Status | Evidence |
|---|---|---|
| Retrieval by code with or without subcodes (MVP A9, code part) | Implemented and tested (Stage 6b) | `tests/app/test_app_retrieval.py`, `test_ui_retrieval.py` |
| Retrieval filtered by document, document group or attribute (MVP A9; J1 step 5 "filtered by sector"; "Retrieval: results equal an independent SQL oracle for random filter combinations", MVP section 4.2) | **Not implemented** (deferred to A9 by scope) | The A7 data and indexes (`document_group_member_by_document`, `document_attribute_value_by_attribute`) exist; no query or UI uses them for retrieval |

### E. Future case management and comparative retrieval

| Requirement (source) | Status | Evidence |
|---|---|---|
| Basic comparative retrieval per group or attribute value (MVP A11; J2 step 3) | Deferred (A11) | |
| Cases as entities; code x document-group count table (MVP Tier D and Tier B) | Deferred | DATA_MODEL section 7 records the provision |

### F. Related requirements A7 touches but does not own

| Requirement (source) | Status | Evidence |
|---|---|---|
| v1 to v2 migration: explicit consent, verified backup first, exact schema check, post-commit full check, no data change (TR-MIG, ADR-004) | Implemented and tested | A7.2a-c; A7.5 end-to-end on a genuine v1 project with Unicode content (declined, accepted, backup, preserved records) and the production fault scenarios |
| Delete-document command that removes memberships and values first (DATA_MODEL section 4) | Not implemented (no delete-document command exists at all; pre-existing) | ARCHITECTURE section 3 records the requirement; the `RESTRICT` references make a bare delete impossible |
| Backup restore and crash-recovery UI | Not implemented (pre-existing release blocker) | DATA_MODEL section 5; handoff |
| REFI-QDA export of groups and attributes (MVP A12 text subset exports sets "when code groups exist"; variables on import, M7) | Deferred | |
| Journeys J1-J3 completed through the GUI (MVP A15) | Not complete: J1 steps 5-6 and J2 steps 3-5 need A9, A11, A8, A12 | The A7 steps (J1 step 2, J2 step 1) are covered |
| Accessibility (UX section 6) | Not certified | Scripted smoke tests only; no manual or screen-reader review |

## 3. End-to-end research workflow (v1 to v2)

Synthetic data only. Every expectation is independent of the application's DTOs: the research records are read from the v1
file with a plain read-only `sqlite3` connection (tables `author`, `project_info`, `document`, `source_revision`,
`quotation`, `code`, `coding`, in full, in rowid order) and compared after every step; the source bytes and canonical
texts were also written by hand in the test (a CRLF file, a file with a BOM, an NFD text, a text with a ZWJ sequence and
flags), the quotation ranges were chosen by hand (including one ending inside an e + U+0301 cluster) and the groups and
attributes are checked against a model kept by the test.

| Step | App level (`tests/app/test_a7_integration.py`) | Through the window (`tests/ui/test_ui_a7_integration.py`) | Native Windows (`tools/gui_smoke_a7.py`) |
|---|---|---|---|
| 1-4 genuine v1 project with Unicode documents, codes, quotations, codings; baseline snapshot | yes (production creation code with version 1 named) | same builder | same |
| 5-6 open through the consent workflow; **decline** changes nothing | file digest and backup folder unchanged; ordinary open refused (`MIGRATION_REQUIRED`); assessment read-only | consent answered "no": banner, no project, file digest and backups unchanged | the real consent dialog, **No migrar** pressed; file digest unchanged |
| 7-8 accept on a fresh copy; protective backup; full v2 integrity | backup recorded, its digest equals the manifest, the backup file is v1 and equals the baseline; `check_full` clean and complete | schema v2, backup named in the banner | same |
| 9 reopen | yes | yes | yes |
| 10-12 flat groups, a document in several groups, attributes of all four types | yes | yes | yes |
| 13 assign, overwrite, clear values | yes (add-only: no backup; overwrite, clear, mixed: verified backup) | yes | yes |
| 14 rename a group and an attribute | yes (backup) | yes | (renames covered by the A7.3/A7.4 native smoke tests) |
| 15 remove a membership | yes (backup) | yes, confirmation first | cancelled once, confirmed once |
| 16 delete a group and an attribute after confirmation | counts from the expected views equal the model | confirmation states "1 valor de documentos" | cancelled once, confirmed once |
| 17 reopen, verify survivors | model equals SQL, preserved tables equal the baseline, `check_full` clean | same, plus the panel shows the surviving values | SQL oracle: groups, attributes, preserved records equal the v1 baseline |

Result: in every run the preserved tables were identical to the v1 snapshot after **every** A7 step (migration, group and
attribute creation, membership changes, value assignment, overwrite, clear, rename, removal, deletion); the quotation
ranges, snapshots, source bytes, revisions and coding relations never changed. Navigation to an existing coded
quotation in the migrated project shows the document and puts the cursor at the stored start (checked in the window test
and natively).

## 4. Backups, atomicity and integrity in the integrated state

`tests/app/test_a7_integration.py` runs every destructive command from the **migrated** project with groups, memberships,
attributes and values present: group edit, membership removal, mixed membership change, group deletion, attribute
rename, value overwrite, value clear, attribute deletion (eight commands), and checks the preserved tables, the model and
`check_full` (clean and complete) afterwards:

- failed backup creation (`create_verified_backup` raising "no space"): every one of the eight is refused with
  `pre_change_backup` and **nothing changes**; creating and add-only commands still work with backups impossible;
- an injected fault on the statement of each command's write transaction (after earlier writes of the same command for
  the mixed membership change): every one rolls back completely;
- stale expected views (someone else changed the same group, attribute and values): every one is refused with
  `REFERENCE_NOT_FOUND` before any backup file appears;
- the backup classification matches the accepted contract: none for create and additions to empty fields; a verified
  backup (verification "storage" or "application") recorded before every destructive command;
- full integrity clean after each destructive operation and after closing and reopening.

No backup pruning or retention change was made (no production code changed).

## 5. Unicode and canonical-value fidelity

Checked across storage, application, the real value dialog (run without showing it), display and reopening
(`tests/ui/test_ui_a7_integration.py`, plus the A7.4 suites):

- a boolean *false* is stored as a row and shown as *No*; no value has no row and is shown as *(sin valor)*; both survive
  closing and reopening;
- empty text is never saved (Guardar is disabled); whitespace-only text (`"   "`) is stored exactly;
- NFC and NFD values are stored as different texts (different lengths) and keep their form;
- a 28-digit decimal (`12345678901234567890.12345678`) is displayed with a decimal comma, stays exactly as stored when
  another attribute is saved, and is never rounded; a decimal comma typed by the person is converted to the canonical text
  and needs a second **Guardar** (the first one only rewrites the field and shows the banner);
- invalid dates (`2026-02-30`) and decimals (`1.50`, `1e3`) never cause a partial write: the valid text sent in the same
  batch is not written either;
- a text containing a no-break space, CRLF, U+2028, U+2029, U+FFFC and a zero-width space is stored exactly (through the
  window's own request); the dialog shows it **read-only**, and saving another attribute leaves that value byte for byte
  unchanged. **Product limitation, not full editing support:** such a text cannot be edited in the dialog (only kept or
  cleared with **Sin valor**), and typing or pasting those characters into a text editor is refused with a message.

## 6. GUI geometry, navigation and concurrency

**The A7.4 correction (long busy message for a read widened the window) stays effective**:
`test_no_read_request_has_a_longer_busy_message_than_the_longest_one_that_existed_before_a7` checks every `Load*`
request's busy text (or the default) against the longest pre-A7 read message by rendered width.

`tests/ui/test_ui_a7_geometry.py` (offscreen, a 1000-paragraph document with the code's quotations plus 100 more, three
groups, eight attributes with values on both documents): at 1100 x 520 and 1280 x 720, with the two reads of a document
selection **held pending** and then delivered one by one, the window width and the text viewport width never change (pending
or after any reply) and the late quotation (0.5 and 0.999 of the document) is visible with its exact UTF-16 position;
dragging the attribute panel's splitter (collapse, expand, restore, extremes) changes neither width and the target stays
visible after navigating again; a burst of document selections, three project close and reopen cycles with reads in
flight, ends consistent (the settled panel belongs to the selected document, the viewport equals the window minus the
same chrome).

`tests/ui/test_ui_a7_large.py` (large group, a private copy of the pinned large project: 5,000 quotations on the 1.9 M code
point document, ten groups, thirty attributes with values on all three documents, window created at 1100 x 520 and at
1280 x 720): the Stage 6a cross-document navigation (visible, exact, **painted** with the emphasis colour) at 0.75 and
0.999 under the final A7 interface; a pending attribute read beside the 1.9 M code point document load changes no
geometry and the quotation list stays complete (5,000); rapid navigation over the three large documents settles on the
last selection with the matching attribute panel and unchanged geometry.

Combined group and attribute panels (`tests/ui/test_ui_a7_integration.py`): document A to B to A and group A to B to A
selections with the repeated same-key refreshes and **every reply delivered in the worst order** (newest first, then each
obsolete one): after each delivery the panels show either the initial or the final state, never the value of a document
that was left, and the obsolete replies are recorded as discarded; an old error arriving after a newer success changes
neither panel nor the banner; closing the project with group and attribute reads pending leaves both panels empty and the
lock free; closing the window while a value change runs lets it finish (the value is stored) with a group read queued
behind it, the worker finished and the lock released; during a migration no group or attribute action can start and the
panels load afterwards.

The Stage 6a navigation tests were also repeated under the final UI (section 11).

## 7. Large-project performance (measurements only; no thresholds)

`tools/a7_benchmark.py`: five runs, each on a fresh copy of a **genuine v1** large project (11.50 MiB: documents of about
1.9 M and 1.0 M code points, 5,404 quotations) plus 300 small documents, 40 groups of 60 members (2,400 memberships), 20
attributes and 5,980 values. Python 3.15.2, Windows 11. Milliseconds, medians with the minimum and maximum. Database and
GUI timings are separate; a command that takes a verified backup includes it. Raw runs: `a7-integrated-benchmark.json`.

| Database / application (no Qt) | Median | Min | Max |
|---|---|---|---|
| migrate the genuine v1 project and open it (verified backup, source check, step, full v2 check, protective backup) | 19,163 | 16,546 | 20,605 |
| reopen the migrated v2 project (includes its protective backup) | 177 | 143 | 201 |
| list 40 groups with their 2,400 members, first call / repeated | 24.2 / 15.4 | 16.4 / 14.3 | 33.9 / 29.0 |
| the members of one group | 0.28 | 0.21 | 0.38 |
| list the 20 attribute definitions with counts | 1.4 | 1.2 | 2.2 |
| read one document's 20 attributes | 1.6 | 1.3 | 2.9 |
| add-only batch of 20 values to one document (no backup) | 17.1 | 13.7 | 394.6 |
| clear 20 values of one document (backup first) | 6,297 | 6,009 | 6,722 |
| rename a group / rename an attribute (backup first) | 6,423 / 6,309 | 5,564 / 5,464 | 7,289 / 7,037 |
| delete a group of 60 members (backup first) | 6,487 | 5,406 | 8,020 |

| GUI (native Windows platform, real window and worker) | Median | Min | Max |
|---|---|---|---|
| open the project until idle with the group and attribute panels filled (includes the protective backup) | 6,221 | 6,016 | 9,506 |
| show the short / single-paragraph / 1.9 M code point document until displayed and idle, each with its attribute read | 75 / 753 / 1,450 | 63 / 691 / 1,296 | 127 / 1,241 / 2,063 |
| select a code and list its coded quotations | 49 | 22 | 58 |
| navigate from the short document to a late coded quotation | 1,725 | 1,544 | 2,438 |

Reading: group and attribute reads cost milliseconds; the five-second-plus commands are the whole-project backup (the
project changed since the previous one, so none was reusable) and the migration is dominated by the three full
integrity checks, as in A7.2c. One add-only batch took 395 ms in one run against a median of 17 ms (an outlier of the
machine, not investigated). One of five GUI runs measured a window-width change of 512 pixels (see section 8).

## 8. Native Windows verification

`tools/gui_smoke_a7.py` (native `windows` Qt platform, real window, worker and dialogs; a timer owned by the script presses
the real buttons): 27 of 27 checks. Covered: the genuine v1 project and its consent dialog (declined, then accepted); groups
(one with a long Unicode name: accents, an em dash, a ZWJ sequence, a combining accent), members, a removal cancelled and then confirmed; attributes of the four types;
one value dialog with an invalid-then-corrected number, an exact decimal typed with a comma (conversion confirmed by a
second Guardar), a date, a *No* beside a Sí/No without a value; an attribute deletion cancelled and then confirmed
("1 valor de documentos"; the safe button is the default); navigation to a coded quotation; close, reopen and an
independent SQL read of the survivors and of the research records against the v1 baseline. 23 screenshots are in
`screenshots/` (all inspected).

Inspection of the screenshots found: no clipped dialog text; invalid, converted and no-value states are explicit; singular
and plural forms are correct; the consent text is complete. Observations (not fixed, recorded as limitations):

- the OS clamped the requested 1280-pixel window to 1024 x 576 in this session, so the panel shows only one or two table
  rows and the left lists are small (all content is reachable by scrolling); the one-line empty-state hint of the document
  panel is cut at the right edge at that width;
- the existing **Códigos** toolbar still overflows (**Editar código**, **Mover código** and **Exportar libro de códigos**
  are in the overflow menu at this width), as does part of the **Proyecto** toolbar; both are pre-existing and were not
  touched; the **Grupos** toolbar and the attribute panel buttons are all visible;
- a long group name wraps in the group list (the member count stays visible only after scrolling in the 1024-pixel
  layout).

Limitations of scripted smoke testing: the dialogs are driven by a timer that sets widget values and clicks buttons, so
keyboard operation, focus order, input methods, high-contrast themes and screen readers are not exercised; the
screenshots are grabs of widgets, not of the screen; the layouts were inspected by one reviewer at 1024 and 1280 logical
pixels. **No accessibility certification is claimed.**

### Window geometry findings

1. **Shrinking an open window lets the layout widen it again (pre-existing, not an A7 regression).** While writing the
   large A7 test, a window that had opened at a wider size (the main window widens itself to about 1434 pixels when a
   project opens), was resized back to 1100 pixels and then navigated to a late quotation grew again by about 260 pixels,
   moving the text viewport. The same sequence **fails identically on the commit before A7** (`e833fb2`: viewport 772 against
   532), so it is a latent property of the window's layout, not of A7. The A7 tests therefore create each window at its
   target size before opening the project (as the Stage 6a tests do). It is a candidate for its own corrective increment.
2. On the native platform the operating system clamps a 1280-pixel request to 1024 pixels at window creation in 14 of 22
   probe runs; in the other 8 the window is 1280 wide. `tools/gui_geometry_probe.py` recorded every width change with the
   step, the window's minimum width, the busy-indicator text and the Python stack over **22 native runs** with A7 content
   (300 small documents, 10 groups, 30 attributes): **no width change occurred in any step after the window was
   created**; the only changes are the creation-time clamp (the frame is the tool's own `resize` call).
3. **One unexplained observation:** in one of the five native benchmark runs the window width changed by 512 pixels
   between "after open" and the end of the session. It did not recur in the 22 probe runs and was not captured with a
   trace; it is reported, not explained, and not hidden.

## 9. Production fault harness

`tools/fault_harness.py run --destructive --scenario <name> --repetitions 3` for the seven production migration
scenarios (disposable synthetic projects in a scratch folder; the harness terminates only its own workers): **all 21 runs
passed** (0 failed, 0 inconclusive, 0 folders left behind). Summaries: `a7-5-production-faults.json`.

| Scenario | Result |
|---|---|
| `migrate_production_before_commit` (killed inside the step) | pass x3 |
| `migrate_production_after_commit` (killed right after COMMIT) | pass x3 |
| `migrate_production_after_migration` | pass x3 |
| `migrate_production_failed_step` (I/O error injected) | pass x3 |
| `migrate_production_backup_failed` | pass x3 |
| `migrate_production_invalid_source` | pass x3 |
| `migrate_production_uncertain_commit` | pass x3 |

## 10. Final quality gate

`.venv\Scripts\python.exe -I tools\check.py` on the tree of the A7.5 commit (evidence files excluded: the gate reads nothing
under `docs/` except `docs/research-baseline`):

| Step | Result |
|---|---|
| source scan, research baseline, ruff format, ruff check, mypy | PASS |
| import-linter | PASS, 8 contracts kept |
| pytest (normal) | **1980 passed, 2 skipped** (the documented environmental skips: symbolic links need a privilege this account lacks), 54 deselected (baseline 1932 passed: +48) |
| pytest large | **54 passed** (baseline 46: +8) |

The normal group grew from about 3 to 5 minutes: each destructive-command test builds a genuine v1 project and migrates it.
**No production defect was found by the integrated testing**, and no source file was modified in this stage.

## 11. Stage 6a navigation regression under the final A7 UI (repeated runs)

Five repeated runs of the Stage 6a cross-document navigation tests (`test_a_late_target_is_visible_exact_and_painted...`,
`test_navigation_from_the_huge_single_paragraph...`, `test_a_target_is_visible_in_a_larger_window...` in
`test_ui_large_document.py`, and the normal-group `test_ui_navigation_visibility.py` cases), 12 test executions per run: **60
of 60 passed**, with the viewport-width and visibility assertions unchanged. The A7.4 flake (4 of 6 runs failing before
the busy-message correction, 0 of 6 after) did not return. The A7.5 large and geometry tests passed in the gate and again in
their own runs.

## 12. Known limitations (product, not defects of this stage)

- No document-navigator filters and no retrieval filters by document, group or attribute (sections 2 C and D).
- Attribute values are edited one document at a time; numbers have no thousands separators (a localized "1.500,5" is
  refused, not guessed); no partial dates; a stored text with Qt-sensitive characters can be kept or cleared but not
  edited; the document panel's table shows a long text shortened (the tooltip holds the whole value).
- No delete-document command; no backup restore or crash-recovery UI (pre-existing release blockers).
- Window geometry: the latent shrink-then-grow behaviour (section 8, finding 1) and the **Códigos** toolbar overflow.
- Accessibility is not reviewed; the native smoke is scripted.

## 13. Recommended next increment

**A9.1: document group and attribute filters, read-only first.** (a) a query that returns the documents matching a set
of groups and attribute conditions (equality for text, boolean and date, comparison for number and date using the exact
canonical types), verified against an independent SQL oracle on random filter combinations as MVP section 4.2 requires;
(b) the **Documentos** navigator filter control the accepted UX already describes; (c) then the same filter on the
coded-quotation retrieval (A9 proper), keeping retrieval by code unchanged. Separately scheduled, because they are
independent blockers: the delete-document command with its cleanup (ARCHITECTURE section 3), the backup restore and
recovery UI, and a corrective increment for the window-geometry finding. Do not start any of them without separate
authorization.
