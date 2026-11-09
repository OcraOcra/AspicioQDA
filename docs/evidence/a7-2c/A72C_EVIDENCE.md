# A7.2c evidence: consent-based v1 to v2 migration

Status: written 2026-11-09 on branch `m1/a7`, on top of `1b77b9d` (A7.2b). Synthetic data only; no researcher project was used or migrated.
Schema definitions are unchanged: `SCHEMA_V1` SHA-256 `0e646b30…dfe508`, `SCHEMA_V2_STEP` SHA-256 `745fb726…40d6`.
A7.2c does **not** implement creating or editing document groups or attributes.

## 1. Production fault scenarios (`tools/fault_harness.py`, outside the normal gate)
Disposable synthetic v1 projects in an approved scratch folder; the real migration runs through `ProjectSession.migrate_and_open` in a worker process inside the harness's job object. Machine-readable results: `a7-2c-production-faults.json` (3 repetitions each, 21 of 21 pass). All 30 scenarios of the harness also passed once after the change (30 of 30, 32 verified terminations).

| Scenario | Interruption | Observed state | Result |
|---|---|---|---|
| `migrate_production_before_commit` | killed inside the step, before COMMIT | an **inert journal** remained in 3 of 3 runs (not assumed in advance), so the normal opening refuses (`RECOVERY_REQUIRED`); the project file was unchanged, v1 exact schema, no v2 table, integrity ok; the explicitly authorized inert-journal resolution restored the normal opening (`MIGRATION_REQUIRED`); the mandatory backup was recorded; running the migration again then succeeded (v2) | pass |
| `migrate_production_after_commit` | killed right after the step's COMMIT | no journal; v2 exact schema, 4 new tables, integrity ok; opens normally and passes the full check; a second migration is a no-op (nothing replays the migration), backups and file unchanged | pass |
| `migrate_production_after_migration` | killed after `migrate_project` returned, before the session opened or verified the project | same as above | pass |
| `migrate_production_failed_step` | I/O error injected inside the step | reported `migration_failed:IO_FAILURE`; the file is byte for byte the v1 source; no journal; backup kept | pass |
| `migrate_production_backup_failed` | the backup folder cannot be created | reported `migration_failed`; the file is byte for byte the v1 source | pass |
| `migrate_production_invalid_source` | a v1 revision digest does not match | reported `migration_failed:MIGRATION_PRECONDITION_FAILED`; the file is unchanged; backup kept | pass |
| `migrate_production_uncertain_commit` | the step really commits, then the commit is reported as unknown (controlled injection) | reported `migration_uncertain:COMMIT_OUTCOME_UNKNOWN`; the file **is** v2 and opens; no retry; a second migration is a no-op | pass |

Limitation recorded by the first row: after a crash before COMMIT the project stays refused until the controlled recovery procedure (ADR-004) is run; there is no recovery UI. The window shows the ordinary "necesita una recuperación" refusal. Two details of the harness: the checkpoints identify the step's COMMIT on the project file (building the expected schema in a private in-memory database commits too, inside the step, and would otherwise be mistaken for it); and the campaign budget (200 terminations in total) now runs the synthetic two-step scenarios 4 times instead of 6, to make room for the three killing production scenarios.

## 2. Manual v1 recovery (verified)
`tests/storage/test_schema_v2.py::test_the_documented_manual_recovery_of_the_v1_project_works`: migrate a synthetic v1 project; find the `-migration-v1-` backup and its `.json` manifest; the manifest's `sha256` equals the digest of the actual backup bytes; copy (not move) the artifact to a new name; the migrated project and the backup keep their digests; the copy is a genuine v1 project (`application_id`, `user_version = 1`, `check_full_v1` clean) whose every table, including the original bytes, equals the pre-migration project; this build opens it only through the migration prompt, and migrating the copy works again. The procedure is documented in `DATA_MODEL.md` §5. The backup artifact is directly usable: no unpacking or extension is required.

## 3. Large project timings (`tools/migration_benchmark.py`; measurements only, no thresholds)
Large synthetic project built as a genuine v1 project: 11.48 MiB, two documents of about 1.9 M and 1.0 M code points, 5,890 codings. Five runs on fresh copies; Python 3.15.2, Windows 11, SQLite 3.53.4. Medians in milliseconds (min–max); components are timed inside the total. Raw: `a7-2c-migration-benchmark.json`.

| Component | Median ms | Min–max |
|---|---:|---|
| Source validation alone (`assess_migration`: open safeguards, exact schema, `integrity_check`, `foreign_key_check`, `check_full_v1`) | 4,702 | 4,602–5,069 |
| Engine: open and validate the source | 92 | 87–100 |
| Engine: verified migration backup (v1) | 138 | 125–170 |
| Engine: application check of the source (`check_full_v1`) | 4,742 | 4,534–5,007 |
| Engine: migration step (one transaction) | 29 | 27–31 |
| Session: open the migrated project | 75 | 73–95 |
| Session: post-commit full check (`check_full_v2`) | 4,677 | 4,550–4,930 |
| Session: protective on-open backup (v2, including its application check) | 4,665 | 4,598–4,751 |
| **Total `migrate_and_open`** | **14,435** | 14,111–14,829 |

The three full integrity checks (before, after and inside the protective backup) dominate: each hashes the whole corpus once. The migration itself changes no existing data and takes about 29 ms.

## 4. Native Windows GUI smoke test (`tools/gui_smoke_migration.py`)
The real `MainWindow` and session worker on the **native `windows` Qt platform**, the real consent dialog (pressed by a script-owned timer; screenshot taken) and a synthetic v1 project. All 18 checks passed: the dialog text and buttons are the specified ones (**Migrar proyecto**, **No migrar**, default **No migrar**); declining left the file byte for byte unchanged, took no backup, opened nothing and released the lock; accepting migrated, verified and opened the project (schema v2, document listed, banner names the generated backup file name, backup exists); closing released the lock; reopening the migrated project showed no dialog; closing the window finished the worker and released the lock.

## 5. Gate
Normal and large suites, the eight import contracts and the pinned v1 goldens: see the commit message and the final report of the stage. Existing consent-free behaviour (`ProjectSession.open` refusing a v1 project with `MIGRATION_REQUIRED`) is unchanged and tested.
