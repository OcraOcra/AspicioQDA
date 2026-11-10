# A9.1d closeout: large-project verification and A9.1 completion

Status: **A9.1 is complete at the domain and application layers (read-only filtered retrieval), subject to the evidence below. A9 is not
complete.** Branch `m1/a9`, on `4ed02bd7baff40638d401d4237ce9ba15c02bf1e` (A9.1c); written 2026-11-10. Scope is A9.1d only: large-project
oracle tests, a focused benchmark tool, the A9.1 section of `docs/architecture/ARCHITECTURE.md` and this file. **No production code, worker,
Qt, storage, schema, migration, dependency, ADR, MVP-scope or golden change.** Synthetic data only; no real researcher project and no access to
the research workspace. Nothing pushed, merged or rebased.

## 1. Verdict
| | |
|---|---|
| **A9.1 COMPLETE** | `RetrievalFilter` (domain), `matching_document_ids` (shared reader), `retrieve_filtered` / `FilteredRetrieval` (application): read-only filtered retrieval in one read transaction, equal to an independent SQL oracle on a small world (420 seeded combinations, A9.1c) and on the 300-document large project (this stage), with the unfiltered behaviour unchanged. |
| **A9 NOT COMPLETE** | Not implemented and not claimed: worker integration (no request carries a `RetrievalFilter` yet), the retrieval-filter UI (dialog, summary, accessibility), the quotation context preview and the full GUI acceptance of A9. Nothing in the window reaches `retrieve_filtered`. |
| **Deferred, outside A9.1 and not implemented** | Retrieval and search as tabs over the centre area (UX_WORKFLOWS); memos linked to quotations, codes and documents (A8); export of a filtered retrieval; comparative retrieval per group or attribute value (A11). |

## 2. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch | `4ed02bd7baff40638d401d4237ce9ba15c02bf1e` on `m1/a9` |
| `git status --short` | empty |
| A9.1c commit and evidence | present (`4ed02bd`, `docs/evidence/a9-1c/A91C_EVIDENCE.md`) |
| Gate on the untouched baseline (waited to the end before any repository file was created or edited) | `.venv\Scripts\python.exe -I tools\check.py` exit 0, 8 of 8 PASS: **2330 passed, 2 skipped** (the two symbolic-link privilege skips), **61 large passed**, **8 contracts kept** |
| Golden JSON before any change | SHA-256 `fd5e8c3397eb1f801d29e5561adc32f48fde2c0ded7b6bbca04825324c0d2dda`, `tools/a91a_golden.py` `bade8d967a83cd7c560860bc09fcef814f2b065a3046e7aa3c00c0b5b0f16f26` |

Process note: while the baseline gate ran I only read files and wrote drafts outside the repository (the scratch folder); the first repository
file was created after the gate finished.

## 3. Commit history of A9.1
| Increment | Commit | Content |
|---|---|---|
| A9.1a | `3d4604d14527fb2441ade4ed2fb85644a8dac557` | baseline goldens (57 tests) and the shared `matching_document_ids` reader |
| A9.1b | `9fb2c53d3d26a4bc52e2697d0b5683c9e91be427` | pure `domain.retrieval_filter.RetrievalFilter` (74 tests) |
| A9.1c | `4ed02bd7baff40638d401d4237ce9ba15c02bf1e` | `retrieve_filtered`, `FilteredRetrieval`, the independent SQL oracle (42 tests) |
| A9.1d | the commit that adds this file (see `git log`) | large-project oracle tests, benchmark tool, ARCHITECTURE.md section, this closeout |
Parent of A9.1a: `ab8bc047520c734f9b0e47245cacc9f1360cd12d` (A7.6).

