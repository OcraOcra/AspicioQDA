# AspicioQDA Engineering & Verification Loop Rules

These rules operationalize `CLAUDE.md` and `docs/development/PROJECT_HANDOFF.md` for every development increment.

## 1. Authority & Non-Negotiables
- `CLAUDE.md` is the supreme engineering authority; accepted ADRs (`docs/decisions/ADR-001` through `ADR-007`) override any other document.
- Never copy, access, or reference LucemQDA, QualCoder, or ATLAS.ti code, binaries, strings, icons, screenshots, or internal schemas.
- Never add network access, telemetry, or automatic transmission. Logs must remain content-free (`docs/architecture/PRIVACY_SECURITY.md`).
- Use synthetic, user-authored data only. Research fixtures may enter only via `docs/research-baseline/` with SHA-256 hashes. Never open or modify real research data.

## 2. Architecture & Layer Boundaries
Follow `docs/architecture/ARCHITECTURE.md` Section 2 strictly (enforced by `import-linter` and `tools/check.py`):
- Dependency direction: `ui -> interchange -> app -> (text | storage) -> domain`.
- Qt (`PySide6` / `shiboken6`) is allowed **only** in `ui`.
- `sqlite3` is allowed **only** in `storage`.
- `regex` is allowed **only** in `src/aspicioqda/text/graphemes.py`.
- No network modules anywhere in the codebase.

## 3. Single-Writer Transactions & Data Preservation
Follow `docs/architecture/ARCHITECTURE.md` Section 3, `docs/architecture/DATA_MODEL.md`, and `ADR-004`:
- Every mutation must go through an application command as a single transaction (`BEGIN IMMEDIATE`) on the single writer connection.
- Raise typed errors; destructive or bulk commands must create a verified backup first.
- Never perform side-effect deletion of quotations, source bytes, or memos (`DATA_MODEL.md` cascade audit). Revisions are immutable (`ADR-005`), and original bytes are preserved (`ADR-007`).
- Every import and export must report what it transformed, merged, skipped, or lost, and write atomically via a partial file before renaming.

## 4. `SessionWorker` Threading Model
Follow `src/aspicioqda/ui/worker.py`, `ADR-001`, and `docs/architecture/ARCHITECTURE.md`:
- Qt widgets live exclusively on the GUI thread.
- A single worker thread (`ui/worker.py: SessionWorker`) owns `ProjectSession`.
- The GUI communicates via immutable requests and receives immutable DTO replies.
- Per-panel request sequences must enforce strict latest-request-wins semantics.

## 5. Unicode Code-Point Contracts
Follow `docs/architecture/UNICODE_CONTRACT.md`, `ADR-002`, and `ADR-003`:
- Never silently alter or normalize stored source text.
- Every quotation range is expressed in Unicode code points `[start, end)` (start inclusive, end exclusive) bound to a `revision_id` and text hash.
- Never pass bare `(start, end)` integer pairs across module boundaries.
- Non-representable conversions must return an explicit result; never round or snap. Split grapheme-cluster boundaries must be stored exactly and flagged.
- Always include Unicode fixtures (e.g., combining marks, non-BMP emoji/surrogate pairs, mixed line endings) for any change touching text or offsets.

## 6. Autonomous Verification Loop (Up to 4 Iterations)
- Run all Python checks through the repository venv in isolated mode:
  - Focused tests: `.venv\Scripts\python.exe -I -m pytest <path>`
  - Full quality gate: `.venv\Scripts\python.exe -I tools\check.py`
  - Native Windows UI tests: fresh pytest process with `ASPICIOQDA_UI_TEST_PLATFORM=windows`.
- Iterate autonomously up to **4** times to diagnose and fix implementation or test-setup defects.
- **Never** weaken assertions, skip failing tests, relax `mypy`/`ruff`/`import-linter` rules, or hide failures by rerunning until green.
- If a failure persists after 4 iterations, stop, preserve the raw log, and report the exact failure and blockers.

## 7. Evidence Logging (`docs/evidence/`)
- Record verification evidence in English under `docs/evidence/<stage>/`.
- Include the starting Git baseline (`branch`, `HEAD`, `status`), bounded scope, acceptance criteria, exact commands executed, observed outputs/counts, and all known limitations or verification gaps.
- Distinguish clearly between implementer-run checks and unrun checks. Never claim formal acceptance.

## 8. Mandatory Stop & Spanish Manual QA (`walkthrough.md`)
- Leave every completed increment **uncommitted** for independent audit and owner acceptance. Never run `git commit`, `git push`, or switch branches without explicit authorization.
- Write `walkthrough.md` and all user-facing chat responses and manual QA instructions in **Spanish**, detailing step-by-step native Windows verification for the owner.
