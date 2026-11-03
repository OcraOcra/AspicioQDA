# ADR-005 — Immutable source revisions; document text read-only in the MVP

Status: **Accepted** (2026-11-01)

## Context
Text editing after coding is not in the MVP (FR-DOC-004).
- EXP-008r (V-exp, FIND-086): the reference product follows edits, excludes inserts at boundaries, clamps spanning deletions and **deletes** quotations whose text is fully deleted. One manual-run anomaly is unexplained (FIND-084).
- Static evidence (F4, V-bin types and call edges; behaviour inferred): edits create a new document version and remap anchors.

## Decision
- `source_revision` rows are immutable. Quotations reference a `revision_id` (with the document id, composite FK).
- The current revision is `MAX(seq)` per document. There is no `document.current_revision_id`, which avoids a circular foreign key (DATA_MODEL §3).
- In the MVP each document has exactly one revision and its text cannot be edited.

## Alternatives rejected
- **Editable text with in-place offset adjustment:** large UI and mapping cost, not requested, and the risky part is the policy for emptied or split quotations.
- **A `current_revision_id` column:** creates a document ↔ revision FK cycle that needs deferred constraints.
- **Event sourcing:** more machinery than an append-only revision table.

## Consequences
- A post-MVP edit command appends `seq + 1` and re-anchors quotations in one transaction.
- That command must decide explicitly — never silently — what happens to clamped, emptied or split quotations (EXP-008r is reference behaviour, not a requirement).
