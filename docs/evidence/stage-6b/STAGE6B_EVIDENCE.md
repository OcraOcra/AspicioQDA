# Stage 6b evidence: retrieval of coded quotations by code, optionally including subcodes

Status: **implemented and verified for the code-and-subcode part of MVP A9 only.** Branch `m1/stage-6b`, from
`1c9fcf4bde08f7c63fd977d9d0bebce27bc823bc` (Stage 6a); written 2026-11-07. The highlighting experiment (`m1/highlight-experiment`)
was neither merged nor consulted: no highlighting code changed and **ADR-001 remains unresolved**. No schema, ADR, ROADMAP or
MVP_SCOPE change. Synthetic data only. "Not measured" means exactly that.

## 0. Read this first
| | |
|---|---|
| **What Stage 6b delivers** | A read-only application query `retrieve_by_code(session, code_id, include_subcodes)` and the "Citas codificadas" panel with an "Incluir subcódigos" toggle, a counts line, per-row match descriptions and unchanged navigation. |
| **What it does NOT deliver (A9 remainder)** | Retrieval by **document, document group and attribute** (they need A7), quotations **in context** beyond the existing jump, retrieval tabs, any export of retrieval results, comparative retrieval (A11). A9 is therefore **not complete**. |
| **Known limitation, separately tracked** | `queries.code_hierarchy` (the data behind the code tree) **silently omits codes that are unreachable from the roots** (a cycle or a missing parent hides the whole subtree without an error). It was deliberately **not changed** (decision D2). The new retrieval does not use it and fails closed instead. **Resolved afterwards in Stage 6b.1:** the tree fails closed too (`docs/evidence/stage-6b1/STAGE6B1_EVIDENCE.md`). |
| **Result** | Baseline gate before the change: 1404 passed, 2 skipped, 44 large passed, 8 contracts. After: see section 10. |

## 1. Retrieval semantics (`src/aspicioqda/app/retrieval.py`)
- The selected code must exist (`ValidationError REFERENCE_NOT_FOUND`). Without `include_subcodes` only codings of that code
  match; with it, codings of the code and of every descendant at any depth. A quotation matches if any of its codings matches.
- **One result per quotation** (`RetrievedQuotation`): `view` is the same `QuotationView` that `queries.coded_quotations`
  returns, with **all** of the quotation's codings (matching or not); `matched` lists **every matching coding**
  (`MatchedCoding`: coding id, code id, code name, `MatchKind.DIRECT` or `SUBCODE`, depth, and `path` = code names from the
  selected code down to the code applied, so equal names under different parents stay distinguishable).
- Quotation coded with the parent and a descendant: once, with both matches, counted as direct. Quotation matched by two
  descendants only: once, subcode-only, both codings kept.
- **Counts** (`CodeRetrieval`): `direct_quotations` = distinct quotations with a coding of the selected code;
  `subcode_only_quotations` = distinct quotations with at least one matching descendant coding and none of the selected code;
  `total_quotations` = distinct quotations returned (their sum); `matching_codings` = distinct matching coding relationships
  (a quotation with two matches counts twice here, once above); `descendant_codes` = descendants whose codings were included
  (0 without the toggle). Plus `code_name`, `is_codable`, `include_subcodes`.
- **Order:** quotations by document listing order (creation time, id), then start, end, id: exactly `coded_quotations`
  (with the toggle off the views and their order are equal to it, asserted for every code). `matched` by depth, name, code id,
  coding id.
- Stored ids, revision ids, text hashes, snapshots and code-point `[start, end)` are returned as stored; nothing is searched,
  re-anchored or re-verified (decision D5; the integrity checker and navigation checks cover that). Quotations bound to an older
  revision are included. The coded-quotation **export** has one row per coding and verifies snapshots: it is not this list.
- A category (`is_codable` false) can be selected: no direct codings (the repository refuses them), but descendants may have.

