# A9 closing checklist (APPROVED, 2026-12-01)

Status: **APPROVED, 2026-12-01.** Originally drafted 2026-11-29 and approved by the owner on 2026-12-01. It defines what "the rest of the A9 acceptance" means, because no document previously listed it (`docs/development/PROJECT_HANDOFF.md` §5.5; `docs/product/MVP_SCOPE.md` A9 status note).

It is built **only** from statements that already exist in:
- `docs/product/MVP_SCOPE.md` (the A9 row, §4.2 and the J1 journey)
- `docs/product/UX_WORKFLOWS.md` (§1, §3 and §6)
- accepted evidence

It adds no new requirement. Once approved, the only change outside this file is one pointer sentence in the MVP_SCOPE A9 status note. The checklist changes no ADR and no acceptance criterion.

Status terms:
- **MET**: accepted evidence exists.
- **PARTIAL**: evidence exists but does not cover the whole item.
- **OPEN**: no evidence yet.
- **DECISION**: the owner must choose.

## 1. Approved closing items

| # | Item | Source | Current evidence | Status |
|---|---|---|---|---|
| C1 | Retrieval by code without subcodes | MVP_SCOPE A9 | Stage 6b (`4acf8f1`); A9.2d native acceptance | MET |
| C2 | Retrieval by code with subcodes, using a shared fail-closed hierarchy | MVP_SCOPE A9 | Stage 6b / 6b.1 (`6347809`) | MET |
| C3 | Filter by document, group and attribute, combined conjunctively | MVP_SCOPE A9 | A9.1 (domain/app); A9.2 (UI); A9.5 owner checks M01, M02, M04 to M06 | MET |
| C4 | "Results equal an independent SQL oracle for random filter combinations" | MVP_SCOPE §4.2 | A9.1c/d: independent read-only `sqlite3` oracle and large-project verification, at domain/app level | MET (owner decision, 2026-12-01). Application-level SQL oracle is sufficient; GUI coverage is provided by C8 |
| C5 | Quotations in context (overview, **Ampliar contexto**, exact Unicode copy) | MVP_SCOPE A9 | A9.3 (`56b1322`), A9.3e (`e5a4004`) | MET, with A9.3d's limitations |
| C6 | Jump to the document (current revision; historical revision refused visibly) | MVP_SCOPE A9 | A9.3d R7, R8; `tests/ui/test_ui_a93c3_journey.py::test_enter_and_double_click_on_historical_revision_row_refuse_visibly_without_reanchoring` (offscreen + native Windows, `docs/evidence/a9-close/A9_CLOSEOUT.md`) | MET |
| C7 | Export of the shown (optionally filtered) retrieval | MVP_SCOPE A9 / A12 | A9.4 (`78e26e1`) | MET. XLSX belongs to A12 |
| C8 | J1 step 5 through the GUI: retrieve a parent code including subcodes, filtered by the text attribute `sector` | UX_WORKFLOWS §3 J1.5; MVP_SCOPE A15 | Owner native Windows J1.5 walkthrough (2026-12-01; `docs/evidence/a9-6/A96_EVIDENCE.md` §7): identical SHA-256 before open and after close (`45A2C813AE24D99ABE764A238ED1F4689519D17155430C487C8DEEBA2085704A`) | MET |
| C9 | Retrieval opens **as a tab over the centre area**, so the document context stays one click away | UX_WORKFLOWS §1 | A9.6 (`docs/evidence/a9-6/A96_EVIDENCE.md`): single centre retrieval tab alongside document viewer; offscreen + native tests + owner native Windows QA (2026-12-01) | MET |
| C10 | Keyboard-only operation of the A9 interactions | UX_WORKFLOWS §6 | A9.3c3; A9.5 M03; A9.6 (`docs/evidence/a9-6/A96_EVIDENCE.md`): offscreen + native keyboard focus-chain tests and owner native Windows keyboard QA (2026-12-01) | MET |
| C11 | Logs and messages hold no research content | PRIVACY_SECURITY | Automated tests (A9.3c1, A9.3c2b2, A9.3c3, A9.4, A9.6 `docs/evidence/a9-6/A96_EVIDENCE.md`) and owner native Windows QA (2026-12-01) | MET |
| C12 | Unrestricted full quality gate green on the closure tree | Handoff §8 | Clean `tools/check.py` (8/8 PASS: 3229 non-large passed, 5 skipped in 625.64 s; 85 `large` passed in 472.05 s) and clean native Windows `tests/ui` (967 passed, 12 skipped in 620.79 s) on the closing tree (`docs/evidence/a9-close/A9_CLOSEOUT.md`) | MET |

## 2. NOT VERIFIED items carried from A9.3d / A9.5: owner disposition

Owner decision (2026-12-01): **APPROVED.** All items below are carried forward (as accepted limitations visible in `docs/development/PROJECT_HANDOFF.md` §6) except the two marked "Required", plus one whole-directory native `tests/ui` run with C12 at closure. Display, assistive-technology and DPI items are cross-cutting obligations of A13/A14 and ADR-001. They are not specific to A9.

