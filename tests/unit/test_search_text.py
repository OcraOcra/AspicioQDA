"""In-memory Unicode folding, search engine, and KWIC context tests (Stage A10.1, UNICODE_CONTRACT §6).

Includes an independent token-based brute-force Python reference oracle verifying every hit range, matched text,
total hit count, and KWIC window across all 8 boolean combinations of ``(ignore_case, ignore_diacritics, whole_word)``.
"""

import dataclasses
import unicodedata
from itertools import product
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.search import DEFAULT_KWIC_WIDTH, MAX_KWIC_WIDTH, MIN_KWIC_WIDTH, SearchQuery
from aspicioqda.text import context as context_module
from aspicioqda.text import search as search_module
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.context import SideStatus, SplitStatus, context_window, context_window_verified
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError
from aspicioqda.text.hashing import sha256_text
from aspicioqda.text.limits import TextLimits
from aspicioqda.text.search import (
    FoldedRevisionView,
    RevisionSearchPage,
    TextSearchHit,
    build_search_view,
    fold_query_text,
    search_revision,
)

REV = RevisionId(new_id())
FIXTURES = Path(__file__).resolve().parents[2] / "docs" / "research-baseline" / "harness" / "fixtures"
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
FLAGS = "\U0001f1e8\U0001f1f7\U0001f1ea\U0001f1f8"
SECRET_TEXT = "Entrevista confidencial Participante 77 sobre soberan\u00eda"
SECRET_QUERY = "confidencial Participante 77"


# --- independent brute-force reference oracle -----------------------------------------------------------------------


def _oracle_fold_piece(ch: str, *, ignore_case: bool, ignore_diacritics: bool) -> str:
    step = ch.casefold() if ignore_case else ch
    if ignore_diacritics:
        return "".join(c for c in unicodedata.normalize("NFD", step) if unicodedata.category(c) != "Mn")
    return step


