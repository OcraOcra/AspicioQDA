# UX and research workflows

Status: approved direction (2026-11-01). Scope is in `MVP_SCOPE.md`; this file covers interaction and terminology only. Familiar QDA conventions are used, but no vendor visual assets, wording or layouts are copied.

## 1. Main window
| Area | Content |
|---|---|
| Left navigator | **Documentos** (list with groups and attribute filters), **Códigos** (tree with counts), **Memos** |
| Centre | Read-only document view. Quotations are drawn as coloured highlights; overlapping and nested ones stay distinguishable. A labelled coding margin is Tier B |
| Right or bottom: **Citas** panel | Quotations at the cursor, or for the selected code or document. Each shows its codes, a context preview and linked memos. Double-click jumps to the passage in the document |
| Status bar | "Guardado" after every command, the project path, integrity warnings |

Retrieval and search open as tabs over the centre area, so the document context stays one click away.

## 2. Core interactions (few clicks, no lost context)
- **Code a passage:** select text → `Ctrl+K` opens a type-ahead code picker. Enter applies the code; typing a new name and pressing Enter creates and applies it. Recently used codes appear first. One shortcut plus typing.
- **Quotation without a code:** `Ctrl+Q` creates a quotation from the selection.
- **Remove a coding:** in the Citas panel or the context menu.
- **Navigation:** clicking a code lists its quotations; clicking a quotation scrolls the document and selects the passage. Back and forward history (`Alt+←` / `Alt+→`).
- **Retrieval by code (Stage 6b; the code part of A9):** the **Citas codificadas** panel lists the quotations of the selected code. **Incluir subcódigos** (unchecked by default, session only, reset when the project closes) adds the codings of every descendant code at any depth. Each quotation appears once; every matching coding is shown, marked as direct or as a subcode with its path below the selected code (so equal names under different parents are distinguishable); the counts above the list give distinct quotations (direct, only through subcodes, total) and, separately, matching codings. A category that cannot be applied can be selected (it has no direct codings, its subcodes may). A damaged code hierarchy refuses the retrieval with a message and shows nothing partial. Double-click still jumps to the passage. Retrieval by document, group or attribute and the in-context preview are not implemented yet (they need A7 and later stages).
- **Opening an older project (Stage A7.2c):** a project that uses an older file format is not opened or changed silently. After checking, in a read-only way, that it can be migrated, the window explains what will happen and asks: a verified backup of the original is created first, documents, revisions, citas and codificaciones are not modified, older versions of the application will not open the migrated project, and restoring the backup is manual for now. **Migrar proyecto** migrates, verifies and opens it (the success message appears only afterwards and names the backup file); **No migrar** leaves it unchanged and closed. A project that cannot be migrated safely (damaged, newer version, needs recovery, open elsewhere) is refused with a message and no question is asked.
- **Document groups (Stage A7.3):** the left pane has a **Grupos** list (name and member count, ordered by Spanish collation) and, below it, the members of the selected group. Groups are flat; a document may belong to no group, one or several. **Nuevo grupo…** and **Editar grupo…** open a form with a name and an optional description; **Guardar** stays disabled, with the reason in Spanish, while the name is not acceptable. **Miembros del grupo…** lists every document with a check box; confirming applies the difference. Double-click or Enter on a member (or **Abrir documento**) shows that document in the document view. **Eliminar grupo…** asks for confirmation that states the member count and that only the group and its memberships are removed (documents, revisions, quotations and codings are untouched). Adding documents needs no confirmation and no backup; **removing** documents asks for confirmation (with the count) and every rename, description change, removal and deletion first takes a verified backup; if the backup fails nothing changes. A group, member list or count that changed since it was shown (another change, a stale view) is refused with a message and the list is refreshed; nothing is applied to a different state than the one the person saw. Empty states say so: no groups, no group selected, a group without members. Only one change runs at a time. Attributes, filtering by group or attribute (A9) and the comparison tables are not part of this stage.
- **Memo:** `Ctrl+M` creates a memo linked to the current quotation, code or document. The memo editor lists its "Evidencias vinculadas", each of which opens in context.
- **Destructive actions:** a confirmation shows impact counts (for example "Se eliminarán 12 codificaciones; las citas se conservan"). Backups are automatic (DATA_MODEL §5).
- **Unsupported selections:** a zero-length selection gives a clear message. A boundary inside a composed character gets a visible flag and tooltip; the boundary is never moved.

## 3. User journeys (also the GUI acceptance scenarios)
**J1 — Interviews (thematic analysis).**
1. Import 4 transcripts (`.txt`/`.docx`) and read the import report.
2. Add attributes `sector` (text), `fecha` (date), `edad` (number).
3. Code inductively, then arrange codes into a hierarchy.
4. Write one memo per theme, linking 3+ quotations.
5. Retrieve the quotations of a parent code including subcodes, filtered by `sector`.
6. Export quotations to XLSX and the memo with its evidence to Markdown.
7. Close, reopen and verify everything.

**J2 — Comparative case study.**
1. Create document groups per case (for example two municipalities).
2. Code both cases with the same codebook.
3. Compare the coded evidence per group (comparative retrieval, A11; the count table is Tier B).
4. Write case memos with linked evidence.
5. Export.

**J3 — Political documents / critical discourse analysis.**
1. Import a law, a press release (`.md`) and a legislative transcript.
2. Search accent-insensitively (`"soberania"` finds `"soberanía"`) and open the hits in context.
3. Create quotations and code discursive strategies.
4. Write an analytic memo.
5. Export the REFI-QDA package and the quotations.

## 4. Terminology (Spanish UI; fixed glossary)
| UI term | Meaning | Not to confuse with |
|---|---|---|
| Documento | An imported source text (read-only in the MVP) | Its original file, which is kept but not displayed |
| Cita | A quotation: an exact passage of a document | A coding |
| Código | A concept in the codebook (hierarchical) | A group |
| Codificación | The assignment of one code to one cita | The cita itself |
| Comentario | A short note on one entity | A memo |
| Memo | Analytic writing that can link documents, códigos and citas | A comentario |
| Grupo de documentos | A named set of documents (for example a case) | Hierarchy |
| Atributo | A typed property of a document (for example sector, fecha) | A code |

## 5. Internationalization
All UI strings go through the toolkit's translation mechanism from the first commit; Spanish (es) is the source language. English is Tier C. Dates, numbers and sorting follow the active locale (Spanish collation for code and document lists). Stored data is locale-independent (ISO 8601 dates, `.` as decimal separator in attribute values).

## 6. Accessibility
Keyboard-only operation for all Tier A interactions. The document view must be readable by Narrator. Screen-reader quality is a stack selection criterion (`docs/roadmap/M0_SPIKES.md` S3).
