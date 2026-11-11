# A9.3a evidence: exact bounded Unicode context windows

Branch `m1/a9`, built on `a16c113`. Scope: the pure Unicode layer only (`text/graphemes.py`, new `text/context.py`).
No application command, worker, UI, schema, dependency or ADR change. The design is the Opus A9.3a reconciliation
report (read-only review, not committed), which supersedes the original A9.3a segmentation design.

## 1. Verified baseline

* HEAD `a16c113db05669c871a144bbc0c3268e7850f163`, branch `m1/a9`, clean tree.
* `tools\check.py` before any edit: ruff format and check clean, mypy strict clean (181 files), 8 import contracts kept,
  2532 passed + 2 environmental skips (symbolic-link privilege), 72 large passed.

## 2. Observed pinned-runtime behaviour (regex 2026.9.29)

* Property data is Unicode 18.0.0; rule GB9c keeps its UAX #29 revision 47 (Unicode 17) form, which requires a preceding
  Indic consonant. Revision 49 (Unicode 18) removes that requirement.
* From the read-only review (reference files downloaded to a scratch folder, not committed): `\X` agrees with
  GraphemeBreakTest-17.0.0 in 766 of 766 cases and with GraphemeBreakTest-18.0.0 in 843 of 853; the 10 differences are
  all GB9c (test-file lines 179, 180, 659, 660, 859, 860, 871, 875, 876, 879). CPython 3.15 `iter_graphemes` shows the
  same 766/766 and the same 10 failures. These two counts were not re-measured in this increment (the reference files
  are deliberately not in the repository).
* Re-observed here on the pinned build and now pinned by tests (`test_gb9c_pinned_runtime_behaviour`, 12 cases): the ten
  GB9c sequences from the report segment as the older rule form says (for example U+094D U+0915 breaks after U+094D),
  `U+0915 U+094D U+0915` is one cluster, and `U+0915 U+1CF5 U+0915` breaks after the first consonant (Unicode 18 linker
  data with the older rule).
* Documentation: the module docstring of `text/graphemes.py`, the constant comment, one bullet in
  `docs/architecture/UNICODE_CONTRACT.md` section 5 and the docstring of `tests/regression/test_grapheme_oracle.py` say
  "Unicode 18.0.0 property data, GB9c in its revision 47 form" and do not claim full Unicode 18 UAX #29 conformance.
  `GRAPHEME_UNICODE_VERSION`, the pinned dependency and every existing assertion are unchanged.

## 3. Safe-restart predicate and proof obligations

`is_safe_restart(text, p)` is true when `p == 0`, `p == len(text)`, or `text[p]` is in the SAFE alphabet (U+0020 to U+007E,
LF, TAB) and neither exclusion applies: `text[p-1]` is `GCB=Prepend` while `text[p]` is not LF or TAB (GB9b, with GB5
keeping a break before LF and TAB), or `text[p-1]` is CR and `text[p]` is LF (GB3). Prepend comes from the same regex
build as `\X`. No pair `\X` call is used by the production predicate.

* L1 (p is a boundary): every GB rule that can join in front of a SAFE character is GB3 or GB9b, both excluded.
* L2 (restart): chains crossing p (GB9c, GB11, GB12/13) would need `text[p]` to be InCB Extend/Linker, Extend, ZWJ or
  Regional Indicator. No SAFE character is, so the boundaries after p equal p plus the boundaries of `text[p:]`.
* L3 (truncation): each rule decides position q from `text[..q]` and exactly one character on the right, so
  boundaries strictly before the slice limit are exact; the limit itself is a boundary only if it is the end of the text.
* L4 (edges): the window edges are at or outside `[low, high]`, so the quotation is never entered.
* L5 (binding to the build), permanent tests:
  * `test_every_safe_character_has_a_trivial_grapheme_property`: all 97 SAFE characters are `GCB` Other, LF or Control and
    have no ExtPict, InCB, Regional Indicator, Extend, ZWJ, SpacingMark, Prepend, CR or Hangul property.
  * `test_exhaustive_pair_segmentation_equals_the_predicate` (large): every non-surrogate code point (1,112,064) followed by
    `a`, LF and TAB (3,336,192 pairs): the pair's `\X` break equals the property predicate. 0 mismatches.
  * Property tests: the predicate equals the pair-based predicate; `safe(p)` implies p is a boundary and the boundaries
    after p equal those of `text[p:]` (L1, L2) on adversarial texts.
  * The review's one-off check over every code point and every SAFE character (107,870,208 pairs, 0 mismatches) is not
    repeated in the gate; the permanent tests above cover the properties it established.