## 4. The large project, as verified
`tests/app/test_app_retrieval_filters_large.py::test_the_worlds_have_the_documented_properties` reads the actual files with SQL and asserts
the numbers below; it prints them (run with `-s`). Both worlds are built from a **copy** of the pinned Stage 6a project by
`tools/retrieval_filter_benchmark.py` (`build_pinned_world`, `disperse`); the benchmark and the oracle tests use that one builder.
| Table | **Pinned** world | **Dispersed** world |
|---|---|---|
| documents | 300 (the three pinned large documents and 297 small ones) | 300 |
| document groups / memberships | 40 groups of exactly 60 members, 2,400 memberships (overlapping) | same |
| attributes / stored values | 21 (20 typed: 5 text, 5 number, 5 date, 5 boolean, and the text attribute `Corpus`), 4,484 values on about 70 % of the documents | same |
| codes | 26 in three levels | 26 |
| quotations | **5,404**, all on the three large documents (the pinned count) | **5,714** = 5,404 + 310 added to 127 small documents |
| codings | 5,890 | 6,513 = 5,890 + 623 |
The **pinned** world is the pinned project plus the A7.6 setup (297 small documents, groups, attributes: the same recipe and seed as
`tests/ui/test_ui_a76_large.py`); the pinned project itself is not changed. Because its 5,404 quotations sit on only three documents, a document, group or attribute filter can only
select between eight subsets of them. The **dispersed** world is therefore an addition of this stage (about 40 % of the small documents get
one to four quotations with one to three codings each, `DISPERSION_SEED` 20261112, inserted through `repo.insert_quotation` and
`repo.insert_coding` in one transaction as fixture-only setup, like the existing small documents); the pinned quotations are untouched and the
test asserts that the three large documents still hold exactly 5,404. `check_full` is clean and complete on both worlds. Both worlds are
read-only after setup. The root code **Trabajo** with subcodes has 2,672 candidate quotations (pinned) and 2,878 (dispersed).

## 5. Large-project oracle results
The oracle is the A9.1c one, imported (`tests.app.test_app_retrieval_filters.oracle`): a read-only `sqlite3` connection, a recursive CTE for
the descendants, `IN`, `EXISTS`, `NOT EXISTS` and `ORDER BY`. It calls none of `matching_document_ids`, `matches`, `passes`, `filter_documents`
or the retrieval's result building. There is no second oracle. For every combination the test compares: the **ordered quotation ids**, the
**matching coding ids** of each quotation, that every coding of each returned quotation (matching or not) is in its view, `direct`,
`subcode_only`, `total` and `matching_codings` counts, `descendant_codes`, `documents_in_scope`, `documents_total`, `documents_with_results`
and `unfiltered_total_quotations`; and, as an extra consistency check, that the result is exactly the ordered subsequence of the unfiltered
`retrieve_by_code`.
| Run | Count | Result |
|---|---|---|
| Directed cases, pinned world | 30 filters x 4 codes (Trabajo with and without subcodes, Condiciones with subcodes, Salario) = 120 | equal; 78 non-empty |
| Directed cases, dispersed world | 33 filters x 4 codes = 132 | equal; 108 non-empty |
| **Seeded campaign, pinned world, seed 20261113** | **70** random combinations (any of the 26 codes, toggle, documents, groups, attributes) | equal |
| **Seeded campaign, dispersed world, seed 20261114** | **160** random combinations | equal |
| Batch boundaries, seed 20261115 | 85 runs: 14 seeded non-empty cases, `QUERY_CHUNK` set to the result size and the candidate size minus one, equal and plus one (and 1, 2), each equal to the default-chunk result **and** to the oracle | equal |
| Empty filter against `retrieve_by_code` | 26 codes x with and without subcodes x 2 worlds = 104 | the very same `CodeRetrieval`; ids and direct counts equal the oracle |
The seeded combinations total **230** (requirement: at least 150); counting the directed cases (252), the boundary runs (85 plus the 14
reference runs they start from) and the empty-filter comparisons (104), the oracle was consulted 685 times. **Discrepancies: none.** The seeds are fixed and the coverage below was identical in two separate
runs of the file (random record ids differ, the data and the filters do not).
One development note, not hidden: the first run of the new file failed in `test_seeded_combinations_on_the_pinned_world_equal_the_oracle`
at a **coverage threshold I had set** (at least 3 pinned combinations whose results have a quotation with several matching codings or are
subcode-only; the pinned world gave 1 each). Every oracle comparison up to that point had agreed. The two thresholds were lowered to 1 for the
pinned world only (`SPARSE_ON_PINNED`); the dispersed world, which the same filters reach with 20 and 25 hits, keeps them at 5. No expectation
about the retrieval was changed.

