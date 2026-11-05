# Data model and persistence

Status: approved direction (2026-11-01). Schema v1 (§2) final 2026-11-04. The SQLite connection policy is ADR-004 A5b, accepted 2026-11-03 (§5). Rationale for consequential choices: ADR-002 (anchors), ADR-003 (canonical text), ADR-004 (persistence), ADR-005 (revisions), ADR-006 (identity), ADR-007 (source bytes).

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

## 2. Schema
### 2.1 Schema v1 (final 2026-11-04; M1)
Schema v1 holds only the M1 entities: `author`, `project_info`, `document`, `source_revision`, `quotation`, `code`, `coding` and the view `current_revision`. Later entities (§2.3) arrive by numbered migrations. `SCHEMA_V1` in `src/aspicioqda/storage/schema.py` is the exact executable expansion of the DDL below; a test pins its SHA-256, so any change is deliberate.

Notation (each expands to the SQL shown):
| Notation | SQL |
|---|---|
| `nonul(c)` | `instr(c, char(0)) = 0` |
| `uuid(c)` | `c GLOB` 8-4-4-4-12 lowercase hex: `'[0-9a-f]…[0-9a-f]-…'`, each position a `[0-9a-f]` class |
| `ts(c)` | `c GLOB 'YYYY-MM-DDTHH:MM:SS.mmmZ'` (each digit a `[0-9]` class; hour `[0-2][0-9]`, minute and second `[0-5][0-9]`) `AND substr(c, 12, 2) < '24' AND strftime('%Y-%m-%dT%H:%M:%fZ', c) IS c` |
| `sha256(c)` | `length(c) = 64 AND c NOT GLOB '*[^0-9a-f]*'` |
| `T(c) …` | `c TEXT NOT NULL … CHECK (nonul(c))`; `T(c) CHECK (x)` means `CHECK (nonul(c) AND (x))`; `T?(c)` is the nullable form |