* Mutation check (run once, mutants not kept): removing the Prepend exclusion, removing the CR-LF exclusion, widening the
  SAFE alphabet, treating the artificial slice end as a boundary, a cap off-by-one, and applying the Prepend exclusion to
  LF/TAB were each detected by the new tests. The CR-LF mutant survived the first property run, so `\r\n`, Prepend plus
  LF and Prepend plus TAB were added as atoms of the adversarial alphabet and it is now caught.

## 4. Algorithm and result contract

`locate(text, q, cap=1024) -> Located(previous, next, restart, predicate_evaluations, segmented_code_points)`:
scan `q, q-1, ..., max(0, q-cap)` for the first safe position (at most `cap + 1` evaluations); if none, everything is
`None`. Otherwise segment the slice `text[restart : min(n, q+cap+1)]` (at most `2*cap + 1` code points) with the pinned
`\X`, shift by `restart`, drop a final boundary equal to the slice limit unless the limit is `n`. `previous` is the greatest
kept boundary `<= q` (always present); `next` is the least kept boundary `>= q`, or `None`. Per call the work is at most
`3*cap + 2` and does not depend on `n`.

`context_window(text, anchor: CpRange, width=160, cap=1024) -> ContextWindow` (frozen, slots):

* `anchor` is the same object that was passed in; the quotation is never changed.
* `low = max(0, start-width)`, `high = min(n, end+width)`. Left edge is 0 if `low == 0`, else `locate(low).previous`;
  right edge is `n` if `high == n`, else `locate(high).next`. A side whose value is `None` is
  `ContextSide(UNAVAILABLE, None, "")`; there is no fallback position. Otherwise
  `ContextSide(AVAILABLE, edge, text[edge:start])` or `text[end:edge]`.
* `start_split` and `end_split` are `SplitStatus` values: `NOT_SPLIT` if `locate(x).previous == x`, `SPLIT` if
  `previous < x`, `UNDETERMINED` if `previous is None`.
* `work` is the sum over the distinct `locate` calls (at most four: low, start, end, high), so at most `4*(3*cap + 2)`,
  12,296 for the production cap. This counts segmentation work only. The binding check reads the text once.
* Errors: `RevisionMismatchError` if `sha256_text(text) != anchor.text_sha256`; `PositionOutOfRangeError` if the anchor
  ends past the text; `ValueError` for a negative width or a cap below 1.
* `text/context.py` imports no `regex`, never constructs `GraphemeBoundaries`, and does not know SQLite or Qt.

## 5. Tests, seeds and differential oracles

New: `tests/unit/test_context_window.py` (86 tests, 9 of them `large`) and a 12-case GB9c pin in
`tests/unit/test_graphemes.py`. Oracles: full `GraphemeBoundaries` (boundaries and the existing `check_split`) and a
pair-segmentation safe predicate; neither is used by production code.

* Report cases 1-9: pair-test counterexamples (`0915 094D 0915`, `0915 1CF5 0915`, `1F468 200D 1F468`,
  `1F1E6 1F1E8 1F1E6`), the ten GB9c sequences embedded in Spanish text, Prepend before printable ASCII, LF and TAB,
  CR-LF, a mark on a space, NFD, NBSP, U+2028, U+2029, U+FEFF, cap and cap+1 thresholds in both directions, the end of
  the text at `q+cap+1`, unbounded clusters (marks, 2000 L jamo, ZWJ chain, 2000 regional indicators, CJK), artificial
  slice endpoints, whole-text and width-0 windows, a quotation splitting a grapheme, partially unavailable windows.
* Case 10: harness fixtures Interview_D (with U+1F6B2), F12 (S1 65-69 and S2 93-94 split at the end, S3 99-118 not),
  X06b V1, V5 and V11, at every start position for caps 3, 16 and 1024.
* Property tests (Hypothesis, 400 examples each, no example database, explicit seeds): 9301 predicate equals the pair
  predicate; 9302 L1 and L2; 9303 `locate` equals the oracle, and UNAVAILABLE has its stated reason (no safe position in
  the scanned range, or no boundary in the forward range); 9304 whole window equals the oracle (cap 1 to 32, width 0 to 40,
  alphabet of 34 adversarial atoms plus `st.characters`); 9305 dense small alphabet with many unavailable cases; 9306 edges
  move only outward and work is bounded; 9307 long texts with a cluster longer than the budget.
* Counter independence: a recording stand-in for the compiled `\X` pattern shows the code points really segmented are at
  most `4*(2*cap + 1)` in at most four calls, for texts of 10, 5,000 and 300,000 code points and widths up to 5,000, and
  that the reported `work` is at least that. A monkeypatched `GraphemeBoundaries.__init__` that raises is never reached.
