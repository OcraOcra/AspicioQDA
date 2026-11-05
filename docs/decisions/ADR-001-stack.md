# ADR-001 — Language, GUI toolkit and packaging

Status: **Accepted — 2026-11-03.** Approved explicitly by the user after reviewing the M0 and M0b evidence, the historical S3 Narrator observations, the manual marginalia accessibility results and the LGPL compliance planning. This approves the technology architecture; it is **not** certification that implementation, accessibility, security or distribution requirements are satisfied (see "Carried-forward commitments"). Factual amendments since acceptance: "Runtime amendment: Python 3.15" (2026-11-04) and "Dependency record: PySide6" (2026-11-05). Earlier text in this file (Context, pre-spike evidence, M0 review, conditional recommendation, draft decision text) is preserved as historical record; where it conflicts with "Decision", the Decision section wins.
**Runtime amendment accepted (2026-11-04, by the user, Stage 4.3e):** Python 3.15 replaces Python 3.14 as the runtime; see "Runtime amendment: Python 3.15" below. Everything else in this ADR is unchanged.
Date: 2026-11-01

## Context
AspicioQDA needs:
- a reliable read-only document view with exact Unicode selections, overlapping coded highlights and fast navigation (UNICODE_CONTRACT, MVP_SCOPE A4–A5);
- a Spanish-first, accessible UI;
- Windows distribution, with cross-platform support later where feasible;
- SQLite persistence (ADR-004);
- long-term maintenance by a small academic team.

Local AI, transcription and MCP are future capabilities, not MVP dependencies.

## Candidates
1. Python 3.14 + PySide6 6.12 (Qt 6, LGPLv3) + stdlib `sqlite3`
2. C# / .NET 10 LTS + Avalonia 12 (MIT) + AvaloniaEdit 12 (MIT) + Microsoft.Data.Sqlite
3. Rust + TypeScript + Tauri 2 (MIT/Apache-2.0) + CodeMirror 6 (MIT) + rusqlite

## Pre-spike evidence (upstream documentation, package registries and issue trackers, 2026-11-01/02; no benchmarks)
Current versions from the registries on 2026-11-02:
- PySide6 6.12.0 (2026-10-08; abi3 wheels; Python 3.10–3.15)
- .NET SDK 10.0.403 (LTS)
- Avalonia 12.1.4; Avalonia.AvaloniaEdit 12.0.0
- Tauri 2.12.5 (crate; MSRV 1.90) and @tauri-apps/cli 2.12.4
- @codemirror/view 6.43.15 and @codemirror/state 6.7.6
- Rust stable 1.99.1

| Topic | Python + PySide6 | .NET + Avalonia | Rust/TS + Tauri |
|---|---|---|---|
| Text widget | QTextEdit/QPlainTextEdit with extra selections and custom margins. Positions are UTF-16 even from Python | AvaloniaEdit: background renderers, margins; 12.0.0 is current, compatibility with Avalonia 12.1 to be confirmed in the spike | CodeMirror 6 decorations and gutters. Overlapping marks merge into one DOM element; the author recommends custom range splitting |
| Unicode | Domain strings are code-point native; UTF-16 at the widget | UTF-16 everywhere; `Rune` for code points | Rust UTF-8, JS UTF-16; `unicode-segmentation`, `Intl.Segmenter` |
| Accessibility | Qt UIA exists. Open NVDA/Narrator issues in text widgets (QTBUG-130489: blank lines not announced; QTBUG-69472) | Avalonia documents UIA support on Windows; AvaloniaEdit's editor automation peer is unknown | WebView2/Chromium accessibility is mature |
| Packaging | `pyside6-deploy` (wraps Nuitka 4.x: AGPLv3 with an exception for created binaries) or PyInstaller 6.22 (GPLv2+ with an exception for distributed programs) | `dotnet publish` self-contained | Tauri bundler (MSI/NSIS). WebView2 bootstrapper, or an offline installer (~127 MB) for offline sites |
| Team | One language; the existing research tooling is Python | One language, strong static typing | Two languages and an IPC boundary |
| Telemetry to disable during spikes | none known in pip/PySide6 | .NET SDK CLI telemetry is on by default (`DOTNET_CLI_TELEMETRY_OPTOUT=1`); Avalonia build tooling has had build telemetry (verify; opt out if present) | Tauri CLI: verify; npm: no install scripts beyond the listed packages |
| This machine | Python 3.14.7 and 3.15.1 installed | .NET 10.0.12 runtime only (no SDK); VS Build Tools 2026 present | Node 24 / npm 11.19; WebView2 runtime 156; VS Build Tools 2026 present (C++ workload unverified); no Rust |

