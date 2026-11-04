"""SQLite header parsing and companion-file detection (Step 3.2). Nothing here may change a file."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from aspicioqda.domain.errors import ErrorCode, StorageError, UnsupportedContent, ValidationError
from aspicioqda.storage.header import (
    APPLICATION_ID,
    HEADER_SIZE,
    SqliteHeader,
    check_committed_version,
    check_stable_fields,
    companion_path,
    find_sidecars,
    read_header,
)

type ProjectFactory = Callable[..., Path]
type Snapshot = Callable[[Path], tuple[list[str], dict[str, str]]]


def header_bytes(path: Path) -> bytearray:
    return bytearray(path.read_bytes()[:HEADER_SIZE])


def patched(data: bytearray, offset: int, value: bytes) -> bytes:
    data[offset : offset + len(value)] = value
    return bytes(data)


def test_application_id_is_aqda() -> None:
    assert APPLICATION_ID == 0x41514441 == 1095844929
    assert APPLICATION_ID.to_bytes(4, "big") == b"AQDA"


def test_valid_project_header(project_file: ProjectFactory) -> None:
    header = read_header(project_file(user_version=3))
    assert header.application_id == APPLICATION_ID
    assert header.user_version == 3
    assert header.encoding_name == "UTF-8"
    assert header.page_size == 4096
    assert not header.is_wal
    check_stable_fields(header)
    check_committed_version(header, max_user_version=3)


def test_reading_the_header_changes_nothing(project_file: ProjectFactory, snapshot: Snapshot) -> None:
    path = project_file()
    before = snapshot(path.parent)
    mtime = path.stat().st_mtime_ns
    read_header(path)
    find_sidecars(path)
    assert snapshot(path.parent) == before
    assert path.stat().st_mtime_ns == mtime


@pytest.mark.parametrize("size", [0, 1, 16, 99])
def test_truncated_header_is_not_a_project(size: int) -> None:
    with pytest.raises(ValidationError) as info:
        SqliteHeader.parse(b"SQLite format 3\x00".ljust(size, b"\x00")[:size])
    assert info.value.code is ErrorCode.NOT_A_PROJECT
    assert info.value.detail == {"reason": "header_truncated", "size": size}


def test_non_sqlite_file_is_not_a_project(tmp_path: Path) -> None:
    path = tmp_path / "entrevista.sqlite"
    path.write_bytes(("Entrevista con la participante 7. " * 10).encode())
    with pytest.raises(ValidationError) as info:
        read_header(path)
    assert info.value.code is ErrorCode.NOT_A_PROJECT
    assert info.value.detail["reason"] == "not_sqlite"
    assert "Entrevista" not in str(info.value)


def test_page_size_one_means_65536(project_file: ProjectFactory) -> None:
    header = SqliteHeader.parse(patched(header_bytes(project_file()), 16, b"\x00\x01"))
    assert header.page_size == 65536
    check_stable_fields(header)


@pytest.mark.parametrize(
    ("offset", "value", "reason"),
    [
        (18, b"\x02\x02", "wal_mode"),
        (18, b"\x01\x02", "wal_mode"),
        (56, (2).to_bytes(4, "big"), "text_encoding"),
        (56, (3).to_bytes(4, "big"), "text_encoding"),
        (56, (0).to_bytes(4, "big"), "text_encoding"),
        (16, (1000).to_bytes(2, "big"), "page_size"),
        (16, (256).to_bytes(2, "big"), "page_size"),
        (20, b"\x08", "reserved_bytes"),
        (21, b"\x40\x20\x10", "payload_fractions"),
        (44, (5).to_bytes(4, "big"), "schema_format"),
    ],
)
def test_unsupported_formats_are_refused(project_file: ProjectFactory, offset: int, value: bytes, reason: str) -> None:
    header = SqliteHeader.parse(patched(header_bytes(project_file()), offset, value))
    with pytest.raises(UnsupportedContent) as info:
        check_stable_fields(header)
    assert info.value.code is ErrorCode.UNSUPPORTED_FILE_FORMAT
    assert info.value.detail["reason"] == reason


@pytest.mark.parametrize("application_id", [0, 1, -1, 0x47504B47, 0x41514442])
def test_foreign_application_ids_are_refused(project_file: ProjectFactory, application_id: int) -> None:
    header = read_header(project_file(application_id=application_id))
    assert header.application_id == application_id  # signed big-endian, as SQLite stores it
    with pytest.raises(ValidationError) as info:
        check_stable_fields(header)
    assert info.value.code is ErrorCode.NOT_A_PROJECT
    assert info.value.detail["reason"] == "foreign_application_id"


def test_real_wal_and_utf16_files_are_refused(project_file: ProjectFactory) -> None:
    with pytest.raises(UnsupportedContent) as wal:
        check_stable_fields(read_header(project_file("wal.sqlite", wal=True)))
    assert wal.value.detail["reason"] == "wal_mode"
    with pytest.raises(UnsupportedContent) as utf16:
        check_stable_fields(read_header(project_file("utf16.sqlite", encoding="UTF-16le")))
    assert utf16.value.detail["reason"] == "text_encoding"


@pytest.mark.parametrize(("user_version", "code"), [(0, ErrorCode.NOT_A_PROJECT), (-5, ErrorCode.NOT_A_PROJECT)])
def test_unset_user_version_is_not_a_project(project_file: ProjectFactory, user_version: int, code: ErrorCode) -> None:
    header = read_header(project_file(user_version=user_version))
    assert header.user_version == user_version
    with pytest.raises(ValidationError) as info:
        check_committed_version(header, max_user_version=1)
    assert info.value.code is code


def test_future_user_version_is_refused(project_file: ProjectFactory) -> None:
    header = read_header(project_file(user_version=2))
    with pytest.raises(UnsupportedContent) as info:
        check_committed_version(header, max_user_version=1)
    assert info.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert info.value.detail == {"found": 2, "supported": 1}
    check_committed_version(header, max_user_version=2)
    check_committed_version(replace(header, user_version=1), max_user_version=2)  # older: a later migration


def test_max_user_version_must_be_positive(project_file: ProjectFactory) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        check_committed_version(read_header(project_file()), max_user_version=0)


def test_read_header_errors(tmp_path: Path) -> None:
    with pytest.raises(StorageError) as missing:
        read_header(tmp_path / "no-existe.sqlite")
    assert missing.value.code is ErrorCode.NOT_FOUND
    assert not (tmp_path / "no-existe.sqlite").exists()
    with pytest.raises(StorageError) as folder:
        read_header(tmp_path)
    assert folder.value.code is ErrorCode.NOT_A_FILE


def test_sidecar_detection(project_file: ProjectFactory, snapshot: Snapshot) -> None:
    path = project_file()
    assert not find_sidecars(path).any
    for suffix, field in (("-journal", "journal"), ("-wal", "wal"), ("-shm", "shm")):
        companion = companion_path(path, suffix)
        companion.write_bytes(b"")
        before = snapshot(path.parent)
        found = find_sidecars(path)
        assert getattr(found, field) is True
        assert found.any
        assert snapshot(path.parent) == before
        companion.unlink()


def test_companion_paths_append_to_the_full_name(tmp_path: Path) -> None:
    path = tmp_path / "mi proyecto.v1.sqlite"
    assert companion_path(path, "-journal").name == "mi proyecto.v1.sqlite-journal"


def test_hot_journal_header_is_read_without_touching_the_pair(hot_journal_pair: Path, snapshot: Snapshot) -> None:
    before = snapshot(hot_journal_pair.parent)
    header = read_header(hot_journal_pair)
    check_stable_fields(header)  # stable fields stay trustworthy with a journal present
    assert find_sidecars(hot_journal_pair).journal
    assert snapshot(hot_journal_pair.parent) == before
