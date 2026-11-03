# Architecture

Status: approved direction (2026-11-01). Language and toolkit are **open** (ADR-001). Everything here is stack-neutral.
Evidence tags: **V-exp** verified experiment · **V-bin** verified binary metadata · **Obs** observed vendor structure · **I** inference · **S** public standard · **DES** our design decision. Vendor observations explain risks; they are not templates.

## 1. Shape: a modular monolith
One desktop process with one SQLite project file. There are no services, event bus, CQRS, event sourcing, plugin system, DI container or query language.
Why: one user and one machine, with an offline requirement. The reference product's command/work-unit pattern (Obs, BINARY-SURVEY F6) solves a real need — atomic commands plus integrity checks. Here a plain transaction per command meets that need. Its nested transactions, commit-conflict levels and reflection-based modules (F6/F7) are not needed.

## 2. Modules
| Module | Responsibility | Depends on | Why it exists |
|---|---|---|---|
| `domain` | Entity value types, the typed `Range`, invariants and validation; no I/O | — | One set of rules for UI, storage and interchange (TR-ENT-001) |
| `text` | Decoding, canonicalization (ADR-003), hashing, code-point↔UTF-16 maps, grapheme queries, folded search view. Pure functions | domain | All Unicode decisions in one testable place (UNICODE_CONTRACT) |
| `storage` | Connection policy and the single writer, schema and migrations, query functions, integrity checker, backup, advisory lock file | domain | One home for SQL and durability (DATA_MODEL, ADR-004) |
| `app` | Commands (one transaction each) and queries returning plain DTOs and typed errors; the project session that wires the modules together | domain, text, storage | The only mutation path. Future AI, transcription or MCP features would call these same services (nothing built for them now) |
| `interchange` | CSV/XLSX/Markdown exports, HTML report (Tier B), REFI-QDA export, REFI-QDA import (M7) with fidelity report | app, domain, text | Format concerns stay out of the model; no REFI names in the schema (TR-ENT-001) |
| `ui` | Windows, views, presenters, the widget↔code-point adapter, translatable Spanish strings | app, text | Presentation only: no SQL, no business rules |

Dependency direction: `ui → app → {domain, text, storage}`; `interchange → {app, domain, text}`; `domain` depends on nothing. These rules are enforced by an import-linter-style check in CI (tool chosen with the stack).
Wiring: a `ProjectSession` built in one composition function owns the writer connection and passes it to the services by constructor. No container.

## 3. Commands and transactions
- Every user-level change is one command, e.g. `ImportDocuments`, `CreateQuotation`, `ApplyCode`, `RemoveCoding`, `CreateCode`, `MoveCode`, `DeleteCode`, `CreateMemo`, `LinkMemo`, `SetAttribute`, `DeleteDocument`.
- A command validates its input, opens `BEGIN IMMEDIATE` on the single writer, writes, and commits. Any error rolls back and returns a typed error. A command never leaves partial state (TR-INT-002).
- Bulk or destructive commands (import, delete document, migration) take an online backup first (DATA_MODEL §5).
- Queries run on the writer connection or on an in-process read connection. They never write.
- There is no autosave timer. Each command commits, so "save" is implicit and the UI shows "Guardado".

## 4. Errors
Typed errors carry a stable code, a Spanish message key, structured technical detail and the entity ids involved. Error classes: `ValidationError` (user can fix), `IntegrityError` (project problem → offer recovery), `StorageError` (I/O, lock, disk full), `UnsupportedContent` (reported by import/export), `InternalError` (bug). Errors are logged under the privacy rules (PRIVACY_SECURITY §3).

## 5. Interchange
- **Exports** read through `app` queries. They write to a temp file in the target folder, then rename atomically; on failure the temp file is removed (TR-ERR-003). Every export produces a report.
- **REFI-QDA export (Tier A):** text subset — project, users, text sources, plain-text selections, codes (hierarchy, colour, description, `isCodable`), codings, sets (when code groups exist), notes + NoteRefs. Positions are code points over canonical text (IR-SEL-001). Text is written as UTF-8 without BOM and with no LF appended (IR-TXT-001/002). Documents whose canonical text is not NFC-stable and split-cluster quotations each get a warning (FIND-069/083, IR-SEL-003). Output is validated in tests with independent checkers (TR-TEST-003). Whether the app bundles the XSDs for in-app validation depends on OQ-18 (redistribution); tests use local copies.
- **REFI-QDA import (M7, Tier C):** lenient by default, strict for tests (TR-VAL-002). The original package is archived in `import_record`. The report reconciles counts (imported + reported = elements in the file, TR-ERR-002). Known quirks of the reference product are handled knowingly and reported: CR-counting positions, BOM, appended LF, merged duplicates, `Name::value` groups, duplicated memo links (REFI spec §6, OBS-007). Import never rewrites user fields (FIND-061/067).

## 6. Extension boundaries (provision only; nothing prebuilt)
| Future capability | Provision now |
|---|---|
| Text editing | Immutable revisions + `seq` (DATA_MODEL §2); an edit command would append a revision and re-anchor in one transaction under an explicit policy (EXP-008r evidence) |
| PDF/media anchors | `quotation.anchor_kind`; kind-specific anchor tables added by migration |
| Local transcription | Produces text documents that go through the normal import command |
| Local LLM / MCP | Would call `app` services in-process under the PRIVACY_SECURITY §5 rules; no server, no plugin API now |
| Networks, co-occurrence | New tables and SQL over existing ranges |

## 7. Performance assumptions (verified in M0/M1, not assumed)
Typical corpora: tens to a few hundred documents, up to a few MB each. Document text is loaded per document. The search view is computed on demand and cached in memory. FTS5 is added only if measurements show the scan is too slow (A10).