Sources: PyPI (PySide6, PySide6-Essentials, regex, pyinstaller), nuitka.net download/licence page, NuGet (Avalonia, Avalonia.AvaloniaEdit, Microsoft.Data.Sqlite), npm (@tauri-apps/cli, @tauri-apps/api, @codemirror/view, @codemirror/state, esbuild), crates.io (tauri, unicode-segmentation), .NET release metadata, Rust stable channel manifest; Qt for Python `pyside6-deploy` docs; Qt bug tracker QTBUG-130489 and QTBUG-69472; Avalonia accessibility docs; AvaloniaEdit release mirror; Tauri v2 Windows installer docs; CodeMirror discussion "Overlapping Text Annotations"; unicode-segmentation changelog; .NET `Rune` docs.

## Decision procedure
Run S1–S5 per candidate under identical scope and time boxes. Score with the fixed weights in `M0_SPIKES.md` §6. Recommend one stack with explicit trade-offs and reasons for rejecting the others. Then the user reviews.

## M0 review and conditional recommendation (2026-11-02; **not accepted**)
Basis: `AspicioQDA_spikes/M0_RESULTS.md`, `results/*.json` (test statuses re-parsed), the three `BUILD.md` files. No spike was repeated and none was found invalid. Minor record error: M0_RESULTS §3 reports "18 pass" for G1; the JSON has 24 pass, 11 info, 2 not_measured, 1 fail.