* Result of the final run: all pass (section 10).
* No disagreement with full segmentation was found, no SAFE property failed, and no counterexample was produced.

## 6. Large-document results (synthetic corpora of `tools/large_corpus.py`)

Window checks against full segmentation at positions 0, 0.5 and 0.999, quotation lengths 1, 37 and 5,000, widths 160 and
0, caps 1024 and 16; a sweep of about 1,000 positions per document at caps 1024 and 16; about 120 planned quotations per
document, whose determined split status also equals the corpus generator's independent split flags. All equal.

| Document | Code points | Windows measured (defaults) | Sides | Splits (start, end) |
|---|---|---|---|---|
| main (multi-paragraph) | 1,900,309 | 313 | all available | 297 neither, 10 end only, 6 start only |
| single paragraph | 1,000,052 | 400 | all available | 368 neither, 16 end only, 16 start only |

No UNAVAILABLE or UNDETERMINED result occurs on these documents at the production cap, because spaces are SAFE. Those
states are exercised by the targeted and property tests.

## 7. Segmentation-work measurements

Default width 160 and cap 1024; bound `4*(3*1024 + 2) = 12,296`.

| Text | Work min / max over the sample | Notes |
|---|---|---|
| 200-code-point tiny text | 177 | |
| main 1.9M | 4,104 / 4,110 (3,080 at position 0) | independent of length |
| paragraph 1.0M | 1,444 / 4,116 | independent of length |

Unit tests reach the per-call bound exactly (`work == 3*cap + 2` with a safe point at distance `cap`) and never exceed it.
Wall time per window on this machine, including the binding hash: about 15 ms (main) and 13 ms (paragraph), peak
allocation about 8 MB and 4 MB. Full segmentation of the same texts takes 1.05 s and 0.82 s and peaks at about 91 MB and
48 MB. The window time is dominated by hashing and slicing the whole text, not by segmentation; hashing 1.9M code points
alone takes about 3 ms.

## 8. Explicit limitations

* UNAVAILABLE and UNDETERMINED are terminal. They are never retried with a larger cap, snapped or guessed. Text with no
  SAFE character within `cap` code points of an edge (for example long runs of CJK, Thai or other scripts that do not use
  ASCII spaces or punctuation, or a cluster longer than the cap) gets no context on that side and an undetermined split
  status at that quotation end. The "narrower but exact" fallback (report decision D3) is not implemented.
* Segmentation correctness is relative to the pinned build, which implements the older GB9c. The predicate does not
  depend on which form is used; the pin test fails if an upgrade changes GB9c.
* The 107.9M-pair exhaustive check and the GraphemeBreakTest 766/843 counts come from the read-only review and are
  documented here, not re-run on every gate.
* The bound covers segmentation work. Verifying that the text is the anchor's revision hashes the whole text (about 3 ms
  at 1.9M code points). Each returned context string has at most `width + cap` code points.
* The CR-LF exclusion is defensive: canonical text contains no CR.
* Only the typed `CpRange` and exact strings cross the interface; no UTF-16 position or grapheme index is produced here.

## 9. A9.3b prerequisites

* `QuotationContext.split` becomes a per-end `SplitStatus` (tri-state); acceptance (iv) becomes "equals `check_split`
  whenever it is determined".
* The application layer must pass the exact revision text and the stored `CpRange`; a mismatch raises
  `RevisionMismatchError`. Decide whether to keep the per-call hash or hand `context_window` an already verified text.
* Build the window off the UI thread with the existing per-panel latest-request-wins sequence; the preview must show
  UNAVAILABLE and UNDETERMINED explicitly and never substitute viewer-side context.
* A9.2f details-window hooks (auto-close on any retrieval change) must not be bypassed.
* Logs and diagnostics must never contain context text (PRIVACY_SECURITY).
* `CONTEXT_WIDTH = 160` and `LOCATE_CAP = 1024` live in `text/context.py` and `text/graphemes.py`; changing either is an
  approval point (decision D2).

## 10. Final gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree, exit 0:

* source scan and research-baseline manifest: pass; ruff format (238 files) and ruff check: clean;
* mypy strict: no issues in 183 source files;
* import-linter: 8 contracts kept, 0 broken (`regex` is still imported only in `text/graphemes.py`);
* normal tests: 2621 passed, 2 skipped (symbolic-link privilege), 81 deselected. That is 89 more than the baseline's 2532:
  77 in `test_context_window.py` and 12 GB9c pin cases;
* large group: 81 passed (the baseline's 72 plus the 9 new large tests, including the exhaustive pair test).
