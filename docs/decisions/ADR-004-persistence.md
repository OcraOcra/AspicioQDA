# ADR-004 — Persistence: one SQLite file per project, one transaction per command

Status: **Partly accepted.**
- **A5a accepted** (2026-11-01).
- **A5b proposed** — locking and journal configuration pending the M0 S6 results and user review.

## Context
Requirements:
- researchers must not lose work (FR-PRJ-002/003);
- saves and imports must be atomic (TR-INT-002);
- a versioned format with backups before migration (TR-MIG-001…003);
- a portable, self-contained project file.

Research shows the reference product uses one SQLite store per project with backup copies (FIND-028, V-exp), work units with sanity checks and numbered migrations (BINARY-SURVEY F6, V-bin; behaviour inferred). That transaction machinery (nested transactions, commit-conflict levels) is not needed for a single-user application.

## Decision — A5a (accepted)
- One SQLite file per project; that file is the project.
- One `BEGIN IMMEDIATE` transaction per user command, so every change is saved at commit. No separate "save" step.
- `foreign_keys=ON`, verified after opening. `synchronous` is FULL or EXTRA (chosen after S6).
- `application_id` + `user_version`. Numbered forward migrations in one transaction after an online backup. A newer version is refused.
- Integrity checker (DATA_MODEL §6) on open and on demand.
- **Supported backup mechanism: the SQLite online backup API**, written to a temp file, verified, renamed atomically. Taken on open, before import, migration and destructive commands, and on request.
- **Copying an open project file is unsupported** as a backup method, whatever tests observe.
- Process-kill tests demonstrate crash consistency only. **Power-loss durability is not claimed** beyond SQLite's documented guarantees for the chosen settings on the user's storage stack.

## Proposal — A5b (pending S6)
- `locking_mode=NORMAL` with one application-owned writer connection; commands are serialized; `busy_timeout` is set.
- `journal_mode=DELETE`.
- An advisory lock file `<project>.lock` coordinates project opening (friendly message, read-only open, stale-lock takeover). It is **never relied on for integrity or concurrency safety**; SQLite locking and the single writer provide those.
- Alternatives under test: WAL (concurrent readers; but `-wal`/`-shm` sidecar files, unsuitable for network filesystems, more fragile when copied or synced) and EXCLUSIVE locking (prevents any second reader, including diagnostics, backups by other tools and a future read-only second instance).

### S6 assessment of A5b (2026-11-02; **not accepted**)
Basis: `AspicioQDA_spikes/M0_RESULTS.md` §2 and `results/sqlite.json` (Python 3.14.7 stdlib `sqlite3`, SQLite 3.50.4, local NTFS, 200 kills per configuration).
- **The evidence supports A5b for the MVP:** `journal_mode=DELETE`, `locking_mode=NORMAL`, one application-owned writer, advisory lock file with a PID **and process start-time** check (PID reuse is a known gap), `synchronous=EXTRA`, and backups only through the online backup API **from the writer connection** (T2b passed in every configuration).
- **Crash consistency** under process kill: 0 failures in every configuration; kill during migration 10/10 intact. **Power-loss durability was not tested and is not claimed.** EXTRA rests on SQLite's documented behaviour (in DELETE mode, a directory sync after the journal is deleted at commit). Its cost was not measurable: FULL vs EXTRA latency reversed between runs.
- **WAL is not chosen:** the open project becomes three files, network filesystems are a known limit, and the concurrency it offers is not needed with one writer. T4 is **not** a reason: the idle copy missed a row still in the uncheckpointed `-wal`, which is not corruption, and copying an open file stays unsupported whatever the outcome.
- **EXCLUSIVE is not chosen:** a backup from a second connection failed 10/10 ("database is locked"), and it blocks diagnostics.
- **Required handling:**
  - a hot journal prevents a read-only open (T9): offer a read-write recovery open or a clear message;
  - NORMAL locking lets a second instance write (T3): the lock file is needed for user-facing coordination, never for integrity.
- **Not tested:** network shares, sync folders, removable media, read-only directories, power loss.
- **M1 requirement:** repeat T1/T5/T8 through the chosen stack's real persistence layer and record the SQLite version it ships.

## Alternatives rejected
- **Explicit save with an in-memory working copy:** risks losing work on a crash.
- **Event sourcing:** unnecessary for the requirements (no editing in the MVP).
- **A database per entity type or external files for text:** breaks the self-contained project.

## Consequences
- M1 implements the migration runner, integrity checker, backup and lock file before the second feature.
- S6 results decide A5b and the `synchronous` level.
