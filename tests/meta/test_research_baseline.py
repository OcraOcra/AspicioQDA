"""Consistency of the imported synthetic baseline (docs/research-baseline). Checks the data, not production code.

tools/check.py verifies the manifest hashes; these tests check that the recorded metadata and expectations agree
with the fixture bytes, so a later test can rely on them.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

HARNESS = Path(__file__).resolve().parents[2] / "docs" / "research-baseline" / "harness"
# Listed in quotations.json but deliberately not imported (PROVENANCE.md, "Not imported, and gaps").
EXCLUDED_FIXTURES = {"GEN_large_transcript"}


def _load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((HARNESS / "quotations.json").read_text(encoding="utf-8"))
    return data


DATA = _load()
IMPORTED = {name: meta for name, meta in DATA["fixtures"].items() if name not in EXCLUDED_FIXTURES}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_exclusions_are_exactly_the_documented_ones() -> None:
    missing = {name for name, meta in DATA["fixtures"].items() if not (HARNESS / meta["raw_file"]).exists()}
    assert missing == EXCLUDED_FIXTURES
    assert len(IMPORTED) == 16


@pytest.mark.parametrize("name", sorted(IMPORTED))
def test_fixture_files_match_recorded_metadata(name: str) -> None:
    meta = IMPORTED[name]
    raw = (HARNESS / meta["raw_file"]).read_bytes()
    canonical = (HARNESS / meta["canonical_file"]).read_bytes()
    assert _sha256(raw) == meta["raw_sha256"]
    assert _sha256(canonical) == meta["canonical_sha256"]
    text = canonical.decode("utf-8")
    assert len(text) == meta["cp_length"]
    assert len(text.encode("utf-16-le")) // 2 == meta["utf16_length"]
    assert "\r" not in text and not text.startswith("\ufeff")


def test_every_quotation_refers_to_an_imported_fixture_and_matches_its_text() -> None:
    texts = {name: (HARNESS / meta["canonical_file"]).read_text(encoding="utf-8") for name, meta in IMPORTED.items()}
    assert len(DATA["quotations"]) == 112
    for q in DATA["quotations"]:
        text = texts[q["fixture"]]
        assert 0 <= q["start_cp"] < q["end_cp"] <= len(text), q["id"]
        assert text[q["start_cp"] : q["end_cp"]] == q["text"], q["id"]


@pytest.mark.parametrize(
    ("qid", "start", "end", "split"),
    [
        ("D1", 81, 115, False),
        ("D2", 116, 156, False),
        ("C1", 81, 131, False),
        ("C2", 132, 189, False),
        ("F12_Interview_Q_graphemes:S1 ends between e and combining accent", 65, 69, True),
        ("F12_Interview_Q_graphemes:S2 first code point of ZWJ sequence", 93, 94, True),
        ("F12_Interview_Q_graphemes:S3 control", 99, 118, False),
    ],
)
def test_contract_expectations_are_recorded_as_stated(qid: str, start: int, end: int, split: bool) -> None:
    """UNICODE_CONTRACT §8 / MVP_SCOPE §4.2 values equal the imported records (cross-check of two sources)."""
    (q,) = [q for q in DATA["quotations"] if q["id"] == qid]
    assert (q["start_cp"], q["end_cp"], q["split_cluster"]) == (start, end, split)
