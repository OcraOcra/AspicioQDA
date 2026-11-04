# ADR-004 — Persistence: one SQLite file per project, one transaction per command

Status: **Accepted.**
- **A5a accepted** (2026-11-01).
- **A5b accepted** (2026-11-03, by the user, after review of the M0 S6 results and the M1 Stage 3 decision report).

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

## Decision — A5b (accepted 2026-11-03)
**Connection policy.** Every project connection is opened only through `storage.connection`, with `sqlite3.connect(<file: URI>, uri=True, autocommit=True, check_same_thread=True)`.
- The URI uses `mode=rw`, so opening never creates a missing project. `mode=rwc` is used only to create a new file.
- Before any other statement, the connection applies the settings below and reads each one back. Any mismatch closes the connection and refuses the open.
  - `SQLITE_DBCONFIG_DEFENSIVE=1`
  - `SQLITE_DBCONFIG_TRUSTED_SCHEMA=0`
  - `SQLITE_DBCONFIG_DQS_DDL=0` and `SQLITE_DBCONFIG_DQS_DML=0`
  - `SQLITE_DBCONFIG_ENABLE_TRIGGER=0` (schema v1 has no triggers)
  - `SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION=0`
  - `foreign_keys=ON`
  - `journal_mode=DELETE`
  - `locking_mode=NORMAL`
  - `synchronous=EXTRA`
  - `busy_timeout=2000`
  - `temp_store=MEMORY`
- Extension loading is never enabled.

**Triggers.**
- With `ENABLE_TRIGGER=0`, foreign-key actions still work: `ON DELETE CASCADE` and `ON DELETE RESTRICT` were verified on SQLite 3.50.4, and the M1 tests repeat this. Schema triggers do not fire.
- This setting does **not** necessarily disable TEMP triggers (SQLite documents that TEMP triggers remain allowed). It is therefore not a guarantee that no trigger can ever run.
- TEMP triggers exist only within a connection, never in the project file, and the application never creates them. The schema check on open refuses any trigger stored in the file.

**Writer and transactions.**
- Each open project has exactly one application-owned connection, used for both reads and writes. `storage.ProjectStore` owns that connection and its transaction manager, and the application's `ProjectSession` owns the `ProjectStore`. There is no global connection and no second project connection in M1.
- Every command runs in one transaction with explicit SQL: `BEGIN IMMEDIATE`, `COMMIT`, `ROLLBACK`. The connection's own commit and rollback methods are never used.
- A commit whose outcome is uncertain invalidates the connection; the project must be reopened.

**Files.**
- At rest, a project is a single file.
- A file in WAL mode, or one with `-wal`/`-shm` companion files, is refused and left untouched.
- During every write transaction, SQLite creates the rollback journal `<project>-journal` next to the project and deletes it at commit.
- `temp_store=MEMORY` keeps only SQLite's *temporary* files (sorts, temporary tables and indexes, statement journals) in memory. **It does not remove the rollback journal.** The journal contains original page content and is as confidential as the project.

**Coordination (implemented in Stage 4).**
- An advisory lock file `<project>.lock` is held under an operating-system lock for the session. It records the process id, process start time, host, app version and opening time. It contains no user content.
- A live lock on this host refuses the open. A stale lock is taken over, and the takeover is logged. A lock from another host is treated as live.
- The lock file is never relied on for integrity; SQLite's own locking and the single writer provide that.

**Backups (implemented in Stage 4).**
- Ordinary backups use only SQLite's online backup API, run from the writer connection outside any transaction: temporary file in `<project>.backups/` → verify → rename (A5a).
- A raw copy of a project file and its hot journal is **not** a backup under this ADR. Any policy for preserving such a pair before crash recovery is deferred to Stage 4, and needs its own amendment to this ADR.

**Durability claims.**
- Process-kill tests show crash consistency only. S6 ran 200 kills per configuration on local NTFS with 0 failures.
- Power loss was not tested. Durability after power loss rests on SQLite's documented behaviour for `synchronous=EXTRA`, and holds only if the drive and operating system honour flush requests. Consumer drives and USB write caches may not.
- EXTRA was chosen for consistency across platforms. **It is not claimed to add durability over FULL on Windows**: whether SQLite's Windows file layer performs the directory sync that EXTRA adds has not been verified.

**Unsupported while a project is open:**
- network shares (UNC paths are refused);
- cloud-sync folders (OneDrive, Dropbox, Google Drive);
- removable media.

Copying an open project file is not a supported backup method. Copying a *closed* project anywhere is supported.

**File identifier.** `application_id = 0x41514441` ("AQDA", decimal 1095844929), accepted 2026-11-03.
- SQLite's public application-ID registry, read from its official GitHub mirror on 2026-11-03, lists no conflicting value.
- That registry only contains identifiers registered voluntarily, so this is not a guarantee of global uniqueness, and it is not a formal registration. No registration request has been submitted.

**Evidence status.**
- Experimental: M0 S6 (Python 3.14.7, SQLite 3.50.4, local NTFS); the M1 scratch check of foreign-key actions with `ENABLE_TRIGGER=0`.
- Unverified:
  - whether EXTRA adds anything over FULL on Windows;
  - antivirus or sync tools holding or deleting the journal (S6 recorded no antivirus state);
  - real out-of-disk errors (S6 simulated them with `max_page_count`);
  - network shares, sync folders and removable media;
  - power loss.

**Remaining evidence obligations (Stage 4).**
- Repeat the S6 tests through production code: crash kill (T1), migration kill (T8), disk full (T5), read-only file (T6), hot journal (T9), second instance (T3) and stale lock (T7).
- Include a run with antivirus real-time protection on.
- Record the SQLite version the application ships with.

### S6 assessment of A5b (2026-11-02; historical evidence, superseded by the decision above)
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
- **WAL journal mode (A5b):**
  - the open project becomes three files;
  - network filesystems are a known limit;
  - it is more fragile when copied or synced;
  - its concurrent readers are not needed with one writer.
- **EXCLUSIVE locking (A5b):**
  - it blocks every second connection, including backups from another connection (S6 T2a: 10/10 failed) and diagnostics;
  - it leaves a `-journal` file while the project is idle.

## Consequences
- M1 implements the migration runner, integrity checker, backup and lock file before the second feature.
- A5b was decided on 2026-11-03: `journal_mode=DELETE`, `locking_mode=NORMAL`, `synchronous=EXTRA`, `busy_timeout=2000`, `temp_store=MEMORY`, plus the connection hardening above. Stage 4 must carry out the evidence obligations listed in A5b.
