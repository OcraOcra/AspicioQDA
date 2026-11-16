# A9.3d acceptance record: the quotation-context experience (overview, Ampliar contexto, navigation)

Documentation-only increment. No production code, test, ADR, tool, dependency or project data changed. The quality gate was
**not** re-run; the gate figures below are historical evidence. This record is the acceptance of **Stage A9.3 only**. It is not
the acceptance of A9 as a whole, of accessibility, or of the MVP.

## 1. Baseline and scope

- Branch `m1/a9`, HEAD `4cbe8330ea0fa4b6a44f620b524b413da8a029ff`, working tree clean before this increment (verified with
  `git branch --show-current`, `git rev-parse HEAD`, `git status --porcelain=v1`).
- Historical gate (A9.3c3.4 evidence section 1, not re-run here): 3030 passed, 5 skipped, 85 large passed, 8 import contracts
  kept.
- Record written 2026-11-16 (system date at the time of writing). **The date of the researcher's approval of decisions A to E
  is not recorded:** no reliable session metadata for it was available to the executor, so none is invented.
- Scope of A9.3: exact bounded Unicode context windows (A9.3a), the revision-safe query (A9.3b, b1), the worker request (c1),
  the overview widget and bottom stack (c2a, c2b1), the live overview with keyboard and menu access (c2b2), the **Ampliar
  contexto** window (c2b3), native Windows acceptance and its corrections (c3, c3.1, c3.2, c3.3, c3.4), and this closure (d). A9.3c3.3 has no
  independently committed evidence file; its documentary references are A9.3c3.4 sections 4 and 8.
- No single A9.3 requirements document exists. The requirements assessed in section 4 were derived from `docs/product/MVP_SCOPE.md`
  (A9: "quotations in context; jump to the document"), `docs/product/UX_WORKFLOWS.md`, the accepted ADRs and the A9.3 evidence.
- Files changed by this increment: `docs/product/UX_WORKFLOWS.md`, `docs/product/MVP_SCOPE.md`, and this file (new).

## 2. Evidence sources and provenance

| Source | Kind | What it supports |
|---|---|---|
| `docs/evidence/a9-3a` to `a9-3c3-4` (`A93A`, `A93B`, `A93B1`, `A93C1`, `A93C2A`, `A93C2B1`, `A93C2B2`, `A93C2B3`, `A93C3`, `A93C31`, `A93C32`, `A93C34`) | Committed evidence: automated tests, native Windows runs with Qt-synthetic events, measurements | Behaviour, Unicode fidelity, freshness, focus, revision safety, geometry |
| Source reading by the executor in this increment (`ui/main_window.py`, `ui/context_preview.py`, `ui/context_dialog.py`, `ui/messages.py`, `text/context.py`, `app/queries.py`) | Read-only inspection | Names, strings and the behaviour documented in `UX_WORKFLOWS.md` |
| Researcher's functional walkthrough (12 items, section 3) | **Human-reported**, supplied by the researcher in chat. Not reproduced, observed or timed by the executor | Manual confirmation of the listed behaviours |
| Read-only checks of the synthetic project folder (earlier in the same session) | Executor observation | File listing only; it does **not** establish integrity (section 6) |

Native evidence in the committed files used **Qt-synthetic** key and mouse events (`QTest`). Such events do not pass through the
Windows keyboard driver and are not evidence of physical-key behaviour. They are reported as automated evidence and are not
promoted to human verification anywhere in this record.

The researcher described the walkthrough project as a synthetic project of 4 documents and 15 quotations, with invented text
only and no real researcher project.

Items not stored in the repository: (1) the 16-step manual acceptance protocol was supplied in the A9.3d preparation report
through the development conversation; (2) a synthetic-project builder is kept at
`C:\Users\marco\AspicioQDA_manual_tests\build_a93d_synthetic_project.py`. A previous read-only verification found that the
builder generates 4 documents and 15 quotations, built with the production application commands plus one SQL insert that
supplies the second revision (no GUI or application command creates one). **This record does not establish that the project
used in the human walkthrough was generated from that script.** The builder was not executed in this increment.

