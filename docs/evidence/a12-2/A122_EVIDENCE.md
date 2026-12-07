# AspicioQDA Increment A12.2 Evidence Record

Status: **Implemented and self-verified (`tools/check.py` 8/8 PASS, exit code 0); left uncommitted on `OcraOcra/a12-2` over `2ee2ffe` for independent read-only audit by `Aspicio-Auditor` and owner acceptance.**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a12-2` |
| Branch | `OcraOcra/a12-2` (branched from `OcraOcra/a12-1`) |
| Base commit (`git rev-parse --short HEAD`) | `2ee2ffe` (unchanged; zero commits made) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`) / SQLite 3.53.4 / `unicodedata` 17.0.0 / `regex` 2026.9.29 |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations, zero write transactions) |
| Strict immutability compliance | Zero changes to `CLAUDE.md`, `pyproject.toml`, `requirements/*`, `src/aspicioqda/domain/*`, `src/aspicioqda/storage/*`, `src/aspicioqda/text/*`, `src/aspicioqda/ui/*`, `tests/app/golden/a9_1a_baseline.json`, and `tools/a91a_golden.py`; zero third-party dependencies added; zero `tempfile` usage (`TID251`); zero network imports; pure-ASCII Python source (only `§` literal); strict `mypy`; all 8 `import-linter` contracts kept |

## 2. Implemented Scope and Architecture

### 2.1 Single-Read Verified REFI-QDA Snapshot (`src/aspicioqda/app/refi_export.py`) — `D4`, `D7`
- `refi_export_snapshot(session)` reads the entire strict textual subset inside **one** `with store.read() as read:` transaction (`PRAGMA query_only`, verified by a single-read-transaction spy with `reads == 1` and `writes == 0`):
  - Reads `project_info`, all `authors` (`(display_name, id)` order), and all `documents` (creation order `(created_at, id)`).
  - Counts stored revisions per document inside the same transaction (`SELECT document_id, COUNT(*) FROM source_revision GROUP BY document_id`) to compute exact `historical_revisions_omitted` without touching `src/aspicioqda/storage/`.
  - Loads each document's current revision via `repo.get_current_revision(read, doc.id)` and verifies `document_id`, `len(text) == cp_length`, and `sha256_text(text) == text_sha256` fail-closed.
  - Preserves stored `nfc_stable` verbatim without ever recomputing it (`UNICODE_CONTRACT.md` §2a), collecting non-NFC document IDs in `non_nfc_documents`.
  - Records `original_bytes_differ_from_canonical` (`had_bom` or `eol_style in ('CRLF', 'CR', 'mixed')`) and `docx_originals_omitted` (`source_format == 'docx'`).
  - Validates the full stored code hierarchy fail-closed via `app.hierarchy.validated_children` (`IntegrityError(INVALID_STORED_RECORD, reason="code_hierarchy")` on missing parent or cycle).
  - Verifies every quotation (current or historical) against its own revision's `document_id`, `text_sha256`, bounds, and `text_snapshot` fail-closed (`IntegrityError`).
  - Partitions current-revision quotations (exported) from historical-revision quotations (`revision_id != current_revision.id` — never re-anchored; skipped and counted exactly in `historical_quotations_skipped`, `historical_codings_skipped`, and `historical_memo_links_skipped`).
  - Checks grapheme split status for every exported quotation via `aspicioqda.text.graphemes.locate` (never importing `regex`), falling back to `GraphemeBoundaries` up to `GRAPHEME_FALLBACK_MAX_CP = 200_000` code points per document, or reporting `undetermined_cluster_quotations` without guessing.
  - Reads all `memos` (`(created_at, id)` order) and `memo_link` rows (`repo.list_links_for_memos`), strictly separating `quotation.comment` from linked memos, preserving true unlinked project memos as `project_note_ids` without misclassifying historical-quotation-only memos as project memos.
  - Counts omitted `D7` metadata inside the same snapshot: `groups_omitted`, `group_memberships_omitted`, `attributes_omitted`, and `attribute_values_omitted`.