**Actual coverage** (asserted as minimums in the tests; pinned out of 70 / dispersed out of 160):
| Coverage counter | Pinned | Dispersed |
|---|---|---|
| non-empty / empty results | 31 / 39 | 107 / 53 |
| subcodes on / off | 31 / 39 | 85 / 75 |
| document-only / group-only / attribute-only filters | 7 / 9 / 8 | 12 / 26 / 26 |
| two or more dimensions / all three | 35 / 6 | 69 / 12 |
| two or more groups selected (overlap) | 27 | 55 |
| one to three selected documents (highly restrictive) | 20 | 34 |
| "Sin valor" selected | 16 | 51 |
| boolean false / true selected | 5 / 6 | 14 / 8 |
| decimal / date selected | 12 / 10 | 31 / 34 |
| text NFC / NFD / blank-text selected | 6 / 4 / 7 | 16 / 7 / 13 |
| a selected value that no document holds | 17 | 38 |
| a returned quotation with several matching codings | 1 | 20 |
| subcode-only results | 1 | 25 |
| filter removed something | 54 | 132 |
| a document in scope without results | 55 | 129 |
| candidates above `QUERY_CHUNK` (400) | 4 | 32 |
| returned above `QUERY_CHUNK` | 1 | 11 |
| few returned (within one chunk) out of many candidates | 0 | 14 |
| results from the added small documents | 0 | 105 |
The directed cases additionally assert that the fixture really holds the distinctions they test: NFC and NFD text scopes are both non-empty and
disjoint; boolean false and "Sin valor" scopes are non-empty and disjoint and their union is "false or Sin valor"; the 28-digit decimal and its
neighbour have non-empty, disjoint scopes; a value nobody holds, and "Sin valor" of an attribute every document has, select no document.

## 6. Requirement to test
All tests are in `tests/app/test_app_retrieval_filters_large.py` (11 tests, marker `large`) unless another file is named.
| Requirement (A9.1d) | Evidence |
|---|---|
| Direct and descendant-code retrieval | directed cases (4 code/toggle pairs), seeded campaigns (all 26 codes), empty-filter test (26 codes x 2) |
| Document-only, group-only, attribute-only filters | directed: main, paragraph, short, a document with no quotation, a group, every group, Corpus, boolean, number, date, text; coverage counters above |
| Combined document, group and attribute | directed "documents, a group and attributes", "a restrictive three-way", "two attributes"; 6 / 12 three-dimension combinations |
| Overlapping groups and multiple codings | directed "two overlapping groups holding the main document" (the test asserts at least three groups hold it); `matched` coding ids compared exactly, so quotations with several matching codings (1 / 20 in the campaigns, many in the directed root cases) are checked |
| Boolean false against missing | directed false / true / Sin valor / false or Sin valor, with scope assertions |
| Canonical decimal and date | directed 28-digit decimal, its neighbour, `-2.5` or `0`, a date; refusal of `1.50` as not canonical on the large project |
| Exact Unicode | directed NFC, NFD, both, two blanks; coverage NFC / NFD / blank |
| Zero-result conditions | directed zero-result cases; 39 / 53 empty campaign results |
| Highly restrictive document subsets | directed short document, one and three added documents; 20 / 34 combinations |
| Retrieval across chunk boundaries | default 400 crossed (4 / 32 candidate and 1 / 11 returned counts above it); 85 boundary runs with the chunk equal to, one below and one above the result and candidate sizes |
| Expected results from the independent oracle | the imported A9.1c oracle; no production filtering function is called for an expectation |
| Ordered quotation ids, matching coding ids, direct and subcode-only counts, total matching codings, documents in scope, documents with results, unfiltered total, descendant counts | the asserts of `compare` (section 5) |
| Golden hashes unchanged | `tests/app/test_app_a91a_goldens.py` (57), pinned body hash; file SHA-256 above, unchanged at the end |
| Unfiltered `retrieve_by_code` output identical | goldens; the Stage 6b large test against the generator's plan (`tests/app/test_app_retrieval_large.py`); the empty-filter test here |
| A9.1b domain tests unchanged | `tests/unit/test_retrieval_filter.py` (74), byte-identical file |
| A9.1c oracle still green | `tests/app/test_app_retrieval_filters.py` (42), unchanged |
| Stage 6b and A7.6 green | `tests/app/test_app_retrieval.py`, `tests/ui/test_ui_retrieval.py`, `tests/app/test_app_document_filters*.py`, `tests/ui/test_ui_a76_large.py`, all unmodified |
| No project data rewritten or repaired | file SHA-256 before and after every campaign; one digest over the quotation, coding, code, membership, attribute-value and document rows taken at setup and compared at the end |
| Stored ranges and snapshots unchanged | the same digest (the quotation rows hold ids, revision ids, text hashes, ranges and snapshots) |
| `check_full` passes | `test_after_everything_the_stored_rows_are_unchanged_and_the_integrity_check_is_clean`: clean and complete on both worlds |
| No nested read or write transaction | `test_a_filtered_retrieval_is_one_read_transaction_and_never_a_write_on_the_large_project`: exactly one `read`, a write transaction would raise |
| No per-document N+1 pattern | the exact statement formula of section 8, checked on both worlds |

