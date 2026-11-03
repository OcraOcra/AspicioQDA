# ADR-007 — Original source bytes stored inside the project

Status: **Accepted** (2026-11-01)

## Context
The original file must be retrievable byte-for-byte (FR-DOC-002, TR-INT-004). The reference product's export does not let you recover the original, because it changes line endings and appends LF (FIND-026/033, V-exp). Researchers move projects between machines and share them with supervisors; referenced external files go missing.

## Decision
- Store the imported file's bytes as a BLOB in `source_revision.original_bytes`, with its SHA-256, next to the canonical text and its SHA-256.
- No external file references in the MVP.

## Alternatives rejected
- **Path + hash only:** the project stops being self-contained; renamed or deleted files break provenance.
- **A separate media folder next to the database:** two artifacts to keep consistent, back up and copy.

## Consequences
- Project size ≈ originals + canonical text (text corpora are small; DOCX adds its packaging).
- Backups include the originals (PRIVACY_SECURITY P5).
- REFI external sources (`relative:`/`absolute:`) are reported, not imported, in M7 (IR-PKG-003).
