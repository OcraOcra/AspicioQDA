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
| `ui` | Windows, views, presenters, the widget↔code-point adapter, translatable Spanish strings | app, interchange, text | Presentation only: no SQL, no business rules |

Dependency direction: `ui → app → {domain, text, storage}`; `ui → interchange → {app, domain, text}`; `domain` depends on nothing. Since Stage 5.5 the import-linter layers contract reads `ui → interchange → app → (text | storage) → domain`, and the Qt-free, regex, sqlite3, public-storage-API and file-system-internals contracts also cover `interchange`. These rules are enforced by an import-linter-style check in CI (tool chosen with the stack).
Wiring: a `ProjectSession` built in one composition function owns the writer connection and passes it to the services by constructor. No container.

## 3. Commands and transactions
- Every user-level change is one command, e.g. `ImportDocuments`, `CreateQuotation`, `ApplyCode`, `RemoveCoding`, `CreateCode`, `MoveCode`, `DeleteCode`, `CreateMemo`, `LinkMemo`, `SetAttribute`, `DeleteDocument`.
- A command validates its input, opens `BEGIN IMMEDIATE` on the single writer, writes, and commits. Any error rolls back and returns a typed error. A command never leaves partial state (TR-INT-002).
- Bulk or destructive commands (import, delete document, migration) take an online backup first (DATA_MODEL §5).
- **`RemoveCoding` (Stage 5.7)** unlinks one code from one quotation: it deletes exactly the coding row named by its id, after checking it still joins the expected quotation and code (otherwise `REFERENCE_NOT_FOUND`, before any backup or write). It is destructive and there is no undo, so the UI asks for an explicit confirmation, and the command first reuses or creates a verified backup of the current state (same qualifying rule as D8-1, purpose `destructive`); if that fails, nothing changes. The quotation, the code and every other coding stay as stored; a quotation left without codes is kept and shown as "Sin código" (DATA_MODEL §4).
- Queries run on the writer connection or on an in-process read connection. They never write.
- **`EditCode` / `MoveCode` (Stage 5.8)** change one code row: its name, description, colour or parent. The id, `is_codable`, creation metadata and every coding stay as stored, so the change is global (every coding, list and new export shows it), unlike `RemoveCoding`, which is local to one quotation. The caller's view of the code is checked (a stale view is refused); invalid values, a missing parent, a cycle (the code itself or one of its descendants as parent) and sibling-name conflicts are refused before any backup or write. Overwriting stored values cannot be undone, so these are treated as destructive commands: a verified backup of the current state is reused or created first. A code gaining or losing children keeps its codability; only codable codes are applied.
- There is no autosave timer. Each command commits, so "save" is implicit and the UI shows "Guardado".

## 4. Errors
Typed errors carry a stable code, a Spanish message key, structured technical detail and the entity ids involved. Error classes: `ValidationError` (user can fix), `IntegrityError` (project problem → offer recovery), `StorageError` (I/O, lock, disk full), `UnsupportedContent` (reported by import/export), `InternalError` (bug). Errors are logged under the privacy rules (PRIVACY_SECURITY §3).

## 5. Interchange
- **Exports** read through `app` queries. They write to a temp file in the target folder, then rename atomically; on failure the temp file is removed (TR-ERR-003). Every export produces a report.
- **Basic coded-quotation export, version 1 (Stage 5.5).** "Exportar resultados…" writes Markdown (`.md`), CSV (`.csv`) or plain text (`.txt`). The exact format rules are in the `interchange.coded_quotations` module docstring; the contract is:
  - *Content.* One record per coding (code applied to a quotation): document id and name; the quotation's revision id, sequence number and canonical-text SHA-256; quotation id; `[start, end)` in code points (0-based, end exclusive); the stored `text_snapshot` exactly; quotation comment, creation time and author (id and display name); code id and name; coding id, creation time and author. Uncoded quotations are counted, not exported. Nothing is invented; no generation time is written, so the same committed state gives identical bytes (before closing and after reopening).
  - *Consistency.* Everything is read in one read transaction (rollback journal: the shared lock is held to the end, so no write commits in between). Each snapshot is compared with its revision's text at `[start, end)` and the anchor hash with the revision's; a difference refuses the export (`SNAPSHOT_MISMATCH` / `REVISION_MISMATCH`).
  - *Order.* Documents in creation order (as listed in the window), quotations by start, end, id; codings by code name (code-point order), code id, coding id.
  - *Encoding.* UTF-8 without BOM. Markdown and text use LF line ends; CSV is RFC 4180 with CRLF record ends, every field quoted, quotes doubled, line breaks inside a field kept as stored (LF).
  - *Literal text.* Markdown puts quotations, comments and multi-line or edge-white-space names in fenced code blocks whose backtick fence is longer than any backtick run inside; other names have Markdown punctuation backslash-escaped; headings never contain user text. Plain text puts the same values between delimiter lines chosen per file so they occur in no exported text. In both, the export adds exactly one LF after the content.
  - *CSV formula protection.* A cell of a user-text column (document name, quotation text, comment, code name, author names) starting with `=`, `+`, `-`, `@`, TAB or CR gets one leading apostrophe, and the row's `celdas_protegidas` column names each such column. Removing that one apostrophe restores the exact stored text; Markdown and text exports never add it.
  - *Publication.* The destination is chosen by the user. The file is written as `.aqda-export-<random>.partial` in the destination folder (created exclusively), `fsync`-ed, then renamed onto the target without replacement: an existing target is refused (`ALREADY_EXISTS`) and never overwritten. On failure only that partial file is removed, and only while it is still the file this export created. Destinations inside `<project>.backups` or `<project>.recovery` are refused. The project and its backups are only read.
  - *Privacy.* The dialog title, the start message and the completion message say the file contains verbatim research content (PRIVACY_SECURITY P6). Errors and messages carry codes and counts only.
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
