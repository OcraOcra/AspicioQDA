"""The shared file-system helpers (Stage 4, Step 4.1a): behaviour moved unchanged out of ``storage.project_file``."""

import hashlib
import os
import sys
from pathlib import Path

import pytest

from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.storage import fsops, project_file
from aspicioqda.storage.fsops import identity_of, is_reparse_point, remove_own_files, rename_no_replace


def test_project_creation_still_uses_the_moved_helpers() -> None:
    assert project_file._rename_no_replace is fsops.rename_no_replace
    assert callable(project_file._remove_own_files)


def test_rename_moves_a_file_onto_a_free_target(tmp_path: Path) -> None:
    source, target = tmp_path / "a.tmp", tmp_path / "b.final"
    source.write_bytes(b"datos")
    rename_no_replace(source, target)
    assert not source.exists() and target.read_bytes() == b"datos"


def test_rename_never_replaces_an_existing_target(tmp_path: Path) -> None:
    source, target = tmp_path / "a.tmp", tmp_path / "b.final"
    source.write_bytes(b"nuevo")
    target.write_bytes(b"existente")
    with pytest.raises(StorageError) as caught:
        rename_no_replace(source, target)
    assert caught.value.code is ErrorCode.ALREADY_EXISTS and caught.value.__cause__ is None
    assert source.read_bytes() == b"nuevo" and target.read_bytes() == b"existente"


def test_rename_of_a_missing_source_is_an_io_failure(tmp_path: Path) -> None:
    with pytest.raises(StorageError) as caught:
        rename_no_replace(tmp_path / "missing", tmp_path / "target")
    assert caught.value.code is ErrorCode.IO_FAILURE and dict(caught.value.detail) == {"reason": "rename_failed"}


def test_rename_permission_error_is_access_denied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(source: object, target: object) -> None:
        raise PermissionError(13, "denied", str(source))

    monkeypatch.setattr(os, "rename", denied)
    with pytest.raises(StorageError) as caught:
        rename_no_replace(tmp_path / "a", tmp_path / "b")
    monkeypatch.undo()
    assert caught.value.code is ErrorCode.ACCESS_DENIED
    assert str(tmp_path) not in str(caught.value)


def test_remove_own_files_removes_only_the_given_paths(tmp_path: Path) -> None:
    mine, other = tmp_path / "mine.tmp", tmp_path / "other.txt"
    mine.write_bytes(b"x")
    other.write_bytes(b"y")
    folder = tmp_path / "folder"
    folder.mkdir()
    remove_own_files((mine, tmp_path / "missing", folder))  # missing and undeletable paths are ignored
    assert not mine.exists() and other.read_bytes() == b"y" and folder.is_dir()


def test_identity_distinguishes_files_and_follows_hard_links(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"1")
    b.write_bytes(b"2")
    assert identity_of(os.stat(a)) != identity_of(os.stat(b))
    link = tmp_path / "a-link"
    os.link(a, link)
    assert identity_of(os.lstat(link)) == identity_of(os.lstat(a))
    with open(a, "rb") as handle:
        assert identity_of(os.fstat(handle.fileno())) == identity_of(os.lstat(a))


def test_reparse_points_are_recognized(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.write_bytes(b"")
    assert not is_reparse_point(os.lstat(plain))
    assert not is_reparse_point(os.lstat(tmp_path))
    if sys.platform != "win32":  # pragma: no cover
        pytest.skip("junctions are a Windows feature")
    import _winapi

    target = tmp_path / "target"
    target.mkdir()
    junction = tmp_path / "junction"
    _winapi.CreateJunction(str(target), str(junction))
    assert is_reparse_point(os.lstat(junction))


# --- Stage 4.4a-R2: moving a held file through its own handle ----------------------------------------------------


def test_a_file_held_for_relocation_is_moved_through_its_handle_without_replacing(tmp_path: Path) -> None:
    source = tmp_path / "p-journal"
    source.write_bytes(b"\x00" * 512 + b"datos")
    (tmp_path / "aside").mkdir()
    taken = tmp_path / "aside" / "taken"
    taken.write_bytes(b"x")
    fd = fsops.open_for_relocation(source)
    try:
        identity = os.fstat(fd).st_ino
        with pytest.raises(PermissionError):  # nobody else may write, rename or delete it meanwhile
            open(source, "r+b").close()
        with pytest.raises(PermissionError):
            os.rename(source, tmp_path / "x")
        with pytest.raises(PermissionError):
            os.remove(source)
        with pytest.raises(FileExistsError):
            fsops.rename_open_file_no_replace(fd, taken)
        assert taken.read_bytes() == b"x"
        target = tmp_path / "aside" / "journal.inert"
        fsops.rename_open_file_no_replace(fd, target)
        assert os.fstat(fd).st_ino == identity == os.lstat(target).st_ino and not source.exists()
        assert fsops.sha256_of_descriptor(fd)[1] == hashlib.sha256(b"\x00" * 512 + b"datos").hexdigest()
    finally:
        os.close(fd)


def test_relocation_is_refused_while_another_handle_lacks_delete_sharing(tmp_path: Path) -> None:
    source = tmp_path / "p-journal"
    source.write_bytes(b"y")
    with open(source, "rb"), pytest.raises(PermissionError):
        fsops.open_for_relocation(source)
    os.close(fsops.open_for_relocation(source))  # once released, it can be held