## 7. Performance and scaling
`tools/retrieval_filter_benchmark.py` (measurements only, never a pass/fail gate; no threshold was invented):
```
.venv\Scripts\python.exe -I tools\retrieval_filter_benchmark.py --scratch <new or empty folder outside the repository> --out <report.json>
```
It builds the pinned and the dispersed worlds once (setup, not measured) and then, in each of **5 runs** per world, opens a **fresh copy** of
the closed project in a scratch folder and times each scenario twice: the first call (a colder session) and a second call. The tables give
the median, minimum and maximum over the 5 runs of the **second** call and of the first call, wall-clock milliseconds in this process on this
machine (Windows 11, Python 3.15.2). "Ratio" is the median over the runs of (scenario / unfiltered root retrieval **of the same run**), which
cancels machine speed. "Parts" time the repository functions the retrieval is made of, each in its own read transaction, warm.
Scenario codes: root **Trabajo** with subcodes unless stated; the unfiltered leaf is **Salario**.

**Two measurement sets, both reported.** The first full run (kept for the record, not used below) had a machine-wide step change: the
unchanged reference operation `open_ms` (open with its protective backup, which this stage does not touch) went from about 5.0 s to 9.1 s in
the middle of the run and every timing grew by a factor of about 1.7 from that point (for example the unfiltered root: 225 ms in run 1, 380 ms
in the later runs). The benchmark was run once more; in that set `open_ms` stays between 5.0 and 5.7 s (one 7.4 s outlier in the dispersed
world), the spread is small, and it is the set shown. The ratios of the noisy set agree with it (highly selective 0.74 to 0.75 of the unfiltered
root, zero result 0.76 to 0.77). The medians of a noisy set are not claimed.

#### Pinned world (2,672 candidates for the root with subcodes)

| Scenario | Candidates | Returned | Docs in scope | First call ms (median / min / max) | Second call ms (median / min / max) | Second / unfiltered root, same run (median) |
|---|---|---|---|---|---|---|
| 1. unfiltered root Trabajo with subcodes (`retrieve_by_code`) | 2,672 | 2,672 | n/a | 197.2 / 191.0 / 208.9 | 203.9 / 196.1 / 217.9 | 1.00 |
| 1b. same, empty `RetrievalFilter` (`retrieve_filtered`) | 2,672 | 2,672 | 300 | 212.7 / 211.0 / 232.0 | 216.1 / 213.3 / 237.1 | 1.09 |
| 2. unfiltered leaf Salario (`retrieve_by_code`) | 290 | 290 | n/a | 23.8 / 22.2 / 25.3 | 24.1 / 22.4 / 25.8 | 0.12 |
| 3. document-only: 22 documents (the two largest and 20 small) | 2,672 | 2,670 | 22 | 222.8 / 218.7 / 241.6 | 220.3 / 217.1 / 232.8 | 1.10 |
| 4. group-only: one group of 60 holding the main document | 2,672 | 2,478 | 60 | 209.5 / 199.4 / 210.7 | 208.1 / 206.2 / 217.6 | 1.05 |
| 5a. attribute-only: Corpus = grande (1 document) | 2,672 | 2,478 | 1 | 221.6 / 215.1 / 229.2 | 217.8 / 209.9 / 312.8 | 1.08 |
| 5b. attribute-only: Corpus = corto (298 documents) | 2,672 | 2 | 298 | 151.1 / 144.7 / 156.0 | 154.2 / 146.8 / 158.6 | 0.76 |
| 6. combined: 22 documents, that group, Corpus grande or parrafo | 2,672 | 2,478 | 1 | 228.4 / 224.8 / 241.0 | 229.7 / 219.5 / 245.8 | 1.12 |
| 7. zero result: Corpus = a value nobody holds | 2,672 | 0 | 0 | 154.5 / 145.3 / 164.3 | 155.8 / 146.2 / 166.5 | 0.77 |
| 8. highly selective: the short document only | 2,672 | 2 | 1 | 148.1 / 142.3 / 150.0 | 148.4 / 142.3 / 164.2 | 0.76 |

Parts (warm, one read transaction each, ms; median / min / max):