```sql
-- Both set inside the creation transaction, together with the tables and the first rows.
PRAGMA application_id = 1095844929;   -- 0x41514441, "AQDA" (ADR-004)
PRAGMA user_version   = 1;

CREATE TABLE author (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(display_name) CHECK (length(display_name) >= 1)
) STRICT;
CREATE TABLE project_info (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  singleton INTEGER NOT NULL DEFAULT 1 UNIQUE CHECK (singleton = 1),
  T(name) CHECK (length(name) >= 1),
  T(description) DEFAULT '',
  T(created_at) CHECK (ts(created_at)),
  T(created_by) REFERENCES author(id) ON DELETE RESTRICT,
  T(modified_at) CHECK (ts(modified_at)),
  T(modified_by) REFERENCES author(id) ON DELETE RESTRICT
) STRICT;
CREATE TABLE document (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(name) CHECK (length(name) >= 1),
  T(description) DEFAULT '',
  -- created_at, created_by, modified_at, modified_by exactly as in project_info
) STRICT;
CREATE TABLE source_revision (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(document_id) REFERENCES document(id) ON DELETE RESTRICT,
  seq INTEGER NOT NULL CHECK (seq >= 1),
  original_bytes BLOB NOT NULL,                                   -- any bytes; never constrained
  T(original_sha256) CHECK (sha256(original_sha256)),
  T(original_filename) CHECK (length(original_filename) >= 1),
  T(source_format) CHECK (source_format IN ('txt', 'md', 'docx')),
  T?(extractor_version),                                          -- NULL for txt/md
  T(encoding) CHECK (length(encoding) >= 1),                      -- values checked in code (no rebuild for new encodings)
  had_bom INTEGER NOT NULL CHECK (had_bom IN (0, 1)),
  T(eol_style) CHECK (eol_style IN ('LF', 'CRLF', 'CR', 'mixed', 'none')),
  T(text),
  T(text_sha256) CHECK (sha256(text_sha256)),
  cp_length INTEGER NOT NULL CHECK (cp_length >= 0),
  nfc_stable INTEGER NOT NULL CHECK (nfc_stable IN (0, 1)),
  T(created_at) CHECK (ts(created_at)),
  CHECK (length(text) = cp_length),
  CHECK ((source_format = 'docx') = (extractor_version IS NOT NULL)),
  UNIQUE (document_id, seq),
  UNIQUE (id, document_id, text_sha256)
) STRICT;
CREATE TABLE quotation (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(document_id), T(revision_id), T(revision_text_sha256),
  T(anchor_kind) DEFAULT 'text' CHECK (anchor_kind = 'text'),
  start_cp INTEGER NOT NULL CHECK (start_cp >= 0),
  end_cp INTEGER NOT NULL CHECK (end_cp > start_cp),
  T(text_snapshot) CHECK (length(text_snapshot) = end_cp - start_cp),
  T(comment) DEFAULT '',
  -- created_at, created_by, modified_at, modified_by exactly as in project_info
  FOREIGN KEY (revision_id, document_id, revision_text_sha256)
    REFERENCES source_revision (id, document_id, text_sha256) ON DELETE RESTRICT
) STRICT;
CREATE TABLE code (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T?(parent_id) REFERENCES code(id) ON DELETE RESTRICT CHECK (parent_id IS NULL OR parent_id <> id),
  T(name) CHECK (length(name) >= 1),
  T?(color) CHECK (color IS NULL OR color GLOB '#[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'),
  T(description) DEFAULT '',
  is_codable INTEGER NOT NULL DEFAULT 1 CHECK (is_codable IN (0, 1)),
  -- created_at, created_by, modified_at, modified_by exactly as in project_info
) STRICT;
CREATE TABLE coding (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(quotation_id) REFERENCES quotation(id) ON DELETE CASCADE,
  T(code_id) REFERENCES code(id) ON DELETE RESTRICT,
  T(created_at) CHECK (ts(created_at)),
  T(created_by) REFERENCES author(id) ON DELETE RESTRICT,
  UNIQUE (quotation_id, code_id)
) STRICT;
CREATE UNIQUE INDEX code_sibling_name ON code (COALESCE(parent_id, ''), name);
CREATE INDEX code_by_parent ON code (parent_id);
CREATE INDEX quotation_by_revision ON quotation (revision_id, document_id, revision_text_sha256);
CREATE INDEX quotation_by_document ON quotation (document_id, start_cp, end_cp);
CREATE INDEX coding_by_code ON coding (code_id);
CREATE VIEW current_revision AS
  SELECT r.* FROM source_revision r
  WHERE r.seq = (SELECT MAX(s.seq) FROM source_revision s WHERE s.document_id = r.document_id);
```
Conventions:
- Every table is `STRICT`. Ids are lowercase canonical UUID text of any version (ADR-006); new ids are v4. Imported GUIDs are kept; REFI export writes them in uppercase.
- Timestamps are UTC ISO 8601 with millisecond precision and a `Z` suffix; impossible dates (February 30, hour 24) are rejected.
- **Every TEXT column rejects U+0000** (`nonul`). SQLite's `length()`, `GLOB` and `strftime()` stop at the first U+0000, so without it a UUID, digest or colour followed by U+0000 and other text passes its format check, and text containing U+0000 can satisfy `length(text) = cp_length` with the length of the prefix. Verified on SQLite 3.50.4 and repeated on SQLite 3.53.4, the selected runtime (Stage 4.3e; `tests/storage/test_schema.py`). `original_bytes` is a BLOB and stays unconstrained.
- Colours are lowercase `#rrggbb`. An import that lowercases a colour reports it.
- No sort-order columns: lists sort with locale collation in the UI.
- Author references are `ON DELETE RESTRICT`; no command deletes authors.
- Changing the `source_format` list, `anchor_kind` or the DOCX/extractor rule needs a table-rebuild migration (foreign keys off), which the migration runner does not support yet.

Enforcement split:
| Enforced by SQLite (schema v1) | Enforced by commands and the integrity checker (§6) |
|---|---|
| Column types; id, timestamp, digest and colour formats; U+0000 absent | Digests equal the SHA-256 of `text` and `original_bytes` |
| `length(text) = cp_length` (code points) | `end_cp ≤ cp_length`; `substr(text, start_cp + 1, end_cp - start_cp) = text_snapshot` (SQLite counts from 1, stored offsets from 0) |
| `0 ≤ start_cp < end_cp`; snapshot length = range length | The quotation's revision is the document's current revision |
| Quotation bound to its revision's id, document and `text_sha256` (composite FK) | Revisions are never updated (no UPDATE path; digests re-checked) |
| At most one `project_info` row (`singleton`) | Exactly one `project_info` row; every document has a revision |
| No code is its own parent; sibling names unique (exact comparison: NFC and NFD forms differ) | The code hierarchy is acyclic; only codable codes are applied |
| No duplicate coding; foreign keys and their delete actions | `original_filename` is a bare file name, never a path |

