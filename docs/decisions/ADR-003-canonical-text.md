# ADR-003 — Canonical text: UTF-8, BOM excluded, LF line endings, no Unicode normalization

Status: **Accepted** (2026-11-01)

## Context
Positions need one exact text. Research evidence (V-exp):
- the reference product removes the BOM (FIND-050);
- it converts CRLF to LF and remaps CR-counting positions (FIND-049, FIND-033);
- it keeps NFD text unnormalized (FIND-053);
- it appends one LF on export (FIND-026);
- it misplaces imported selections after the first non-NFC position (FIND-069/083).

The REFI standard requires UTF-8 plain text (S, Spec 1.5 §9.1.2) and says nothing about line endings (FIND-044). Every candidate UI toolkit represents line breaks as LF or as block separators.

## Decision
- Canonical text is produced once at import:
  1. strict UTF-8 decode;
  2. BOM removed and recorded;
  3. CRLF and lone CR → LF, style recorded;
  4. **no other change** — in particular no NFC/NFD/NFKC normalization, no trimming, no appended or removed final newline.
- `.md` is source text. `.docx` canonical text is the extracted body text (UNICODE_CONTRACT §2), with the extractor and its version recorded.
- The original bytes are always kept (ADR-007).
- Documents containing U+0000 and invalid UTF-8 are rejected with an explanation. Other encodings only by explicit user choice (Tier C).

## Alternatives rejected
- **Keep CRLF in canonical text:** widget positions would no longer match the text one-to-one, and REFI peers (the reference product) count LF. The CR information is preserved in the original bytes and `eol_style`, so nothing is lost.
- **Normalize to NFC:** changes researchers' data and repeats the class of defect observed in the reference product.
- **Keep the BOM as a character:** it is an encoding signature, not content, and counting it shifts positions (FIND-050).

## Consequences
- The import report always states BOM and EOL handling.
- "Export original" returns the exact file.
- REFI export writes canonical text exactly (no BOM, no appended LF).
- Re-extracting a DOCX is never automatic, so stored anchors never depend on extractor versions.