## 3. Manual acceptance results (human-reported)

Provenance: direct human-reported results supplied by the researcher in the instruction that requested this closure and in the
preceding conversation. They were **not** independently reproduced by the executor. No timestamps or observations beyond the
verdicts were supplied. The 12 items are a **functional subset** of the 16-step manual protocol prepared in A9.3d and are not
equivalent to it.

| # | Item | Reported |
|---|---|---|
| 1 | Accidental document selection prevention | PASS |
| 2 | Opening quotation context with Alt+Enter | PASS |
| 3 | Keyboard context menu | PASS |
| 4 | Enter and double-click navigation | PASS |
| 5 | Rapid quotation switching | PASS |
| 6 | Returning to attributes | PASS |
| 7 | Opening the expanded context dialog | PASS |
| 8 | Reading and copying a long quotation | PASS |
| 9 | Closing the expanded dialog | PASS |
| 10 | Navigating to a current-revision quotation | PASS |
| 11 | Handling a historical-revision quotation | PASS |
| 12 | Closing and reopening the project | PASS |

Summary as reported: 12 PASS, 0 FAIL. What the reports do **not** say (kept open in section 6): which physical key opened the
context menu; whether the expanded window was opened by keyboard, mouse or both; what exactly was copied or checked after
copying; what Enter on the historical row showed; whether focus visibility and focus restoration were looked at separately;
and any observation on whether the icon-only control could be understood (protocol step 16). The protocol's launch step is
implied by the other results but was not reported on its own.

## 4. Requirements and evidence assessment

Status terms: PASS (evidence of the stated kind exists), NOT VERIFIED, DECISION (a product decision recorded in section 5).
"Automated/native" means committed tests plus native Windows runs with synthetic events.

| # | Requirement (derived) | Automated/native evidence | Human-reported (section 3) | Status |
|---|---|---|---|---|
| R1 | Exact bounded Unicode context windows; no normalization; the quotation text equals the stored text | A9.3a property and exhaustive tests; A9.3c3 section 6 (14-case matrix, display text equals the oracle, native) | items 7, 8 (visual) | PASS for display. **Exact clipboard fidelity NOT VERIFIED** |
| R2 | Revision-safe, verified query that fails closed (revision id, hash, range) | A9.3b, b1, c1; A9.3c3 section 5 (damage and stale reference, real flow) | not separately observable | PASS (automated) |
| R3 | Alt+Enter and the keyboard context menu open the context; Enter and double-click keep navigating | A9.3c2b2, c3 section 3 (synthetic events, offscreen and native) | items 2, 3, 4 | PASS. Keypad Enter and the key used for the menu: NOT VERIFIED |
| R4 | No stale text; strict latest-wins; one request in flight | A9.3c2b2 and c3 (rapid switching, replies held, 50 rapid changes, mutants detected) | item 5 | PASS |
| R5 | Return to attributes (Escape, **Volver a atributos**, Shift+Tab) | A9.3c3 section 3 steps 3, 6, 7 | item 6 (not specified which routes) | PASS |
| R6 | **Ampliar contexto**: open, read, copy, close, focus returns to the control | A9.3c2b3 (66 tests), c3 section 3 steps 8, 9 | items 7, 8, 9 | PASS. Immediate Escape after opening: NOT VERIFIED |
| R7 | Current-revision navigation, revalidated, id-based | A9.3c3 section 3 step 10 | item 10 | PASS |
| R8 | Historical revision: context readable, **Ir a la cita** unavailable | A9.3c3 section 5 (overview and window) | item 11 | PASS. Enter or double-click on a historical row: see section 7 |
| R9 | Close and reopen invalidate every context | A9.3c3 section 5 (real worker round trip) | item 12 | PASS |
| R10 | Read-only: the project file bytes are not changed by the context experience | A9.3c3 section 3 step 14 (bytes and folder listing unchanged, tests) | none | PASS for the tests. **Integrity of the walkthrough project NOT VERIFIED** |
| R11 | An incidental window focus return chooses no document (c3.2) | A9.3c3.2 (22 tests, native) | item 1 | PASS |
| R12 | Keyboard-only operation of Tier A interactions (`UX_WORKFLOWS` section 6) | A9.3c3 section 3, 11: every step by keyboard with synthetic events; focus indicator measured (384 of 784 px differ) | items 2, 3 are keyboard routes; the others are not specified | PASS by automated evidence; physical-keyboard coverage partial |
| R13 | Narrator readability of the document view (`UX_WORKFLOWS` section 6, ADR-001 gate) | none for A9.3 surfaces; A9.3 did not change the document view | none | **NOT VERIFIED**; the gate is pending independently of A9.3 |
| R14 | Layout at the supported display sizes | A9.3c3 sections 7, 8 (125 % primary monitor, synthetic small screens) | none | PASS (synthetic); real small display, 200 %, mixed DPI NOT VERIFIED |
| R15 | Logs and messages hold no research content | fixed sentences only, tested (A9.3c1, A9.3c2b2, A9.3c3 section 5) | n/a | PASS (automated) |
| R16 | Documentation describes the shipped behaviour | n/a | n/a | Was FAIL; closed by this increment (section 8) |

