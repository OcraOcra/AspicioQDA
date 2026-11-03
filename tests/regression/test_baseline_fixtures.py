"""Regression coverage on the Stage 2a synthetic baseline (docs/research-baseline).

Secondary evidence only: the canonical files and metadata were produced by the M0 spike's implementation, and the
split-cluster flags by the research oracle. The specification is ADR-002/ADR-003 and UNICODE_CONTRACT; the
spec-based tests live in tests/unit. Agreement here shows two implementations match on these inputs.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.limits import TextLimits
from aspicioqda.text.positions import PositionMap

HARNESS = Path(__file__).resolve().parents[2] / "docs" / "research-baseline" / "harness"
LIMITS = TextLimits(max_input_bytes=1 << 20, max_code_points=1 << 20)
DATA: dict[str, Any] = json.loads((HARNESS / "quotations.json").read_text(encoding="utf-8"))
FIXTURES = {name: meta for name, meta in DATA["fixtures"].items() if (HARNESS / meta["raw_file"]).exists()}


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_canonicalization_matches_the_baseline(name: str) -> None:
    meta = FIXTURES[name]
    raw = (HARNESS / meta["raw_file"]).read_bytes()
    c = canonicalize(raw, LIMITS)
    assert c.text.encode("utf-8") == (HARNESS / meta["canonical_file"]).read_bytes()
    assert (c.original_sha256, c.text_sha256) == (meta["raw_sha256"], meta["canonical_sha256"])
    assert (c.cp_length, c.had_bom, c.eol_style, c.nfc_stable) == (
        meta["cp_length"],
        meta["had_bom"],
        meta["eol_style"],
        meta["nfc_stable"],
    )
    assert PositionMap(c.text, RevisionId(new_id())).u16_length == meta["utf16_length"]


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_every_baseline_quotation_round_trips_through_utf16(name: str) -> None:
    meta = FIXTURES[name]
    c = canonicalize((HARNESS / meta["raw_file"]).read_bytes(), LIMITS)
    rev = RevisionId(new_id())
    m = PositionMap(c.text, rev)
    quotations = [q for q in DATA["quotations"] if q["fixture"] == name]
    assert quotations
    for q in quotations:
        anchor = CpRange(rev, c.text_sha256, CodePoint(q["start_cp"]), CodePoint(q["end_cp"]))
        sel = m.range_to_u16(anchor)
        assert c.text.encode("utf-16-le")[2 * sel.start : 2 * sel.end].decode("utf-16-le") == q["text"], q["id"]
        assert m.range_to_cp(sel) == anchor, q["id"]


@pytest.mark.parametrize(
    ("name", "qid", "start", "end"),
    [
        ("Interview_D_unicode", "D1", 81, 115),
        ("Interview_D_unicode", "D2", 116, 156),
        ("Interview_C_crlf", "C1", 81, 131),
        ("Interview_C_crlf", "C2", 132, 189),
    ],
)
def test_contract_ranges_select_the_expected_text(name: str, qid: str, start: int, end: int) -> None:
    """UNICODE_CONTRACT §8 ranges over our canonical text select the text recorded from exp02/expected-B.json."""
    c = canonicalize((HARNESS / FIXTURES[name]["raw_file"]).read_bytes(), LIMITS)
    (q,) = [q for q in DATA["quotations"] if q["id"] == qid]
    assert c.text[start:end] == q["text"]


def test_crlf_fixture_has_no_cr_and_keeps_original_bytes() -> None:
    raw = (HARNESS / FIXTURES["Interview_C_crlf"]["raw_file"]).read_bytes()
    c = canonicalize(raw, LIMITS)
    assert b"\r\n" in raw and "\r" not in c.text
    assert c.eol_style == "CRLF"
    assert c.original_size == len(raw)
