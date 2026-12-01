---
description: Execute one authorized AspicioQDA development increment with verification loop, evidence logging, and Spanish manual QA handoff
---

# `/increment` Workflow

Follow these steps in order for a single, explicitly authorized increment:

1. **Read Authorities & Contracts**
   - Read `CLAUDE.md` and `docs/development/PROJECT_HANDOFF.md`.
   - Read the relevant accepted ADRs (`docs/decisions/ADR-*.md`), topic contracts (`docs/product/MVP_SCOPE.md`, `docs/product/UX_WORKFLOWS.md`, `docs/architecture/ARCHITECTURE.md`, `docs/architecture/DATA_MODEL.md`, `docs/architecture/UNICODE_CONTRACT.md`, `docs/architecture/PRIVACY_SECURITY.md`), and the latest evidence under `docs/evidence/`.

2. **Verify Git State**
   - Run `git branch --show-current`, `git rev-parse HEAD`, `git status --porcelain=v1`, and `git log --oneline -5`.
   - Compare against `PROJECT_HANDOFF.md` Section 3. Report any unexpected branch, commit, or dirty working tree to the user before proceeding.

3. **Confirm Authorized Scope**
   - Confirm the single authorized increment, its bounded file scope, acceptance criteria, and failure cases.
   - Do not expand scope, modify ADRs/MVP scope, add dependencies, or touch real research data without explicit user authorization.

4. **Implement the Increment**
   - Write all code, tests, identifiers, and docstrings in English.
   - Enforce layer boundaries (`ui -> interchange -> app -> (text | storage) -> domain`), single-writer transactions (`BEGIN IMMEDIATE`), `SessionWorker` threading, and Unicode code-point contracts.
   - For bugs, write the failing test first where practical; include Unicode fixtures for any text or offset changes.

5. **Run the Verification Loop (Max 4 Iterations)**
   - Run focused tests: `.venv\Scripts\python.exe -I -m pytest <path>`
   - Run static checks and, when changes are broad or acceptance requires it, the full quality gate: `.venv\Scripts\python.exe -I tools\check.py`
   - If UI behavior changed, run relevant native Windows UI tests in a fresh process with `ASPICIOQDA_UI_TEST_PLATFORM=windows`.
   - Fix confirmed defects and re-run up to 4 iterations without weakening assertions or skipping tests.

6. **Write Evidence Record (English)**
   - Create or update the evidence file under `docs/evidence/<stage>/` with the Git baseline, commands run, exact observed results/counts, and explicit limitations or verification gaps.

7. **Update `task.md` & Write `walkthrough.md` (Spanish)**
   - Update `task.md` to reflect completed implementation and verification steps.
   - Write `walkthrough.md` in **Spanish** with clear native Windows manual QA instructions for the owner, changed files, and any open questions or limitations.

8. **Stop Uncommitted**
   - Do **not** run `git commit`, `git push`, or switch branches.
   - Respond to the user in **Spanish** summarizing the changed files, exact verification results, limitations, and manual QA steps, and await independent audit and owner acceptance.
