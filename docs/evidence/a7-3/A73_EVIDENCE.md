# A7.3 evidence: document groups and membership management

Baseline: `c148f6c16d3a6f2c954701e1df1027663015a852` (A7.2c), clean tree, gate 1730 passed / 2 skipped / 46 large / 8 contracts.
Python 3.15.2, SQLite 3.53.4, Windows 11. All data synthetic. No schema change, no migration change (`schema.py`,
`migrations.py` and the pinned hashes are untouched). This file records measurements and observations; the behaviour is
specified in UX_WORKFLOWS (document groups) and ARCHITECTURE section 3 (document groups and membership).

## Final gate

`.venv\Scripts\python.exe -I tools\check.py`, run on the final tree of the commit apart from this evidence file and the
two JSON/PNG evidence sets (the gate reads nothing under `docs/` except `docs/research-baseline`):

| Step | Result |
|---|---|
| source scan, research baseline, ruff format, ruff check, mypy | PASS |
| import-linter | PASS, 8 contracts kept |
| pytest (normal) | **1801 passed, 2 skipped**, 46 deselected (baseline 1730 passed: +71 group tests) |
| pytest large | 46 passed |

The first gate run of this stage failed one test, `tests/storage/test_repo.py::test_revisions_cannot_be_changed_through_the_repository`:
a guard that lists every mutating repository function and every `UPDATE` / `DELETE FROM` statement. It was extended for
exactly the three group mutators (`update_document_group`, `delete_document_group`, `replace_group_members`) and their
statements (the group update sets only name, description and the modification audit; the deletes touch only the two
group tables); every other assertion of the guard is unchanged (no `REPLACE`, no `INSERT OR`, the code update and the
coding delete are still pinned). The gate was then run again in full and is green.

## Tests added (71)

- `tests/storage/test_repo_groups.py` (8): the repository functions against an independent SQL oracle.
- `tests/app/test_app_groups.py` (39): commands and query (name policy, exact uniqueness, NFC and NFD, stale views,
  rollback after injected faults, required backups and backup failure, stale count in the transaction, cascade only
  memberships, documents, revisions, quotations and codings preserved, deterministic ordering, reopen, read-only queries).
- `tests/ui/test_ui_groups.py` (24): panel, dialogs, confirmations, empty states, member navigation, strict latest-request-wins
  (A to B to A, same-key refresh, stale success and error replies, rapid selection, project close with a read pending,
  window close during a mutation), Spanish plural agreement.

## Large synthetic project (measurements only; no thresholds)

`tools/groups_benchmark.py`, 5 runs on a fresh copy of the Stage 6a large project (11.54 MiB: 1.9 M and 1.0 M code point
documents, 5,404 quotations) plus 300 small documents; 40 groups of 60 members (2,400 memberships). Wall clock in this
process, milliseconds. Raw runs in `groups-benchmark.json`.

| Operation | Median | Min | Max |
|---|---|---|---|
| create 40 groups (total) | 196.5 | 172.5 | 203.1 |
| create one group | 4.9 | 4.3 | 5.1 |
| add 60 members to each of 40 groups, no backup (total) | 622.7 | 593.3 | 847.6 |
| add 60 members to one group | 15.6 | 14.8 | 21.2 |
| list 40 groups with 2,400 members, first call | 11.2 | 10.6 | 22.4 |
| list, repeated (median of 5) | 12.0 | 11.7 | 19.3 |
| rename one group (includes the verified backup) | 4,953.9 | 4,822.4 | 8,490.1 |
| remove 5 members (includes the verified backup) | 4,933.1 | 4,810.7 | 8,468.1 |
| delete a 60-member group (includes the verified backup) | 4,848.6 | 4,756.4 | 8,905.5 |

Reading: the group commands themselves cost milliseconds. Every destructive command cost about 5 seconds because
each took a new verified backup of the whole 11.5 MiB project (the project had changed since the previous backup, so
none was reusable). Runs 4 and 5 of 5 were slower (up to about 8.9 s) for reasons not investigated, so read the maxima as machine variance, not as a trend. The UI shows a busy state during a change and runs
it on the worker thread; no threshold is claimed.

## Native Windows GUI smoke test

`tools/gui_smoke_groups.py` on the native `windows` Qt platform with the real `MainWindow`, the real worker thread and
the real group dialogs (only the file chooser is scripted; a script-owned timer fills in and presses the real dialogs).
31 checks, all true; result in `gui-smoke-groups.json`, screenshots in `screenshots/` (all inspected):
empty state, whitespace-only name (Guardar disabled with the reason), creation of a name with accents and an em dash,
adding two members (no confirmation, no backup), renaming a second group (verified backup taken), removing one member
(confirmation with the count; the destructive button is not the default), opening a member's document, deleting a group
(confirmation with the member count; documents remain), closing (lock released, worker finished). An independent
read-only SQLite connection on the closed file confirmed one group left, no memberships and the three documents and
revisions unchanged.

Findings fixed after the first inspection (the first run passed every check but the screenshots showed them):

- The **Grupos** toolbar shared the first row with the project and code toolbars, so four of its five actions were in the
  overflow menu. It now has its own row and every action is visible.
- A long group name was cut off with its member count hidden behind a horizontal scroll bar. The list now wraps and
  has no horizontal scroll bar; the tooltip keeps the full name and description.
- The confirmations read "1 documentos" and "sus 1 pertenencias". Counts of one now use the singular and a test pins it.

The pre-existing **Codigos** toolbar still overflows at this window width; it is not part of A7.3 and was left alone.

## Document-deletion compatibility review

No document-deletion command exists (only `delete_coding` and `insert_document`'s own undo delete rows), so the
`RESTRICT` references from `document_group_member` and `document_attribute_value` to `document` break nothing today. The
future delete-document command must delete the document's memberships and attribute values explicitly, in its own
transaction, after its confirmation and backup, and must report those counts; recorded in ARCHITECTURE section 3. It is
not implemented in A7.3.

## Not done in A7.3

Attribute commands and editors (A7.4), filters by group or attribute and comparison (A9, A11), case management, search,
highlighting, ADR changes, new dependencies, a document-deletion command. A7 and A9 are not complete.