Binding requirements examined for conflict with decisions A to E:

- `UX_WORKFLOWS.md` section 6: "Keyboard-only operation for all Tier A interactions" (A9 "quotations in context" is Tier A).
  The A9.3 interactions are all reachable by keyboard (R12). The icon-only control is reached by Tab and `Space`; it is not
  invisible to the keyboard. No conflict. The physical-keyboard coverage is partial and is recorded as such.
- `UX_WORKFLOWS.md` section 6 and ADR-001 (gate, "Carried-forward items" 1 and 4): Narrator readability **of the document
  view** is an acceptance gate that is still pending since the M0 spike, and "no accessibility acceptance is claimed". A9.3
  did not change the document view and does not claim the gate. The new surfaces have no screen-reader evidence; this is
  recorded as NOT VERIFIED and is not waived. No conflict with A to E.
- Before this increment no document outside `docs/evidence` stated a minimum display size or resolution (text search of
  `docs/` for "1024", "1280x720", "minimum window", "screen size", "resolución"); `UX_WORKFLOWS.md` now records only the
  provisional recommendation of decision C. The 572 px minimum height is therefore a pre-existing property,
  not a violated requirement. The researcher's 1280 x 720 at 100 % is a provisional recommendation, not a requirement.
- `CLAUDE.md` non-negotiables relevant to A9.3 (no silent change of source text, anchors bound to revision id and hash, no
  mutation outside commands, no research text in logs): satisfied by the automated evidence above. Nothing in this increment
  weakens them.

**Result: no approved disposition conflicts with a binding requirement.** Decisions A to E are product limitations or
tracked issues; none of them waives a requirement.

## 5. Approved decisions A to E

**Source of approval:** the researcher's instruction "AspicioQDA — A9.3d: Acceptance Documentation Closure" (human
authorization block and Step 2), which records dispositions A to E "as my approved product decisions, subject to
compatibility with existing binding requirements". Approval date: not recorded (see section 1). The executor's preferred
dispositions in the preceding assessment were not applied except where they match the text below.