| Part | ms |
|---|---|
| candidate codings of the root and its subcodes | 42.1 / 41.0 / 43.6 |
| candidate quotations loaded (all of them) | 89.0 / 82.9 / 92.2 |
| codings and views of all candidates | 59.2 / 56.8 / 64.9 |
| codings and views of the short document's quotations only | 0.3 / 0.2 / 0.3 |
| document scope of the empty filter (filter_documents) | 9.0 / 7.9 / 11.1 |
| document scope of the group filter (filter_documents) | 10.1 / 10.0 / 10.6 |

Reference (unchanged operation, open with protective backup): 5079 / 5023 / 5662 ms; runs [5022.67, 5023.43, 5078.86, 5662.12, 5085.91]

#### Dispersed world (2,878 candidates)

| Scenario | Candidates | Returned | Docs in scope | First call ms (median / min / max) | Second call ms (median / min / max) | Second / unfiltered root, same run (median) |
|---|---|---|---|---|---|---|
| 1. unfiltered root Trabajo with subcodes (`retrieve_by_code`) | 2,878 | 2,878 | n/a | 242.3 / 217.4 / 315.1 | 221.5 / 216.7 / 284.3 | 1.00 |
| 1b. same, empty `RetrievalFilter` (`retrieve_filtered`) | 2,878 | 2,878 | 300 | 241.4 / 225.5 / 295.9 | 258.3 / 230.2 / 293.6 | 1.09 |
| 2. unfiltered leaf Salario (`retrieve_by_code`) | 307 | 307 | n/a | 27.1 / 26.5 / 29.4 | 26.5 / 24.1 / 29.8 | 0.12 |
| 3. document-only: 22 documents (the two largest and 20 small) | 2,878 | 2,683 | 22 | 246.1 / 228.0 / 392.1 | 245.1 / 228.8 / 302.6 | 1.07 |
| 4. group-only: one group of 60 holding the main document | 2,878 | 2,524 | 60 | 228.1 / 218.9 / 263.7 | 226.5 / 219.5 / 249.0 | 1.01 |
| 5a. attribute-only: Corpus = grande (1 document) | 2,878 | 2,478 | 1 | 237.5 / 221.8 / 250.7 | 233.8 / 224.2 / 250.3 | 1.06 |
| 5b. attribute-only: Corpus = corto (298 documents) | 2,878 | 208 | 298 | 173.4 / 170.0 / 201.8 | 170.7 / 161.6 / 209.6 | 0.77 |
| 6. combined: 22 documents, that group, Corpus grande or parrafo | 2,878 | 2,478 | 1 | 247.6 / 230.8 / 305.3 | 246.7 / 234.7 / 299.5 | 1.09 |
| 7. zero result: Corpus = a value nobody holds | 2,878 | 0 | 0 | 165.7 / 154.1 / 219.1 | 166.7 / 159.2 / 190.2 | 0.73 |
| 8. highly selective: the short document only | 2,878 | 2 | 1 | 161.0 / 155.0 / 175.0 | 170.8 / 156.6 / 186.6 | 0.77 |

Parts (warm, one read transaction each, ms; median / min / max):

| Part | ms |
|---|---|
| candidate codings of the root and its subcodes | 46.1 / 44.1 / 53.0 |
| candidate quotations loaded (all of them) | 95.4 / 91.9 / 102.1 |
| codings and views of all candidates | 68.5 / 66.4 / 74.7 |
| codings and views of the short document's quotations only | 0.3 / 0.2 / 0.3 |
| document scope of the empty filter (filter_documents) | 8.5 / 8.1 / 9.8 |
| document scope of the group filter (filter_documents) | 10.4 / 9.8 / 12.3 |

Reference (unchanged operation, open with protective backup): 5028 / 5009 / 7412 ms; runs [5008.52, 5017.96, 5028.38, 5078.73, 7412.3]

**What the numbers say** (pinned world, second call medians; the dispersed world agrees within a few percent):
- The unfiltered root retrieval returns 2,672 quotations in about 204 ms; the empty `RetrievalFilter` costs 216 ms (ratio 1.09: the filter
  machinery on an empty filter is the document, group and attribute reads, about 9 ms, plus bookkeeping).
- A filter that keeps nearly all candidates costs 5 to 12 percent more than the unfiltered call (ratios 1.05 to 1.12; dispersed 1.01 to 1.09).
- A filter that keeps **2** of 2,672 candidates (scenarios 5b and 8) or **none** (7) costs about **three quarters** of the unfiltered call
  (ratios 0.76 to 0.77; about 150 ms against 204 ms). It does not become cheap when it keeps almost nothing.
