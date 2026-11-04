"""Shared fixtures for storage tests. All files live under pytest's ``tmp_path``.

Fixture databases are written with plain ``sqlite3`` here (test code), never through the code under test.
"""

import hashlib
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Final

import pytest

from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.header import APPLICATION_ID
from aspicioqda.storage.project_file import create_project, open_project

TEST_SCHEMA = (
    "CREATE TABLE parent (id INTEGER PRIMARY KEY, label TEXT NOT NULL) STRICT",
    "CREATE TABLE child (id INTEGER PRIMARY KEY,"
    " parent_id INTEGER NOT NULL REFERENCES parent(id) ON DELETE CASCADE) STRICT",
    "CREATE TABLE keeper (id INTEGER PRIMARY KEY) STRICT",
    "CREATE TABLE keeper_ref (id INTEGER PRIMARY KEY,"
    " keeper_id INTEGER NOT NULL REFERENCES keeper(id) ON DELETE RESTRICT) STRICT",
    "CREATE TABLE audit (n INTEGER NOT NULL) STRICT",
    "CREATE TRIGGER parent_audit AFTER INSERT ON parent BEGIN INSERT INTO audit VALUES (1); END",
)

type ProjectFactory = Callable[..., Path]


def write_project_file(
    path: Path,
    *,
    user_version: int = 1,
    application_id: int = APPLICATION_ID,
    encoding: str | None = None,
    wal: bool = False,
) -> Path:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        if encoding is not None:
            conn.execute(f"PRAGMA encoding = '{encoding}'")
        conn.execute(f"PRAGMA application_id = {application_id}")
        conn.execute(f"PRAGMA user_version = {user_version}")
        for statement in TEST_SCHEMA:
            conn.execute(statement)
        if wal:
            conn.execute("PRAGMA journal_mode = WAL")
    finally:
        conn.close()
    return path


@pytest.fixture
def project_file(tmp_path: Path) -> ProjectFactory:
    """Factory: a valid AspicioQDA-marked database (test schema, one trigger) at ``tmp_path / name``."""

    def factory(name: str = "proyecto.sqlite", **kwargs: object) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return write_project_file(path, **kwargs)  # type: ignore[arg-type]

    return factory


@pytest.fixture
def hot_journal_pair(tmp_path: Path) -> Path:
    """A database plus a hot rollback journal, built deterministically in process.

    A transaction with a tiny page cache is left open, and the database and its journal are copied while it is open
    (a test fixture only: copying an open project is never a backup method). The copy pair is what a crash leaves.
    """
    work = tmp_path / "hot"
    work.mkdir()
    source = write_project_file(work / "origen.sqlite")
    conn = sqlite3.connect(source, autocommit=True)
    try:
        conn.execute("PRAGMA cache_size = 2")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("PRAGMA user_version = 7")
        for i in range(200):
            conn.execute("INSERT INTO parent (label) VALUES (?)", (f"fila {i} " + "x" * 2000,))
        journal = Path(str(source) + "-journal")
        assert journal.exists(), "the fixture needs a spilled rollback journal"
        target = work / "recuperar.sqlite"
        shutil.copyfile(source, target)
        shutil.copyfile(journal, Path(str(target) + "-journal"))
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    return target


@pytest.fixture
def snapshot() -> Callable[[Path], tuple[list[str], dict[str, str]]]:
    """Factory: the names and SHA-256 of every file in a folder, to prove an operation changed nothing."""

    def take(folder: Path) -> tuple[list[str], dict[str, str]]:
        names = sorted(p.name for p in folder.iterdir())
        hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()}
        return names, hashes

    return take


# --- schema v1 projects (Step 3.3) ----------------------------------------------------------------------------------

AUTHOR_ID: Final = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
PROJECT_ID: Final = ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
CREATED_AT: Final = Timestamp("2026-11-04T09:15:00.250Z")
# Stand-ins for confidential research content: no error message may ever contain them.
SECRET_PROJECT_NAME: Final = "Entrevistas confidenciales Participante 7"
SECRET_AUTHOR_NAME: Final = "Investigadora Secreta Rojas"
SECRET_FOLDER: Final = "Caso reservado Hospital San Juan"


def make_author(display_name: str = SECRET_AUTHOR_NAME) -> Author:
    return Author(AUTHOR_ID, display_name)


def make_info(name: str = SECRET_PROJECT_NAME, description: str = "") -> ProjectInfo:
    return ProjectInfo(PROJECT_ID, name, description, CREATED_AT, AUTHOR_ID, CREATED_AT, AUTHOR_ID)


@pytest.fixture
def created_project(tmp_path: Path) -> Callable[..., Path]:
    """Factory: create a schema-v1 project with ``create_project``, close it, and return its path."""

    def factory(name: str = "proyecto.aspicio", **kwargs: str) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        store = create_project(path, make_info(**kwargs), make_author())
        store.close()
        return path

    return factory


@pytest.fixture
def v1_store(created_project: Callable[..., Path]) -> Iterator[ProjectStore]:
    """An open schema-v1 project (closed after the test)."""
    store = open_project(created_project())
    yield store
    store.close()


@pytest.fixture
def secret_strings() -> tuple[str, ...]:
    """The stand-in confidential values used by ``created_project``; no error may contain any of them."""
    return (SECRET_PROJECT_NAME, SECRET_AUTHOR_NAME, SECRET_FOLDER)