| | Decision | Recorded as |
|---|---|---|
| **A** | Icon-only **Ampliar contexto** | Accepted as a **temporary discoverability limitation**. Facts: the icon is Qt's maximize-window glyph; the tooltip shows for the mouse only; there is no shortcut and no menu entry (A9.3c3 section 11, "poorly" discoverable by assessment, not by user test). **Future improvement:** a visible "Ampliar" label. Not implemented. It would grow the control from 28 to 81 px and the preview's minimum width from 256 to 309 px and would require revising the 60 px width allowance asserted by A9.3c2a's `test_the_width_is_never_fixed_or_driven_by_the_content`; that needs its own authorization |
| **B** | Context overview headers at compact sizes | Accepted as a **limitation**. The overview shows about one line of text at 1024 x 576 and 1100 x 572 (A9.3c3 section 13). The headers are **not** compacted: the range, the revision and the Unicode-boundary information stay. Reading long contexts relies on **Ampliar contexto** (see A) |
| **C** | Minimum window height | The existing **572 px** minimum height is documented. It does not fit a 544 px usable height (a 1024 x 576 display). **1280 x 720 at 100 % scaling is a provisional recommended configuration**, not a verified or universal minimum; no other screen is claimed to work, and nothing is claimed about untested screens |
| **D** | Realized geometry | The 1278 x 714 realized size for a 1280 x 720 request on the 125 % monitor (A9.3c3.4 section 4) is recorded as **non-blocking and unresolved**. The evidence attributes it tentatively to fractional-ratio rounding; the cause of the 6 px was **not investigated** |
| **E** | Intermittent pytest termination | Tracked **separately** as an unresolved environmental or test-harness issue, **non-blocking** for limited acceptance unless a reproducible acceptance-critical failure or an application crash is established. Seen three times (A9.3c2b1, A9.3c2b3, A9.3c3.1 at `test_ui_a93c1_context_worker.py`), not reproduced in later runs; the cause is **not identified**. Hypotheses H1 to H4 in A9.3c3 section 12 remain unproven |

## 6. Limitations and NOT VERIFIED items

Product limitations (accepted, section 5): A, B, C. Tracked, unresolved: D, E.

**NOT VERIFIED (kept open; no inference from other evidence):**

| Item | Why it stays open |
|---|---|
| Exact clipboard Unicode fidelity (NFD vs NFC, NBSP, newline behaviour) | The researcher reported that reading and copying passed; no report states what was compared after copying. A visual copy is not proof of exact fidelity. To be handled separately |
| Byte-for-byte integrity of the original synthetic project | No SHA-256 baseline recorded before the first open. It is **not** inferred from file timestamps or from the difference between the main file and a backup file (a backup copy need not be byte-identical to its source). To be handled separately |
| Physical keypad Enter (and `Alt` + keypad Enter) | Synthetic events only |
| Real 1024 x 576 display | Only synthetic small screens and window sizes were tested |
| 200 % scaling | A9.3c3 reached 187.5 %, 250 % and 300 % for layout only; fonts, icons and a real 200 % display were not examined |
| Mixed-DPI manual verification | Native placement tests used two monitors with synthetic events; no human observation |
| Narrator or NVDA on the overview, the window and the focus return | No assistive technology was run. Names and descriptions are set (tested as properties); how they are announced is unknown |
| High-contrast themes | Not run |
| Immediate Escape after the window appears; first-key-after-dialog; focus restoration and focus visibility as separate human observations | A9.3c3 section 4 saw a synthetic Escape swallowed for a few milliseconds; whether a person can hit it is unknown. The human report gives one verdict per item |
| Which physical key opened the context menu | The report says "keyboard context menu" only |
| Understandability of the icon-only control (protocol step 16) | No observation reported |
| Whole-directory native `tests/ui` run after A9.3c3.4 | Not reported in the evidence |

**Classification of what is not a defect:** the items above are **unverified requirements**, not confirmed defects. A, B and C
are **product limitations**. D and E are **tracked issues with unknown cause**. No confirmed product defect in A9.3 was found.
The only confirmed defect was documentary (obsolete text), corrected in section 8.

## 7. Outstanding issues and follow-up ownership