## 2. Hierarchy integrity (decision D1)
With `include_subcodes`, all codes are read **in the same read transaction** and the **whole** hierarchy is validated before
anything is returned: a parent that does not exist, a cycle, or any code unreachable from the roots gives
`IntegrityError(INVALID_STORED_RECORD, reason=code_hierarchy)` with at most 20 code ids; no partial result, nothing repaired or
modified (the project file is byte-identical afterwards, tested). The check is global, so a damaged corner far from the selected
code also refuses. The traversal is iterative (explicit stack, visited sets); a 1,500-level chain (deeper than Python's default
recursion limit) works. Without `include_subcodes` the hierarchy is not read and the old direct-only behaviour is kept, also in a
damaged project (tested).

## 3. Read-only query design and batching
One `store.read()` transaction (`PRAGMA query_only`, held shared lock: an outside write during the read is blocked, tested). New
read-only functions in `storage/repo.py`, no write path, schema untouched: `list_codings_for_codes`, `list_quotations_by_ids`,
`list_codings_for_quotations`. They bind at most `QUERY_CHUNK` (400) ids per statement, de-duplicate the ids, merge the chunks
and order the rows in Python afterwards, so the result does not depend on the split (tested with chunk sizes 1, 2, 3, 5 for the
whole retrieval and 1, 2, 3 and 4 for the readers, with repeated ids and unknown ids). `coded_quotations` does one query per
quotation; the retrieval does a constant number of statements per 400 ids.

## 4. Qt panel (decisions D3, D4)
- "Citas codificadas": a checkbox **"Incluir subcódigos"** (`includeSubcodes`; unchecked by default; enabled when a code is
  selected; session state only, reset when the project closes), a counts label (`codedCounts`) and the list (now word-wrapped, with a
  tooltip, so the match description is readable in the narrow panel).
- Counts text, toggle off: `Citas: N · Codificaciones: M`; toggle on: `Citas: N (directas: D; solo por subcódigos: S) · Codificaciones
  coincidentes: M`; for a category a suffix `· categoría: no se aplica directamente`.
- Rows: unchanged with the toggle off. With it on, a second line: `Coincide: Raiz (directa); Hijo A › Nieto (subcódigo)` (the path
  below the selected code for subcodes).
- New read request `LoadCodeRetrieval(code_id, include_subcodes)`; `LoadCodedQuotations` and `coded_quotations` stay.
  Navigation (`_navigate`), "Ir a la cita", removal of a coding and the highlights are untouched.
- **Latest wins:** a reply is applied only if the selected code **and** the toggle still equal the request's; otherwise it is
  logged "discarded". Toggling clears the list at once, so results of the other setting never stay on screen. Closing, generations
  and worker ownership are inherited from `_on_reply`.
- **Damaged hierarchy:** the list and counts are cleared and the banner says: "La jerarquía de códigos del proyecto está dañada (un
  código sin superior o un ciclo). No se muestran resultados parciales; compruebe la integridad del proyecto. (INVALID_STORED_RECORD)".
- The code tree, text view and highlighting code were not changed.

## 5. Tests and oracle
- `tests/app/test_app_retrieval.py` (31 tests): hand-computed cases (Raiz 9/3/6/12 with 4 descendant codes, Hijo A 5/3/2/6 with 1, category
  0 direct, ...); the **independent oracle** is a raw read-only `sqlite3` connection with a recursive SQL query for descendants, compared
  for every code with and without subcodes (quotation ids and order, matched coding ids, all counts); toggle off equals
  `coded_quotations`; parent+descendant and two-descendant quotations; non-matching codings stay in the view; non-codable category;
  same names under different parents (different ids and paths); deterministic order including identical ranges (ties by id); stored
  ids, revision, hash, range and snapshot equal the stored rows; unknown code; five damaged hierarchies (2-cycle, 3-cycle, cycle below
  a category, missing parent, orphan subtree) refused with `code_hierarchy`, rows and file bytes unchanged, toggle off unaffected; the
  reported ids are the unreachable codes; at most 20 ids; a 1,500-deep chain; project unchanged and `check_full` clean after all
  retrievals; no write can interleave; results equal after close and reopen; chunk-size independence; batch readers equal the simple
  ones.
