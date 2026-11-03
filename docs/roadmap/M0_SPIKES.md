# M0 feasibility spikes: protocol (authoritative)

Status: approved for **preparation and S6 only** (2026-11-01). The candidate spikes (S1–S5) each need user approval of an exact install list first. ADR-001 and the A5b part of ADR-004 stay *Proposed* until the measured results are reviewed.

## 1. Rules
- Workspace: `C:\Users\marco\Projects\AspicioQDA_spikes\` (throwaway; never part of the production repository).
- The research workspace is read-only. Only the fixtures listed in §3 are copied, with SHA-256s.
- No ATLAS.ti, atlasti MCP, REA or Windows-MCP. No LucemQDA/QualCoder.
- No installs without approval of an exact list: name, version, source, licence, network behaviour.
- Every number is measured on this machine and reported with the method; anything not measured is reported as "not measured". Repeated timings report the median of 5 runs and the machine specification.
- Time box per candidate: S1+S2 ≤ 4 h of agent work, S4 ≤ 1 h. An overrun is recorded as a result ("incomplete within time box" + reason), not extended silently.
- The spikes are not prototypes: no domain model, no persistence beyond S6, no UI beyond what a criterion needs.

## 2. Uncertainties → spikes
| Risk | Spike |
|---|---|
| Unicode selection fidelity | S1 |
| Overlapping quotation rendering | S2a |
| Navigation to coded evidence | S2b |
| Accessibility | S3 |
| Windows packaging | S4 |
| Maintainability by a small academic team | S5 |
| SQLite durability, locking and recovery (stack-neutral) | S6 |

## 3. Shared harness (`AspicioQDA_spikes/harness/`, Python standard library only)
- `fixtures/`: copies of `exp02/input/Interview_D_unicode.txt` and `Interview_C_crlf.txt`; source texts extracted from `exp05/input/EXP005_F12_grapheme_split.qdpx` and `exp06b/input/EXP006b_mapping.qdpx`; generated edge-case strings; a generated ~2 MB Spanish transcript with 5,000 quotations including overlaps and nesting (fixed seed). `MANIFEST.sha256` covers every file.
- `quotations.json`: fixture, code-point range, expected text and flags (split cluster, overlap group).
- `canonicalize.py`: the ADR-003 procedure (strict UTF-8, BOM out, CRLF/CR → LF, nothing else).
- `check_results.py`: validates `results/<stack>.json` against the schema in §5.
- `oracle_offsets.py`: a copy of the research `tools/offsets.py` with a provenance note (reference subset of UAX #29; fails closed).

## 4. Candidate spikes (one minimal throwaway app per stack, identical scope)
| Spike | Task | Pass criteria |
|---|---|---|
| S1 | Load canonical text read-only; map widget positions ↔ code points | Widget raw text equals canonical text for every fixture, after a documented separator mapping. Each `quotations.json` range set programmatically reads back identically. A 10,000-sample random cp → widget → cp round trip is the identity. No position inside a surrogate pair is produced. Split clusters are flagged. Segmenter and Unicode version recorded |
| S2a | Render 3 overlapping + 2 nested quotations, plus minimal margin brackets | All 5 visually distinguishable; a click returns the right quotation ids |
| S2b | Quotation list → jump to quotation #4,000 in the 2 MB text (scroll + select) | Measured: open + decorate ms, jump ms, memory after load (provisional target: open ≤ 2 s on this machine; jump visibly immediate) |
| S3 | Accessibility checklist (≤ 15 min, performed by the user) | Narrator (NVDA if the user installs it): line reading, blank lines, selection announcement, keyboard-only selection. Recorded by the user, not by the agent |
| S4 | Windows installable artifact | Size, cold-start ms, offline install, bundled-licence inventory |
| S5 | Complexity record from S1+S2 | LOC, languages/toolchains, build steps, dependency count, test setup effort |

## 5. Result schema (`results/<stack>.json`)
```json
{"stack": "python-pyside6|dotnet-avalonia|tauri-codemirror|sqlite",
 "versions": {"...": "..."}, "machine": {"os": "...", "cpu": "...", "ram_gb": 0},
 "tests": [{"id": "S1.roundtrip", "status": "pass|fail|not_measured|incomplete", "detail": "..."}],
 "metrics": [{"id": "S2b.open_ms", "median": 0, "runs": [0, 0, 0, 0, 0], "unit": "ms", "method": "..."}],
 "limitations": ["..."]}
```

## 6. Scoring (weights fixed before any spike runs)
| Criterion | Weight |
|---|---|
| Editor fidelity and Unicode (S1) | 25 |
| Maintainability (S5, team fit) | 20 |
| Accessibility (S3) | 10 |
| Packaging (S4) | 10 |
| Testability (headless tests, CI) | 10 |
| Navigation / overlap UX (S2) | 10 |
| i18n | 5 |
| Performance (S2b) | 5 |
| Licences / dependencies | 5 |
Fit with future local AI/MCP is a tie-breaker only. A hard failure of an S1 criterion disqualifies a candidate unless a documented workaround passes.

## 7. S6 — SQLite configuration (stack-neutral; Python standard library `sqlite3`)
Configurations:
| ID | journal | locking | synchronous |
|---|---|---|---|
| C1 | DELETE | NORMAL | FULL |
| C2 | DELETE | NORMAL | EXTRA |
| C3 | WAL | NORMAL | FULL |
| C4 | DELETE | EXCLUSIVE | FULL |
All configurations use `foreign_keys=ON`, explicit `BEGIN IMMEDIATE … COMMIT`, and a schema that reuses DATA_MODEL patterns.

| Test | Method | Pass |
|---|---|---|
| T1 crash consistency | Child process commits numbered transactions in a loop and reports each acknowledged commit; the parent kills it at random moments (N iterations) | `integrity_check = ok`, `foreign_key_check` empty, last row = last acknowledged commit or the next one |
| T2 online backup during writes | Backup API while a writer is active | Backup passes integrity and equals a committed state |
| T3 second opener | Another process opens and tries to read and write | Error class and timing recorded; advisory lock-file behaviour recorded |
| T4 open-file copy (informational) | Copy the file while open idle and during writes | Observed only. **Copying an open file stays unsupported whatever the outcome** |
| T5 disk full | `max_page_count` forces `SQLITE_FULL` mid-transaction | Rollback; database intact |
| T6 read-only target | Read-only file attribute | Error class recorded; no corruption |
| T7 stale lock file | Kill the holder | Stale lock detected (pid not alive) |
| T8 crash during migration | Kill inside the migration transaction | Old schema version intact; pre-migration backup intact |
| T9 hot journal + read-only open | After a T1 kill, open read-only first | Behaviour recorded (affects read-only open, Tier B) |
| T10 commit latency | Median time of a small command transaction | Informational: cost of FULL vs EXTRA vs WAL |
Limitation, always reported: killing a process tests crash consistency, **not power-loss durability**, which depends on the OS, drive caches and storage stack.

## 8. Outputs
- `AspicioQDA_spikes/results/*.json` and `AspicioQDA_spikes/M0_RESULTS.md` (findings, scores, failures, unmeasured items, draft recommendation).
- After user review: ADR-001 and ADR-004 updated.
