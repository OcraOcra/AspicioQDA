# A9.1b evidence: the pure RetrievalFilter domain model

Status: **implemented and verified.** Branch `m1/a9`, on `3d4604d14527fb2441ade4ed2fb85644a8dac557` (A9.1a, parent
`ab8bc047520c734f9b0e47245cacc9f1360cd12d`); written 2026-11-10. Scope is A9.1b only: one new pure domain module and its unit
tests. No change to `app/`, `storage/`, `ui/`, the schema, migrations, `domain/document_filter.py` or any golden; no new
dependency, ADR or MVP-scope change. `app/retrieval.py` is untouched and nothing calls the new module yet. Synthetic data only.
Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch | `3d4604d14527fb2441ade4ed2fb85644a8dac557` on `m1/a9`; `HEAD~1` is `ab8bc04` (A7.6) |
| `git status --short` | empty |
| Gate on the untouched baseline | exit 0, 8 of 8 PASS: **2214 passed, 2 skipped** (the two symbolic-link privilege skips), **61 large passed**, **8 contracts kept**; mypy 165 files |

Process note (reported, not hidden): while that baseline gate was running I created `domain/retrieval_filter.py` in `src/` for about a
minute before noticing and moving it out of the tree. The lint steps had finished before the file existed (mypy 165 files, as in the
A9.1a gate; ruff format 210 files, which is 211 with the file) and pytest had already collected, so the baseline result describes the
untouched tree. The tree was clean again before the gate ended.

## 2. The model (`src/aspicioqda/domain/retrieval_filter.py`, 124 lines)
`RetrievalFilter` is a frozen, slotted dataclass:
- `document_ids: frozenset[DocumentId] = frozenset()`
- `documents: DocumentFilter = EMPTY_FILTER`: the A7.6 filter, reused unchanged (groups and attribute conditions); the name says which part
  of the retrieval it narrows.

Members: `RetrievalFilter.of(document_ids=(), documents=EMPTY_FILTER)` (repeated ids count once), `is_empty`,
`restricted_to(known_documents, known_groups, known_attributes)`; module level: `EMPTY_RETRIEVAL_FILTER`,
`check_retrieval_values(criteria, types)` and the predicate `passes(criteria, document_id, memberships, values)`.

