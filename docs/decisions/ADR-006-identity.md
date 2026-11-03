# ADR-006 — Identity: UUIDs for every entity, including coding assignments

Status: **Accepted** (2026-11-01)

## Context
REFI-QDA identifies every element by GUID (S), including `Coding` elements. The reference product keeps imported GUIDs, including coding GUIDs (FIND-038/046, V-exp), and keeps all entities in one GUID id space, with coding assignments as entities of their own (BINARY-SURVEY F5, V-bin).

## Decision
- Every entity has a random UUIDv4 primary key stored as lowercase canonical text: project, author, document, revision, quotation, code, **coding**, groups, memo, attribute.
- Association rows (group membership, memo links, attribute values) use composite keys.
- Imported GUIDs are kept as ids, parsed canonically (TR-ID-002). Duplicates on import are reported and remapped.
- REFI export writes uppercase GUIDs.

## Alternatives rejected
- **Integer keys with GUIDs assigned at export:** breaks identity across round trips and needs mapping tables.
- **A coding as a plain junction row without id:** cannot preserve REFI `Coding@guid` or later carry its own memo or provenance.

## Consequences
- Ids never derive from content or names (TR-ID-001).
- UNIQUE(quotation_id, code_id) still prevents duplicate codings (FR-MULTI-002).
