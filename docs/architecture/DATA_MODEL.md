# Data model and persistence

Status: approved direction (2026-11-01). The SQLite locking and journal configuration is **provisional** until the M0 S6 results are reviewed (ADR-004). Rationale for consequential choices: ADR-002 (anchors), ADR-003 (canonical text), ADR-004 (persistence), ADR-005 (revisions), ADR-006 (identity), ADR-007 (source bytes).

## 1. Entities
| Entity | Purpose | Notes |
|---|---|---|
| project_info | The one project row | Name, description, audit fields. Import never overwrites the description (contrast FIND-061/067) |
| author | Local user identity for attribution | Single local user in the MVP; export privacy option (Tier C) |
| document | A source in the corpus | Name, description. Text lives in revisions |
| source_revision | Immutable content of a document | Original bytes + canonical text + hashes + canonicalization record |
| quotation | An exact passage of one revision | Code-point range + verification snapshot + comment |
| code | A codebook concept | Adjacency-list hierarchy, colour, description, `is_codable` |
| coding | Assignment of one code to one quotation | Has its own id (REFI `Coding@guid`, F5 V-bin) |
| code_group / document_group | Named sets | Code groups Tier B; document groups Tier A |
| memo, memo_link | Analytic writing and its links | Links point to exactly one of document, quotation or code; an unlinked memo is a project memo |
| attribute, document_attribute_value | Typed document metadata | Types: text, number, date, boolean; a missing value means no row |
| import_record | Archive of an imported package + fidelity report | M7 |