- **Does loading every candidate before the document filter matter?** Yes, measurably, and it is where the time goes: loading the candidate
  codings and all candidate quotations takes 42 + 89 = 131 ms of the 204 ms (about two thirds), the document scope adds about 10 ms, and the
  codings and views of **all** candidates cost 59 ms while those of the short document's 2 quotations cost 0.3 ms. The cost of a filtered
  retrieval is therefore about `candidate loading + scope + views of the kept quotations`: the first part does not shrink with the filter.
- Scaling with the number of candidates is roughly linear: the unfiltered leaf Salario (290 candidates) takes about 24 ms against about 204 ms
  for 2,672 (pinned; 307 against 2,878 in the dispersed world).
- **No serious scalability concern was observed**: the slowest scenario is about 0.26 s (the empty filter on the dispersed world) on a project of
  300 documents and 5,400 to 5,700 quotations. This is
  not a threshold, only a measurement. A possible future optimization (not implemented, not scheduled, no redesign started): read, in the same
  transaction, only the quotations of the documents in scope (a `document_id IN (...)` read in batches, or one join) instead of every
  quotation of the code, so that a selective filter stops paying for the candidates it discards. It would have to keep the order, the
  counts (including `unfiltered_total_quotations`, which needs the unfiltered count) and the goldens unchanged.
- First and second calls differ little (pinned unfiltered root: 197 against 204 ms), so the session caches matter little at this size.

## 8. SQL statement behaviour
Every repository read passes through `repo._reader`; a spy counts the statements of one `retrieve_filtered`. The number is **not constant**.
`test_statements_follow_batches_and_distinct_codes_never_documents` checks, at `QUERY_CHUNK` 7, 50, 400, 1600 and 100,000, on both worlds,
for every third directed filter with three code settings, that the measured count equals this formula exactly (`ceil(n / chunk)` is a batch
count; 0 when `n` is 0):
```
statements = 1                                           read the code
           + 1 if documents are selected                 read the documents (existence check)
           + 3                                           groups, attributes, documents (filter references)
           + 1 if groups are selected, and ceil(attribute conditions / chunk)   (a non-empty nested filter only)
           + 1 if subcodes                               the code list (hierarchy)
           + ceil((descendants + 1) / chunk)             codings of the selected codes
           + ceil(candidates / chunk) + 1                candidate quotations and the document order (if candidates)
           + ceil(kept / chunk) + distinct codes         codings of the kept quotations and one code-name read per distinct code
                                                         in them (if anything is kept)
```
No term is a number of documents, and none is per quotation: documents in scope 1, 22, 60 or 300 cost the same while the batch counts and the
distinct codes are equal. What does grow is the number of batches (candidates and kept quotations over `QUERY_CHUNK`) and the number of distinct
codes in the returned quotations (at most the number of codes: 26 here). The tables show it at the default 400 and at other batch sizes
(scenario ids as in section 7: s1a unfiltered root, s1b empty filter, s2 unfiltered leaf, s3 documents, s4 group, s5a/s5b attributes, s6 combined,
s7 zero result, s8 highly selective):

#### Dispersed world

| Scenario | Candidates | Returned | QUERY_CHUNK 50 | 100 | 400 (default) | 1600 | 6400 |
|---|---|---|---|---|---|---|---|
| s1a | 2,878 | 2,878 | 146 | 88 | 46 | 34 | 32 |
| s1b | 2,878 | 2,878 | 149 | 91 | 49 | 37 | 35 |
| s2 | 307 | 307 | 39 | 33 | 27 | 27 | 27 |
| s3 | 2,878 | 2,683 | 145 | 89 | 48 | 37 | 35 |
| s4 | 2,878 | 2,524 | 143 | 89 | 49 | 38 | 36 |
| s5a | 2,878 | 2,478 | 138 | 84 | 45 | 34 | 32 |
| s5b | 2,878 | 208 | 97 | 66 | 43 | 37 | 36 |
| s6 | 2,878 | 2,478 | 140 | 86 | 47 | 36 | 34 |
| s7 | 2,878 | 0 | 66 | 37 | 16 | 10 | 9 |
| s8 | 2,878 | 2 | 69 | 40 | 19 | 13 | 12 |

#### Pinned world