Differences from the 2026-11-01 draft: the quotation stores `revision_text_sha256` and its composite foreign key replaces `UNIQUE (id, document_id)` (ADR-002 binds anchors to the revision hash); `STRICT`; the format, length and U+0000 checks; the `project_info` singleton; `RESTRICT` on every author reference; explicit indexes for foreign-key lookups; and only the M1 tables are in v1.

### 2.2 Creating and opening a project file
- **Creation** (version 0 to 1) is not a migration. The file is built at `<target>.creating-<random>` in the target folder, in one transaction holding the DDL, both pragmas, the author row and the `project_info` row. It is verified (schema, `quick_check`, `foreign_key_check`, identifiers), closed, then renamed onto the target without replacing anything; the result is opened through the normal opening path. A failure before the rename removes only the files the creation made; an existing target is never replaced.
- **Opening** never writes. It refuses foreign, WAL, journal-bearing (`RECOVERY_REQUIRED`), unset-version and newer-version files before SQLite reads them (ADR-004 A5b), then requires the complete schema to equal schema v1 exactly (tables, indexes, views, triggers and their SQL; only SQLite's `sqlite_stat*` statistics tables are tolerated), `quick_check` = ok and an empty `foreign_key_check`. An older version is refused with `MIGRATION_REQUIRED`; M1 has no migrations, and each later migration runs only after a verified online backup.

### 2.3 Later milestones (draft; not in schema v1, each added by a numbered migration)
```sql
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
When these tables are finalized, they follow the §2.1 conventions (`STRICT`, format checks, U+0000 rule).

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
- One `BEGIN IMMEDIATE` transaction per command.
- Foreign keys on and verified at open.
- `application_id` + `user_version`.
- Numbered forward migrations, each in one transaction, after an online backup. A newer `user_version` → refuse to open, change nothing.
- Integrity checker (§6).
- Backups use the SQLite **online backup API** only: write to a temp file in `<project>.backups/`, verify, then rename atomically. Backups are taken on open, before import, migration and destructive commands, and on request, with rolling retention. On open, a failed integrity check offers the newest backup that passes the check.

**Decided (A5b, accepted 2026-11-03; ADR-004 holds the full text and evidence):**
- Every project connection applies and reads back: `journal_mode=DELETE`, `locking_mode=NORMAL`, `synchronous=EXTRA`, `busy_timeout=2000`, `temp_store=MEMORY`, `foreign_keys=ON`, and the hardening switches (defensive mode on, untrusted schema functions off, double-quoted strings off, triggers off, no extension loading). A mismatch refuses the open. The URI uses `mode=rw`, so opening never creates a file.
- One application-owned connection per open project serves reads and writes (`storage.ProjectStore`, owned by the application's `ProjectSession`). Commands are serialized; reads run with `query_only` set.
- A project in WAL mode, or with `-wal`/`-shm` companions, is refused and left untouched; WAL and EXCLUSIVE locking were rejected.
- A `-journal` next to a project (a crash leftover) refuses the open with `RECOVERY_REQUIRED` and changes nothing. Recovery is a separate procedure delivered in Stage 4 with the lock file.
- Identifiers: `application_id = 0x41514441` ("AQDA"), `user_version` = schema version (1 in M1). Creation and opening follow §2.2.
- `EXTRA` is not claimed to add durability over `FULL` on Windows. Network shares, sync folders and removable media are unsupported while a project is open.

**Fixed limits:**
- **Copying an open project file is an unsupported backup workflow**, whatever tests observe. The supported mechanisms are the in-app backup and copying the file after the project is closed.
- Process-kill tests show crash consistency only. **Power-loss durability** depends on the OS, drive and storage stack and is not claimed beyond SQLite's documented guarantees for the chosen `synchronous` level.
- The **lock file** `<project>.lock` (held under an operating-system lock for the session; pid, process start time, host, app version, opened_at; no user content; Stage 4) is **advisory** coordination for a friendly "already open" message, read-only open (Tier B) and stale-lock takeover. Integrity and concurrency safety rest on SQLite's own locking plus the single writer, never on the lock file.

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