### 2.2 Deterministic Pure-Stdlib `.qdpx` Serializer (`src/aspicioqda/interchange/refi_export.py`) — `D4`, `D7`, `D10`
- Pure Python 3.15 stdlib (`io`, `re`, `zipfile`, `xml.sax.saxutils`); 100% in-memory ZIP assembly with fixed `ZipInfo` (`date_time = (1980, 1, 1, 0, 0, 0)`, `compress_type = zipfile.ZIP_DEFLATED`, `external_attr = 0o644 << 16`, `create_system = 3`) and fixed member order: `project.qde` followed by `sources/<UPPER-GUID>.txt` in document creation order.
- Uppercase canonical GUIDs everywhere (`XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX`; `ADR-006`, `DATA_MODEL.md` §2.1).
- `project.qde`: UTF-8 without BOM (`<?xml version="1.0" encoding="utf-8"?>`), namespace `urn:QDA-XML:project:1.0`, exact REFI-QDA 1.0 `Project.xsd` `xs:sequence` child order and attribute names (`Project` without illegal `guid` attribute, `creatingUserGUID`/`modifyingUserGUID` on `Project`, `creatingUser`/`modifyingUser` on `TextSource`/`PlainTextSelection`/`Coding`/`Note`, iterative `<Code>` tree serialization with `Description? -> NoteRef* -> Code*`, `<PlainTextSelection>` with `Description?` (`quotation.comment`) `-> Coding* -> NoteRef*`, `<Notes><Note><PlainTextContent>`). Empty optional containers (`<CodeBook>`, `<Sources>`, `<Notes>`) are omitted so even an empty project produces a valid minimal `.qdpx`.
- `D4`: exports full nested `<CodeBook>` inside `project.qde`; no standalone `.qdc`.
- `D7`: omits `<Sets>`, `<Variables>`, `<Cases>`, `<Links>`, `<Graphs>` and reports exact omitted counts in `RefiExportReport`.
- `D10`: fails closed with existing `aspicioqda.domain.errors.UnsupportedContent(ErrorCode.INVALID_TEXT_VALUE, entity_ids=(entity_id,), detail={"entity": ..., "field": ..., "reason": "xml_disallowed_char", "codepoint": ord(ch)})` whenever any string serialized into `project.qde` XML contains an XML 1.0 disallowed code point (`U+0000..U+0008`, `U+000B`, `U+000C`, `U+000E..U+001F`, `U+D800..U+DFFF`, `U+FFFE`, `U+FFFF`). Meanwhile, `sources/<UPPER-GUID>.txt` stores raw canonical UTF-8 (`revision.text.encode("utf-8")`) — no BOM, no appended LF, unaffected by XML 1.0 control-character restrictions.
- Content-free `RefiExportReport` and `RefiExportSummary` (`export_refi_qda(session, target) -> RefiExportSummary`): strictly counts, canonical entity IDs, archive size, and SHA-256 digest — zero corpus text, names, or file paths.
- Atomic publication via `app.exports.write_export(session, target, data)` (refuses non-`.qdpx` suffix, existing targets, and `.backups`/`.recovery` folders; reopen produces byte-identical `.qdpx` output).

## 3. Clean-Room Boundary and Official REFI-QDA 1.0 `Project.xsd` Provenance (`D6`)

- Under the owner's one-time scoped `A12.2` authorization, `ATLASti_Recon` was inspected in strictly read-only mode solely to verify REFI-QDA 1.0 `Project.xsd` rules and copy ONLY the official open-standard REFI-QDA 1.0 schema (`QDA-XML version 1.0`, Release Date 18 March 2019, `urn:QDA-XML:project:1.0`, 27,287 bytes) to `docs/research-baseline/Project.xsd`.
- `docs/research-baseline/MANIFEST.sha256` was updated with one added line (`77608205d5c17c6a60f75e771dd825d8e36eb7db24f8fe7cb86d47e70f83c0f5  Project.xsd`) while keeping every pre-existing manifest entry and hash (including `PROVENANCE.md` and all 34 `harness/` files) **100% unchanged**. Both `tools/check.py` `research baseline` and `tests/meta/test_research_baseline.py` pass cleanly.
- Clean-room scan confirmed zero occurrences of `ATLASti_Recon`, `QualCoder`, or `LucemQDA` anywhere in `src/` or `tests/`, and zero vendor source code or vendor quirks were copied into `src/` or `tests/`.

## 4. Verification Results