| Scenario | Candidates | Returned | QUERY_CHUNK 50 | 100 | 400 (default) | 1600 | 6400 |
|---|---|---|---|---|---|---|---|
| s1a | 2,672 | 2,672 | 134 | 80 | 40 | 30 | 28 |
| s1b | 2,672 | 2,672 | 137 | 83 | 43 | 33 | 31 |
| s2 | 290 | 290 | 33 | 27 | 23 | 23 | 23 |
| s3 | 2,672 | 2,670 | 138 | 84 | 44 | 34 | 32 |
| s4 | 2,672 | 2,478 | 134 | 82 | 44 | 34 | 32 |
| s5a | 2,672 | 2,478 | 134 | 82 | 44 | 34 | 32 |
| s5b | 2,672 | 2 | 65 | 38 | 18 | 13 | 12 |
| s6 | 2,672 | 2,478 | 136 | 84 | 46 | 36 | 34 |
| s7 | 2,672 | 0 | 62 | 35 | 15 | 10 | 9 |
| s8 | 2,672 | 2 | 65 | 38 | 18 | 13 | 12 |

At the default 400, the unfiltered root retrieval runs 40 statements (pinned) and the highly selective one 18 for the same 2,672 candidates:
both read the 7 candidate batches, but the second reads one batch of codings and the code names of its 2 quotations only. **The statement
count is not claimed to be globally constant.**

## 9. Compatibility and integrity
| Check | Result |
|---|---|
| A9.1a golden JSON unchanged | SHA-256 `fd5e8c3397eb1f801d29e5561adc32f48fde2c0ded7b6bbca04825324c0d2dda` after the final gate, as before; `tools/a91a_golden.py` `bade8d96...b16f0c43` (the full value is in section 2) unchanged; the 57 golden tests pass with the pinned body hash |
| Unfiltered `retrieve_by_code` identical | the goldens (all 9 codes, with and without subcodes, damaged hierarchies), the 31 Stage 6b tests, the 2 Stage 6b large tests against the generator's plan, the 11 UI retrieval tests and, here, 104 empty-filter comparisons on the large project: all pass, none modified |
| A9.1b domain tests unchanged | `tests/unit/test_retrieval_filter.py` (74), not in the diff |
| A9.1c independent oracle green | `tests/app/test_app_retrieval_filters.py` (42), not in the diff; its oracle is imported here, not copied |
| Stage 6b and A7.6 green | `tests/app/test_app_retrieval.py` (31), `tests/ui/test_ui_retrieval.py` (11), `tests/app/test_app_document_filters.py` (38), the reader tests (8), `tests/ui/test_ui_a76_large.py` (7): all pass in the gate |
| No existing test expectation, golden, source or production file touched | `git diff --stat HEAD` lists only `docs/architecture/ARCHITECTURE.md` (+11, -2); untracked: the new test, the new tool and this file. `src/aspicioqda/app/retrieval.py` still has SHA-256 `62a521e5fa7d48885ec49ffada633b3dbb6235db7fc0958bdc779e0fa43c1aea`, the value A9.1c recorded |
| No project data rewritten or repaired | the file SHA-256 of each world is identical before and after each seeded campaign (asserted), and one digest over the quotation, coding, code, membership, attribute-value and document rows is identical at the end of the file's tests; the retrieval never writes (a write transaction would raise in the test) |
| Stored quotation ranges, hashes and snapshots unchanged | the same digest covers every quotation row (id, document, revision id, text hash, range, snapshot, authors, times) |
| `check_full` | clean and complete on the pinned and the dispersed world after all retrievals |
| No nested read, write or second read transaction | exactly one `read` per filtered and per unfiltered retrieval on the large project; `transaction` is replaced by a function that raises |
| No per-document N+1 | the exact statement formula of section 8 holds at five batch sizes on both worlds; no term is a number of documents |

**Seeded-defect check of the new tests** (ad hoc, in-process monkey patches of `app.retrieval` during one test run with a temporary test
file that was deleted afterwards; nothing in the repository was edited, `git status` shows only the intended files): the group part of the
filter ignored, the attribute part ignored, selected documents OR-ed instead of AND-ed, selected documents ignored, `documents_total` off by
one, and the last candidate quotation dropped when the read needs two batches: **6 of 6 caught** by the directed cases; the no-op control
passed.

