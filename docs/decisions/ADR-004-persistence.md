# ADR-004 — Persistence: one SQLite file per project, one transaction per command

Status: **Accepted.**
- **A5a accepted** (2026-11-01).
- **A5b accepted** (2026-11-03, by the user, after review of the M0 S6 results and the M1 Stage 3 decision report).
- **A5b crash-recovery amendment accepted** (2026-11-04, by the user, after the Stage 4.3 review: decisions R1–R5 and corrections A–B).
- **A5b recovery-quarantine amendment accepted** (2026-11-04, by the user, after the Stage 4.3b review: decisions A–E).
- **A5b runtime amendment accepted** (2026-11-04, by the user, Stage 4.3e): SQLite 3.53.4 from Python 3.15.2 replaces SQLite 3.50.4; fail-closed recovery runtime policy.
- **Backup-trigger decisions D8-1 and D8-3 recorded** (2026-11-05, by the user, Stage 5.1): see *Backups*.
- **A5b inert-journal resolution amendment accepted** (2026-11-04, by the user, Stage 4.4a-R2): a narrow, explicitly authorized exception to decision R2 after the Stage 4.4a fault harness showed that a small write killed before COMMIT leaves an inert journal that blocked the project indefinitely.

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
- With `ENABLE_TRIGGER=0`, foreign-key actions still work: `ON DELETE CASCADE` and `ON DELETE RESTRICT` were verified on SQLite 3.50.4 and re-verified on SQLite 3.53.4 (Stage 4.3e), and the M1 tests repeat this. Schema triggers do not fire.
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
- A raw copy of a project file and its hot journal is **not** a backup under this ADR. It may exist only as the forensic preservation defined under *Crash recovery* below.
- *Backup triggers (decisions D8-1 and D8-3, accepted 2026-11-05, Stage 5.1).*
  - **Change-gated (D8-1).** On ordinary opening and before an import, an existing backup is reused only if it is a recorded, verified backup of the project *as it is now* (same project id, schema version, project-file identity and header change counter; the backup file still matches its manifest's size and SHA-256). A missing, stale, modified, unrecorded or incompletely verified backup never qualifies just because a manifest exists. Otherwise a new verified backup is taken through the normal backup path (store, lock and verification safeguards unchanged).
  - **On ordinary opening (D8-3).** The backup is protective, not a precondition: if it cannot be reused or created, an otherwise valid project still opens, and the session returns a typed warning that the user interface must show. Backup protection is never reported as successful when it failed.
  - **Before an import (D8-3).** Mandatory: if no qualifying verified backup of the pre-import state can be reused or created, the import is refused before anything is written, so no document, revision or coding is partially committed.
  - Unchanged: the mandatory backup before migrations and before destructive commands. Automatic backup retention and deletion remain unapproved.

**Crash recovery (amendment accepted 2026-11-04).**
- *Scope.* A project whose rollback journal remains after a crash is refused by the normal opening (`RECOVERY_REQUIRED`). It is never recovered automatically. Recovery is a separate procedure that the user must explicitly authorize, run while the application holds the project lock.
- *Three phases.*
  1. A read-only inspection reports the state.
  2. A separate approval binds the exact inspected state (identities, sizes, modification times and SHA-256 digests of the project file and journal) and is single-use. This token is an application safeguard against accidental execution, not proof of consent: the user interface must put a real confirmation in front of it, and that confirmation discloses that the committed schema version cannot be known before recovery.
  3. The execution re-inspects and refuses on any difference.
- *Detection.* A journal is treated as hot only when SQLite itself reports it hot to a read-only connection (`SQLITE_READONLY_ROLLBACK`) **and** no SQLite connection holds a lock on the file.
  - The lock check takes SQLite's own Windows lock bytes on an independent handle, only after every read-only probe connection is closed.
  - A successful read, `SQLITE_BUSY` or any other error is inconclusive and refuses recovery.
  - A journal that is not hot (inert, zero-length, or owned by another writer) is never rolled back, deleted or changed by the application, and never set aside automatically or merely because its header starts with zeros. The only exception is the explicitly authorized *inert-journal resolution* below, which may move an independently classified inert journal aside without replacement or deletion.
  - Classification decides the path: **HOT** → the controlled SQLite recovery; **INERT** → the separately authorized inert-journal resolution; **INCONCLUSIVE**, **EXTERNAL_ACTIVITY** or **REFUSED** → no resolution of any kind.
- *Forensic preservation (mandatory).*
  - Before recovery, the project file and its journal are copied byte for byte while the application holds SQLite's lock bytes. The copy goes to `<project>.recovery/<timestamp>-<random>/` under neutral names SQLite cannot pair, with a content-free manifest of sizes and SHA-256 digests. The copies must match the approved digests.
  - The preserved pair is **forensic evidence, not a backup**: it is never offered as a restore point, never authorizes a migration, is outside any backup retention, is never deleted automatically and is as confidential as the project.
  - It proves neither historical authenticity nor power-loss durability.
  - If preservation cannot be completed, recovery is refused.
  - This preservation is the only permitted copy of a project file and its journal. Ordinary backups remain online-backup copies only (A5a).
- *Rollback.* The rollback is SQLite's own hot-journal rollback, started deliberately on a dedicated read-write connection. That connection is the one narrow exception to the A5b connection procedure:
  - it applies only the DBCONFIG hardening switches, and no file-touching PRAGMA, because those would start the rollback before approval and preservation;
  - after preservation and after the recovery-pending marker is published (below), it runs `BEGIN IMMEDIATE; COMMIT`, and is then closed;
  - the project is then verified through a dedicated, internal **verification opening**. It is identical to the normal opening — project lock, canonical path and location rules, file identity, header checks, refusal of companion files, the complete A5b policy applied and read back — except that it *requires* the exact recovery-pending marker of this recovery instead of refusing it. Only the recovery procedure may use it (enforced by the source scan). It is not a general-purpose bypass, and no opening has a parameter to ignore a marker.

  The application never edits, truncates, replaces or deletes a journal, never simulates SQLite's rollback, and never renames a journal except through the inert-journal resolution below.
- *Recovery-pending marker (amendment accepted 2026-11-04).*
  - `<project>.recovery-pending` is a separate, persistent safety record. It is **not** a backup and **not** part of the forensic preservation.
  - *Publication.* It is published only after the forensic preservation is complete, and before any SQLite operation that can roll a journal back: written to an exclusively created temporary file, flushed, then moved onto its name without replacing anything. If publication fails, recovery is refused and no rollback is started. An existing object is never overwritten. Power-loss durability of the marker is not claimed beyond the flush requests of the storage stack.
  - *Content.* A format version, its kind (`recovery_pending` for a hot-journal rollback, `inert_resolution_pending` for an inert-journal resolution, so the two are never confused), a creation time and the generated name of the preservation folder. No research data, project or author name, path, account name or other identifying content. Its data never authorizes a recovery or a finalization on its own.
  - *Enforcement.* Any object at the marker's exact canonical path — valid, empty, malformed, foreign, inaccessible or of any file type — makes the normal opening refuse (`RECOVERY_REQUIRED`, reason `recovery_pending`) before SQLite touches the project file. Project creation at that path is refused the same way. Migration and backups need an opened project and are therefore refused too.
  - *Removal.* A marker is never removed by the normal opening, by general cleanup or by background maintenance.
    - A recovery that ends `RECOVERED` (its own rollback, every check passed) removes its own marker as its final step, only if it is still the exact file that recovery published.
    - An interrupted, refused-after-publication or uncertified recovery keeps the marker; so does a failed removal.
    - A marker that already exists blocks a new recovery as well: rollback is never restarted automatically, a marker is never deleted to allow a retry, and an earlier authorization is never reused. Restarting or resolving such a recovery while its journal remains needs a separately authorized procedure that is not part of this amendment.
  - *Later finalization* of a pending project whose journal is absent:
    1. the matching project lock;
    2. a recognizable marker that names an existing, completed forensic preservation;
    3. fresh verification through the verification opening: the checks of *Verification* below for the committed version (review findings allowed; corruption, violations, incomplete checks, unsupported versions and uncertain results refused);
    4. the result bound to the exact file identity and SHA-256 digest of the project file and the identity of the marker;
    5. a separate, explicit, single-use finalization approval (an application safeguard, not proof of consent: the user interface must put a real confirmation in front of it, disclosing that the provenance of the rollback is uncertain);
    6. revalidation of all of this immediately before the exact approved marker is removed.

    A failed or interrupted finalization never makes an unverified project accessible. A verification that fails can never be finalized; the project stays blocked until a later, separately authorized workflow.
- *Verification.* After the rollback, the committed `user_version` decides what is checked:
  - the exact schema of that version, `integrity_check`, `foreign_key_check`, and that version's registered application checker (review findings allowed; corruption, violations or an incomplete check are not);
  - a newer version than the application supports is not opened, migrated or changed further;
  - an older version still needs its normal, separately authorized migration;
  - backups are never restored automatically.
- *Inert-journal resolution (amendment accepted 2026-11-04, Stage 4.4a-R2).* For a journal SQLite does not report hot (typically a writer killed before COMMIT with no page written to the project file, so the file is still its last committed state). It is never automatic; it reuses the three phases, the lock, the runtime policy, the forensic preservation and the marker:
  1. *Inspection* (read-only): SQLite, through a fresh read-only connection on the validated runtime, reports the journal not hot; no SQLite connection holds a lock; identities, sizes, modification times and SHA-256 digests are stable. Only `INERT_JOURNAL` can be approved.
  2. *Approval*: a separate, single-use authorization of its own kind (a hot-journal approval never authorizes a resolution and vice versa), bound to the exact inspected state; an application safeguard, not proof of consent (the user interface must put a real confirmation in front of it).
  3. *Execution*, all while the application holds SQLite's lock bytes on the project file **and** one handle on the journal opened with read and delete access that shares only reading (no other program can open the journal for writing, rename or delete it; a program already holding it without delete sharing makes the procedure refuse): re-inspection and revalidation of identities, sizes, times and digests through those handles; the mandatory forensic preservation of the project file and the journal byte for byte (as for a hot journal, manifest probe `SQLITE_OK`); publication of the marker (kind `inert_resolution_pending`) **before** the journal's location changes; then the journal is moved, **through that same handle**, into an exclusively created folder `<project>.recovery/set-aside-<preservation>/journal.inert` without replacing anything, and its identity and bytes are checked again. Then the handles and lock bytes are released and the project is verified through the verification opening with the full checks of *Verification* for its committed version, together with the preservation and the set-aside journal. Only then is the marker removed.
  - The journal's bytes are never edited; it is never deleted, never moved anywhere else and never moved back automatically. Success is never inferred from the journal's original path being empty.
  - A failure or interruption after the marker's publication leaves the marker, the preservation and the journal (in place or set aside) and keeps the normal opening refused. Nothing is resumed silently and no approval is reused; a project whose journal was set aside but not verified is finalized only by the later verification and its separate approval (*Later finalization*), which also requires the set-aside journal to be intact. A failed verification never restores, deletes or rewrites the project file or the journal.
  - Outcomes: `INERT_JOURNAL_SET_ASIDE` (moved aside, every check passed, marker removed) or `SET_ASIDE_NOT_VERIFIED` (with a reason; blocked); refusals as `RECOVERY_REFUSED`. These are distinct from the hot-journal outcomes: setting an inert journal aside is not a SQLite rollback. Neither proves historical authenticity.
  - Limits: a program that ignores SQLite's locks could create a new file at the journal's path after the move; it is detected by the verification (companion files are refused), not prevented. The move is a metadata operation; its durability across power loss is not claimed.
- *Outcomes.*
  - `REFUSED`: no recovery was performed.
  - `RECOVERED`: the application's own rollback found the approved state unchanged, and every applicable check passed.
  - `ATTEMPTED_NOT_VERIFIED`: a rollback was attempted, or the state changed during execution (for example the journal vanished before the application's rollback), and the result cannot be certified. The provenance of a change is reported as uncertain unless it is demonstrated.

  A completed preservation is always kept. `RECOVERED` means verified, not authentic; every other outcome after the marker's publication leaves the project blocked.
- *Limits.*
  - SQLite cannot prove that a journal belongs to the database beside it: a foreign journal can be played back, and passing checks are not proof that the recovered data is authentic.
  - Programs that ignore SQLite's locks are detected only through size, time and digest changes, never excluded.
  - Between releasing the lock bytes and the application's own rollback, another SQLite connection could act; that is reported as a state change, never attributed.
  - The marker is a companion file. Deleting it, or copying the project file elsewhere without it, outside AspicioQDA defeats it. This is documented, not prevented.
  - *SQLite runtime.* SQLite before 3.53.3 lacks the fix for the 2026-06-24 report that a crafted hot journal can make the rollback delete an arbitrary file (trunk check-in `6d8da8861c`, branch-3.53 `9471fa2c9c`). SQLite 3.50.4, the earlier runtime, does not contain it. The selected runtime, SQLite 3.53.4, does: the official SQLite timeline shows the path from `9471fa2c9c` through 3.53.3 (`d4c0e51e4a`) to 3.53.4 (`bf7c7f3003`). No exploit was run; the fix is established from the official sources and the exact source ID, not by testing malicious journals.
- *Recovery runtime policy (fail-closed; amendment accepted 2026-11-04).*
  - Recovery runs only on an explicitly validated SQLite runtime. A private allowlist in the storage layer binds each validated runtime to its exact SQLite version, its complete `sqlite_source_id()` and the SHA-256 of its sorted compile options (the source ID alone does not identify a build: a custom build of the same sources shares it). A version number alone is never accepted as evidence of the fix.
  - The identity is read from the SQLite library actually loaded by the running process, through a private in-memory connection (one process loads one SQLite library; the project file is never touched for this).
  - It is checked before a recovery consumes its authorization or preserves anything, and again inside the internal rollback helper before it connects. An unknown or unvalidated runtime refuses recovery (`RECOVERY_REFUSED`, reason `sqlite_runtime_unvalidated`) before anything is changed. There is no caller-controlled override. Read-only inspection, probes and the later verification, which cannot roll a journal back, stay available.
  - Validated runtimes: SQLite **3.53.4**, `2026-07-24 19:02:57 bf7c7f30031888f4e796e429ab3978879485813aaca6f641c7b33e4e09459bcc`, compile options SHA-256 `5e6e32ec78c079faee298e32450347df3d69523d22f4f5eb1d7c1d0ce4f90d9e` (Python 3.15.2 for Windows x64). Adding an entry needs a validation like Stage 4.3e and an amendment here.
  - The allowlist is **not** cryptographic proof that the loaded DLL is authentic. Release packaging must separately verify the bundled `sqlite3.dll` (its SHA-256 and signature) against the validated runtime.

**Durability claims.**
- Process-kill tests show crash consistency only. S6 ran 200 kills per configuration on local NTFS with 0 failures. **That evidence was collected on the earlier runtime (Python 3.14.7, SQLite 3.50.4)**; it has not been repeated on SQLite 3.53.4 (Stage 4.4).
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
- Experimental: M0 S6 (Python 3.14.7, SQLite 3.50.4, local NTFS; earlier runtime); the M1 scratch check of foreign-key actions with `ENABLE_TRIGGER=0`.
- *Runtime evidence (Stage 4.3e; Python 3.15.2, SQLite 3.53.4, compile options as 3.50.4's plus `ENABLE_PERCENTILE`; synthetic projects, no process kills).* The complete M1 test suite passes on the selected runtime: the A5b hardening switches and pragmas applied and read back; DELETE journal, EXTRA synchronous, foreign keys with `ENABLE_TRIGGER=0`; STRICT tables, constraints and the U+0000 rule; the project lock and SQLite's Windows lock bytes (any SQLite lock makes them unavailable; holding them blocks every SQLite connection); `SQLITE_READONLY_ROLLBACK` for a hot journal; verified online backups and digests; migration evidence and version-specific source checks; controlled recovery, forensic preservation and recovery-pending markers. The lock-byte page itself is part of the SQLite file format (1073741824–1073742335).
- Unverified:
  - whether EXTRA adds anything over FULL on Windows;
  - antivirus or sync tools holding or deleting the journal (S6 recorded no antivirus state);
  - real out-of-disk errors (S6 simulated them with `max_page_count`);
  - network shares, sync folders and removable media;
  - power loss.

**Remaining evidence obligations (Stage 4).**
- Repeat the S6 tests through production code: crash kill (T1), migration kill (T8), disk full (T5), read-only file (T6), hot journal (T9), second instance (T3) and stale lock (T7).
- Include a run with antivirus real-time protection on.
- Record the SQLite version the application ships with: SQLite 3.53.4 (Stage 4.3e). The S6 repetitions above run on it.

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
