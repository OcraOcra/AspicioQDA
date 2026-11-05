# Stage 4 evidence: durability, locking, backups and crash recovery

Content-free record of the Stage 4 fault-injection evidence (M1). Synthetic projects only. The JSON summaries in this
folder are the harness's own output, copied unchanged; they contain no research content, project or user names, paths
or project bytes (checked before copying: the only digests are the SQLite source ID and compile-options digest).
Decisions live in ADR-004; this file only records what was run and what it shows.

## Runtime
- Python 3.15.2 for Windows x64; SQLite 3.53.4, `sqlite_source_id()` `2026-07-24 19:02:57 bf7c7f30031888f4e796e429ab3978879485813aaca6f641c7b33e4e09459bcc`, compile-options SHA-256 `5e6e32ec78c079faee298e32450347df3d69523d22f4f5eb1d7c1d0ce4f90d9e` (the validated recovery runtime, ADR-004).
- Local NTFS. Microsoft Defender real-time protection: **confirmed active** for the Step 4.4b runs (read-only `Get-MpComputerStatus`; third-party products are not detected). Not recorded for the Step 4.4a and 4.4a-R2 runs.

## Runs
The harness is `tools/fault_harness.py` with its worker `tools/fault_worker.py`; it runs only when invoked explicitly
with `--destructive`, never in `tools/check.py`. Every termination is `TerminateJobObject` on a job object the harness
created for that worker, verified by exit code, launcher exit and zero active processes.

| File | Step | Harness at | Command (scratch parent elided) | Seed | Runs | Verified terminations | Result |
|---|---|---|---|---|---|---|---|
| `step-4.4a-bounded.json` | 4.4a | `bbd5222` | `run --destructive --repetitions 3` | none (deterministic) | 48 | 54 | 48 pass |
| `step-4.4a-R2-bounded.json` | 4.4a-R2 | `aebd1f8` | `run --destructive --repetitions 3` | none (deterministic) | 60 | 78 | 60 pass |
| `step-4.4b-pilot.json` | 4.4b pilot | intermediate, **not committed** | `run --destructive --plan pilot --seed 44021 --max-terminations 29` | 44021 | 23 | 28 | 22 pass, **1 inconclusive** |
| `step-4.4b-repilot.json` | 4.4b re-pilot | `052e3b5` | `run --destructive --scenario commit_window_small --scenario commit_window_large --repetitions 3 --seed 44021 --max-terminations 6` | 44021 | 6 | 6 | 6 pass |
| `step-4.4b-campaign.json` | 4.4b campaign | `052e3b5` | `run --destructive --plan campaign --seed 44022 --max-terminations 166` | 44022 | 144 | 166 | 144 pass |

Every command is `.venv\Scripts\python.exe -I tools\fault_harness.py ... --scratch-parent <disposable local folder> --summary <file>`.

- **Step 4.4b total: 200 verified terminations in 173 runs** (recovery and resolution runs terminate a writer first,
  then the procedure: two terminations per run). They are not 200 independent test cases.
- **The pilot's inconclusive run is kept:** a small COMMIT finished and the worker exited before the seeded termination,
  so no termination could be verified. The harness was then changed (the worker stays alive after COMMIT returns; delay
  ranges calibrated without terminations) and the two COMMIT-window scenarios were re-piloted. The pilot ran on that
  intermediate, uncommitted harness version and cannot be reproduced exactly.
- In the pilot file, the inconclusive run's availability is recorded as `damaged_or_uncertified`; it was classified
  before the `unclassified_no_observation` category existed. It is **not** a damaged project.
- **Reproducibility.** Deterministic-checkpoint scenarios reproduce at the listed commits. COMMIT-window terminations
  reproduce only in distribution: the seed fixes each delay, but operating-system scheduling decides where the
  termination lands, so the classification of individual runs will differ between replays.

## COMMIT window (Step 4.4b, 44 terminations)
Seeded delays 0–8 ms (3-row transaction) and 0–35 ms (1500 rows, cache spill) after a deterministic pause right before
COMMIT. The effect is classified from the files, never assumed from the delay:

