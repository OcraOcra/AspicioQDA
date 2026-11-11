"""Split-cluster flags compared with the research oracle's recorded results (historical regression evidence).

The oracle (`tools/offsets.py`, not copied) implements a documented subset of UAX #29 on Unicode 16.0.0 data and
fails closed on text it does not support; our segmenter is regex 2026.9.29 (Unicode 18.0.0 property data, GB9c in its
UAX #29 revision 47 form; UNICODE_CONTRACT section 5). A difference is
therefore not automatically a defect. Every difference must be listed in KNOWN_DIFFERENCES with a classification:

- "rule": a UAX #29 rule the oracle's subset does not implement (for example GB9c);
- "unicode-version": a character property that changed between Unicode 16.0 and 18.0 (cite the evidence);
- "unexplained": under investigation;
- "suspected-defect": believed to be our bug.

The test fails only on a new, unclassified difference, or on a listed one that no longer occurs.
"""

import json
from pathlib import Path
from typing import Any

from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.graphemes import GraphemeBoundaries
from aspicioqda.text.limits import TextLimits

HARNESS = Path(__file__).resolve().parents[2] / "docs" / "research-baseline" / "harness"
DATA: dict[str, Any] = json.loads((HARNESS / "quotations.json").read_text(encoding="utf-8"))
LIMITS = TextLimits(max_input_bytes=1 << 20, max_code_points=1 << 20)

# quotation id -> (classification, explanation). Empty: no difference observed on this baseline.
KNOWN_DIFFERENCES: dict[str, tuple[str, str]] = {}


def _our_flags() -> dict[str, bool]:
    flags: dict[str, bool] = {}
    by_fixture: dict[str, list[dict[str, Any]]] = {}
    for q in DATA["quotations"]:
        by_fixture.setdefault(q["fixture"], []).append(q)
    for name, quotations in by_fixture.items():
        c = canonicalize((HARNESS / DATA["fixtures"][name]["raw_file"]).read_bytes(), LIMITS)
        rev = RevisionId(new_id())
        g = GraphemeBoundaries(c.text, rev)
        for q in quotations:
            check = g.check_split(CpRange(rev, c.text_sha256, CodePoint(q["start_cp"]), CodePoint(q["end_cp"])))
            flags[q["id"]] = check.is_split
    return flags


def test_differences_from_the_oracle_are_exactly_the_classified_ones() -> None:
    ours = _our_flags()
    answered = [q for q in DATA["quotations"] if q["oracle_status"] in ("OK", "NOT_REPRESENTABLE")]
    assert len(answered) == 93
    differences = {
        q["id"]: (q["split_cluster"], ours[q["id"]]) for q in answered if q["split_cluster"] != ours[q["id"]]
    }
    assert set(differences) == set(KNOWN_DIFFERENCES), f"unclassified or vanished differences: {differences}"
    for classification, explanation in KNOWN_DIFFERENCES.values():
        assert classification in ("rule", "unicode-version", "unexplained", "suspected-defect") and explanation


def test_text_the_oracle_refused_is_still_segmented() -> None:
    refused = [q for q in DATA["quotations"] if q["oracle_status"] == "UNSUPPORTED_TEXT"]
    assert len(refused) == 19
    ours = _our_flags()
    assert all(q["id"] in ours for q in refused)
    assert ours["GEN:jamo_whole"] is False  # UAX #29 GB6/GB7: L V T jamo form one cluster
