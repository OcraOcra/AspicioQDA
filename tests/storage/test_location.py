"""Project paths and storage locations (ADR-004 A5b; Stage 4, Steps 4.1a and 4.1b).

Location heuristics are exercised by replacing the Windows queries (drive type, attributes, environment); no network
share, mapped drive, ``subst`` drive or sync client is created. Every file lives under pytest's ``tmp_path``.
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest

from aspicioqda.domain.errors import AppError, ErrorCode, StorageError, ValidationError
from aspicioqda.storage import location
from aspicioqda.storage.location import (
    canonical_project_path,
    classify_location,
    require_supported_location,
    same_project_path,
)
from aspicioqda.storage.locking import acquire_project_lock, held_in_this_process, lock_path_for

if sys.platform != "win32":  # pragma: no cover
    pytest.skip("project locations are checked on Windows", allow_module_level=True)

import _winapi

SECRET_FOLDER: Final = "Caso reservado Hospital San Juan"
SYNC_VARIABLES: Final = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    work = tmp_path / SECRET_FOLDER
    work.mkdir()
    return work


@pytest.fixture
def no_sync_roots(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in SYNC_VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def refused(action: Any, code: ErrorCode, reason: str | None = None) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    if reason is not None:
        assert caught.value.detail.get("reason") == reason, str(caught.value)
    assert caught.value.__cause__ is None
    return caught.value


# --- classification (heuristic, three outcomes) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("drive_type", "reason"),
    [("remote", "network_drive"), ("removable", "removable_drive"), ("cdrom", "optical_drive")],
)
def test_unsupported_drive_types_are_confirmed(
    folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None, drive_type: str, reason: str
) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: drive_type)
    assessment = classify_location(folder / "p.aqda")
    assert assessment.assessment == "unsupported" and assessment.unsupported_reasons == (reason,)
    assert assessment.indeterminate_reasons == () and assessment.method == "heuristic"


@pytest.mark.parametrize(
    ("drive_type", "reason"),
    [("unknown", "drive_type_unknown"), ("no_root_dir", "drive_type_unknown"), ("ramdisk", "ram_disk")],
)
def test_unclassifiable_drive_types_are_indeterminate(
    folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None, drive_type: str, reason: str
) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: drive_type)
    assessment = classify_location(folder / "p.aqda")
    assert assessment.assessment == "indeterminate" and assessment.indeterminate_reasons == (reason,)
    assert assessment.unsupported_reasons == ()


def test_cloud_placeholder_attribute_is_confirmed(
    folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None
) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: "fixed")
    real_lstat = os.lstat

    def placeholder(path: Any) -> Any:
        if Path(path) == folder:
            return SimpleNamespace(st_file_attributes=0x0040_0000, st_reparse_tag=0)  # recall on data access
        return real_lstat(path)

    monkeypatch.setattr(os, "lstat", placeholder)
    assessment = classify_location(folder / "p.aqda")
    monkeypatch.undo()
    assert assessment.unsupported_reasons == ("cloud_files",)


def test_cloud_reparse_tag_is_confirmed(folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: "fixed")
    real_lstat = os.lstat

    def cloud_folder(path: Any) -> Any:
        if Path(path) == folder:
            return SimpleNamespace(st_file_attributes=0x400, st_reparse_tag=0x9000_101A)  # a cloud-family tag
        return real_lstat(path)

    monkeypatch.setattr(os, "lstat", cloud_folder)
    assessment = classify_location(folder / "p.aqda")
    monkeypatch.undo()
    assert assessment.unsupported_reasons == ("cloud_files",)


def test_sync_folder_from_the_environment_is_confirmed(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: "fixed")
    for variable in SYNC_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
        monkeypatch.setenv(variable, str(folder))
        assert classify_location(folder / "p.aqda").unsupported_reasons == ("sync_folder",)
        monkeypatch.setenv(variable, str(folder) + "2")  # a sibling with a common prefix does not match
        assert classify_location(folder / "p.aqda").unsupported_reasons == ()
        monkeypatch.delenv(variable)


def test_no_indicator_is_never_called_safe(folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: "fixed")
    assessment = classify_location(folder / "p.aqda")
    assert assessment.assessment == "no_indicator_found"
    assert assessment.unsupported_reasons == assessment.indeterminate_reasons == ()
    assert "safe" not in repr(assessment) and "supported" not in assessment.assessment


def test_real_temporary_folder_is_classified_without_error(folder: Path) -> None:
    assessment = classify_location(folder / "p.aqda")
    assert assessment.drive_type in {"fixed", "removable", "remote", "cdrom", "ramdisk", "unknown", "no_root_dir"}
    assert assessment.assessment in {"unsupported", "indeterminate", "no_indicator_found"}


def test_classification_keeps_the_unc_refusal() -> None:
    refused(lambda: classify_location(Path(r"\\servidor\recurso\p.aqda")), ErrorCode.UNSUPPORTED_LOCATION)


# --- enforcement before any lock or file ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("drive_type", "reason", "assessment"),
    [
        ("remote", "network_drive", "unsupported"),
        ("removable", "removable_drive", "unsupported"),
        ("cdrom", "optical_drive", "unsupported"),
        ("unknown", "drive_type_unknown", "indeterminate"),
        ("ramdisk", "ram_disk", "indeterminate"),
    ],
)
def test_unsupported_and_indeterminate_locations_get_no_lock(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_sync_roots: None,
    drive_type: str,
    reason: str,
    assessment: str,
) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: drive_type)
    error = refused(
        lambda: acquire_project_lock(folder / "p.aqda", retry_seconds=0), ErrorCode.UNSUPPORTED_LOCATION, reason
    )
    assert error.detail["assessment"] == assessment
    assert list(folder.iterdir()) == [] and held_in_this_process() == 0


def test_sync_folder_and_cloud_files_get_no_lock(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: "fixed")
    monkeypatch.setenv("OneDrive", str(folder))
    refused(
        lambda: acquire_project_lock(folder / "p.aqda", retry_seconds=0), ErrorCode.UNSUPPORTED_LOCATION, "sync_folder"
    )
    assert list(folder.iterdir()) == []


def test_parent_resolving_to_a_network_path_is_refused(
    folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None
) -> None:
    """A mapped network drive (or a link to a share) resolves to a UNC path: refused before anything is created."""
    real = os.path.realpath

    def mapped(path: Any, *args: Any, **kwargs: Any) -> str:
        if Path(path) == folder:
            return r"\\servidor\recurso\carpeta"
        return str(real(path, *args, **kwargs))

    monkeypatch.setattr(os.path, "realpath", mapped)
    refused(lambda: canonical_project_path(folder / "p.aqda"), ErrorCode.UNSUPPORTED_LOCATION, "network_path")
    refused(
        lambda: acquire_project_lock(folder / "p.aqda", retry_seconds=0),
        ErrorCode.UNSUPPORTED_LOCATION,
        "network_path",
    )
    monkeypatch.undo()
    assert list(folder.iterdir()) == []


def test_supported_location_returns_its_assessment(
    folder: Path, monkeypatch: pytest.MonkeyPatch, no_sync_roots: None
) -> None:
    monkeypatch.setattr(location, "_drive_type", lambda root: "fixed")
    assert require_supported_location(folder / "p.aqda").assessment == "no_indicator_found"


# --- canonical paths and aliases ----------------------------------------------------------------------------------


def test_canonical_path_of_an_ordinary_and_a_unicode_path_is_unchanged(folder: Path) -> None:
    for name in ("proyecto.aqda", "Jose\N{COMBINING ACUTE ACCENT} \U0001f6b2.aqda"):
        path = folder / name
        assert canonical_project_path(path) == path  # a new file: name kept exactly
        path.write_bytes(b"")
        assert canonical_project_path(path) == path
        assert lock_path_for(path) == folder / f"{name}.lock"


def test_letter_case_variants_share_one_lock(folder: Path) -> None:
    path = folder / "Proyecto.aqda"
    path.write_bytes(b"")
    upper = Path(str(path).upper())
    assert canonical_project_path(upper) == path  # the real name, as stored
    assert same_project_path(canonical_project_path(upper), path)
    with acquire_project_lock(path, retry_seconds=0) as lock:
        assert lock.project_path == path
        refused(lambda: acquire_project_lock(upper, retry_seconds=0), ErrorCode.PROJECT_LOCKED, "this_process")
    assert sorted(p.name for p in folder.iterdir()) == ["Proyecto.aqda", "Proyecto.aqda.lock"]


def test_a_junction_to_the_folder_shares_the_same_lock(folder: Path, tmp_path: Path) -> None:
    path = folder / "proyecto.aqda"
    path.write_bytes(b"")
    junction = tmp_path / "atajo"
    _winapi.CreateJunction(str(folder), str(junction))
    alias = junction / "proyecto.aqda"
    assert canonical_project_path(alias) == path
    with acquire_project_lock(alias, retry_seconds=0) as lock:
        assert lock.project_path == path and lock.lock_path == folder / "proyecto.aqda.lock"
        refused(lambda: acquire_project_lock(path, retry_seconds=0), ErrorCode.PROJECT_LOCKED, "this_process")
    assert not (tmp_path / "atajo.lock").exists()


def test_a_new_project_through_a_junction_is_locked_at_its_real_folder(folder: Path, tmp_path: Path) -> None:
    junction = tmp_path / "atajo"
    _winapi.CreateJunction(str(folder), str(junction))
    with acquire_project_lock(junction / "nuevo.aqda", retry_seconds=0) as lock:
        assert lock.project_path == folder / "nuevo.aqda"
        refused(
            lambda: acquire_project_lock(folder / "nuevo.aqda", retry_seconds=0),
            ErrorCode.PROJECT_LOCKED,
            "this_process",
        )


def test_hard_linked_project_files_are_refused_under_every_name(folder: Path, tmp_path: Path) -> None:
    path = folder / "proyecto.aqda"
    path.write_bytes(b"")
    other = tmp_path / "otro-nombre.aqda"
    os.link(path, other)
    for name in (path, other):
        refused(lambda name=name: canonical_project_path(name), ErrorCode.UNSUPPORTED_LOCATION, "hard_linked_project")
        refused(
            lambda name=name: acquire_project_lock(name, retry_seconds=0),
            ErrorCode.UNSUPPORTED_LOCATION,
            "hard_linked_project",
        )
    assert sorted(p.name for p in folder.iterdir()) == ["proyecto.aqda"]  # no lock file was created


def test_a_symbolic_link_as_project_file_is_refused(folder: Path, tmp_path: Path) -> None:
    target = tmp_path / "real.aqda"
    target.write_bytes(b"")
    link = folder / "enlace.aqda"
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("creating symbolic links needs a privilege this account does not have")
    refused(lambda: canonical_project_path(link), ErrorCode.UNSUPPORTED_LOCATION, "project_reparse_point")


def test_a_junction_as_project_path_is_refused(folder: Path, tmp_path: Path) -> None:
    target = tmp_path / "destino"
    target.mkdir()
    _winapi.CreateJunction(str(target), str(folder / "proyecto.aqda"))
    refused(lambda: canonical_project_path(folder / "proyecto.aqda"), ErrorCode.UNSUPPORTED_LOCATION)
    assert list(target.iterdir()) == []


def test_missing_parent_and_invalid_names_are_refused_before_anything(tmp_path: Path) -> None:
    refused(lambda: canonical_project_path(tmp_path / "no-existe" / "p.aqda"), ErrorCode.NOT_FOUND, "parent_folder")
    file_parent = tmp_path / "archivo"
    file_parent.write_bytes(b"")
    refused(lambda: canonical_project_path(file_parent / "p.aqda"), ErrorCode.NOT_FOUND, "parent_folder")
    with pytest.raises(ValidationError) as reserved:
        acquire_project_lock(tmp_path / "aux.aqda", retry_seconds=0)
    assert reserved.value.code is ErrorCode.INVALID_FILE_NAME
    assert sorted(p.name for p in tmp_path.iterdir()) == ["archivo"]


def test_existing_folder_at_the_project_path_is_left_to_the_established_refusals(folder: Path) -> None:
    (folder / "carpeta.aqda").mkdir()
    assert canonical_project_path(folder / "carpeta.aqda") == folder / "carpeta.aqda"


def test_location_errors_hold_no_paths(folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = folder / "proyecto.aqda"
    path.write_bytes(b"")
    os.link(path, tmp_path / "otro.aqda")
    errors: list[AppError] = [
        refused(lambda: canonical_project_path(path), ErrorCode.UNSUPPORTED_LOCATION),
        refused(lambda: canonical_project_path(folder / "falta" / "p.aqda"), ErrorCode.NOT_FOUND),
    ]
    monkeypatch.setattr(location, "_drive_type", lambda root: "remote")
    errors.append(
        refused(lambda: acquire_project_lock(folder / "nuevo.aqda", retry_seconds=0), ErrorCode.UNSUPPORTED_LOCATION)
    )
    for error in errors:
        assert isinstance(error, StorageError)
        rendered = f"{error} {error!r} {dict(error.detail)!r}".casefold()
        for secret in (SECRET_FOLDER, str(folder), "proyecto", "servidor"):
            assert secret.casefold() not in rendered
