# Privacy and local-first security contract

Status: approved (2026-11-01). Context: AspicioQDA holds confidential academic material such as interview transcripts with participants' words. The MVP protects it by keeping everything local and avoiding leaks. It does **not** encrypt.

## 1. What the MVP provides
| # | Protection | MVP behaviour | Verification |
|---|---|---|---|
| P1 | Offline operation | The application has no network code paths: no telemetry, update checks, crash upload, online fonts or remote resources | E2E suite passes with networking disabled; dependency review flags any library that does network I/O |
| P2 | No automatic transmission | No research content ever leaves the machine by itself | Code review rule (CLAUDE.md) |
| P3 | Content-free diagnostics | Logs are local, size-limited and rotating. They contain ids, counts, error codes, timings and stack traces only — never document, quotation or memo text, document names, code names, attribute values or full file paths | Test: after the E2E scenario no corpus string occurs in the logs |
| P4 | Temporary files | DOCX extraction happens in memory; no extracted content goes to the system temp folder. Export temp files live in the target folder and are renamed atomically or deleted on failure. Backups are written as temp files inside `<project>.backups/`, then renamed | Fault-injection test checks no leftovers |
| P5 | Backups | Treated exactly like the project: same folder tree, same confidentiality. The UI states that backups contain the full project; deleting a project explains where its backups are | UI text review |
| P6 | Export awareness | The export dialog states that the file contains verbatim research content. Exports are written only where the user chooses | UI checklist |
| P7 | Clipboard | Copying quotations is always a user action. Documentation notes that Windows clipboard history or cloud clipboard may retain copied text | Docs |
| P8 | Settings | App settings hold paths to recent projects and UI preferences only, never content | Review |

## 2. What the MVP does not provide (stated plainly in the docs and the About dialog)
- **Encryption at rest.** The project file and backups are ordinary files protected only by the operating system (account permissions, BitLocker if enabled). Anyone with access to the files can read them.
- **Authentication or multiple user accounts.**
- **Protection from malware or an administrator on the same machine.**
- **Sync-folder safety.** Placing projects in OneDrive, Dropbox or Google Drive folders is the user's choice. A warning on such paths is Tier C.

## 3. Logging rule (for developers)
Log `{event, entity_kind, entity_id, count, error_code, duration_ms}`. Never log strings from the corpus, memos, code names or user-entered fields. Paths are logged only as a project-relative marker. Exceptions that embed user text (for example a parse error quoting input) are redacted before logging.

## 4. Future network integrations
Any future feature that uses the network (remote LLM, update check, cloud backup):
- is off by default and enabled by explicit, per-feature consent;
- shows a visible indicator when active;
- documents exactly which data leaves the machine;
- needs its own ADR and user approval before implementation.

## 5. Future MCP / local AI boundary (not built in the MVP)
- MCP access, if added, runs inside the AspicioQDA process and calls the same application services through the single writer.
- Transport is local only (stdio or loopback with a per-session token); no remote binding.
- Access is scoped to the open project and read-only by default. Write operations require confirmation in the app.
- Every call is recorded in an audit log containing ids and operation names, not content.
- Local models process content on the machine. Remote models need explicit per-project consent (§4).
- No MCP server, plugin API or AI infrastructure exists in the MVP.

## 6. Later candidates
Encrypted projects and backups (for example SQLCipher or OS-level options, including a key-management and recovery design), pseudonymized export (Tier C), secure deletion guidance. Each needs an ADR.