## 10. Quality gate on the final tree
`.venv\Scripts\python.exe -I tools\check.py` on the final tree, exit 0, **8 of 8 PASS**: source scan (no forbidden patterns), research baseline
(manifest complete, every hash matches), ruff format (217 files already formatted), ruff check, mypy strict (170 source files),
import-linter (**8 contracts kept**, 0 broken), `pytest` **2330 passed, 2 skipped** (the same as the baseline: the new tests carry the
`large` marker), `pytest large` **72 passed** (baseline 61, +11). The new test file is 753 lines and the tool 476 lines; both, with this file,
are ASCII with LF line endings (`ARCHITECTURE.md` keeps the non-ASCII characters it already had; none was added).

**A failed gate run, reported:** the first complete gate on this tree failed at the **source scan** (the other seven steps passed: 2330 passed,
72 large passed): the tool had literal accented characters in string literals, which the scan refuses ("write it as an escape"). I wrote them as
`\u` escapes (the values are unchanged), checked ruff format, ruff check and mypy on both new files, and ran the **entire** gate again from
the start; the result above is that second run. No test, expectation or production file was changed between the two runs.
The unchanged tests also took longer each time (the normal group 5 min 18 s at the baseline, 6 min 45 s, then 7 min 31 s; the large group
4 min 51 s, 11 min 28 s, then 19 min 6 s, the large group having 11 more tests from the second figure on): consistent with the machine-speed
steps seen in the benchmark (section 7), not investigated further.

## 11. Files
New: `tests/app/test_app_retrieval_filters_large.py` (11 large tests), `tools/retrieval_filter_benchmark.py` (shared world builder and
benchmark), this file. Edited: `docs/architecture/ARCHITECTURE.md` (the A9.1 section, two stale sentences corrected: the A7.6 note that said
`app.retrieval` was untouched and the end of the Stage 6b retrieval bullet). Production code: none. The raw benchmark JSON files were
written to the scratch folder and are not part of the repository; the tables above are the evidence.

## 12. Known limitations
- The retrieval loads every candidate quotation of the selected code before the document filter keeps some (section 7). Measured, not
  optimized.
- The pinned project keeps all its quotations on three documents; the dispersed world was added to give the document filter something to
  discriminate. Its quotations are fixture records inserted through the repository functions the commands use (which re-check references,
  digests, ranges and snapshots), not created through the application commands; `check_full` is clean on it.
- The directed cases use four code settings; the 26 codes are covered by the seeded campaigns and the empty-filter test only.
- Timings are one machine, one run of five per world, application layer only (no worker, no Qt); the first full run had a machine-wide
  speed step (section 7).
- The statement formula is derived from the current code; it will fail loudly if the retrieval's reads change, which is its purpose.
- `UX_WORKFLOWS.md` and `MVP_SCOPE.md` are unchanged: the retrieval filter is still, truthfully, not reachable in the interface.
- No query yet returns what a retrieval-filter dialog needs (the document list plus `DocumentFilterOptions` in one read).

## 13. What remains for A9 and the prerequisites for A9.2
Not done (not claimed): worker integration, the retrieval-filter dialog and summary, the context preview, full GUI acceptance, centre-area
tabs for retrieval and search, memos linked to quotations, export of a filtered retrieval, and comparative retrieval (A11).
Prerequisites for A9.2, to be decided or done there:
1. A worker **read** request that carries a `RetrievalFilter` with the code and the toggle, with the per-panel request sequence of Stage 6b.2
   (strict latest-request-wins, a reply applies only if it answers the newest request and still matches the selected code, toggle and active
   criteria).
2. One read query for the dialog: the documents (ids and names) together with `DocumentFilterOptions` in the same transaction (a nested read is
   refused by SQLite, so it needs its own function that uses `matching_document_ids`-style helpers inside one `store.read()`).
3. The interface and its Spanish terms in `UX_WORKFLOWS.md` (needs the user's approval where it touches the MVP scope): dialog, one-line
   summary, accessible names and keyboard operation, empty and error states, the four counts of `FilteredRetrieval`.
4. The rule for criteria that disappear (a deleted group or attribute, a deleted document): explicit pruning with `restricted_to` and a
   banner, as A7.6 does for the navigator filter, never silent.
5. Whether the filter is session-only (as the navigator filter) and how it relates to the navigator filter.
6. The A9.1 contracts above stay frozen: goldens unchanged, `retrieve_by_code` unchanged, the oracle and the large tests green, the architecture
   contracts intact. Re-run `tools/retrieval_filter_benchmark.py` and compare with section 7 if candidate loading is touched; decide on the
   optimization only from a measured user-visible delay, not from this table alone.
