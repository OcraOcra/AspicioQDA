# Agent Instructions for AspicioQDA

1. **Authoritative Rules:** `CLAUDE.md` is the supreme engineering authority in this repository. Read `CLAUDE.md` and `docs/development/PROJECT_HANDOFF.md` before any action.
2. **Source-of-Truth Hierarchy:** Follow `PROJECT_HANDOFF.md` Section 2 strictly. Never invent requirements; report any contradiction between contracts, evidence, and source code to the user.
3. **Language Policy:** Write all code, tests, identifiers, docstrings, evidence files, and git commits strictly in English. Write chat responses, `walkthrough.md`, and manual QA instructions for the user in Spanish.
4. **Python & Test Execution:** Always run checks through the repository venv with isolated mode:
   - Focused tests: `.venv\Scripts\python.exe -I -m pytest <path>`
   - Full quality gate: `.venv\Scripts\python.exe -I tools\check.py`
   - Native Windows UI tests require a fresh pytest process with `ASPICIOQDA_UI_TEST_PLATFORM=windows`.
5. **Strict Authorization Gate:** Never commit, push, switch branches, add dependencies, modify ADRs/MVP scope, run destructive/irreversible schema migrations, add network features, restructure/publish the repository, or touch real research data without explicit user authorization. Leave every completed increment **uncommitted** for independent audit and owner acceptance.
6. **Code Health & Complexity:** Before finishing an increment, verify that all new or modified functions obey the complexity limits in `CLAUDE.md`.