## 2. Schema draft (SQLite; DDL finalized in M1)
```sql
PRAGMA application_id = <fixed 32-bit value chosen in M1>;   -- marks the file type
PRAGMA user_version   = 1;                                   -- schema version

CREATE TABLE author (id TEXT PRIMARY KEY, display_name TEXT NOT NULL);
CREATE TABLE project_info (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES author(id) ON DELETE RESTRICT,
  modified_at TEXT NOT NULL, modified_by TEXT NOT NULL REFERENCES author(id) ON DELETE RESTRICT);
CREATE TABLE document (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES author(id),
  modified_at TEXT NOT NULL, modified_by TEXT NOT NULL REFERENCES author(id));
CREATE TABLE source_revision (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES document(id) ON DELETE RESTRICT,
  seq INTEGER NOT NULL CHECK (seq >= 1),
  original_bytes BLOB NOT NULL, original_sha256 TEXT NOT NULL, original_filename TEXT NOT NULL,
  source_format TEXT NOT NULL CHECK (source_format IN ('txt','md','docx')),
  extractor_version TEXT,                     -- NULL for txt/md
  encoding TEXT NOT NULL, had_bom INTEGER NOT NULL, eol_style TEXT NOT NULL,   -- LF|CRLF|CR|mixed|none
  text TEXT NOT NULL, text_sha256 TEXT NOT NULL, cp_length INTEGER NOT NULL, nfc_stable INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (document_id, seq), UNIQUE (id, document_id));
CREATE VIEW current_revision AS
  SELECT r.* FROM source_revision r
  WHERE r.seq = (SELECT MAX(seq) FROM source_revision WHERE document_id = r.document_id);
CREATE TABLE quotation (
  id TEXT PRIMARY KEY, document_id TEXT NOT NULL, revision_id TEXT NOT NULL,
  anchor_kind TEXT NOT NULL DEFAULT 'text' CHECK (anchor_kind = 'text'),
  start_cp INTEGER NOT NULL, end_cp INTEGER NOT NULL, text_snapshot TEXT NOT NULL,
  comment TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES author(id),
  modified_at TEXT NOT NULL, modified_by TEXT NOT NULL REFERENCES author(id),
  FOREIGN KEY (revision_id, document_id) REFERENCES source_revision(id, document_id) ON DELETE RESTRICT,
  CHECK (start_cp >= 0 AND end_cp > start_cp));
CREATE TABLE code (
  id TEXT PRIMARY KEY, parent_id TEXT REFERENCES code(id) ON DELETE RESTRICT,
  name TEXT NOT NULL, color TEXT, description TEXT NOT NULL DEFAULT '', is_codable INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES author(id),
  modified_at TEXT NOT NULL, modified_by TEXT NOT NULL REFERENCES author(id));
CREATE UNIQUE INDEX code_sibling_name ON code (COALESCE(parent_id, ''), name);
CREATE TABLE coding (
  id TEXT PRIMARY KEY,
  quotation_id TEXT NOT NULL REFERENCES quotation(id) ON DELETE CASCADE,
  code_id TEXT NOT NULL REFERENCES code(id) ON DELETE RESTRICT,
  created_at TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES author(id),
  UNIQUE (quotation_id, code_id));
CREATE TABLE code_group (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '');
CREATE TABLE code_group_member (
  group_id TEXT NOT NULL REFERENCES code_group(id) ON DELETE CASCADE,
  code_id TEXT NOT NULL REFERENCES code(id) ON DELETE CASCADE, PRIMARY KEY (group_id, code_id));
CREATE TABLE document_group (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '');
CREATE TABLE document_group_member (
  group_id TEXT NOT NULL REFERENCES document_group(id) ON DELETE CASCADE,
  document_id TEXT NOT NULL REFERENCES document(id) ON DELETE CASCADE, PRIMARY KEY (group_id, document_id));
CREATE TABLE memo (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, created_by TEXT NOT NULL REFERENCES author(id),
  modified_at TEXT NOT NULL, modified_by TEXT NOT NULL REFERENCES author(id));
CREATE TABLE memo_link (
  memo_id TEXT NOT NULL REFERENCES memo(id) ON DELETE CASCADE,
  document_id TEXT REFERENCES document(id) ON DELETE CASCADE,
  quotation_id TEXT REFERENCES quotation(id) ON DELETE CASCADE,
  code_id TEXT REFERENCES code(id) ON DELETE CASCADE,
  CHECK ((document_id IS NOT NULL) + (quotation_id IS NOT NULL) + (code_id IS NOT NULL) = 1));
CREATE UNIQUE INDEX memo_link_doc  ON memo_link (memo_id, document_id)  WHERE document_id  IS NOT NULL;
CREATE UNIQUE INDEX memo_link_quo  ON memo_link (memo_id, quotation_id) WHERE quotation_id IS NOT NULL;
CREATE UNIQUE INDEX memo_link_code ON memo_link (memo_id, code_id)      WHERE code_id      IS NOT NULL;
CREATE TABLE attribute (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
  type TEXT NOT NULL CHECK (type IN ('text','number','date','boolean')));
CREATE TABLE document_attribute_value (
  document_id TEXT NOT NULL REFERENCES document(id) ON DELETE CASCADE,
  attribute_id TEXT NOT NULL REFERENCES attribute(id) ON DELETE CASCADE,
  value TEXT NOT NULL,                        -- canonical per type: decimal '.', ISO date, 'true'|'false'
  PRIMARY KEY (document_id, attribute_id));
-- M7: CREATE TABLE import_record (id TEXT PRIMARY KEY, kind TEXT NOT NULL, original_bytes BLOB NOT NULL,
--                                 report_json TEXT NOT NULL, created_at TEXT NOT NULL);
```
Conventions:
- Ids are lowercase canonical UUID text (ADR-006). Imported GUIDs are kept; REFI export writes them in uppercase.
- Timestamps are UTC ISO 8601 with millisecond precision and a `Z` suffix.
- No sort-order columns: lists sort with locale collation in the UI.

## 3. Insertion strategy (no FK cycle)
There is deliberately no `document.current_revision_id`; the current revision is `MAX(seq)` (view `current_revision`).
- `ImportDocument` is one `BEGIN IMMEDIATE` transaction: insert `document`, insert `source_revision(seq = 1)`, commit.
- The invariant "every document has ≥ 1 revision" is enforced by that command and checked by the integrity checker; an FK cannot express it.
- MVP invariant: every quotation references its document's current revision (text is read-only, ADR-005).

## 4. Cascade audit
| Action | Database | Command | Preserved |
|---|---|---|---|
| Delete document | RESTRICT from revisions and quotations blocks a bare delete | Confirm with counts → backup → delete memo links, codings, quotations, attribute values, group memberships, revisions, then the document — in one transaction | Memos, codes |
| Delete quotation | Its codings and memo links cascade | Confirm with counts | Memos, codes, source |
| Remove the last coding of a quotation | — | Quotation remains, shown as "sin código" (filterable) | Quotation |
| Delete code | RESTRICT from codings and child codes | Confirm → re-parent children to the deleted code's parent → delete its codings → delete the code | Quotations, memos, other codes |
| Delete memo | Its links cascade | Confirm | All linked entities |
| Delete group / attribute | Memberships / values cascade | Confirm with counts | Documents, codes |
No path deletes source bytes or quotations as a side effect. Contrast: the reference product deletes a quotation when its whole text is deleted (FIND-086, V-exp). `PRAGMA foreign_keys` must read 1 after opening, or the project is refused.

