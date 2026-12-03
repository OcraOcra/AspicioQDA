# Data model and persistence

Status: approved direction (2026-11-01). Schema v1 (§2.1) final 2026-11-04. Schema v2 (§2.3: document groups and typed attributes) implemented 2026-11-09 (Stage A7.2b) with its explicit migration (Stage A7.2c). Schema v3 (§2.6: analytic memos and memo links) implemented 2026-12-02 (Stage A8.1) with its explicit `2 → 3` (and chained `1 → 2 → 3`) migration. The SQLite connection policy is ADR-004 A5b, accepted 2026-11-03 (§5). Rationale for consequential choices: ADR-002 (anchors), ADR-003 (canonical text), ADR-004 (persistence), ADR-005 (revisions), ADR-006 (identity), ADR-007 (source bytes).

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
| code_group / document_group | Named sets | Code groups Tier B; document groups Tier A (`document_group` and `document_group_member` exist since schema v2; see §2.3. The application does not create or edit them yet) |
| memo, memo_link | Analytic writing and its links | Links point to exactly one of document, quotation or code; an unlinked memo is a project memo. Tables exist since schema v3 (§2.6); full CRUD, evidence navigation, and UI implemented in Milestone M4 / A8 (Stages A8.1–A8.3) |
| attribute, document_attribute_value | Typed document metadata | Types: text, number, date, boolean; a missing value means no row. Tables exist since schema v2 (§2.3); the application defines attributes and edits document values since Stage A7.4 (ARCHITECTURE §3), with filtering of the **Documentos** list by attribute since Stage A7.6 (read-only, exact equality of the canonical text; no schema change) and filtering of the coded-quotation retrieval still to come (A9) |
| import_record | Archive of an imported package + fidelity report | M7 |