### 4.1 Focused REFI-QDA & Offline XSD 1.0 Validation (`tests/app/test_app_refi_export.py`)
- Executed with offline `.NET System.Xml.Schema.XmlSchemaSet` (`XmlResolver = $null`, `DtdProcessing = Prohibit`) inside sandbox: **20 passed in 11.86s** (exit code 0).
- Executed with offline JDK 25 JAXP (`JAVA_HOME=C:\Users\marco\tools\jdk-25.0.5+8`, `ACCESS_EXTERNAL_DTD=""`, `ACCESS_EXTERNAL_SCHEMA=""` on both `SchemaFactory` and `Validator`): **20 passed in 10.93s** (exit code 0).
- Includes unconditional clean-room Python structural validator (`validate_qdpx_structure`), offline `Project.xsd` 1.0 validation on empty, full, baseline-fixture, control-char-source, and large-project exports, plus two negative XSD sanity assertions confirming illegal `Project@guid` and out-of-order `<Notes>` before `<Sources>` are rejected.
- Baseline fixture assertions verified:
  - `Interview_D_unicode`: D1 (81–115, `U+1F6B2`), D2 (116–156), exact canonical bytes, `non_nfc_documents` excludes it.
  - `Interview_C_crlf`: C1 (81–131), C2 (132–189), no CR in exported source bytes, counted in `original_bytes_differ_from_canonical`.
  - `F12_Interview_Q_graphemes`: S1 (65–69) and S2 (93–94) flagged in `split_cluster_quotations`; S3 (99–118) NOT flagged.
  - `X06b_EXP006b_V1..V11`: all recorded positions exact; stored `nfc_stable=False` documents reported in `non_nfc_documents` without recomputation (plus dedicated SQLite flip test proving stored `nfc_stable` is never recomputed).
  - `GEN_edge_cases`: BOM stripped, mixed EOL canonicalized, counted in `original_bytes_differ_from_canonical`, exact canonical bytes without appended LF.

### 4.2 Large-Project REFI-QDA Benchmark (`@pytest.mark.large`)
Executed `tests/app/test_app_exports_large.py::test_a122_refi_qda_export_on_large_synthetic_project` against a private copy of the ~2.9 M code-point Stage 6a large synthetic corpus (3 documents, 5,404 quotations, 5,890 codings, 26 codes, 2 memos, 4 NoteRefs, 1 group / 2 memberships omitted, 1 attribute / 1 value omitted; `1 passed in 105.50s` including one-time fixture setup):

| Phase | Observed Measurement |
|---|---|
| `export_refi_qda` (snapshot + verification + grapheme checks + XML + ZIP + atomic publish) | `6,546.9 ms` (`1,129,687` bytes, `362` split-cluster quotations, `2` non-NFC documents, `0` undetermined) |
| Clean-room pure-Python structural validator (`validate_qdpx_structure`) | `208.1 ms` |
| Official `Project.xsd` 1.0 offline validation (`jaxp`) | `1,124.4 ms` |

### 4.3 Full Quality Gate (`tools/check.py`)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a12-2` (outside the restricted Windows sandbox so all 16 NTFS junction/hardlink storage tests run cleanly):
```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I tools\check.py
```

Exit code: **0** (**8/8 PASS**, total wall time `23m48s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `337 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 249 source files` |
| `import-linter` | **PASS** | `Analyzed 127 files, 785 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` | **PASS** | `3782 passed, 5 skipped, 97 deselected in 635.26s (0:10:35)` |
| `pytest large` | **PASS** | `97 passed, 3787 deselected in 785.83s (0:13:05)` |

## 5. File Inventory (Uncommitted on `OcraOcra/a12-2` over `2ee2ffe`)

### Created Files (5)
- `src/aspicioqda/app/refi_export.py`
- `src/aspicioqda/interchange/refi_export.py`
- `tests/app/test_app_refi_export.py`
- `docs/research-baseline/Project.xsd`
- `docs/evidence/a12-2/A122_EVIDENCE.md`

### Modified Files (2)
- `docs/research-baseline/MANIFEST.sha256` (added `Project.xsd` SHA-256 entry; zero existing hashes modified)
- `tests/app/test_app_exports_large.py` (added `test_a122_refi_qda_export_on_large_synthetic_project`)

## 6. Known Limitations / Deferred Scope
- UI integration of REFI-QDA `.qdpx` export (menu/button wiring, report presentation, and Spanish notices) is deferred to `A12.3` (`src/aspicioqda/ui/` remained 100% untouched in `A12.2`).
- Document groups (`<Sets>`) and typed document attributes (`<Variables>`) are intentionally excluded from the strict textual subset per owner decision `D7`, with exact omission counts reported in `RefiExportReport`.
- Standalone `.qdc` export is intentionally excluded per owner decision `D4` (the full `<CodeBook>` is exported inside `.qdpx`).
