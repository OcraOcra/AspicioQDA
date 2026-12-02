"""Test support for migrations: genuine v1 projects and synthetic chains above production's latest version (A7.2a).

Not a test module. Two things live here so that every storage test uses the same, reviewed definitions.

**Synthetic migration chains.** A synthetic chain is production's own chain (``PRODUCTION_MIGRATIONS``) followed by
test-only steps, so its versions are relative to the newest production version (``V_BASE``): ``V_A = V_BASE + 1`` and
``V_B = V_BASE + 2``. A real production migration moves them all up without touching the tests that use them. Every
object a synthetic step creates is named ``test_...`` so that it can never collide with a production table (memos
arrive with A8). The ``Migration`` and ``MigrationRegistry`` construction rules are *not* relative: a registry always
starts at schema 1, and the tests of those rules keep absolute versions.

**``create_v1_project``.** Builds a genuine schema-v1 project through the supported creation code
(``storage.project_file.create_project``) for tests that exercise migration *from* v1 after production has moved on.
``create_project`` builds the version named by ``schema.CURRENT_SCHEMA_VERSION``, read when it is called, so the helper
names version 1 for exactly that call inside a ``pytest.MonkeyPatch.context()``, which restores the value on every
exit, error included. It neither creates a newer schema nor registers a production migration.
"""

from pathlib import Path
from typing import Any, Final

import pytest

from aspicioqda.domain.records import Author, ProjectInfo
from aspicioqda.storage import schema
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import PRODUCTION_MIGRATIONS, Migration, MigrationRegistry
from aspicioqda.storage.project_file import create_project

# --- versions ------------------------------------------------------------------------------------------------------

#: The newest production schema version (1 while production has no migration).
V_BASE: Final = PRODUCTION_MIGRATIONS.latest
#: The versions the first and the second synthetic step reach on top of production.
V_A: Final = V_BASE + 1
V_B: Final = V_BASE + 2

#: Production's own source checkers (one per production version a project may be migrated from).
PRODUCTION_CHECKS: Final = PRODUCTION_MIGRATIONS.source_checks
#: The production checker of a project at ``V_BASE`` (what a migration validates a source of that version with).
PRODUCTION_SOURCE_CHECK: Final = dict(PRODUCTION_CHECKS)[V_BASE]

# --- synthetic steps -----------------------------------------------------------------------------------------------

PROBE_A_STATEMENTS: Final = (
    "CREATE TABLE test_probe (\n  id TEXT NOT NULL PRIMARY KEY CHECK (instr(id, char(0)) = 0),\n"
    "  title TEXT NOT NULL CHECK (instr(title, char(0)) = 0),\n"
    "  created_by TEXT NOT NULL REFERENCES author(id) ON DELETE RESTRICT CHECK (instr(created_by, char(0)) = 0)\n"
    ") STRICT",
    "CREATE INDEX test_probe_by_author ON test_probe (created_by)",
    "ALTER TABLE code ADD COLUMN test_note TEXT NOT NULL DEFAULT '' CHECK (instr(test_note, char(0)) = 0)",
)
PROBE_B_STATEMENTS: Final = (
    "CREATE TABLE test_probe_link (\n  probe_id TEXT NOT NULL REFERENCES test_probe(id) ON DELETE CASCADE,\n"
    "  code_id TEXT NOT NULL REFERENCES code(id) ON DELETE CASCADE,\n  PRIMARY KEY (probe_id, code_id)\n) STRICT",
    "UPDATE code SET test_note = 'migrado'",
)
PROBE_A_NAME: Final = "test_add_probe"
PROBE_B_NAME: Final = "test_add_probe_link"
#: One small table, for tests that only need some step to exist.
NOTE_STATEMENTS: Final = ("CREATE TABLE test_note (id TEXT PRIMARY KEY NOT NULL) STRICT",)


def make_test_steps(base: int) -> tuple[Migration, Migration]:
    """The two synthetic steps, starting from schema version ``base`` (the newest version of the chain below them)."""
    return (
        Migration(base, base + 1, PROBE_A_NAME, PROBE_A_STATEMENTS),
        Migration(base + 1, base + 2, PROBE_B_NAME, PROBE_B_STATEMENTS),
    )


def single_step(name: str, *statements: str, base: int = V_BASE) -> Migration:
    """One synthetic step from ``base`` (production's newest version by default) to the next version."""
    return Migration(base, base + 1, name, statements)


def chain(
    *steps: Migration, checks: tuple[tuple[int, Any], ...] = PRODUCTION_CHECKS, base: MigrationRegistry | None = None
) -> MigrationRegistry:
    """A registry that is ``base`` (production's chain by default) followed by synthetic ``steps``."""
    below = PRODUCTION_MIGRATIONS if base is None else base
    return MigrationRegistry((*below.migrations, *steps), source_checks=checks)


# --- genuine v1 and v2 projects ------------------------------------------------------------------------------------


def create_v1_project(path: Path, info: ProjectInfo, author: Author, *, lock: ProjectLock) -> ProjectStore:
    """Create a genuine schema-v1 project with the production creation code and return it opened (like
    ``create_project``). The version is named by patching ``schema.CURRENT_SCHEMA_VERSION`` for this one call only."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(schema, "CURRENT_SCHEMA_VERSION", 1)
        return create_project(path, info, author, lock=lock)


def create_v2_project(path: Path, info: ProjectInfo, author: Author, *, lock: ProjectLock) -> ProjectStore:
    """Create a genuine schema-v2 project with the production creation code and return it opened (like
    ``create_project``). The version is named by patching ``schema.CURRENT_SCHEMA_VERSION`` for this one call only."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(schema, "CURRENT_SCHEMA_VERSION", 2)
        return create_project(path, info, author, lock=lock)