- `tests/ui/test_ui_retrieval.py` (11 tests): default unchecked/disabled; exact counts and rows (toggle off and on); category selection;
  reset on project close; navigation through a subcode result to another document at the exact UTF-16 cursor position with the
  emphasized range; moving a code while the toggle is on refreshes the results; five rapid code and toggle changes with a held worker
  (only the latest state shown, obsolete replies "discarded"); a late reply for another toggle state never replaces the list; damaged
  hierarchy refusal with banner and empty list (and the direct list returns with the toggle off); closing the window while a retrieval is
  held applies nothing and frees the lock.
- `tests/app/test_app_retrieval_large.py` (marker `large`, 2 tests): for **all 26 codes**, with and without subcodes, the retrieval on
  the Stage 6a large project (5,404 quotations, 5,890 codings, three levels) equals an oracle computed from the generator's plan and code
  tree (ids, order, direct / subcode-only / total / matching counts, matched code ids, stored ranges, all codings in the views).
- Sanity of the tests: three deliberately seeded defects in `retrieve_by_code` (matching codings counted as quotations; "direct" true for any
  match; the hierarchy-unreachable check disabled) were each caught by the app tests; the file was restored (identical) afterwards. This
  was an ad hoc check, not part of the suite.
- No existing test was changed, weakened, skipped or deselected.

## 6. Unicode
The fixtures contain an astral character, a ZWJ family sequence, a combining mark and a quotation ending inside a cluster. Results carry
the stored code-point range and snapshot unchanged (compared with the stored rows and with slices of the source text); the first code
point of a ZWJ sequence and a cluster-splitting range are returned exactly as stored. Navigation through a subcode result to the
astral-shifted position placed the cursor at the independent UTF-16 position and emphasized exactly the stored range (UI test and native
smoke test). Nothing is searched by text.

## 7. Large-project measurements (`tools/retrieval_benchmark.py`; `retrieval-benchmark.json`)
Native Windows machine of the earlier stages (i7-1165G7, Windows 11), Python 3.15.2. In each of 5 runs a fresh copy of the closed project is
opened (median 4.7 s, 4.68 to 4.89 s, includes the protective backup) and each case is timed twice (first call colder, then warm). Medians
(minimum to maximum over the 5 runs), milliseconds; the project build is setup and not measured. **No threshold is claimed.**
| Case | Quotations | Matching codings | First call | Second call |
|---|---|---|---|---|
| existing `coded_quotations`, leaf Salario | 290 | - | 20.7 (19.0-21.3) | - |
| leaf Salario | 290 | 290 | 21.8 (21.4-22.3) | 22.7 (21.6-23.4) |
| leaf Salario, with subcodes (no descendants) | 290 | 290 | 24.3 (22.7-24.6) | 24.1 (23.3-24.9) |
| middle Condiciones | 82 | 82 | 6.4 (5.4-6.5) | 5.5 (4.7-5.7) |
| middle Condiciones, with subcodes | 923 | 949 | 69.8 (67.0-71.5) | 70.8 (67.0-87.2) |
| root Trabajo | 122 | 122 | 9.6 (8.8-10.7) | 8.3 (7.8-8.4) |
| root Trabajo, with subcodes | 2,672 | 2,939 | 193.2 (188.8-208.3) | 194.6 (187.2-200.1) |
| root Comunidad, with subcodes | 2,728 | 2,951 | 198.3 (194.2-212.7) | 200.4 (196.4-205.0) |
The cost grows with the number of returned quotations (about 0.07 ms each; the whole-hierarchy validation adds about 2 to 3 ms on 26 codes: leaf
24.3 against 21.8 ms). It is measured in the application layer; the window adds list filling and the worker hop (not measured here).