| Issue | Class | Owner and next action |
|---|---|---|
| Visible "Ampliar" label (A) | Product improvement, unscheduled | Researcher decides; needs authorization to revise the A9.3c2a width-allowance test |
| Window minimum height 572 px (C) | Pre-existing layout limitation | Researcher decides whether a layout increment is scheduled and which minimum display to support |
| 1278 x 714 realized geometry (D) | Unexplained, non-blocking | Investigate only if a visible clipping appears in a real mixed-DPI check |
| Intermittent pytest termination (E) | Environmental or test-harness, unresolved | Separate investigation. On the next occurrence keep the exit code, the Windows Event Log entry and a `-X faulthandler` log (A9.3c3 section 12). Becomes blocking if an application crash or a reproducible acceptance-critical failure is established |
| Sporadic native test `test_the_resize_after_open_sequence_behaves_the_same_with_and_without_an_active_filter` and one unexplained failed native smoke run | Native-test uncertainty, not corrected | A9.3c3.4 section 11 and A9.3c3.1 section 5; treat the native smoke as strong but not perfectly deterministic |
| Optional Unicode clipboard verification; synthetic-project integrity re-test | Evidence gaps | Handled separately, as the researcher stated. The integrity re-test needs a new project, a SHA-256 recorded **before** the first open, and another after closing |
| Enter or double-click on a **historical-revision** coded row | Documented from the source, not separately evidenced | The source routes it through the ordinary jump (`_coded_activated` to `_navigate`; `app/queries.quotations_by_document` includes earlier-revision quotations; `_displayed_range` returns nothing for another revision) so the warning *Esta cita no se puede localizar en el texto mostrado.* is shown. No automated test targets this path and the human report for item 11 does not describe it |
| Exact path from a historical range to the document view; re-reading the project when the window opens | Not designed (A9.3c3 section 13 item 8) | Future design decision |
| **Pending: shortcuts named in `UX_WORKFLOWS.md` section 2** (`Ctrl+K` code picker, `Ctrl+Q` quotation without a code, `Ctrl+M` memo) | Documentation question, **not corrected** | Actual behaviour: a text search of `src/aspicioqda/ui` finds no such shortcut; the only context-related shortcuts are `Alt+Return`, `Alt+Enter` and an Escape shortcut. Contractual intent is **not** established: these look like planned interactions of A5, A6 and A8 (memos are not built in the UI), and whether the keys are to stay is a decision for the researcher. Left unchanged by this increment |
| **Outside A9.3d:** the remainder of A9 (retrieval as a tab over the centre area, export of a filtered retrieval, the rest of the A9 acceptance); comparative retrieval (A11) | Other stages | Roadmap |
| **Outside A9.3d:** the ADR-001 Narrator gate for the document view and the carried-forward accessibility items | Stack-level obligation, pending since M0 | Researcher test per `docs/roadmap/M0_SPIKES.md` S3 |

## 8. Final acceptance status and rationale

**ACCEPT WITH EXPLICIT LIMITATIONS** (Stage A9.3 only).

Rationale:

1. The documentation is closed: the obsolete statement is corrected, the workflow, the current and historical revision
   rules, the glossary terms and the limitations are in `UX_WORKFLOWS.md`, and the status note is in `MVP_SCOPE.md`.
2. The committed automated and native evidence supports the derived functional requirements (R1 to R11, R15) as stated in
   section 4, and the researcher reported 12 of 12 functional items as PASS. That report is human-reported and is treated as
   such. This does not mean that every requirement is completely verified: R1, R3, R6, R8 and R10 contain subcases that remain
   NOT VERIFIED or undocumented (sections 6 and 7), and they stay open.
3. No binding requirement conflicts with decisions A to E (section 4). The limitations are explicit, none waives a requirement,
   and no confirmed defect in A9.3 remains. D and E are tracked and non-blocking by the researcher's decision; E becomes
   blocking only on a reproducible acceptance-critical failure or an application crash, none of which was reported.
4. The acceptance is **limited**: it is a functional acceptance with the NOT VERIFIED items of section 6 retained. It does
   **not** claim accessibility acceptance, support for 200 % scaling, mixed-DPI or small displays, screen-reader or high-contrast
   behaviour, exact clipboard fidelity, or integrity of the walkthrough project.
5. It does not close A9 as a whole, and it does not close the ADR-001 Narrator gate.

Later findings: a later result (a section 6 item that fails or is newly verified, an application crash, a withdrawn decision)
does not by itself change this classification. It must be assessed against the binding requirements examined in section 4,
documented, and used to revise this record only when that assessment justifies it.