def _oracle_is_word(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat[0] in ("L", "N", "M") or cat == "Pc"


def _oracle_search_ranges(
    text: str,
    query_text: str,
    *,
    ignore_case: bool,
    ignore_diacritics: bool,
    whole_word: bool,
) -> list[tuple[int, int]]:
    """Independent token-based brute-force oracle: no ``array('I')``, no ``str.find``, no ASCII fast path."""
    needle = "".join(
        _oracle_fold_piece(ch, ignore_case=ignore_case, ignore_diacritics=ignore_diacritics) for ch in query_text
    )
    assert needle, "oracle expects a query that does not fold empty"

    # Build explicit canonical tokens: [start, end, folded_piece].
    tokens: list[list[Any]] = []
    for i, ch in enumerate(text):
        piece = _oracle_fold_piece(ch, ignore_case=ignore_case, ignore_diacritics=ignore_diacritics)
        if not piece:
            if ignore_diacritics and unicodedata.category(ch) == "Mn" and tokens and tokens[-1][1] == i:
                tokens[-1][1] = i + 1
            continue
        tokens.append([i, i + 1, piece])

    matches: list[tuple[int, int]] = []
    t_idx = 0
    num_tokens = len(tokens)
    needle_len = len(needle)

    while t_idx < num_tokens:
        acc = ""
        end_idx = t_idx
        while end_idx < num_tokens and len(acc) < needle_len:
            acc += tokens[end_idx][2]
            end_idx += 1
        if acc == needle:
            c_start = int(tokens[t_idx][0])
            c_end = int(tokens[end_idx - 1][1])
            word_ok = True
            if whole_word:
                if _oracle_is_word(text[c_start]) and c_start > 0 and _oracle_is_word(text[c_start - 1]):
                    word_ok = False
                if _oracle_is_word(text[c_end - 1]) and c_end < len(text) and _oracle_is_word(text[c_end]):
                    word_ok = False
            if word_ok:
                matches.append((c_start, c_end))
                t_idx = end_idx
                continue
        t_idx += 1

    return matches


def _assert_matches_oracle(
    text: str,
    query: SearchQuery,
    *,
    cap: int = 1024,
    check_windows: bool = True,
) -> RevisionSearchPage:
    expected = _oracle_search_ranges(
        text,
        query.text,
        ignore_case=query.ignore_case,
        ignore_diacritics=query.ignore_diacritics,
        whole_word=query.whole_word,
    )
    view = build_search_view(
        text,
        REV,
        expected_sha256=sha256_text(text),
        ignore_case=query.ignore_case,
        ignore_diacritics=query.ignore_diacritics,
    )
    page = search_revision(view, query, cap=cap)
    assert page.total_hits == len(expected)
    assert [(h.anchor.start, h.anchor.end) for h in page.hits] == expected
    for hit in page.hits:
        assert hit.anchor.revision_id == REV
        assert hit.anchor.text_sha256 == view.text_sha256
        assert hit.matched_text == text[hit.anchor.start : hit.anchor.end]
        if check_windows:
            ref_window = context_window(text, hit.anchor, width=query.kwic_width, cap=cap)
            assert hit.before == ref_window.before
            assert hit.after == ref_window.after
            assert hit.start_split is ref_window.start_split
            assert hit.end_split is ref_window.end_split
    return page


# --- module contract & context_window_verified ----------------------------------------------------------------------


def test_text_search_module_has_no_forbidden_imports() -> None:
    source = Path(search_module.__file__ or "").read_text(encoding="utf-8")
    for forbidden in ("import regex", "from regex", "tempfile", "sqlite3", "PySide6", "aspicioqda.storage"):
        assert forbidden not in source


def test_context_window_verified_matches_context_window_without_rehashing(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "Inicio caf\u00e9 y cafe\u0301 con " + FAMILY + " fin."
    anchor = CpRange(REV, sha256_text(text), CodePoint(7), CodePoint(11))
    ref = context_window(text, anchor, width=25, cap=32)

    def fail_hash(_text: str) -> str:
        raise AssertionError("context_window_verified must not recompute sha256_text")

    monkeypatch.setattr(context_module, "sha256_text", fail_hash)
    got = context_window_verified(text, anchor, width=25, cap=32)
    assert got == ref

    with pytest.raises(ValueError):
        context_window_verified(text, anchor, width=-1)
    with pytest.raises(ValueError):
        context_window_verified(text, anchor, width=True)
    with pytest.raises(ValueError):
        context_window_verified(text, anchor, cap=0)
    with pytest.raises(PositionOutOfRangeError):
        context_window_verified("ab", anchor)


# --- Spanish J3 accent-insensitive fixtures -------------------------------------------------------------------------


def test_spanish_j3_accent_and_case_insensitive_fixtures() -> None:
    # Literal NFD + Mn folding per UNICODE_CONTRACT §6:
    # U+00F1 (n with tilde) decomposes in NFD to 'n' + U+0303 (Mn), so 'ninos' matches 'ni\u00f1os'
    # when ignore_diacritics=True and stays distinct when ignore_diacritics=False.
    text = (
        "La soberan\u00eda alimentaria, la Educaci\u00f3n p\u00fablica, la Educacio\u0301n c\u00edvica, "
        "la ling\u00fc\u00edstica aplicada y los ni\u00f1os de la regi\u00f3n."
    )
    view = build_search_view(text, REV, ignore_case=True, ignore_diacritics=True)

    p_sob = search_revision(view, SearchQuery("soberania"))
    assert [h.matched_text for h in p_sob.hits] == ["soberan\u00eda"]

    p_edu = search_revision(view, SearchQuery("educacion"))
    assert [h.matched_text for h in p_edu.hits] == ["Educaci\u00f3n", "Educacio\u0301n"]
    assert all(h.start_split is SplitStatus.NOT_SPLIT and h.end_split is SplitStatus.NOT_SPLIT for h in p_edu.hits)

    p_ling = search_revision(view, SearchQuery("linguistica"))
    assert [h.matched_text for h in p_ling.hits] == ["ling\u00fc\u00edstica"]

    p_ninos = search_revision(view, SearchQuery("ninos"))
    assert [h.matched_text for h in p_ninos.hits] == ["ni\u00f1os"]

    # When ignore_diacritics=False, n + tilde does not fold to n.
    view_strict_diac = build_search_view(text, REV, ignore_case=True, ignore_diacritics=False)
    assert search_revision(view_strict_diac, SearchQuery("ninos", ignore_diacritics=False)).total_hits == 0
    p_ninos_exact = search_revision(view_strict_diac, SearchQuery("NI\u00d1OS", ignore_diacritics=False))
    assert [h.matched_text for h in p_ninos_exact.hits] == ["ni\u00f1os"]


# --- NFD combining marks, stacked marks, leading orphan Mn, and SplitStatus.SPLIT honesty ---------------------------


def test_nfd_absorption_stacked_marks_and_orphan_leading_mark() -> None:
    text = "\u0301abc cafe\u0301 a\u0323\u0301 fin"
    page_abc = _assert_matches_oracle(text, SearchQuery("abc"))
    assert page_abc.total_hits == 1
    assert (page_abc.hits[0].anchor.start, page_abc.hits[0].anchor.end) == (1, 4)
    assert page_abc.hits[0].matched_text == "abc"
    assert page_abc.hits[0].start_split is SplitStatus.NOT_SPLIT

    page_cafe = _assert_matches_oracle(text, SearchQuery("Caf\u00e9"))
    assert [h.matched_text for h in page_cafe.hits] == ["cafe\u0301"]
    assert page_cafe.hits[0].end_split is SplitStatus.NOT_SPLIT

    page_stacked = _assert_matches_oracle(text, SearchQuery("a", whole_word=True))
    assert [h.matched_text for h in page_stacked.hits] == ["a\u0323\u0301"]
    assert page_stacked.hits[0].start_split is SplitStatus.NOT_SPLIT
    assert page_stacked.hits[0].end_split is SplitStatus.NOT_SPLIT


def test_ignore_diacritics_false_preserves_nfc_vs_nfd_and_reports_split_cluster_honestly() -> None:
    # Option A (UNICODE_CONTRACT §6 + ADR-003): no NFD normalization when ignore_diacritics=False.
    text = "Caf\u00e9 y cafe\u0301 fin"
    nfc_query = SearchQuery("caf\u00e9", ignore_case=True, ignore_diacritics=False)
    nfd_query = SearchQuery("cafe\u0301", ignore_case=True, ignore_diacritics=False)
    base_query = SearchQuery("cafe", ignore_case=True, ignore_diacritics=False)

    p_nfc = _assert_matches_oracle(text, nfc_query)
    assert [h.matched_text for h in p_nfc.hits] == ["Caf\u00e9"]

    p_nfd = _assert_matches_oracle(text, nfd_query)
    assert [h.matched_text for h in p_nfd.hits] == ["cafe\u0301"]

    # Matching "cafe" inside NFD "cafe\u0301" stops before U+0301 and honestly flags SplitStatus.SPLIT.
    p_base = _assert_matches_oracle(text, base_query)
    assert p_base.total_hits == 1
    hit = p_base.hits[0]
    assert hit.matched_text == "cafe"
    assert (hit.anchor.start, hit.anchor.end) == (7, 11)
    assert hit.start_split is SplitStatus.NOT_SPLIT
    assert hit.end_split is SplitStatus.SPLIT
    assert hit.after.text.startswith("\u0301")


# --- 1-to-many casefold() expansions (\u00df, \ufb01, \u0130, \ufb03) -----------------------------------------------


def test_one_to_many_casefold_rejects_partial_boundaries_and_matches_exact_canonical_ranges() -> None:
    # U+00DF -> "ss", U+FB01 -> "fi", U+FB03 -> "ffi", U+0130 -> "i\u0307"
    text = "Stra\u00dfe s\u00df a\u00df\u0301 \ufb01lm \ufb03ce \u0130stanbul"

    # Partial matches inside \u00df ("ss") are rejected; standalone "s" still matches.
    p_s = _assert_matches_oracle(text, SearchQuery("s"))
    assert [h.matched_text for h in p_s.hits] == ["S", "s", "s"]

    # Full folded match "ss" matches each \u00df cleanly, including after rejected overlap in "s\u00df"
    # and absorbing trailing combining mark in "a\u00df\u0301".
    p_ss = _assert_matches_oracle(text, SearchQuery("ss"))
    assert [h.matched_text for h in p_ss.hits] == ["\u00df", "\u00df", "\u00df\u0301"]

    # Ligatures \ufb01 -> "fi" and \ufb03 -> "ffi": partials rejected, full folded match accepted.
    assert _assert_matches_oracle(text, SearchQuery("f")).total_hits == 0
    assert _assert_matches_oracle(text, SearchQuery("ff")).total_hits == 0
    assert [h.matched_text for h in _assert_matches_oracle(text, SearchQuery("fi")).hits] == ["\ufb01"]
    assert [h.matched_text for h in _assert_matches_oracle(text, SearchQuery("ffi")).hits] == ["\ufb03"]

    # U+0130 with ignore_diacritics=True folds to "i" (single CP); with ignore_diacritics=False folds to "i\u0307".
    p_i_nodiac = _assert_matches_oracle(text, SearchQuery("i", ignore_case=True, ignore_diacritics=True))
    assert [h.matched_text for h in p_i_nodiac.hits] == ["\u0130"]

    p_i_strict = _assert_matches_oracle(text, SearchQuery("i", ignore_case=True, ignore_diacritics=False))
    assert p_i_strict.total_hits == 0

    p_idot_strict = _assert_matches_oracle(text, SearchQuery("i\u0307", ignore_case=True, ignore_diacritics=False))
    assert [h.matched_text for h in p_idot_strict.hits] == ["\u0130"]


# --- Astral emoji, ZWJ, flags, NBSP, U+2028/U+2029, and baseline fixtures -------------------------------------------


def test_astral_emoji_zwj_flags_nbsp_and_unicode_separators() -> None:
    text = f"Bicicleta \U0001f6b2\u00a0familia {FAMILY}\u2028banderas {FLAGS}\u2029fin \U0001f6b2"
    needles = (
        "\U0001f6b2",
        FAMILY,
        FLAGS,
        "familia",
        "banderas",
        "\U0001f6b2\u00a0familia",
        f"{FAMILY}\u2028banderas",
        f"{FLAGS}\u2029fin",
    )
    for needle in needles:
        for ignore_case, ignore_diacritics, whole_word in product((False, True), repeat=3):
            q = SearchQuery(
                needle,
                ignore_case=ignore_case,
                ignore_diacritics=ignore_diacritics,
                whole_word=whole_word,
                kwic_width=MIN_KWIC_WIDTH,
            )
            _assert_matches_oracle(text, q)


def _canonical_fixture(name: str) -> str:
    raw = (FIXTURES / f"{name}.raw").read_bytes()
    return canonicalize(raw, TextLimits(max_input_bytes=1 << 16, max_code_points=1 << 16)).text


@pytest.mark.parametrize(
    ("name", "needle"),
    [
        ("Interview_D_unicode", "\U0001f6b2"),
        ("F12_Interview_Q_graphemes", "a"),
        ("X06b_EXP006b_V1", "e"),
        ("X06b_EXP006b_V5", "a"),
        ("X06b_EXP006b_V11", "o"),
    ],
)
def test_research_baseline_fixtures_match_oracle_and_context_windows(name: str, needle: str) -> None:
    text = _canonical_fixture(name)
    for ignore_case, ignore_diacritics, whole_word in product((False, True), repeat=3):
        query = SearchQuery(
            needle,
            ignore_case=ignore_case,
            ignore_diacritics=ignore_diacritics,
            whole_word=whole_word,
            kwic_width=DEFAULT_KWIC_WIDTH,
        )
        _assert_matches_oracle(text, query)


# --- whole_word boundary cases --------------------------------------------------------------------------------------


def test_whole_word_boundaries_across_punctuation_accents_nbsp_underscores_and_phrases() -> None:
    text = (
        "Educaci\u00f3n (\u00bfeducaci\u00f3n?) coeducaci\u00f3n educaciones "
        "_educaci\u00f3n educaci\u00f3n_1 la\u00a0educaci\u00f3n\u00a0azul "
        "cafe\u0301 cafe\u0301s una nueva vida comienza renueva vida nueva vidal x(a)y"
    )
    p_edu = _assert_matches_oracle(text, SearchQuery("educacion", whole_word=True))
    assert [h.matched_text for h in p_edu.hits] == ["Educaci\u00f3n", "educaci\u00f3n", "educaci\u00f3n"]

    p_cafe = _assert_matches_oracle(text, SearchQuery("cafe", whole_word=True))
    assert [h.matched_text for h in p_cafe.hits] == ["cafe\u0301"]

    # With ignore_diacritics=False and whole_word=True, "cafe" does not match inside NFD "cafe\u0301" (Mn is a word CP).
    p_cafe_strict = _assert_matches_oracle(text, SearchQuery("cafe", ignore_diacritics=False, whole_word=True))
    assert p_cafe_strict.total_hits == 0

    p_phrase = _assert_matches_oracle(text, SearchQuery("nueva vida", whole_word=True))
    assert [h.matched_text for h in p_phrase.hits] == ["nueva vida"]

    # Punctuation-bounded query has non-word edges, so whole_word does not require delimiters outside "(" and ")".
    p_punct = _assert_matches_oracle(text, SearchQuery("(a)", whole_word=True))
    assert [h.matched_text for h in p_punct.hits] == ["(a)"]


# --- LOCATE_CAP unavailability & honesty ----------------------------------------------------------------------------


def test_locate_cap_unavailability_surfaces_honest_side_and_split_statuses() -> None:
    text = "\u4e00" * 50 + "\u4e01" + "\u4e00" * 50
    query = SearchQuery("\u4e01", ignore_case=False, ignore_diacritics=False, kwic_width=MIN_KWIC_WIDTH)
    page = _assert_matches_oracle(text, query, cap=4)
    assert page.total_hits == 1
    hit = page.hits[0]
    assert (hit.anchor.start, hit.anchor.end) == (50, 51)
    assert hit.matched_text == "\u4e01"
    assert hit.before.status is SideStatus.UNAVAILABLE and hit.before.edge is None and hit.before.text == ""
    assert hit.after.status is SideStatus.UNAVAILABLE and hit.after.edge is None and hit.after.text == ""
    assert hit.start_split is SplitStatus.UNDETERMINED
    assert hit.end_split is SplitStatus.UNDETERMINED


# --- skip / take pagination and lazy KWIC extraction ----------------------------------------------------------------


def test_pagination_skip_take_parity_and_lazy_kwic_extraction(monkeypatch: pytest.MonkeyPatch) -> None:
    text = " ".join(f"item{i} caf\u00e9" for i in range(12))
    view = build_search_view(text, REV, ignore_case=True, ignore_diacritics=True)
    query = SearchQuery("cafe", kwic_width=24)

    full = search_revision(view, query)
    assert full.total_hits == 12
    assert len(full.hits) == 12

    for skip in (0, 1, 5, 11, 12, 20):
        for take in (None, 0, 1, 3, 12, 50):
            page = search_revision(view, query, skip=skip, take=take)
            assert page.total_hits == full.total_hits
            expected_slice = () if take == 0 else full.hits[skip : None if take is None else skip + take]
            assert page.hits == expected_slice

    # Verify context_window_verified is called ONLY for materialized hits (0 times when take == 0).
    calls: list[CpRange] = []
    real_window = context_window_verified

    def spy_window(t: str, anchor: CpRange, width: int = 160, cap: int = 1024) -> Any:
        calls.append(anchor)
        return real_window(t, anchor, width=width, cap=cap)

    monkeypatch.setattr(search_module, "context_window_verified", spy_window)

    count_only = search_revision(view, query, skip=0, take=0)
    assert count_only.total_hits == 12 and count_only.hits == ()
    assert calls == []

    sliced = search_revision(view, query, skip=4, take=3)
    assert sliced.total_hits == 12 and len(sliced.hits) == 3
    assert len(calls) == 3
    assert [c.start for c in calls] == [h.anchor.start for h in full.hits[4:7]]


# --- immutability, error handling, strict types, and privacy sentinels ----------------------------------------------


def test_folded_view_and_result_objects_are_immutable() -> None:
    text = "Hola caf\u00e9"
    view = build_search_view(text, REV)
    assert isinstance(view, FoldedRevisionView)
    assert not hasattr(view, "__dict__")
    assert view.revision_id == REV
    assert view.text_sha256 == sha256_text(text)
    assert view.cp_length == len(text)
    assert view.ignore_case is True
    assert view.ignore_diacritics is True
    assert view.canonical_text == text
    assert view.folded_text == "hola cafe"

    with pytest.raises(AttributeError):
        view.folded_text = "x"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        del view.folded_text
    with pytest.raises(AttributeError):
        view._cp_start = None  # type: ignore[assignment]
    with pytest.raises(AttributeError):
        del view._cp_start

    page = search_revision(view, SearchQuery("cafe"))
    assert isinstance(page, RevisionSearchPage)
    assert isinstance(page.hits[0], TextSearchHit)
    with pytest.raises(dataclasses.FrozenInstanceError):
        page.total_hits = 0  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        page.hits[0].matched_text = ""  # type: ignore[misc]


def test_build_search_view_type_guards_surrogates_and_revision_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "Texto can\u00f3nico"
    digest = sha256_text(text)

    # Matching expected_sha256 succeeds.
    assert build_search_view(text, REV, expected_sha256=digest).text_sha256 == digest

    # Mismatched expected_sha256 raises RevisionMismatchError.
    with pytest.raises(RevisionMismatchError):
        build_search_view(text, REV, expected_sha256="0" * 64)

    # Lone surrogates raise ValueError without leaking text.
    with pytest.raises(ValueError) as exc_info:
        build_search_view(SECRET_TEXT + "\ud800", REV)
    assert SECRET_TEXT not in str(exc_info.value) and "Participante 77" not in str(exc_info.value)

    # 32-bit array index bound check.
    monkeypatch.setattr(search_module, "_MAX_ARRAY_CP", 5)
    with pytest.raises(ValueError):
        build_search_view("abcdef", REV)

    # Strict type guards.
    with pytest.raises(TypeError):
        build_search_view(123, REV)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_search_view("ok", 123)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_search_view("ok", REV, expected_sha256=123)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_search_view("ok", REV, ignore_case=1)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_search_view("ok", REV, ignore_diacritics=0)  # type: ignore[arg-type]


def test_fold_query_text_and_search_revision_errors_and_privacy_sentinels() -> None:
    # folds_empty when query consists solely of combining marks and ignore_diacritics=True.
    with pytest.raises(ValidationError) as exc_empty:
        fold_query_text("\u0301\u0323", ignore_case=True, ignore_diacritics=True)
    assert exc_empty.value.code is ErrorCode.INVALID_TEXT_VALUE
    assert exc_empty.value.detail == {"field": "query", "reason": "folds_empty"}

    # Same combining mark query does NOT fold empty when ignore_diacritics=False.
    assert fold_query_text("\u0301", ignore_case=False, ignore_diacritics=False) == "\u0301"

    # Strict bool guards on fold_query_text.
    with pytest.raises(TypeError):
        fold_query_text("ok", ignore_case=1, ignore_diacritics=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        fold_query_text("ok", ignore_case=True, ignore_diacritics=0)  # type: ignore[arg-type]

    # options_mismatch on search_revision (even for empty view or take=0).
    view_ci_di = build_search_view(SECRET_TEXT, REV, ignore_case=True, ignore_diacritics=True)
    for bad_query in (
        SearchQuery(SECRET_QUERY, ignore_case=False, ignore_diacritics=True),
        SearchQuery(SECRET_QUERY, ignore_case=True, ignore_diacritics=False),
        SearchQuery(SECRET_QUERY, ignore_case=False, ignore_diacritics=False),
    ):
        with pytest.raises(ValidationError) as exc_mismatch:
            search_revision(view_ci_di, bad_query, take=0)
        err = exc_mismatch.value
        assert err.code is ErrorCode.CONSTRAINT_VIOLATION
        assert err.detail == {"field": "view", "reason": "options_mismatch"}
        rendered = f"{err} {err!r} {dict(err.detail)!r}"
        assert SECRET_QUERY not in rendered and SECRET_TEXT not in rendered and "Participante 77" not in rendered

    # folds_empty inside search_revision even when view is empty and take=0.
    empty_view = build_search_view("", REV, ignore_case=True, ignore_diacritics=True)
    with pytest.raises(ValidationError) as exc_rev_empty:
        search_revision(empty_view, SearchQuery("\u0301", ignore_case=True, ignore_diacritics=True), take=0)
    assert exc_rev_empty.value.code is ErrorCode.INVALID_TEXT_VALUE
    assert exc_rev_empty.value.detail == {"field": "query", "reason": "folds_empty"}

    # Strict type and bound guards on search_revision.
    good_q = SearchQuery("hola")
    with pytest.raises(TypeError):
        search_revision("not a view", good_q)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        search_revision(view_ci_di, "not a query")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        search_revision(view_ci_di, good_q, skip=True)
    with pytest.raises(ValueError):
        search_revision(view_ci_di, good_q, skip=-1)
    with pytest.raises(TypeError):
        search_revision(view_ci_di, good_q, take=False)
    with pytest.raises(ValueError):
        search_revision(view_ci_di, good_q, take=-1)
    with pytest.raises(TypeError):
        search_revision(view_ci_di, good_q, cap=True)
    with pytest.raises(ValueError):
        search_revision(view_ci_di, good_q, cap=0)


# --- property-based reference oracle across all 8 boolean combinations ----------------------------------------------


_CORPUS_ATOMS = [
    "a",
    "A",
    "e",
    "E",
    "i",
    "I",
    "n",
    "N",
    "s",
    "S",
    "f",
    " ",
    "_",
    ".",
    ",",
    "-",
    "\u00a0",
    "\u2028",
    "\u2029",
    "\u00e9",
    "\u00c9",
    "\u00f1",
    "\u00d1",
    "\u00fc",
    "\u0301",
    "\u0323",
    "\u0303",
    "\u0345",
    "\u00df",
    "\ufb01",
    "\ufb03",
    "\u0130",
    "\U0001f6b2",
    FAMILY,
    FLAGS,
]
_QUERY_ATOMS = [
    "a",
    "e",
    "i",
    "n",
    "s",
    "ss",
    "fi",
    "ffi",
    "i\u0307",
    "\u00e9",
    "e\u0301",
    "\u00f1",
    "\u00df",
    "\ufb01",
    "\u0130",
    " ",
    "_",
    ".",
    "\U0001f6b2",
    FAMILY,
]

_TEXTS = st.lists(st.sampled_from(_CORPUS_ATOMS), min_size=0, max_size=35).map("".join)
_QUERIES = (
    st.lists(st.sampled_from(_QUERY_ATOMS), min_size=1, max_size=4)
    .map("".join)
    .filter(lambda s: not all(c.isspace() for c in s))
)
_ORACLE_SETTINGS = settings(database=None, max_examples=120, deadline=None)


@seed(10101)
@_ORACLE_SETTINGS
@given(_TEXTS, _QUERIES)
def test_property_matches_independent_oracle_across_all_8_option_combinations(text: str, query_text: str) -> None:
    for ignore_case, ignore_diacritics in product((False, True), repeat=2):
        view = build_search_view(text, REV, ignore_case=ignore_case, ignore_diacritics=ignore_diacritics)
        folded_q = "".join(
            _oracle_fold_piece(ch, ignore_case=ignore_case, ignore_diacritics=ignore_diacritics) for ch in query_text
        )
        if not folded_q:
            with pytest.raises(ValidationError) as exc_info:
                fold_query_text(query_text, ignore_case=ignore_case, ignore_diacritics=ignore_diacritics)
            assert exc_info.value.detail == {"field": "query", "reason": "folds_empty"}
            continue
        for whole_word in (False, True):
            query = SearchQuery(
                query_text,
                ignore_case=ignore_case,
                ignore_diacritics=ignore_diacritics,
                whole_word=whole_word,
                kwic_width=MIN_KWIC_WIDTH,
            )
            expected = _oracle_search_ranges(
                text,
                query_text,
                ignore_case=ignore_case,
                ignore_diacritics=ignore_diacritics,
                whole_word=whole_word,
            )
            page = search_revision(view, query, cap=16)
            assert page.total_hits == len(expected)
            assert [(h.anchor.start, h.anchor.end) for h in page.hits] == expected
            for hit in page.hits:
                assert hit.matched_text == text[hit.anchor.start : hit.anchor.end]
            # Verify KWIC window parity on the first hit (keeps runtime fast while checking every combination).
            if page.hits:
                first = page.hits[0]
                ref = context_window(text, first.anchor, width=MIN_KWIC_WIDTH, cap=16)
                assert first.before == ref.before
                assert first.after == ref.after
                assert first.start_split is ref.start_split
                assert first.end_split is ref.end_split


def test_deterministic_unicode_corpus_all_8_combinations_with_full_kwic_parity() -> None:
    corpus = (
        "\u0301Inici\u00f3 la educaci\u00f3n y Educacio\u0301n sobre soberan\u00eda, "
        "ling\u00fc\u00edstica, ni\u00f1os, Stra\u00dfe s\u00df a\u00df\u0301, "
        "\ufb01lm, \ufb03ce, \u0130stanbul, cafe\u0301 a\u0323\u0301, "
        f"\U0001f6b2\u00a0{FAMILY}\u2028{FLAGS}\u2029_fin."
    )
    queries = (
        "educacion",
        "Educaci\u00f3n",
        "cafe",
        "Caf\u00e9",
        "cafe\u0301",
        "ninos",
        "ss",
        "s",
        "fi",
        "ffi",
        "i",
        "i\u0307",
        "a",
        "\U0001f6b2",
        FAMILY,
    )
    for query_text in queries:
        for ignore_case, ignore_diacritics, whole_word in product((False, True), repeat=3):
            q = SearchQuery(
                query_text,
                ignore_case=ignore_case,
                ignore_diacritics=ignore_diacritics,
                whole_word=whole_word,
                kwic_width=MAX_KWIC_WIDTH,
            )
            _assert_matches_oracle(corpus, q, check_windows=True)