| Item | Origin | Approved disposition |
|---|---|---|
| Enter or double-click on a historical-revision row | A93D §7 | **Required**: add one automated test (small, closes C6) |
| Byte integrity of a walkthrough project (SHA-256 before the first open and after closing) | A93D §6 | **Required**: fold it into the C8 walkthrough at no extra cost |
| Exact clipboard fidelity after a *refused* copy; `mime.clear()` fallback | A9.3e | Carried forward |
| Physical keypad Enter; the physical key that opened the context menu | A93D §6 | Carried forward |
| Real 1024 x 576 display, 200 % scaling, high contrast, mixed-DPI by a human | A93D §6; A9.5 limitation 3 | Carried forward to A14 |
| NVDA and broader assistive technology (Narrator passed for the A9.5 details) | A93D §6; A9.5 limitation 2 | Carried forward to A14 |
| Immediate Escape after the window opens; whether the icon-only control is understandable | A93D §6 | Carried forward (decision A: visible label unscheduled) |
| Large-project performance of A9.4/A9.5 | A9.4 K.5; A9.5 limitation 4 | Carried forward |
| Whole-directory native `tests/ui` run | A93D §6 | Covered by C12 plus one native `tests/ui` run at closure |

**Owner statement recorded 2026-11-29 (human-reported, not reproduced):** "Regarding manual tests requested previously, all have been completed and PASSED." **Owner instruction (2026-12-01):** do **not** credit any individual checklist row from this general statement; individual rows remain uncredited unless explicitly verified in C8/C12.

## 3. Explicitly outside A9

- **Search (A10).** The C9 tab host must accept a search tab later, but search itself is not part of A9.
- **Comparative retrieval (A11).**
- **XLSX export (A12).**
- **The ADR-001 Narrator gate for the document view.** This is a stack-level obligation, pending since M0 (`docs/roadmap/M0_SPIKES.md` S3).
- **Shortcuts `Ctrl+K`, `Ctrl+Q`, `Ctrl+M` (discrepancy D5).** See §5.

## 4. Baseline gate run (C12 precondition)

**Run on `71a34ab`, clean tree, 2026-11-29: FAIL (exit 1).** The implementer ran it. The raw log is kept outside the repository.

**Results by step:**
- **source scan: FAIL.** 156 hits in 8 files, all introduced by `71a34ab`: literal non-ASCII characters (`ó`, `ú`, `á`, `é`, `í`, `Á`, `«`, `»`) where `tools/check.py:179-184` requires escapes. The A9.5 acceptance sequence did not run the unrestricted gate (A9.5 limitation 5), so the failure was not caught.
- **research baseline:** PASS.
- **ruff format:** PASS.
- **ruff check:** PASS.
- **mypy:** PASS.
- **import-linter:** PASS (8 contracts kept).
- **pytest `-m "not large"`:** PASS (3218 passed, 5 skipped, 506 s).
- **pytest `-m large`:** PASS (85 passed). The wall time was **36 227 s (10 h 04 m)**, against "about a minute" in the comment at `tools/check.py:223`. The cause is not established. Possible causes are system sleep during the run or a real slowdown. Re-time it before relying on it.

**No intermittent failure recurred** in this run: no a92f abort and no storage handle anomaly.

**Remediation (committed in `145c17e`, 2026-12-01):**
- Each literal was rewritten as a `\uXXXX` escape.
- Raw literals containing such characters were turned into equivalent non-raw literals with doubled backslashes.
- `ruff format` was applied, and two long literals were split by implicit concatenation.
- Behaviour cannot change: the parsed AST of every changed file is identical to `71a34ab` (`ast.dump` comparison).

**Checks run after the remediation (re-verified on 2026-12-01 before commit `145c17e`):**
- source scan: PASS
- ruff format: PASS
- ruff check: PASS
- mypy: PASS
- the 5 affected UI test files: 204 passed (recorded prior to `145c17e`; not re-run on 2026-12-01)

The full gate has **not** been re-run on the remediated tree.

## 5. Approved disposition of D5 (shortcuts in UX_WORKFLOWS §2)

The three shortcuts belong to other capabilities:
- `Ctrl+K` (type-ahead code picker) and `Ctrl+Q` (quotation without a code) are coding interactions (A5/A6; ROADMAP M2).
- `Ctrl+M` (memo) belongs to A8 (ROADMAP M4).

None of them is an A9 interaction.

Owner decision (2026-12-01): **APPROVED.**
- Keep all three as contractual in `docs/product/UX_WORKFLOWS.md`.
- Record them as **outside A9** and owned by A5/A6 and A8.
- Track the unbuilt `Ctrl+K`/`Ctrl+Q` as an open A5/A6 gap, rather than letting D5 block A9.

The `UX_WORKFLOWS.md` text stays as it is; with authorisation at closeout, the handoff §9 D5 row will be marked "decided: outside A9" with the decision date (2026-12-01).

## 6. Closing procedure (approved 2026-12-01)

1. Build **A9.6** (C9: single retrieval tab in the centre area alongside the document viewer, preserving single-submitter/single-FIFO-worker ordering — **authorised by owner on 2026-12-01** as the next increment) with its own acceptance criteria, independent audit and owner acceptance.
2. Add the historical-row test (C6).
3. Run the C8 walkthrough on a new synthetic project, with the SHA-256 recorded before the first open and after closing.
4. Run the full gate (C12) and one native `tests/ui` run.
5. Write `docs/evidence/a9-close/A9_CLOSEOUT.md` and record the owner's acceptance decision.
6. With authorisation, update the handoff §§3 to 6 and §9, the A9 status notes in MVP_SCOPE, UX_WORKFLOWS and ARCHITECTURE, and the roadmap status.