### Evidence audit of the draft scores (79.0 / 72.0 / 71.5; arithmetic correct)
- **Demonstrated by tests:** S1 (all criteria, all stacks), S2a, S2b timings, S4 artifact size and start time, dependency counts, licence metadata (not a legal review), no sockets observed.
- **Judgement or documentation only:** Maintainability (weight 20; the maintainers' skills are unknown), Testability for C# and Tauri (headless options not evaluated, but scored as weaknesses), i18n (partly informed), Licences.
- **Not measured for any stack:** screen-reader use, any installer (none built for Python or C# either), developer productivity, Linux/macOS, cold start after reboot, bidi, scrolling, very long lines.
- **Different semantics:** jump time (Qt synchronous repaint / Avalonia forced render / CodeMirror two-frame quantised), open time (Tauri includes IPC and two frames), memory (Tauri sums several processes). Score differences of 0.5–1 point in Performance and Navigation are below measurement resolution; all three meet the ≤ 2 s target.
- **Double counting:** Tauri's supply chain (Maintainability and Licences); Qt's LGPL duties (Packaging and Licences); S2b timing (Navigation and Performance); test setup (S5 and Testability).
- **Gate:** UX_WORKFLOWS §6 requires the document view to be readable by Narrator. The weights stay unchanged, but **actual document readability through Narrator is applied as an acceptance gate**, like an S1 hard failure. An absent or wrong accessible name, or another metadata defect, counts as a potentially remediable issue, not as proof that the editor is unusable.

### Sensitivity (fixed rubric; one unresolved outcome per row)
| Scenario | Python | C# | Tauri |
|---|---|---|---|
| Reported | 79.0 | 72.0 | 71.5 |
| Testability parity (C# 3→4, Tauri 3→3.5) | 79.0 | 74.0 | 72.5 |
| Qt: blank lines read wrongly (A 3→2) | 77.0 | – | – |
| Qt: document not readable (A→1) | 75.0, **gate fails** | – | – |
| Tauri: Narrator fully good (A 4→5) | – | – | 73.5 |
| C#: custom peer exposing ValuePattern only (A→2) / Avalonia framework extension (A→4, M 4→3) | – | 73.0 / 73.0 | – |
| Tauri installer clean (+1) / problematic (−2) | – | – | 72.5 / 69.5 |
| Maintainers confirmed proficient in Python (M 4→4.5) | 81.0 | – | – |
| Maintainers confirmed proficient in C# (M 4→5) | – | 76.0, still gated | – |
| Maintainers confirmed proficient in Rust + TypeScript (M 2.5→4) | – | – | 77.5 |
| Python not available to the maintainers (M 4→2.5) | 73.0 | – | – |
| Worst plausible Python vs best plausible Tauri, maintainer skills excluded | 77.0 | – | 75.5 |

The order changes if Qt fails the Narrator gate, or if the maintainers' skills favour Rust + TypeScript or exclude Python. **The maintainers' long-term skills are an explicit, unanswered decision input; Python familiarity is not assumed.** Neither the Tauri installer nor a performance rerun can change the order.

### Editor and Unicode differences
All are handled by UNICODE_CONTRACT or are bounded UI tasks:
- Qt's LF→U+2029 mapping is handled by reading text from the model.
- Surrogate-interior positions are rejected by the PositionMap on every stack.
- AvaloniaEdit's cluster-splitting caret is a widget override; ranges stay exact and flagged.
- StringInfo has no GB9c; segmentation is used for flags only, and the version is recorded.
- CodeMirror `moveByChar` (if `@codemirror/commands` is adopted) is configurable.
- Tauri's duplicated Rust/TS rules can be reduced by design.
- Python `regex` does not expose its Unicode version: record its pinned release and documented Unicode version.

The structural item is G3's per-OS engines (WebKitGTK, WKWebView) and the Evergreen WebView2 runtime: G3's caret and accessibility evidence does not transfer to other platforms or runtime updates without re-validation. The invariant is unchanged: code points, `[start, end)`, bound to revision id + text hash.

### Accessibility evidence (UI Automation only; no screen reader run yet)
- **G1 Qt:** Edit + TextPattern, exact text; blank lines merged into the previous line range (shape of QTBUG-130489); PySide6 does not bind `textAtOffset`.
- **G3 WebView2:** Edit + TextPattern, per-line children, blank lines separate, no custom code.
- **G2 AvaloniaEdit:** a non-control Group with no TextPattern. A search of the type names in the Avalonia 12.1.4 assemblies in `cs/build_out/fdd` found that the public provider interfaces in `Avalonia.Controls.dll` include Value, Selection, Scroll and others, **but no `ITextProvider`/`ITextRangeProvider`**; those exist only as Win32 COM interop. *Inferred, not verified against Avalonia documentation or source:* a custom AvaloniaEdit peer could expose a ValuePattern, but a line-navigable text pattern appears to require extending Avalonia's automation framework on each OS.
- **Gate test:** the user runs Narrator on G1 and G3 (`AspicioQDA_spikes/S3_NARRATOR_RESULTS.md`). **No result is recorded yet.**

### Input validation (all stacks)
DOCX (M3) and QDPX (M7) imports are untrusted ZIP + XML input.
- **Rust:** gives memory safety for safe Rust code, but **not automatically for native or `unsafe` dependencies**.
- **Python and C#:** memory-safe application code, but their ZIP/XML parsing may go through native libraries.
- **Mandatory in every stack:**
  - decompression limits (size, entry count, ratio);
  - XML external entities/DTDs disabled, and entity expansion bounded;
  - no extraction to disk (in memory, PRIVACY_SECURITY P4) and no trust in archive paths;
  - input size limits;
  - strict UTF-8 (ADR-003);
  - reporting instead of guessing.
- **Consequence:** this is a modest point in Rust's favour; it does not decide the stack.

### Conditional recommendation
**Python 3.14 + PySide6 (Qt 6, LGPL-3.0, dynamically linked) + stdlib `sqlite3`, PyInstaller onedir. Confidence: moderate.** Stated only on these conditions:
1. The Qt document view is readable with Narrator (user test; pending).
2. The maintainers confirm they can support Python long term (pending).
3. Qt's LGPL obligations are acceptable (pending).
4. M1 commits to: a strict type checker in CI with distinct offset types; block-scoped highlighting (not per-segment `ExtraSelection`; 2,044 ms vs 776 ms measured); LGPL texts and replaceable Qt libraries; QtNetwork/TLS excluded, with a no-socket test.

Strongest argument for each alternative:
- **Rust/TS + Tauri:** the best structural accessibility evidence, the smallest artifact (8.6 MB) and a readable Unicode version. **It is the fallback** if the Qt view fails the gate or the maintainers are Rust + TypeScript-proficient. Costs: two languages, an IPC boundary, a large supply chain and per-OS engine re-validation.
- **C# + Avalonia:** static typing, MIT licences, the fastest and simplest overlap renderer (252 ms open). It is blocked by the document-view accessibility path described above; it would be reconsidered only if a supported text pattern is shown to exist.

### Draft decision text (**historical draft; superseded by the "Decision" section**)
> AspicioQDA uses Python 3.14 with PySide6 (Qt 6, LGPL-3.0, dynamically linked), the stdlib `sqlite3` binding and PyInstaller onedir packaging. Core grapheme segmentation uses the pinned `regex` module; its release and Unicode version are recorded and tested against the research oracle. Offset kinds are distinct static types enforced by a strict type checker in CI. The document view uses block-scoped highlighting. The distribution excludes QtNetwork and TLS plugins. Accepted on condition that the Qt document view passed the Narrator test on <date> and that the maintainers confirmed Python.

## Decision
**Accepted by the user on 2026-11-03.**
- **Language and GUI:** Python 3.14 + PySide6 / Qt 6 (LGPL-3.0, dynamically linked). **Amended 2026-11-04: Python 3.15** (see "Runtime amendment: Python 3.15"); every other mention of Python 3.14 in this Decision section is to be read as Python 3.15.
- **Persistence:** Python standard-library `sqlite3` (configuration per ADR-004).
- **Packaging:** PyInstaller **onedir** for the initial Windows distribution.
- Core grapheme segmentation uses the pinned `regex` module (release and Unicode version recorded and tested against the research oracle); offset kinds are distinct static types enforced by a strict type checker in CI; the document view uses block-scoped highlighting.
- The draft text's closing conditions ("accepted on condition that the Narrator test passed ... and that the maintainers confirmed Python") and its wording "excludes QtNetwork and TLS plugins" are **replaced** by the commitments and the Qt module policy below.

### Commitments preserved by this decision
1. **Architecture boundaries.** Domain and application-service code stay independent of Qt and of any LLM framework, enforced by a dependency check in CI (item 4 below).
2. **Contracts and quality.** The Unicode quotation-anchor contract (UNICODE_CONTRACT, ADR-002/003), strict typing with distinct offset types, and automated tests are maintained.
3. **Accessibility issues carried forward (unresolved; see "Carried-forward items").** Qt blank-line announcements, margin-label accessibility, keyboard workflows, overflow navigation.
4. **Hardening tests required in M1/M2:** real mouse drag-and-drop, large-document margin behaviour (huge single paragraph, lazy-layout scroll consistency), 1.0–2.0 display scaling, RTL/bidi, IME.
5. **Maintainer skills are unknown: an accepted risk** with documented mitigations (see the risk section below).
6. **LGPL compliance is a mandatory release gate.** The user's acceptance is in principle; the actual release package must pass `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md` and an appropriate legal review before any public distribution.
7. **M0 and M0b results are historical evidence** and are preserved, not rewritten (`AspicioQDA_spikes/M0_RESULTS.md`, `results/`, `S3_NARRATOR_RESULTS.md`, `m0b/`).
8. **Rust/TypeScript/Tauri is documented as the viable alternative** (strongest argument and revisit triggers: `M0b_DECISION_RECOMMENDATION.md` §3 and §6). **No second implementation is created.**

### Adopted M0b additions and module policy (from the recommendation)
**Python 3.14 + PySide6 (Qt 6, LGPL-3.0, dynamically linked), stdlib `sqlite3`, PyInstaller onedir**, with the M1 commitments of the conditional recommendation (item 4) and:
1. The quotation list is the documented accessible equivalent of the custom-painted margin; test it with Narrator.
2. Margin geometry uses the line of the last included character (`end − 1`), line-aware lanes, a "+N" overflow row with keyboard reachability, and the Qt-free layout module with its test vectors.
3. Hardening tests in M1: huge single paragraph, lazy-layout scroll consistency, 1.0–2.0 display scaling, RTL/bidi, IME, and a manual real-mouse drag-and-drop check.
4. Domain code stays Qt-free and LLM-framework-free, enforced by a dependency check in CI.
5. **Qt module policy (replaces the wording "QtNetwork and TLS excluded" in the draft text above).** The package contains only the Qt modules on an explicit, **versioned allowlist** (one file in the repository, with a reason, licence and security note per module). Adding a module, for example **QtSvg (available under LGPL-3.0; not permanently excluded)**, requires a recorded licence review and security review and an allowlist version bump. QtNetwork and the TLS plugins are **excluded from the initial offline MVP package where feasible**. Exclusion of a module is a packaging choice; it is **not evidence that the application makes no network connections**: offline operation must be verified independently (see the checklist, §1 and §5).

### Two separate things (do not conflate)
- **(a) Acceptance of the technology architecture** (this ADR): Python 3.14 + PySide6 as the stack for the MVP and its desktop evolution.
- **(b) Release-time LGPL compliance verification**: a separate, **mandatory gate before any public distribution** (`docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md` §5). Accepting (a) does not satisfy (b); (b) is not a prerequisite for starting M1, but M1 builds its inventory and allowlist checks.

### Architectural risk: maintainer skills are unknown (documented risk, not a prerequisite for M1)
The future maintainers' programming skills are unknown; Python familiarity is not assumed. This is recorded as an **accepted architectural risk** with mitigations, not as an open question that blocks M1:
- **Onboarding:** a short architecture map (modules, dependency rules, where Qt is allowed), one-command environment setup, a "first change" guide, and a written list of Qt gotchas found in M0/M0b (surrogate-interior positions, LF → U+2029, per-segment `ExtraSelection` cost, geometry from the last included character).
- **Keep the Qt surface thin:** domain and layout code Qt-free (proved workable in M0b: 0.07 s unit tests), UI classes small and separately testable.
- **Testing as the safety net:** strict type checker with distinct offset types, property tests on the Unicode fixtures, headless Qt tests, the vector-tested margin layout, a GUI checklist; CI blocks merges on failure.
- **Reversibility:** the Qt-free layers (domain, persistence, layout) are reusable if the UI toolkit ever changes.
- **Revisit trigger:** if, when a release is planned, no maintainer can support Python/Qt, reopen the decision using `M0b_DECISION_RECOMMENDATION.md` §6.

### Carried-forward items (accepted; none of them blocks the start of M1)
1. **Narrator, document text readability (the original M0 S3 gate): informal supporting evidence exists; full accessibility acceptance remains pending.** Recorded in `AspicioQDA_spikes/S3_NARRATOR_RESULTS.md` (user-reported on 2026-11-02 with the original M0 prototypes; first reported in a separate conversation; the user is not experienced in accessibility testing; not professional certification). **G1 (Python/PySide6), reported:** Narrator reads document lines (by clicking a line or paragraph, it announces the text); text-selection announcements work; **blank lines are skipped / not individually announced**; the user's impression is that Narrator reads the document correctly. **G3 (Rust/Tauri/CodeMirror), impression only:** effectively the same as G1, no important responsiveness difference, selection-state changes announced while navigating; no separate verification. **Not verified (no result is claimed):** the editor's exact accessible name, every keyboard-only navigation path, emoji/grapheme-cluster navigation, quotation-list interaction in the M0 test, highlight legibility, Narrator version and settings, exact spoken output. **So the narrow readability check has supporting informal manual evidence for G1 (with the blank-line weakness, consistent with the Qt UI Automation finding), and the S3 criteria are not all passed.** The ADR gate itself is for the user to judge. **Separate from this**, the later M0b findings of 2026-11-03 on the G1 `dense` prototype (`AspicioQDA_spikes/m0b/M0b_MANUAL_RESULTS.md`: Narrator announces quotation and code lists, identifiers and code names; Alt+Down announces quotations; Enter navigates to the passage; the margin is exposed only as a group, labels not announced individually; overflow-row quotations and drag-and-drop not verified) concern the quotation list and marginalia, are also informal, and must not be read as S3 text-view results.
2. *(Maintainer skills: see the risk section above; not an open prerequisite.)*
3. **Qt LGPL-3.0 distribution obligations: provisionally accepted in principle by the user (2026-11-03); this is not completed legal compliance.** The user is willing to comply with proper notices, availability of the corresponding Qt/PySide6 source, replaceable dynamically linked Qt libraries and respect for users' LGPL rights, and does not intend to buy a commercial Qt licence unless a specific technical or legal requirement makes it necessary. Required next: the per-file licence audit (`AspicioQDA_spikes/m0b/LGPL_LICENCE_AUDIT.md`: not every Qt module is LGPL; the PySide6-Essentials wheel contains GPL-only Qt libraries that must never be bundled) and the compliance checklist `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`, with **verification before any public distribution** and a legal review by a qualified person.
4. **Accessibility issues carried into M1/M2 (unresolved, informal evidence only):** Qt text view blank lines not individually announced; the custom-painted margin's labels not announced individually (the margin is exposed as a group; the quotation list with Alt+Down and Enter is the working path); keyboard-only workflows to be verified end to end (including keyboard assignment, Ctrl+Shift+C, and its announcement); navigation to quotations reached through the "+N más" overflow row not verified; NVDA, bidi and IME untested. No accessibility acceptance is claimed.
If, later, one of these turns into a failure, the decision is reconsidered with the triggers listed in `M0b_DECISION_RECOMMENDATION.md` §6.

This ADR is accepted, but **M1 does not start until the user gives a separate, explicit M1 authorization**; initialising the production repository, installing dependencies and any M1 implementation are "ask first" actions (`CLAUDE.md`).

## Runtime amendment: Python 3.15 (accepted 2026-11-04)
**Reason.** The SQLite shipped with the Python 3.14.7 Windows build (3.50.4) lacks the fix for the 2026-06-24 crafted-hot-journal deletion report (ADR-004 *Crash recovery*, *SQLite runtime*). The official Python 3.15 Windows builds ship SQLite 3.53.4, which contains it. A replaced or self-built `sqlite3.dll` was rejected: it loses the PSF signature, can differ in compile options and is silently overwritten by Python updates.

**Selected runtime.** CPython **3.15.2** for Windows x64 (`tags/v3.15.2:5e58eaa`, 2026-10-25, MSC v.1951), the official python.org build, used side by side with Python 3.14 (which stays installed as a fallback and is not modified):
- obtained as the official nuget.org package `python` 3.15.2 (owners CPython / steve.dower; package SHA-256 `294f5ed7…98f0`), extracted to `%LOCALAPPDATA%\Programs\Python\Python3152`: no installer, no registry entry, no `PATH` change. The full installer was not used because it could have upgraded the existing all-users 3.15.1 in place;
- its `python.exe`, `python315.dll`, `sqlite3.dll` and `_sqlite3.pyd` are byte-identical to those in the python.org embeddable zip, whose SHA-256 (`d012f3aa…1f62`) matches the python.org release page; every one carries a valid Authenticode signature of the Python Software Foundation;
- `python.exe` `d4e19e9a…9fbd`, `python315.dll` `9862572f…b7c2`, `sqlite3.dll` `73530e8f…acd8` (SQLite 3.53.4), `_sqlite3.pyd` `851e8bfa…6295`;
- `unicodedata` reports Unicode **17.0.0** (3.14.7: 16.0.0); see UNICODE_CONTRACT §2a.

**Evidence (Stage 4.3d on 3.15.1, Stage 4.3e on 3.15.2; isolated copies, synthetic data only).**
- Every pinned development and runtime dependency exists at the same version for CPython 3.15 / Windows x64; the binary wheels' SHA-256 match PyPI's published digests and the pure wheels are byte-identical to the Stage 1 wheelhouse. `pip check` clean.
- PySide6 **6.12.0** (PySide6-Essentials 6.12.0, shiboken6 6.12.0, `cp310-abi3` wheels; Qt 6.12.0): QtCore, QtGui and QtWidgets import; an offscreen widget was built, grabbed to an image and the event loop exited cleanly; Unicode label text round-tripped. This is a smoke test, not UI acceptance; when this amendment was accepted PySide6 was not yet a pinned dependency (it is now: see "Dependency record: PySide6").
- The full quality gate in isolation: every step passed except four tests that deliberately pinned the old runtime (Python 3.14, SQLite 3.50.4 twice, Unicode 16.0.0); 1146 others passed, the two symbolic-link skips unchanged, 7 import contracts kept. Two deviations, in the disposable copies only: `requires-python` and the gate's version check were widened, and the environment lived at a short path because a PySide6 wheel exceeds Windows' 260-character limit under a long folder.
- Persistence, locking, backups, migration and recovery behave identically (ADR-004 *Runtime evidence*).

**Consequences.** `requires-python` becomes `>=3.15,<3.16`; the hash-pinned requirements are rebuilt for CPython 3.15; the quality gate requires Python 3.15. Packaging must bundle and verify the SQLite of the validated runtime (ADR-004). Moving to another Python minor or patch release, or another SQLite, needs a new validation and, for recovery, an allowlist entry.

## Dependency record: PySide6 (factual, 2026-11-05)
A record of fact, not a change of decision: the Decision, the module policy and the carried-forward commitments are
unchanged.
- Since M1 Stage 5.3 (authorized by the user) **PySide6-Essentials 6.12.0** and **shiboken6 6.12.0** are runtime
  dependencies: exact pins in `pyproject.toml` and hash pins in `requirements/runtime.txt`, the official Windows x64
  `cp310-abi3` wheels from PyPI (SHA-256 `c9a95102…cb42` and `a1906cb8…438e`, matched against PyPI's published
  digests), installed offline from the local wheelhouse into the CPython 3.15.2 development environment (Qt 6.12.0).
  PySide6-Addons is not installed.
- Licence LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only; the LGPL obligations, the per-file audit and the rule that
  GPL-only Qt libraries in the Essentials wheel are never bundled stay as in "Carried-forward items" and
  `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`. Nothing has been distributed.
- **Module restrictions unchanged and enforced:** the application imports only QtCore, QtGui and QtWidgets; tests may
  also import QtTest. `tools/check.py` refuses any other PySide6 module; an import-linter contract keeps Qt out of
  the domain, text, storage and application layers. QtNetwork and TLS plugins remain excluded; the project's use of Qt does no
  network I/O.
- **Architecture unchanged:** Qt widgets live on the GUI thread; one worker thread owns the project session
  (ARCHITECTURE). This record is not UI, accessibility, security or distribution acceptance.

## Consequences
- The grapheme library and Unicode version (UNICODE_CONTRACT §5) follow from this decision.
- M1 may start only on the user's separate, explicit authorization (this ADR is accepted).