## 2. Schema
### 2.1 Schema v1 (final 2026-11-04; M1)
Schema v1 holds only the M1 entities: `author`, `project_info`, `document`, `source_revision`, `quotation`, `code`, `coding` and the view `current_revision`. Later entities (§2.3, §2.6) arrive by numbered migrations. `SCHEMA_V1` in `src/aspicioqda/storage/schema.py` is the exact executable expansion of the DDL below; a test pins its SHA-256, so any change is deliberate.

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
- **Creation** (version 0 to the current schema version; v3 since Stage A8.1) is not a migration. The file is built at `<target>.creating-<random>` in the target folder, in one transaction holding the DDL, both pragmas, the author row and the `project_info` row. It is verified (schema, `quick_check`, `foreign_key_check`, identifiers), closed, then renamed onto the target without replacing anything; the result is opened through the normal opening path. A failure before the rename removes only the files the creation made; an existing target is never replaced.
- **Opening** never writes. It refuses foreign, WAL, journal-bearing (`RECOVERY_REQUIRED`), unset-version and newer-version files before SQLite reads them (ADR-004 A5b), then requires the complete schema to equal the current schema version exactly (tables, indexes, views, triggers and their SQL; only SQLite's `sqlite_stat*` statistics tables are tolerated), `quick_check` = ok and an empty `foreign_key_check`. An older version is refused with `MIGRATION_REQUIRED` (opening never migrates); a migration is a separate, explicit operation that runs only after the user consented and only after a verified online backup (§2.5, §2.6, §5).

### 2.3 Schema v2: document groups and typed document attributes (implemented; Stage A7.2b)
Schema v2 is `SCHEMA_V1` followed by the step `SCHEMA_V2_STEP` (`document_groups_attributes`, `user_version = 2`) in `src/aspicioqda/storage/schema.py`; a test pins the step's SHA-256 (`745fb726ed40da8f1f3396a3b5a32f2c82ea792cb7b40fe9ff74575e394240d6`) next to the v1 pin. The step is **additive**: four tables and four indexes; no existing table, column, row, index or view changes. A new project is built from v1 plus the step in one creation transaction; a v1 project receives the same statements through the migration of §2.5, and the migration engine requires the migrated schema to equal a fresh one object for object, SQL text included. It uses the notation of §2.1 (`AUDIT` is `created_at`, `created_by`, `modified_at`, `modified_by` as in `project_info`; the `strict`, UUID, timestamp and U+0000 rules of §2.1 apply to every column).
```sql
CREATE TABLE document_group (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(name) CHECK (length(name) >= 1),
  T(description) DEFAULT '',
  -- AUDIT
) STRICT;
CREATE UNIQUE INDEX document_group_name ON document_group (name);            -- exact code-point comparison
CREATE TABLE document_group_member (
  T(group_id) REFERENCES document_group(id) ON DELETE CASCADE,
  T(document_id) REFERENCES document(id) ON DELETE RESTRICT,
  -- created_at, created_by (a membership is never edited)
  PRIMARY KEY (group_id, document_id)
) STRICT;
CREATE INDEX document_group_member_by_document ON document_group_member (document_id);
CREATE TABLE attribute (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(name) CHECK (length(name) >= 1),
  T(value_type) CHECK (value_type IN ('text', 'number', 'date', 'boolean')),
  T(description) DEFAULT '',
  -- AUDIT
  UNIQUE (id, value_type)                                                     -- parent key of the typed foreign key
) STRICT;
CREATE UNIQUE INDEX attribute_name ON attribute (name);
CREATE TABLE document_attribute_value (
  T(document_id) REFERENCES document(id) ON DELETE RESTRICT,
  T(attribute_id),
  T(value_type) CHECK (value_type IN ('text', 'number', 'date', 'boolean')),
  T(value) CHECK (length(value) >= 1),
  -- AUDIT
  PRIMARY KEY (document_id, attribute_id),
  FOREIGN KEY (attribute_id, value_type) REFERENCES attribute (id, value_type) ON DELETE CASCADE,
  CHECK (
       (value_type = 'text' AND length(value) <= 1000)
    OR (value_type = 'boolean' AND value IN ('true', 'false'))
    OR (value_type = 'date' AND value GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                            AND substr(value, 1, 4) <> '0000' AND date(value) IS value)
    OR (value_type = 'number' AND value NOT GLOB '*[^0-9.-]*' AND value NOT GLOB '?*-*' AND value NOT GLOB '*.*.*'
                              AND value GLOB '*[0-9]' AND value NOT GLOB '.*' AND value NOT GLOB '-.*'
                              AND value NOT GLOB '0[0-9]*' AND value NOT GLOB '-0[0-9]*' AND value NOT GLOB '*.*0'
                              AND value <> '-0' AND length(replace(replace(value, '-', ''), '.', '')) <= 28))
) STRICT;
CREATE INDEX document_attribute_value_by_attribute ON document_attribute_value (attribute_id, value_type, value);
```
Design:
- Document groups are **flat** (no hierarchy), a document may be in any number of groups or none, and a group may be empty. Names are unique by exact stored text: NFC and NFD spellings, and different cases, are different names (as code sibling names, §2.1). There is no sort-order column; lists sort with locale collation.
- An attribute is defined once per project and has one of four types; a document has at most one value per attribute. **A missing value is the absence of a row**: never an empty string, and for a boolean never `false`.
- The composite foreign key `(attribute_id, value_type)` makes SQLite itself guarantee that every stored value has its attribute's type; with triggers disabled by the connection policy it is the only cross-table rule SQLite can enforce. As a consequence the type of an attribute that has values cannot be changed (the update violates the key); the database allows it while the attribute has no values, and refusing it is the later command's rule.
- References to documents are `RESTRICT`: a document with memberships or values cannot be deleted by a bare `DELETE`; the delete-document command removes them explicitly, as §4 says. Memberships go with their group, values go with their attribute (`CASCADE`), and no group or attribute command touches documents, revisions, quotations, codings or source bytes.
- No triggers. Differences from the 2026-11-01 draft: `STRICT`, format and U+0000 checks; audit columns; `RESTRICT` instead of `CASCADE` from `document`; `value_type` (renamed from `type`) repeated on the value for the composite key; `description` on groups and attributes; explicit named unique indexes.
- Only values of the types above exist; the checks run with `trusted_schema = OFF` (built-in deterministic functions only).

The still-drafted tables (not implemented; each will be added by a numbered migration; `memo` and `memo_link` moved to implemented schema v3 in §2.6):
```sql
CREATE TABLE code_group (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '');
CREATE TABLE code_group_member (
  group_id TEXT NOT NULL REFERENCES code_group(id) ON DELETE CASCADE,
  code_id TEXT NOT NULL REFERENCES code(id) ON DELETE CASCADE, PRIMARY KEY (group_id, code_id));
-- M7: CREATE TABLE import_record (id TEXT PRIMARY KEY, kind TEXT NOT NULL, original_bytes BLOB NOT NULL,
--                                 report_json TEXT NOT NULL, created_at TEXT NOT NULL);
```
When these tables are finalized, they follow the §2.1 conventions (`STRICT`, format checks, U+0000 rule).


### 2.4 Typed canonical values and their enforcement
A stored value is always the **canonical text** of its type, so equality is text equality and no reader guesses a format. Locale parsing (`3,5`, `07/11/2026`) belongs to the UI, never to storage. The rules live twice, independently: in the CHECK above and in `domain/attribute_values.py`, and `tests/storage/test_schema_v2.py` proves they accept exactly the same values (about 100,000 generated and boundary inputs per run; an exploration of about 1.1 million found no disagreement).

| Type | Canonical form | Refused (never repaired, rounded or normalized) |
|---|---|---|
| `text` | 1 to 1000 code points, exactly as given | empty text; more than 1000 code points (astral characters count once); U+0000; lone surrogates. Whitespace-only text is valid; there is no trimming, no NFC/NFD change, no line-ending conversion (NFC and NFD spellings are different values) |
| `number` | exact decimal `-?(0\|[1-9][0-9]*)(\.[0-9]*[1-9])?`, ASCII digits, at most 28 digit characters | `-0`; `1.50`, `1.0`, `0.0`; `+1`; leading zeros; `1e3`; thousands separators; `.5`, `5.`; non-ASCII digits; more than 28 digits. Never converted to a float; readers use `decimal.Decimal(text)` (exact) |
| `date` | `YYYY-MM-DD`, a real proleptic Gregorian date, years 0001 to 9999 | partial, compact and week dates; year 0000; impossible dates (`2026-02-30`, `1900-02-29`) |
| `boolean` | `true` or `false` | any other spelling; a missing value is not `false` |

The limits (1000 code points, 28 digits) are part of the frozen DDL: changing one later needs a table-rebuild migration, which the migration runner does not support yet (§2.1).

### 2.5 Forward migrations (`1 → 2` and `2 → 3`) and their consequences
The production chain (`storage/migrations.py`) began with step `1 → 2` `document_groups_attributes` (Stage A7.2c) and now chains step `2 → 3` `memos` (§2.6, Stage A8.1), applied only by `migrate_project` and only after the user consented (ARCHITECTURE §3, *Migrate and open*). Ordinary opening refuses any older-version project (`MIGRATION_REQUIRED`) and never migrates.
- **What the engine does** (existing, ADR-004 A5a): under the project lock it opens the source with every opening safeguard, requires the exact source schema of the file's version, `integrity_check`, `foreign_key_check` and one project row; takes a **verified online backup** (purpose `migration`, `-migration-v<source>-` in its file name) and issues single-use evidence for exactly that artifact; runs the source checker of the file's own version (`check_full_v1` for v1, `check_full_v2` for v2; corruption or violations refuse the migration, review findings do not); applies each step in its own `BEGIN IMMEDIATE` transaction, sets `user_version` to the step's target version, verifies the version, the exact target schema and an empty `foreign_key_check` **before** COMMIT. A failure before COMMIT rolls back that step; a commit whose outcome is unknown is reported as such and never retried.
- **What the session adds** (Stage A7.2c; generalized to reached version in Stage A8.1): after COMMIT it opens the migrated file, runs the full integrity check of the version reached (`PRODUCTION_MIGRATIONS.source_check(result.to_version)` — `check_full_v3` when reaching v3; complete, no corruption, no violation) and only then delivers the project. If that check or the opening fails, the project **is** at the version reached (the session says so, with `reached_version`), is closed, and its verified pre-migration backup is kept; nothing is restored or retried automatically.
- **Preserved exactly:** document ids, source revisions (original bytes, canonical text, hashes), quotations (code-point ranges and snapshots), codings, codes, authors, the project row and `nfc_stable` (plus all v2 groups and attribute values during `2 → 3`): every step adds tables and touches no existing row (tests compare every existing table byte for byte before and after).
- **Compatibility:** a migrated project is at the current schema version (v3 since Stage A8.1); builds that only know an earlier version refuse it (`FUTURE_SCHEMA_VERSION`) and change nothing. There is no downgrade: the way back is the verified pre-migration backup (§5). A project is migrated only by explicit consent; a file with a newer version, a damaged source, a pending recovery or a lock held elsewhere is never offered the migration.
- **Fresh and migrated are the same:** tests build fresh v3 projects and migrated projects (`1 → 2 → 3` and `2 → 3`) and compare every `sqlite_schema` row, the identifiers and the pragmas.

### 2.6 Schema v3: analytic memos and memo links (implemented; Stage A8.1)
Schema v3 (`CURRENT_SCHEMA_VERSION = 3`) is `SCHEMA_V1` + `SCHEMA_V2_STEP` followed by the step `SCHEMA_V3_STEP` (`memos`, `user_version = 3`) in `src/aspicioqda/storage/schema.py`; `tests/storage/test_schema_v3.py` pins the step's SHA-256 (`c487220b5a070b8c7836b444071090237a02fcb2f589db37ec13fdd27e6d8e2f`) next to the v1 and v2 pins. The step is **additive**: two tables (`memo`, `memo_link`) and seven indexes; no existing v1 or v2 table, column, row, index or view changes. A new project is built from v1 + v2 + v3 in one creation transaction; a v2 project migrates via `2 → 3` and a v1 project migrates via chained `1 → 2 → 3` through the migration engine of §2.5. It uses the notation of §2.1 (`AUDIT` is `created_at`, `created_by`, `modified_at`, `modified_by` as in `project_info`; the `STRICT`, UUID, timestamp and U+0000 rules of §2.1 apply to every column).
```sql
CREATE TABLE memo (
  T(id) PRIMARY KEY CHECK (uuid(id)),
  T(title) CHECK (length(title) >= 1),
  T(body) DEFAULT '',
  -- AUDIT (author refs ON DELETE RESTRICT)
) STRICT;
CREATE TABLE memo_link (
  T(memo_id) REFERENCES memo(id) ON DELETE CASCADE,
  T?(document_id) REFERENCES document(id) ON DELETE RESTRICT,
  T?(quotation_id) REFERENCES quotation(id) ON DELETE RESTRICT,
  T?(code_id) REFERENCES code(id) ON DELETE RESTRICT,
  -- created_at, created_by (a link is never edited; author ref ON DELETE RESTRICT)
  CHECK ((document_id IS NOT NULL) + (quotation_id IS NOT NULL) + (code_id IS NOT NULL) = 1)
) STRICT;
CREATE UNIQUE INDEX memo_link_doc ON memo_link (memo_id, document_id) WHERE document_id IS NOT NULL;
CREATE UNIQUE INDEX memo_link_quo ON memo_link (memo_id, quotation_id) WHERE quotation_id IS NOT NULL;
CREATE UNIQUE INDEX memo_link_code ON memo_link (memo_id, code_id) WHERE code_id IS NOT NULL;
CREATE INDEX memo_link_by_memo ON memo_link (memo_id);
CREATE INDEX memo_link_by_document ON memo_link (document_id);
CREATE INDEX memo_link_by_quotation ON memo_link (quotation_id);
CREATE INDEX memo_link_by_code ON memo_link (code_id);
```
Design:
- Memo titles are **not unique** (ADR-006; identity is `memo.id`). Both `title` and `body` are stored verbatim with no trimming and no Unicode normalization (`body` defaults to `''`). Application commands (`domain/memos.py`) additionally require `title` to be 1 to 128 code points and not whitespace-only.
- An unlinked memo is a project memo; a memo may link to any number of documents, quotations and codes. The `CHECK` enforces that every `memo_link` row points to exactly one target, and the three partial unique indexes (`memo_link_doc`, `memo_link_quo`, `memo_link_code`) refuse duplicate `(memo_id, target_id)` links.
- **Foreign-key delete actions (matching §4 and the v2 precedent):** `ON DELETE CASCADE` applies **only** to `memo_id` (deleting a memo removes only its `memo_link` rows and never touches linked documents, revisions, quotations or codes). References to targets — `document_id`, `quotation_id`, and `code_id` — are all **`ON DELETE RESTRICT`** (and `created_by`/`modified_by` reference `author(id) ON DELETE RESTRICT`). A bare SQL `DELETE` on a document, quotation or code with memo links is therefore refused by SQLite; application delete commands (`delete_document`, `delete_quotation`, `delete_code`) explicitly remove the relevant `memo_link` rows inside their `BEGIN IMMEDIATE` transaction after taking the mandatory pre-destructive backup.
- Four non-partial lookup/FK indexes (`memo_link_by_memo`, `memo_link_by_document`, `memo_link_by_quotation`, `memo_link_by_code`) support memo and reverse-target queries as well as SQLite's parent-delete foreign-key checks without full table scans.
- No triggers and no new views; compatible with `trusted_schema = OFF`.
- Differences from the 2026-11-01 draft: `STRICT`, UUID/timestamp/U+0000 checks; `created_at`/`created_by` audit columns on `memo_link`; **`ON DELETE RESTRICT`** on `document_id`, `quotation_id`, `code_id` and `author(id)` (replacing the draft's `ON DELETE CASCADE` on targets); and the four non-partial indexes (`memo_link_by_memo`, `memo_link_by_document`, `memo_link_by_quotation`, `memo_link_by_code`).
- Multi-step migration (`1 → 2 → 3`): if step `2 → 3` fails after `1 → 2` committed, the project legitimately remains at v2, the error and UI truthfully report `reached_version = 2` (never claiming the file was unchanged), and the verified pre-migration v1 backup stays untouched.

## 3. Insertion strategy (no FK cycle)
There is deliberately no `document.current_revision_id`; the current revision is `MAX(seq)` (view `current_revision`).
- `ImportDocument` is one `BEGIN IMMEDIATE` transaction: insert `document`, insert `source_revision(seq = 1)`, commit.
- The invariant "every document has ≥ 1 revision" is enforced by that command and checked by the integrity checker; an FK cannot express it.
- MVP invariant: every quotation references its document's current revision (text is read-only, ADR-005).

## 4. Cascade audit
| Action | Database | Command | Preserved |
|---|---|---|---|
| Delete document | `RESTRICT` from revisions, quotations, group memberships (v2), attribute values (v2), and memo links (`memo_link.document_id`, v3) blocks a bare delete | Confirm with counts → backup → delete memo links, codings, quotations, attribute values, group memberships, revisions, then the document — in one `BEGIN IMMEDIATE` transaction | Memos, codes, groups, attributes |
| Delete quotation | Codings cascade (`coding.quotation_id ON DELETE CASCADE`); `RESTRICT` from `memo_link.quotation_id` blocks a bare delete | Confirm with counts → backup → delete its `memo_link` rows, then delete the quotation (codings cascade) — in one `BEGIN IMMEDIATE` transaction | Memos, codes, source |
| Remove the last coding of a quotation | — | Quotation remains, shown as "sin código" (filterable) | Quotation |
| Delete code | `RESTRICT` from codings, child codes, and `memo_link.code_id` blocks a bare delete | Confirm with counts → backup → re-parent children to the deleted code's parent → delete its `memo_link` rows and codings → delete the code — in one `BEGIN IMMEDIATE` transaction | Quotations, memos, other codes |
| Delete memo | Its links cascade (`memo_link.memo_id ON DELETE CASCADE`) | Confirm with link count → backup → delete memo (links cascade) — in one `BEGIN IMMEDIATE` transaction | All linked entities (documents, revisions, quotations, codes) |
| Delete group / attribute | Memberships / values cascade | Confirm with counts | Documents, codes |
| Delete document (schema v2 / v3) | Memberships, attribute values (v2), and memo links (`memo_link.document_id`, v3) reference documents with `ON DELETE RESTRICT`, so a bare delete is refused until the command removes them explicitly | The delete-document row above already lists them | Groups, attributes, memos |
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
- Identifiers: `application_id = 0x41514441` ("AQDA"), `user_version` = schema version (1 in M1, 2 in A7, 3 in M4/A8). Creation and opening follow §2.2.
- `EXTRA` is not claimed to add durability over `FULL` on Windows. Network shares, sync folders and removable media are unsupported while a project is open.

**Migration backup and manual recovery of a v1 project (Stage A7.2c).**
- *Backup.* A migration takes a verified online backup first (purpose `migration`; the file `<stamp>-migration-v1-<random>.aqda-backup` and its manifest `<same name>.json` in `<project>.backups`). The manifest records the file name, size, `sha256`, project id and schema version 1. The artifact is a complete SQLite file with the project's `application_id` and `user_version = 1`: it is directly usable as a v1 project, with no unpacking and no required extension. Backups are never deleted (retention is unapproved).
- *There is no restore function in the application*, and none restores automatically. Manual procedure, verified by `test_the_documented_manual_recovery_of_the_v1_project_works` on synthetic data:
  1. Close AspicioQDA (copying an open project is unsupported).
  2. Open the folder `<project>.aspicio.backups` next to the project file and find the `-migration-v1-` file and its `.json` manifest.
  3. Optional check: `certutil -hashfile "<backup file>" SHA256` must print the manifest's `sha256`.
  4. **Copy** (never move) the backup file to a **new** name outside the backups folder, for example `Proyecto-formato1.aspicio`. Never overwrite the migrated project or the backup.
  5. The copy is a format-1 project with every document, revision, original byte, quotation and coding as before the migration. A build that knows v2 opens it only through the migration prompt (it is migrated again, behind a new verified backup); a build older than schema v2 opens it directly.
  The migrated project and the backup are not changed by this procedure. The same verified pre-migration backup (`-migration-v2-` for `2 → 3`, `-migration-v1-` for `1 → 2 → 3`) and manual copy-restore procedure apply to schema v3 migrations (§2.6).
- *Known limitations.* (1) There is no recovery UI: a project that a crash left with a rollback journal is refused (`RECOVERY_REQUIRED`) and stays blocked until the controlled recovery procedure of ADR-004 is run by a developer. Fault runs of the real migration (`tools/fault_harness.py`, scenarios `migrate_production_*`, 2026-11-09, disposable synthetic projects) observed: killed before COMMIT, an inert journal remained (3 of 3 runs), the project file was unchanged (v1, no v2 table), and after the authorized resolution the migration simply ran again; killed after COMMIT (or after the migration returned), no journal, the project was v2, opened normally and a second migration was a no-op (nothing replays). A failed step, a failed backup and an invalid source left the v1 file byte for byte unchanged. (2) If the migration committed but the post-commit check failed, the project is v2 and is not opened; the v1 backup is the way back. (3) Nothing makes a migration reversible in place.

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
- Attributes (schema v2, full check only): every stored value is the canonical text of its type (`domain/attribute_values.py`, the same rule as the table's CHECK), so a file edited outside SQLite's constraints is still caught (`ATTRIBUTE_VALUE_INVALID`, entity = the document, `related_id` = the attribute). Text values that are not UTF-8 are reported by the text check and skipped here.
- Association tables have no `id`: a broken foreign key in `document_group_member` or `document_attribute_value` is reported with the document id and the other side (group or attribute) as `related_id`; a broken foreign key in `memo_link` (schema v3) is reported with `entity = memo_link`, `entity_id = memo_id` and the broken target id as `related_id` (handling tampered 0-target or multi-target rows safely), never as an SQL error.
- **Version-aware.** The application checks are written per schema version (`check_fast` and `check_full` follow the current version, while `check_full_v1`, `check_full_v2` and `check_full_v3` are pinned to theirs; the migration engine and recovery pick the checker of a file's own version; a version without checks is refused). The v1 and v2 checks and reports are unchanged by later versions (the A7.1 golden reports remain pinned); v2 adds the four group/attribute tables to the foreign-key and text checks and the attribute-value check, and v3 adds `memo` and `memo_link` to the foreign-key, `CHECK`/index classification and UTF-8/NUL text checks. The fast check never reads content.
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