## 8. Native Windows smoke test (`tools/retrieval_smoke.py`)
Native platform `windows`, visible window, 1200x700: **8 of 8 checks passed** (screenshots in the scratch folder, not stored): project opened
with the toggle unchecked and disabled; Raiz selected (toggle enabled, direct list 1: `Citas: 1 · Codificaciones: 1`); toggle on (2 quotations:
`Citas: 2 (directas: 1; solo por subcódigos: 1) · Codificaciones coincidentes: 2`); five rapid toggles ended in the checked state with the
right list; the non-codable category with subcodes listed 1 quotation with the category suffix; activating the directly coded result jumped to
the exact cursor position with one emphasized range inside the viewport; closing ended the worker and freed the lock. A screenshot showed the
two-line rows readable in the narrow panel (the first version, a single line, cut the match description off; it was changed to a second
line, word wrap and a tooltip). This is a scripted smoke test: **not** manual accessibility, screen-reader, keyboard-only or usability testing.

## 9. Concurrency and shutdown
The retrieval is a read request on the single session-owning worker thread (it is not in `CHANGES`; reads stay possible while a change is
pending). Stale replies (different code or toggle) are discarded and logged; the held-worker tests show only the latest state applied. A
retrieval held on the worker while the window closes is completed, discarded, and the worker ends and releases the project lock (no journal or
partial file).

## 10. Quality gate
`.venv\Scripts\python.exe -I tools\check.py` on the final code, **exit 0, all 8 steps PASS**: source scan (no forbidden patterns, including the character-escape rule), research baseline, ruff format (152 files), ruff check, mypy strict, import-linter (**8 contracts kept**, 0 broken), `pytest` **1446 passed, 2 skipped** (the same two symbolic-link privilege skips; the baseline was 1404 passed: +31 app and +11 UI retrieval tests), `pytest large` **46 passed** (baseline 44, +2). The baseline gate on this branch before any change was 1404 / 2 / 44 / 8. This evidence file and the two documentation edits were written after the gate run; the gate does not scan them (it scans `.py` files and the research-baseline manifest), and no code changed after it.

## 11. Remaining gaps and risks
- **A9 remainder:** document, group and attribute filters, quotations in context, tabs, retrieval export, comparative retrieval.
- **`queries.code_hierarchy` omission** (resolved in Stage 6b.1; the text below describes the state at Stage 6b): a damaged hierarchy hides unreachable codes from the tree without any
  message; such codes cannot be selected, and the retrieval refuses with-subcodes retrieval globally instead.
- The retrieval does not re-verify snapshots against revision text (as `coded_quotations`); navigation refuses a quotation whose stored revision
  is not the one on screen.
- The window-level duration, accessibility (screen reader on the new checkbox and two-line rows), keyboard-only operation, display scales other
  than the machine's, and very long code names in the narrow panel were not tested.
- The panel does not yet show the document context of a result beyond the jump.
- **ADR-001 (block-scoped highlighting vs per-quotation `ExtraSelection`) remains unresolved and untouched;** the isolated experiment
  evidence is on `m1/highlight-experiment` and no highlighting variant is approved.

## 12. Files
New: `src/aspicioqda/app/retrieval.py`, `tests/app/test_app_retrieval.py`, `tests/app/test_app_retrieval_large.py`,
`tests/ui/test_ui_retrieval.py`, `tools/retrieval_benchmark.py`, `tools/retrieval_smoke.py`, this file, `retrieval-benchmark.json`.
Edited: `src/aspicioqda/storage/repo.py` (3 read functions, `QUERY_CHUNK`), `src/aspicioqda/ui/worker.py`, `src/aspicioqda/ui/main_window.py`,
`src/aspicioqda/ui/messages.py`, `docs/product/UX_WORKFLOWS.md`, `docs/architecture/ARCHITECTURE.md`.
Repeat: `.venv\Scripts\python.exe -I -m pytest tests/app/test_app_retrieval.py tests/ui/test_ui_retrieval.py`; `-m large tests/app/test_app_retrieval_large.py`;
`tools\retrieval_benchmark.py --scratch <new folder> --out <report.json>` (about 5 minutes); `tools\retrieval_smoke.py --scratch <new folder>`.
