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
- **Typed document attributes (Stage A7.4):** under the document panes, a resizable panel has two tables. **Atributos del proyecto** lists the project's attribute definitions (name, type, and how many documents have a value) and **Atributos del documento** lists every attribute with the selected document's value. **Nuevo atributo…** asks for a name, an optional description and a **type** (Texto, Número, Fecha, Sí/No); the type selector exists only when a definition is created: **Editar atributo…** (rename, description) shows the type and cannot change it, even while no document has a value. The name follows the rule of group names (1–128 characters, not only spaces, kept exactly as typed, unique; a name typed with a combining accent is a different name from the same name typed with a single accented character). **Eliminar atributo…** asks for confirmation that states how many values will be removed (and that documents are never deleted) and deletes only the definition and its values. **Editar atributos…** opens one dialog for the selected document with one editor per attribute and one **Guardar** for all of them: a text editor (1–1000 characters; spaces are kept, a text of only spaces is a valid value), a number field, a calendar date editor, and a Sí/No choice. Each row has **Sin valor**: checked, the document has no value for that attribute (the stored row is removed). “Sin valor” and “No” are different: a missing value is shown as *(sin valor)* and a boolean *false* as *No*. Empty text is not a value; use **Sin valor**. A Sí/No attribute without a value shows an empty choice, and unchecking **Sin valor** needs an explicit choice before **Guardar** is enabled (no value is ever preselected). Values are stored in a canonical, locale-independent form and shown in Spanish form: numbers with a decimal comma (3,5), dates as dd/mm/aaaa, booleans as Sí/No; the tooltip and the line under each editor show the canonical text that is stored (3.5, 2026-11-07). Numbers are exact decimals (digits 0–9, optional minus, decimal point, at most 28 digits, no exponent, no plus sign, no unnecessary zeros, no “-0”): they are never rounded or rewritten, so “1.50”, “1e3” and “+1” are refused with a message. A number typed with a decimal comma (“3,5”) is a conversion: the first **Guardar** rewrites the field to the canonical text (3.5) and asks to review it; only the second **Guardar** saves (“1,50” is still refused). Dates are real calendar dates from year 0001 to 9999; partial dates are not supported (use a text attribute). Creating a definition and filling empty values need no confirmation and no backup; **renaming**, **overwriting** or **clearing** values, and **deleting** a definition each take a verified backup first (and nothing changes if it fails); a batch that adds and also overwrites or clears takes one. If the attribute or the document's values changed since they were shown, the change is refused in Spanish, nothing is overwritten and the panels refresh. Known limitations of this stage: values are edited one document at a time; numbers are typed without thousands separators (a localized “1.500,5” is refused, not guessed); long text values are shortened in the table (the tooltip holds the whole value); there is no filter or comparison by attribute (A9) and no case management; the existing **Códigos** toolbar still overflows at 1280 pixels (tracked separately). The A7 closeout is Stage A7.5.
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