## 5. Persistence policy (ADR-004)
**Decided (A5a):**
- One SQLite file per project, and that file is the project.
- One transaction per command. `synchronous` is FULL or EXTRA, chosen after S6.
- Foreign keys on and verified at open.
- `application_id` + `user_version`.
- Numbered forward migrations, each in one transaction, after an online backup. A newer `user_version` → refuse to open, change nothing.
- Integrity checker (§6).
- Backups use the SQLite **online backup API** only: write to a temp file in `<project>.backups/`, verify, then rename atomically. Backups are taken on open, before import, migration and destructive commands, and on request, with rolling retention. On open, a failed integrity check offers the newest backup that passes the check.

**Provisional until S6 is reviewed (A5b):**
- `locking_mode=NORMAL` with one application-owned writer connection (commands serialized; `BEGIN IMMEDIATE`; `busy_timeout`).
- `journal_mode=DELETE` (single file at rest; works with network shares within SQLite's limits). WAL and EXCLUSIVE are evaluated as alternatives.

**Fixed limits:**
- **Copying an open project file is an unsupported backup workflow**, whatever tests observe. The supported mechanisms are the in-app backup and copying the file after the project is closed.
- Process-kill tests show crash consistency only. **Power-loss durability** depends on the OS, drive and storage stack and is not claimed beyond SQLite's documented guarantees for the chosen `synchronous` level.
- The **lock file** `<project>.lock` (pid, host, app version, opened_at; no user content) is **advisory** coordination for a friendly "already open" message, read-only open (Tier B) and stale-lock takeover. Integrity and concurrency safety rest on SQLite's own locking plus the single writer, never on the lock file.

## 6. Integrity checker
Runs on open (fast subset), on demand, and in tests. It only reads and it lists violations with entity ids.
- Storage: `PRAGMA quick_check` (full `integrity_check` on demand) and `PRAGMA foreign_key_check`.
- Revisions: `sha256(text) = text_sha256`, character length = `cp_length`, `sha256(original_bytes) = original_sha256`.
- Quotations: `substr(text, start_cp + 1, end_cp - start_cp) = text_snapshot` (SQLite counts characters, i.e. code points, for UTF-8 text), `end_cp ≤ cp_length`, revision is current.
- Codes: hierarchy acyclic (recursive CTE).
- Documents: every document has a revision.
- Attributes: values parse according to their type.
- Text: U+0000 never present (rejected at import because SQLite text functions stop at NUL).

## 7. Provisions for deferred features (nothing prebuilt)
| Deferred | Provision |
|---|---|
| Text editing (Tier D) | `seq` + immutable revisions; a future edit command appends a revision and re-anchors quotations transactionally with an explicit policy for clamped, emptied and split quotations (EXP-008r V-exp; no silent deletion) |
| Cases | Migration adds `case`, `case_document` and a `case_id` target for attribute values |
| PDF/media anchors | `anchor_kind` + kind-specific anchor tables by migration |
| Relation types / networks | New tables by migration (relation types first-class, OBS-007) |
| REFI import | `import_record`; every REFI text-subset entity maps 1:1 onto §2 tables. Variables → attributes. A Case with one source → that document's attributes. Multi-source cases → document group + report. Links/Graphs → reported and archived |

## 8. Representation responsibilities
| Representation | Role | Never used for |
|---|---|---|
| `original_bytes` | Immutable archive of the imported file; "export original" | Positions, display, search |
| `text` (canonical) | Sole basis for positions, display, search and all exports. Derived once (ADR-003) and never re-derived automatically, even if an extractor changes | — |
| `text_snapshot` | Verification copy | Truth (the derived slice wins) |
| REFI `sources/<GUID>.txt` | Canonical text exactly. DOCX originals are not embedded in the MVP (reported) | — |
| CSV/XLSX/Markdown exports | Canonical slices plus document, code-point range and revision hash | — |
| `import_record` | Archive of an imported package and its report | Live data |
