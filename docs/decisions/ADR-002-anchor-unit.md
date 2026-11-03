# ADR-002 — Canonical quotation anchor: code points, end exclusive, bound to a revision

Status: **Accepted** (2026-11-01)

## Context
Quotations must survive reopening, export and future toolkit changes without drifting. Research evidence (ATLAS.ti 26.2.0.35442; synthetic text projects):
- REFI-QDA exchange files use code points with exclusive ends (FIND-042/043, V-exp; Spec 1.5 §10.2, S).
- The ATLAS.ti MCP reports grapheme-cluster indices with inclusive ends, without GB9c (FIND-062/066, V-exp). This is an API view.
- The vendor stores UTF-16 element offsets plus a text-element interval (BINARY-SURVEY F1, V-bin rows; the unit reading is an inference).
- Its segmentation comes from the runtime's `StringInfo` (F2, V-bin call edges), so segment indices depend on the runtime's Unicode data (inference).
- Positions computed through a normalized copy were misplaced on import (FIND-069/083; cause hypothesized, HYP-019).

## Decision
- Store every text anchor as `[start, end)` in Unicode code points over the canonical text of one immutable `source_revision`, with the revision's `text_sha256`.
- Store a `text_snapshot` as a verification copy; the derived slice is authoritative (amends FR-QUO-002/TR-ENT-002, see MVP_SCOPE §6).
- UTF-16 and grapheme positions are derived views at boundaries only (UNICODE_CONTRACT §3, §5).

## Alternatives rejected
- **UTF-16 offsets:** couples storage to the UI toolkit and string runtime; the REFI export would need a conversion anyway.
- **Grapheme indices:** boundaries change with the Unicode version and segmenter; they can't express split-cluster selections that real tools produce (FIND-053/054).
- **Inclusive ends:** cannot express empty or adjacent ranges cleanly, and disagree with REFI.
- **No snapshot:** loses a cheap, SQL-checkable corruption detector.

## Consequences
- Each toolkit needs a UTF-16 ↔ code-point boundary map (verified in M0 S1).
- Split-cluster ranges are representable and flagged.
- REFI export needs no position conversion.
- Text editing (post-MVP) must re-anchor by appending a revision (ADR-005).
