"""SQLite database header parsing and companion-file detection, without SQLite (ADR-004 A5b).

Everything here only *reads* the file system: the first 100 bytes of the file, and whether companion files exist. No
SQLite library code runs, so a foreign or damaged file can be refused before SQLite parses it, and a hot rollback
journal is never touched (opening a file with SQLite would recover it as a side effect).

Trust rules (see the Stage 3 hot-journal sequence):

- The *stable* fields (magic, page size, file-format versions, reserved bytes, payload fractions, text encoding,
  ``application_id``) never change after an AspicioQDA project is created, so they are trustworthy even when a
  rollback journal exists.
- ``user_version`` is authoritative only when no ``-journal`` file exists. With a journal present, page 1 may hold
  uncommitted content, so ``user_version`` is provisional and must not be used to refuse the file.

SQLite file format reference: https://www.sqlite.org/fileformat2.html section 1.3.
"""

import os
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.domain.errors import ErrorCode, StorageError, UnsupportedContent, ValidationError

#: ``PRAGMA application_id`` of every AspicioQDA project: ASCII "AQDA" (ADR-004 A5b). Decimal 1095844929.
APPLICATION_ID: Final = 0x41514441

HEADER_SIZE: Final = 100
SQLITE_MAGIC: Final = b"SQLite format 3\x00"

_LAYOUT: Final = struct.Struct(">16sH6B8IIiIi20xII")
_TEXT_ENCODINGS: Final = {1: "UTF-8", 2: "UTF-16le", 3: "UTF-16be"}
_LEGACY_FORMAT: Final = 1  # rollback-journal file format; 2 means WAL


@dataclass(frozen=True, slots=True)
class SqliteHeader:
    """The fields of a SQLite database header that AspicioQDA checks."""

    page_size: int
    write_version: int
    read_version: int
    reserved_bytes: int
    max_payload_fraction: int
    min_payload_fraction: int
    leaf_payload_fraction: int
    change_counter: int
    page_count: int
    schema_format: int
    text_encoding: int
    user_version: int
    application_id: int
    sqlite_version_number: int

    @classmethod
    def parse(cls, data: bytes) -> SqliteHeader:
        """Parse the first 100 bytes of a database file. Raises ``ValidationError(NOT_A_PROJECT)`` if they are not
        a SQLite header."""
        if len(data) < HEADER_SIZE:
            raise ValidationError(ErrorCode.NOT_A_PROJECT, detail={"reason": "header_truncated", "size": len(data)})
        (
            magic,
            raw_page_size,
            write_version,
            read_version,
            reserved_bytes,
            max_fraction,
            min_fraction,
            leaf_fraction,
            change_counter,
            page_count,
            _freelist_trunk,
            _freelist_count,
            _schema_cookie,
            schema_format,
            _default_cache,
            _largest_root,
            text_encoding,
            user_version,
            _incremental_vacuum,
            application_id,
            _version_valid_for,
            sqlite_version_number,
        ) = _LAYOUT.unpack(data[:HEADER_SIZE])
        if magic != SQLITE_MAGIC:
            raise ValidationError(ErrorCode.NOT_A_PROJECT, detail={"reason": "not_sqlite"})
        return cls(
            page_size=65536 if raw_page_size == 1 else raw_page_size,
            write_version=write_version,
            read_version=read_version,
            reserved_bytes=reserved_bytes,
            max_payload_fraction=max_fraction,
            min_payload_fraction=min_fraction,
            leaf_payload_fraction=leaf_fraction,
            change_counter=change_counter,
            page_count=page_count,
            schema_format=schema_format,
            text_encoding=text_encoding,
            user_version=user_version,
            application_id=application_id,
            sqlite_version_number=sqlite_version_number,
        )

    @property
    def encoding_name(self) -> str | None:
        return _TEXT_ENCODINGS.get(self.text_encoding)

    @property
    def is_wal(self) -> bool:
        return self.write_version != _LEGACY_FORMAT or self.read_version != _LEGACY_FORMAT


def read_header(path: Path) -> SqliteHeader:
    """Read and parse the header of ``path`` with a plain, read-only file read. Nothing is written or locked."""
    try:
        with path.open("rb") as handle:
            data = handle.read(HEADER_SIZE)
    except FileNotFoundError:
        raise StorageError(ErrorCode.NOT_FOUND) from None
    except IsADirectoryError:
        raise StorageError(ErrorCode.NOT_A_FILE) from None
    except PermissionError:
        # Windows reports opening a directory as a permission error.
        raise StorageError(ErrorCode.NOT_A_FILE if path.is_dir() else ErrorCode.ACCESS_DENIED) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE) from None
    return SqliteHeader.parse(data)


def check_stable_fields(header: SqliteHeader, *, application_id: int = APPLICATION_ID) -> None:
    """Refuse a header whose never-changing fields do not match an AspicioQDA project.

    These checks are valid even when a rollback journal exists. ``user_version`` is deliberately not checked here.
    """
    if header.application_id != application_id:
        raise ValidationError(ErrorCode.NOT_A_PROJECT, detail={"reason": "foreign_application_id"})
    if header.is_wal:
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "wal_mode"})
    if header.encoding_name != "UTF-8":
        raise UnsupportedContent(
            ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "text_encoding", "value": header.text_encoding}
        )
    page_size = header.page_size
    if page_size < 512 or page_size > 65536 or page_size & (page_size - 1):
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "page_size", "value": page_size})
    if header.reserved_bytes != 0:
        # Non-zero reserved space is used by checksum and encryption extensions this application does not use.
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "reserved_bytes"})
    if (header.max_payload_fraction, header.min_payload_fraction, header.leaf_payload_fraction) != (64, 32, 32):
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "payload_fractions"})
    if header.schema_format not in (1, 2, 3, 4):
        raise UnsupportedContent(
            ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "schema_format", "value": header.schema_format}
        )


def check_committed_version(header: SqliteHeader, *, max_user_version: int) -> None:
    """Refuse an uninitialized or newer-than-supported ``user_version``.

    Call this **only when no rollback journal exists**: with a journal present the header value is provisional.
    """
    if max_user_version < 1:
        raise ValueError("max_user_version must be at least 1")
    if header.user_version < 1:
        raise ValidationError(ErrorCode.NOT_A_PROJECT, detail={"reason": "user_version_unset"})
    if header.user_version > max_user_version:
        raise UnsupportedContent(
            ErrorCode.FUTURE_SCHEMA_VERSION,
            detail={"found": header.user_version, "supported": max_user_version},
        )


@dataclass(frozen=True, slots=True)
class Sidecars:
    """Which SQLite companion files exist next to a database file."""

    journal: bool
    wal: bool
    shm: bool

    @property
    def any(self) -> bool:
        return self.journal or self.wal or self.shm


def companion_path(path: Path, suffix: str) -> Path:
    """The path SQLite uses for a companion file: the database path with ``suffix`` appended."""
    return Path(os.fspath(path) + suffix)


def find_sidecars(path: Path) -> Sidecars:
    """Report companion files with ``lexists`` checks only: nothing is opened, read, changed or removed."""
    return Sidecars(
        journal=os.path.lexists(companion_path(path, "-journal")),
        wal=os.path.lexists(companion_path(path, "-wal")),
        shm=os.path.lexists(companion_path(path, "-shm")),
    )