| Observed | Runs | Transaction state |
|---|---|---|
| Commit point passed (journal deleted) | 23 | complete new state |
| Interrupted inside COMMIT, confirmed (project file or journal changed since the pause) | 18 | complete previous state after the authorized recovery |
| Terminated before COMMIT changed a file | 3 | complete previous state after recovery or inert resolution |

No mixed state was ever observed.

## Acceptance matrix (Stage 4 plan and ADR-004 obligations)
Decision labels as in the Stage 4 plan: D8 backups, D9 project locking, **D10 the fault-injection acceptance suite**.
Hot-journal recovery was decided in the ADR-004 crash-recovery amendments (R1–R5, A–B, then the quarantine, runtime and
inert-journal amendments).

| Requirement | Status | Evidence / limitation |
|---|---|---|
| D9 locking: live instance refused, stale lock taken over, foreign host refused | Verified | Unit and subprocess tests; refused before and taken over after every termination |
| D9 unsupported locations | Verified with limitations | Heuristic; drive types and attributes simulated in tests; no real network, sync or removable media |
| D8 online backup: verify, no-replace publish, manifest, inventory, interruption | Verified | Unit tests; backup terminations report incomplete, unrecorded and recorded correctly; published backups never changed |
| D8 change-gated triggers on open and import | Deferred to Stage 5 | Decisions D8-1 and D8-3 recorded in ADR-004 (2026-11-05) |
| D8 retention and automatic deletion | Deferred | Not approved; nothing is deleted |
| Backup cost | Verified for small and moderate projects | Step 4.2a measured synthetic projects of about 1.1, 11 and **55 MB** (55 MB: 375 ms total without, 591 ms with the application check); no 500 MB or 1 GB test |
| Free-space refusal | Verified | Unit tests; the threshold is provisional |
| Migration evidence, per-step `data_version`, reached version | Verified | Unit tests; migration terminations keep the committed version; no implicit migration |
| Hot-journal recovery with forensic preservation | Verified | Real terminated writers, including inside COMMIT |
| Foreign journal (R3) | Verified with limitations | Can be certified yet historically wrong; preservation is the only mitigation |
| Recovery-pending marker | Verified | Persists across sessions; blocks every opening path |
| Complete forensic-evidence verification | Verified with limitations | A preservation rewritten consistently before its first verification is undetectable |
| Validated-runtime guard | Verified | Positive and negative tests; DLL authenticity is a packaging requirement |
| Inert-journal resolution | Verified | 16 occurrences in Step 4.4b, all resolved through the authorized procedure |
| Restart of a recovery or resolution interrupted after its marker, journal still present | Deferred with release condition | 9 runs safely blocked (`blocked_pending_deferred_restart`); no restart procedure yet |
| T1 crash during writes | Verified with limitations | About 75 write and COMMIT-window terminations through the production transaction manager (raw SQL, not the repository functions); all-or-nothing |
| T3 second instance, T7 stale lock | Verified | |
| T5 disk full | Verified with limitations | Simulated with `max_page_count`; no real disk exhaustion |
| T6 read-only file | Verified | |
| T8 migration termination | Verified | Synthetic two-step test registry |
| T9 hot journal | Verified | |
| External busy writer (RESERVED, EXCLUSIVE) | Verified | Unit tests |
| Run with antivirus active | Verified with limitations | Defender confirmed active (Step 4.4b); third-party products unknown |
| SQLite version recorded | Verified | 3.53.4 (ADR-004) |
| Inaccessible folder | Verified with limitations | Simulated; no real ACL denial |
| Power-loss durability | Not verified | Not claimed |
| `synchronous=EXTRA` adding durability over FULL on Windows | Not verified | Not claimed |

## Scope of the claims
Process termination demonstrates crash consistency of the production code paths only. It says nothing about power
loss, drive or USB write caches, hardware or file-system faults, sync clients or programs that ignore SQLite's locks.