## 3. Semantics
A document passes when it is among the selected documents (**if any**) **AND** the nested `DocumentFilter` accepts its group memberships
and attribute values:
| Rule | Behaviour |
|---|---|
| Selected documents | OR among themselves; an empty selection restricts nothing |
| Document dimension against group and attribute dimensions | AND |
| Groups | OR (inherited); several selected groups, a document in all of them passes once |
| Attributes | different attributes AND, values of one attribute OR (inherited) |
| Missing | "Sin valor" is the absence of a stored row; true, false and missing are three different states (inherited) |
| Comparison | exact canonical text; no float, REAL, normalization, approximation, range or negation (inherited) |
| Empty dimension | no restriction; the empty retrieval filter restricts nothing |
Every dimension only narrows. **There is one implementation of the group and attribute rules:** `passes` calls
`domain.document_filter.matches` (a test replaces `matches` with a spy and shows the nested filter, memberships and values are passed
through unchanged and the verdict is the delegate's, and that a document that is not selected never reaches it).

## 4. Validation, immutability, pruning
- **Construction validates and refuses, never repairs** (`ValidationError(CONSTRAINT_VIOLATION, detail={field: "retrieval_filter",
  reason})`, no entity ids, never the offending text): `document_ids_not_a_frozenset` (list, set, tuple, string, `None`, dict),
  `document_id_format` (not text, empty, uppercase or mixed-case hex, surrounding white space or newline, braces, `urn:uuid:` prefix,
  missing hyphens, too short, too long), `documents_not_a_document_filter` (anything but exactly a `DocumentFilter`). A bad id among good
  ones refuses the whole filter.
- **One id rule across the two models.** `domain/document_filter.py` keeps its id check private and had to stay unchanged, so the module
  applies the same public primitives (`parse_id`, then equality with the given text). A parity test checks that for every battery input
  `RetrievalFilter` and `DocumentFilter` (as a group id) accept or refuse the same text.
- The nested filter validates itself at construction, so no retrieval filter can hold an invalid one; these checks are kept (tested), not
  duplicated.
- `check_retrieval_values(criteria, types)` is `check_condition_values` applied to the nested filter: unknown attribute is
  `REFERENCE_NOT_FOUND`, a value not canonical for its attribute's type is refused with the attribute's id. Document ids are **not** looked
  up (the domain has no document list); existence checks are the application's, inside its read transaction (A9.1c).
- **Immutable and deterministic:** assignment and new attributes raise `AttributeError`; equality and hash do not depend on the order ids,
  groups or conditions were given (all 72 orderings of 3 documents, 2 groups and 3 conditions checked); `passes` is repeatable and
  changes none of its inputs; any read-only mapping and set works.
- **Pruning is explicit and separate.** `restricted_to` returns a new filter without the documents, groups and attribute conditions whose
  ids are not in the given collections (any collection type); the original is untouched; selected values of a kept condition are never
  dropped. Construction, `check_retrieval_values` and `passes` never prune (tested: a filter holding unknown ids is built, matches only by
  exact id, and `check_retrieval_values` fails closed with `REFERENCE_NOT_FOUND` instead of ignoring the unknown attribute).

## 5. Tests (`tests/unit/test_retrieval_filter.py`, 74 tests, 0.5 s of work)
Items 1 to 16 of the plan: empty filter; document-only, group-only, attribute-only and combined; OR among documents; AND between
dimensions; several groups; several attribute conditions; false against missing against true; exact Unicode (NFC, NFD, case, accent,
trailing and no-break spaces, a 28-digit decimal against its neighbour, `0.1` against `0.10`); 13 invalid-id forms plus non-text ids,
non-frozenset selections and non-`DocumentFilter` parts; immutability and determinism; explicit pruning; empty dimensions imposing no
restriction (and "Sin valor" alone being a selection); and the independent evaluators below.
| Independent evaluation | Coverage |
|---|---|
| Hand-written truth table, an evaluator written in a different shape (each attribute condition becomes the set of stored states it accepts, "no row" included) | **524,288** checks: 8 document selections x 4 group selections x 8 x 8 attribute condition options x 4 candidate documents (one never selectable) x 4 memberships x 16 stored states; 2,048 filters, `is_empty` checked for each |
| Seeded random sweep, `random.Random(20261110)` | 3,000 filters x 8 states each, with NFC/NFD, NBSP and unselected documents |
| Hypothesis property, `derandomize=True`, `database=None`, 400 examples, no new dependency (hypothesis is already used by the domain tests) | `passes` equals the evaluator, `is_empty` is right, and dropping the document restriction or the group and attribute restriction can only let more documents through |
Seeded-defect check (ad hoc, in-process patches, nothing stored): AND changed to OR between dimensions, the selected documents ignored,
the groups of the nested filter ignored when documents are selected, pruning removed, uppercase ids accepted: each was caught; a no-op
control passed 74 of 74.

## 6. Compatibility with the existing model and baselines
`domain/document_filter.py` is byte-identical (no tracked file changed: `git diff --stat HEAD` is empty). With no selected documents,
`passes` equals `matches` on the nested filter for every combination tested. The golden JSON is unchanged (SHA-256
`fd5e8c3397eb1f801d29e5561adc32f48fde2c0ded7b6bbca04825324c0d2dda`, body hash pin intact). A targeted run of the complete unit directory,
the A9.1a goldens and helper tests, the A7.6 app and storage tests and the Stage 6b retrieval tests: **722 passed**, none modified.

## 7. Quality gate on the final tree
`.venv\Scripts\python.exe -I tools\check.py`, exit 0, 8 of 8 PASS: source scan (no forbidden patterns), research baseline, ruff format
(212 files), ruff check, mypy strict (167 files), import-linter (**8 contracts kept**, 0 broken), `pytest` **2288 passed, 2 skipped**
(baseline 2214: +74), `pytest large` **61 passed**. No handle-count flake occurred. Both new files are ASCII with LF line endings. The diff
is exactly two new files plus this evidence.

## 8. Files
New: `src/aspicioqda/domain/retrieval_filter.py` (SHA-256 `fc2295e2da3fe5967a08bedf3eb91effaa923b501e8441a6d6710a28aea6cf67`),
`tests/unit/test_retrieval_filter.py` (SHA-256 `b6eae6fdf2ffd0de2a4747a36427c1252e8e6e3aef4e84b6bdefb89572b6765b`), this file.
Edited: none.

## 9. Known limitations
- Nothing uses the model yet; its fit to the retrieval read is proven in A9.1c.
- The id rule is a deliberate small copy of `DocumentFilter`'s private check (that file may not change here); the parity test is what keeps
  the two from drifting.
- `restricted_to` takes the three known-id collections positionally; A9.1c and the window decide what "known" means.
- `ARCHITECTURE.md` does not mention the module yet (A9 documentation stage).

## 10. Prerequisites for A9.1c
1. `retrieve_filtered(session, code_id, include_subcodes, criteria: RetrievalFilter)` runs in **one** `store.read()` and calls
   `matching_document_ids(read, criteria.documents)` (A9.1a) for the group and attribute part, then intersects with `criteria.document_ids`
   (or uses all documents when none are selected) using `passes` semantics.
2. Existence checks inside that read: every selected document id must exist (`REFERENCE_NOT_FOUND`, `entity: document`); group and
   attribute ids are checked by the A9.1a helper; values by `check_retrieval_values` or the helper's own check.
3. Error precedence to settle and test: unknown code, then filter references and values, then the global hierarchy check (subcodes only).
4. With an empty `RetrievalFilter` the result must equal `retrieve_by_code`; the A9.1a goldens must stay green unchanged.
5. The independent SQL oracle (documents `IN`, groups `EXISTS`, attributes `EXISTS` / `NOT EXISTS`, recursive CTE for descendants) must not
   import `domain.retrieval_filter`, `domain.document_filter.matches` or any `app` filter code.
6. Counts and DTO (`FilteredRetrieval`) as in the approved plan: the five counts keep their meaning over the filtered quotations;
   `unfiltered_total_quotations` is read in the same transaction.
