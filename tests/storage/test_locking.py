"""Project lock (ADR-004 A5b, decision D9; Stage 4, Step 4.1a).

Every file lives under pytest's ``tmp_path``. Child processes run ``children/lock_child.py`` and are only ever ended
cooperatively (an ``EXIT`` command or end of stdin); no test kills or terminates a process.
"""

import ctypes
import errno
import gc
import json
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Final

import pytest
from tests.storage.migration_support import V_BASE

from aspicioqda.domain.digests import sha256_bytes
from aspicioqda.domain.errors import AppError, ErrorCode, InternalError, StorageError
from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage import locking
from aspicioqda.storage.fsops import FileIdentity
from aspicioqda.storage.header import companion_path
from aspicioqda.storage.locking import (
    LOCK_OFFSET,
    RECORD_SIZE,
    LockMetadata,
    ProjectLock,
    acquire_project_lock,
    held_in_this_process,
    host_id_for,
    lock_path_for,
)
from aspicioqda.storage.migrations import MigrationResult, migrate_project
from aspicioqda.storage.project_file import create_project, open_project

if sys.platform != "win32":  # pragma: no cover
    pytest.skip("the project lock is implemented for Windows", allow_module_level=True)

import _winapi
import msvcrt

CHILD: Final = Path(__file__).parent / "children" / "lock_child.py"
REPLY_TIMEOUT: Final = 30.0
EXIT_TIMEOUT: Final = 30.0
SECRET_FOLDER: Final = "Caso reservado Hospital San Juan"
APPROVED_FIELDS: Final = {"format", "pid", "process_start", "host_id", "app_version", "opened_at"}
FOREIGN_HOST: Final = host_id_for("OTRO-EQUIPO-REMOTO")
THIS_HOST: Final = host_id_for(locking._computer_name())


# --- helpers


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / SECRET_FOLDER
    folder.mkdir()
    return folder / "proyecto.aqda"


@pytest.fixture(autouse=True)
def no_leaked_locks() -> Iterator[None]:
    assert held_in_this_process() == 0
    yield
    assert held_in_this_process() == 0, "a test left a project lock registered"


def handle_count() -> int:
    """Open handles of this process, after collecting garbage.

    Handles of earlier tests (for example finished child processes) may still be closing, so the count can only be
    compared as "did not grow": a leak shows up as growth.
    """
    gc.collect()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    count = ctypes.c_ulong(0)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    assert kernel32.GetProcessHandleCount(ctypes.c_void_p(kernel32.GetCurrentProcess()), ctypes.byref(count))
    return int(count.value)


def record(fields: dict[str, Any], *, digest: str | None = None, size: int = RECORD_SIZE) -> bytes:
    """A lock record built by hand (any fields, any digest), padded like the real one."""
    body = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    raw = b"AQDA-LOCK/1\n" + body + b"\n" + (digest or sha256_bytes(body)).encode("ascii") + b"\n"
    return raw + b" " * (size - 1 - len(raw)) + b"\n"


def fields(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "format": 1,
        "pid": 424242,
        "process_start": 133000000000000000,
        "host_id": THIS_HOST,
        "app_version": "0.0.0",
        "opened_at": "2026-11-04T09:15:00.250Z",
    }
    return base | changes


def refused(action: Callable[[], object], code: ErrorCode, reason: str | None = None) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    err = caught.value
    assert err.code is code, str(err)
    if reason is not None:
        assert err.detail.get("reason") == reason, str(err)
    assert err.__cause__ is None
    return err


def is_held(lock: ProjectLock) -> bool:
    """``lock.held``, read through a function so the type checker does not keep an earlier narrowing."""
    return lock.held


def os_lock_is_free(lock_file: Path) -> bool:
    """Probe the operating-system lock with a raw handle (then release it at once)."""
    fd = os.open(lock_file, os.O_RDWR | os.O_BINARY)
    try:
        os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            assert exc.errno in {errno.EACCES, errno.EDEADLK}
            return False
        os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return True
    finally:
        os.close(fd)


class Child:
    """A cooperative lock-holding child process. It is never killed: it ends on ``EXIT`` or end of stdin."""

    def __init__(self, project: Path, retry_seconds: float = 0.0) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(CHILD), str(project), str(retry_seconds)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            cwd=project.parent,
        )
        self._lines: queue.Queue[str] = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        ready, _, pid = self.reply().partition(" ")
        assert ready == "READY" and pid.isdigit(), ready
        # The venv's python.exe may be a launcher that runs the interpreter as its own child, so the lock holder's pid
        # is the one the interpreter reports, not necessarily ``Popen.pid``.
        self.pid = int(pid)

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._lines.put(line.rstrip("\n"))
        self._lines.put("<EOF>")

    def send(self, command: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()

    def reply(self) -> str:
        try:
            return self._lines.get(timeout=REPLY_TIMEOUT)
        except queue.Empty:
            pytest.fail(f"child {self.proc.pid} did not answer within {REPLY_TIMEOUT} s (it is not terminated)")

    def ask(self, command: str) -> str:
        self.send(command)
        return self.reply()

    def finish(self) -> int:
        """End cooperatively: close stdin, then wait. A child that does not exit is reported, never killed."""
        if self.proc.stdin is not None and not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            code = self.proc.wait(timeout=EXIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            pytest.fail(f"child {self.proc.pid} did not exit after end of input (it is not terminated)")
        self._reader.join(timeout=EXIT_TIMEOUT)
        if self.proc.stdout is not None:
            self.proc.stdout.close()
        return code


@pytest.fixture
def spawn() -> Iterator[Callable[..., Child]]:
    children: list[Child] = []

    def start(project: Path, retry_seconds: float = 0.0) -> Child:
        child = Child(project, retry_seconds)
        children.append(child)
        return child

    yield start
    for child in children:
        if child.proc.poll() is None:
            child.finish()


# --- 1, 4: acquisition, metadata and release


def test_first_acquisition_writes_only_the_approved_record(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert lock.held and lock.previous_holder is None and lock.still_bound()
        assert held_in_this_process() == 1
        data = lock_path_for(project).read_bytes()
        assert len(data) == RECORD_SIZE and LockMetadata.decode(data) == lock.metadata
        body = json.loads(data.split(b"\n")[1])
        assert set(body) == APPROVED_FIELDS
        assert body["pid"] == os.getpid() and body["format"] == 1 and body["host_id"] == THIS_HOST
        assert body["process_start"] > 0
        assert not os_lock_is_free(lock_path_for(project))
    assert not is_held(lock) and os_lock_is_free(lock_path_for(project))


def test_release_is_idempotent_and_keeps_the_lock_file(project: Path) -> None:
    lock = acquire_project_lock(project, retry_seconds=0)
    written = lock_path_for(project).read_bytes()
    lock.release()
    lock.release()
    assert not lock.still_bound()
    assert lock_path_for(project).read_bytes() == written  # persistent: never deleted, record left in place
    assert sorted(p.name for p in project.parent.iterdir()) == ["proyecto.aqda.lock"]


def test_release_allows_reacquisition_and_reports_the_previous_record(project: Path) -> None:
    first = acquire_project_lock(project, retry_seconds=0)
    first.release()
    with acquire_project_lock(project, retry_seconds=0) as second:
        assert second.previous_holder == first.metadata


def test_lock_file_name_and_project_need_not_exist(project: Path) -> None:
    assert lock_path_for(project) == project.parent / "proyecto.aqda.lock"
    with acquire_project_lock(project, retry_seconds=0):
        assert not project.exists()


# --- 2: same process


def test_second_acquisition_in_this_process_is_refused(project: Path, spawn: Callable[..., Child]) -> None:
    with acquire_project_lock(project, retry_seconds=0):
        refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED, "this_process")
        # The refused attempt closed only its own handle: the first lock is still held, also for other processes.
        child = spawn(project)
        assert child.ask("ACQUIRE") == "REFUSED PROJECT_LOCKED other_process"
        assert held_in_this_process() == 1


def test_operating_system_refuses_a_second_handle_in_this_process(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0):
        assert not os_lock_is_free(lock_path_for(project))  # a raw second handle cannot lock the byte


# --- 3, 4, 5: other processes


def test_another_process_is_refused_while_a_child_holds_the_lock(project: Path, spawn: Callable[..., Child]) -> None:
    child = spawn(project)
    assert child.ask("ACQUIRE") == f"ACQUIRED {child.pid}"
    err = refused(lambda: acquire_project_lock(project, retry_seconds=0.2), ErrorCode.PROJECT_LOCKED, "other_process")
    assert err.detail["holder_known"] is True
    assert err.detail["holder_pid"] == child.pid and err.detail["holder_same_host"] is True
    assert child.ask("RELEASE") == "RELEASED"
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert lock.previous_holder is not None and lock.previous_holder.pid == child.pid
    assert child.finish() == 0


def test_a_child_that_exits_without_releasing_frees_the_lock(project: Path, spawn: Callable[..., Child]) -> None:
    child = spawn(project)
    assert child.ask("ACQUIRE") == f"ACQUIRED {child.pid}"
    assert child.ask("EXIT") == "EXITING"  # normal exit; the lock is never released explicitly
    assert child.finish() == 0
    with acquire_project_lock(project, retry_seconds=5.0) as lock:
        assert lock.previous_holder is not None and lock.previous_holder.pid == child.pid
        assert lock.previous_holder.host_id == THIS_HOST


def test_a_child_is_refused_by_a_lock_held_here(project: Path, spawn: Callable[..., Child]) -> None:
    with acquire_project_lock(project, retry_seconds=0):
        child = spawn(project)
        assert child.ask("ACQUIRE") == "REFUSED PROJECT_LOCKED other_process"
    assert child.ask("ACQUIRE") == f"ACQUIRED {child.pid}"
    assert child.finish() == 0


# --- 6, 7, 8: existing records


def test_stale_record_from_this_host_is_reused(project: Path) -> None:
    lock_file = lock_path_for(project)
    lock_file.write_bytes(record(fields(pid=999_999, process_start=0)))
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert lock.previous_holder is not None
        assert (lock.previous_holder.pid, lock.previous_holder.process_start) == (999_999, 0)
        assert LockMetadata.decode(lock_file.read_bytes()) == lock.metadata


def test_record_from_another_host_is_refused_and_left_untouched(project: Path) -> None:
    lock_file = lock_path_for(project)
    foreign = record(fields(host_id=FOREIGN_HOST))
    lock_file.write_bytes(foreign)
    for _ in range(3):  # never taken over, however often it is tried
        refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_HELD_OTHER_HOST)
        assert lock_file.read_bytes() == foreign
        assert os_lock_is_free(lock_file)


def _ambiguous_records() -> dict[str, bytes]:
    valid = record(fields())
    cut_before_host = valid[: valid.index(b'"host_id"')]
    foreign_body = record(fields(host_id=FOREIGN_HOST)).split(b"\n")[1]
    old_digest = sha256_bytes(valid.split(b"\n")[1])
    return {
        "empty_existing_file": b"",
        "nul_bytes": b"\x00" * RECORD_SIZE,
        "magic_only": b"AQDA-LOCK/1\n",
        "truncated_before_host": cut_before_host,
        "truncated_record": valid[:300],
        "missing_final_newline": valid[:-1] + b" ",
        "bad_checksum": record(fields(), digest="0" * 64),
        "host_edited_old_checksum": record(json.loads(foreign_body), digest=old_digest),
        "extra_field": record(fields(user="alguien")),
        "missing_field": record({k: v for k, v in fields().items() if k != "host_id"}),
        "unknown_format": record(fields(format=2)),
        "bool_as_pid": record(fields(pid=True)),
        "bad_timestamp": record(fields(opened_at="2026-02-30T00:00:00.000Z")),
        "non_canonical_json": valid.replace(b'{"app_version"', b'{ "app_version"'),
        "foreign_bytes": b"Notas de la entrevista\r\n",
        "record_plus_trailer": valid + b"extra",
    }


@pytest.mark.parametrize("name", sorted(_ambiguous_records()))
def test_ambiguous_content_is_never_taken_over(project: Path, name: str) -> None:
    content = _ambiguous_records()[name]
    lock_file = lock_path_for(project)
    lock_file.write_bytes(content)
    before = handle_count()
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "metadata_ambiguous")
    assert handle_count() <= before
    assert lock_file.read_bytes() == content
    assert os_lock_is_free(lock_file)


def test_oversized_lock_file_is_refused_and_left_untouched(project: Path) -> None:
    lock_file = lock_path_for(project)
    content = b"x" * 5000
    lock_file.write_bytes(content)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "metadata_oversized")
    assert lock_file.read_bytes() == content


# --- 9: file objects


def test_directory_at_the_lock_path_is_refused(project: Path) -> None:
    lock_path_for(project).mkdir()
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "not_a_file")


def test_junction_at_the_lock_path_is_refused(project: Path, tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    _winapi.CreateJunction(str(target), str(lock_path_for(project)))
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "reparse_point")
    assert list(target.iterdir()) == []


def test_symbolic_link_at_the_lock_path_is_refused(project: Path, tmp_path: Path) -> None:
    target = tmp_path / "user-file.txt"
    target.write_bytes(b"contenido del usuario")
    try:
        os.symlink(target, lock_path_for(project))
    except OSError:
        pytest.skip("creating symbolic links needs a privilege this account does not have")
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "reparse_point")
    assert target.read_bytes() == b"contenido del usuario"


def test_hard_link_at_the_lock_path_is_refused(project: Path, tmp_path: Path) -> None:
    target = tmp_path / "user-file.txt"
    target.write_bytes(record(fields()))  # even a valid record is not written through a second name
    os.link(target, lock_path_for(project))
    content = target.read_bytes()
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "hard_linked")
    assert target.read_bytes() == content


def test_held_lock_file_cannot_be_renamed_replaced_or_deleted(project: Path, tmp_path: Path) -> None:
    lock_file = lock_path_for(project)
    other = tmp_path / "replacement"
    other.write_bytes(b"")
    with acquire_project_lock(project, retry_seconds=0) as lock:
        with pytest.raises(PermissionError):
            os.rename(lock_file, tmp_path / "moved")
        with pytest.raises(PermissionError):
            os.replace(other, lock_file)
        with pytest.raises(PermissionError):
            os.remove(lock_file)
        assert lock.still_bound()


def test_still_bound_detects_a_different_file_object(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        real = os.lstat(lock_path_for(project))
        fake = os.stat_result((real.st_mode, real.st_ino + 1, *tuple(real)[2:]))
        monkeypatch.setattr(os, "lstat", lambda path: fake)
        bound = lock.still_bound()
        monkeypatch.undo()
        assert not bound


# --- 10: permissions and locations


def test_permission_error_on_the_lock_file_is_access_denied(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_open = os.open
    lock_file = lock_path_for(project)
    lock_file.write_bytes(record(fields()))

    def denied(path: Any, flags: int, mode: int = 0o777) -> int:
        if Path(path) == lock_file:
            raise PermissionError(13, "denied", str(path))
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", denied)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "access_denied")


def test_permission_error_when_creating_is_access_denied(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(path: Any, flags: int, mode: int = 0o777) -> int:
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(os, "open", denied)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "access_denied")
    monkeypatch.undo()
    assert list(project.parent.iterdir()) == []


def test_missing_folder_is_reported(tmp_path: Path) -> None:
    # Step 4.1b: the path is validated before any lock file is created (formerly LOCK_UNAVAILABLE/parent_missing).
    missing = tmp_path / "no-existe" / "proyecto.aqda"
    refused(lambda: acquire_project_lock(missing, retry_seconds=0), ErrorCode.NOT_FOUND, "parent_folder")
    assert not missing.parent.exists()


@pytest.mark.parametrize("path", [r"\\servidor\recurso\proyecto.aqda", "relativo\\proyecto.aqda"])
def test_unc_and_relative_paths_keep_the_existing_refusal(path: str) -> None:
    refused(lambda: acquire_project_lock(Path(path), retry_seconds=0), ErrorCode.UNSUPPORTED_LOCATION)


def test_retry_bounds_are_checked(project: Path) -> None:
    for bad in (-1, 31, float("nan")):
        with pytest.raises(ValueError):
            acquire_project_lock(project, retry_seconds=bad)


# --- 11: no content in errors or metadata


def test_errors_and_metadata_hold_no_paths_or_names(project: Path, spawn: Callable[..., Child]) -> None:
    lock_file = lock_path_for(project)
    errors: list[AppError] = []
    with acquire_project_lock(project, retry_seconds=0):
        errors.append(refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED))
        metadata_bytes = lock_file.read_bytes()
    child = spawn(project)
    assert child.ask("ACQUIRE").startswith("ACQUIRED")
    errors.append(refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED))
    assert child.ask("RELEASE") == "RELEASED"
    lock_file.write_bytes(record(fields(host_id=FOREIGN_HOST)))
    errors.append(refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_HELD_OTHER_HOST))
    lock_file.write_bytes(b"Notas privadas")
    errors.append(refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE))
    missing = project.parent / "otra carpeta" / "x.aqda"
    errors.append(refused(lambda: acquire_project_lock(missing, retry_seconds=0), ErrorCode.NOT_FOUND))

    computer = locking._computer_name().casefold()
    user = os.environ.get("USERNAME", "").casefold()
    forbidden = [SECRET_FOLDER.casefold(), str(project.parent).casefold(), "proyecto", computer]
    if user:
        forbidden.append(user)
    for err in errors:
        rendered = " ".join([str(err), repr(err), *map(str, err.detail.values())]).casefold()
        for text in forbidden:
            assert text not in rendered, (err.code, text)
    body = json.loads(metadata_bytes.split(b"\n")[1])
    assert set(body) == APPROVED_FIELDS
    for value in (body["app_version"], body["opened_at"], metadata_bytes.decode("ascii").casefold()):
        assert SECRET_FOLDER.casefold() not in value.casefold() and "proyecto" not in value.casefold()
    for name in (computer, user):
        if name and any(c not in "0123456789abcdef" for c in name):  # a hex-only name could occur in a digest
            assert name not in metadata_bytes.decode("ascii").casefold()


# --- 12: handles


def test_repeated_acquire_and_release_leak_no_handles(project: Path) -> None:
    acquire_project_lock(project, retry_seconds=0).release()  # first use creates the file
    before = handle_count()
    for _ in range(50):
        lock = acquire_project_lock(project, retry_seconds=0)
        fd = lock._fd
        lock.release()
        with pytest.raises(OSError) as caught:
            os.fstat(fd)
        assert caught.value.errno == errno.EBADF
    assert handle_count() <= before


def test_refusals_leak_no_handles(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0):
        before = handle_count()
        for _ in range(20):
            refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED)
        assert handle_count() <= before


# --- 13: concurrent attempts


@pytest.mark.parametrize("round_number", [1, 2, 3])
def test_concurrent_threads_yield_exactly_one_owner(project: Path, round_number: int) -> None:
    participants = 8
    start = threading.Barrier(participants, timeout=REPLY_TIMEOUT)
    everyone_tried = threading.Barrier(participants, timeout=REPLY_TIMEOUT)
    mutex = threading.Lock()
    outcomes: list[str] = []
    owners = {"now": 0, "max": 0}

    def participant() -> None:
        start.wait()
        try:
            lock = acquire_project_lock(project, retry_seconds=0)
        except StorageError as exc:
            with mutex:
                outcomes.append(exc.code.value)
            everyone_tried.wait()
            return
        with mutex:
            owners["now"] += 1
            owners["max"] = max(owners["max"], owners["now"])
            outcomes.append("ACQUIRED")
        everyone_tried.wait()  # the owner keeps the lock until every participant has tried
        with mutex:
            owners["now"] -= 1
        lock.release()

    threads = [threading.Thread(target=participant) for _ in range(participants)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=REPLY_TIMEOUT)
        assert not thread.is_alive()
    assert outcomes.count("ACQUIRED") == 1
    assert outcomes.count(ErrorCode.PROJECT_LOCKED.value) == participants - 1
    assert owners["max"] == 1


def test_concurrent_processes_yield_exactly_one_owner(project: Path, spawn: Callable[..., Child]) -> None:
    children = [spawn(project) for _ in range(4)]
    for _round in range(3):
        for child in children:
            child.send("GO")
        replies = {child.pid: child.reply() for child in children}  # all four tried; nobody has released yet
        winners = [pid for pid, reply in replies.items() if reply == f"ACQUIRED {pid}"]
        assert len(winners) == 1, replies
        assert all(
            reply == "REFUSED PROJECT_LOCKED other_process" for pid, reply in replies.items() if pid != winners[0]
        ), replies
        err = refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED)
        assert err.detail["holder_pid"] == winners[0]
        winner = next(child for child in children if child.pid == winners[0])
        assert winner.ask("RELEASE") == "RELEASED"
    for child in children:
        assert child.ask("EXIT") == "EXITING"
        assert child.finish() == 0


# --- exceptional paths


def _assert_clean_after_failure(project: Path, before: int) -> None:
    assert handle_count() <= before
    assert held_in_this_process() == 0
    with acquire_project_lock(project, retry_seconds=0):  # the OS lock and the registry were both released
        pass


def test_failure_of_the_os_lock_call_cleans_up(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    acquire_project_lock(project, retry_seconds=0).release()
    before = handle_count()

    def broken(fd: int, mode: int, nbytes: int) -> None:
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(msvcrt, "locking", broken)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "io")
    monkeypatch.undo()
    _assert_clean_after_failure(project, before)


def test_failure_writing_the_record_cleans_up(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    acquire_project_lock(project, retry_seconds=0).release()
    before = handle_count()

    def broken(fd: int, data: bytes) -> None:
        raise OSError(errno.ENOSPC, "no space")

    monkeypatch.setattr(locking, "_write_record", broken)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "io")
    monkeypatch.undo()
    _assert_clean_after_failure(project, before)


def test_identity_change_after_locking_is_refused(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    acquire_project_lock(project, retry_seconds=0).release()
    before = handle_count()
    real_lstat = locking._lstat
    calls = {"n": 0}

    def changed(path: Path) -> os.stat_result | None:
        calls["n"] += 1
        info = real_lstat(path)
        if calls["n"] < 3 or info is None:  # creation check and pre-open check see the real file
            return info
        return os.stat_result((info.st_mode, info.st_ino + 1, *tuple(info)[2:]))

    monkeypatch.setattr(locking, "_lstat", changed)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "identity_changed")
    monkeypatch.undo()
    _assert_clean_after_failure(project, before)


def test_keyboard_interrupt_while_waiting_cleans_up(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    acquire_project_lock(project, retry_seconds=0).release()
    before = handle_count()

    def interrupted(fd: int) -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(locking, "_try_lock_byte", interrupted)
    with pytest.raises(KeyboardInterrupt):
        acquire_project_lock(project, retry_seconds=0)
    monkeypatch.undo()
    _assert_clean_after_failure(project, before)


def test_concurrent_publication_leaves_one_complete_file(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Someone else publishes the lock file between this call's check and its own rename.
    real_publish = locking._publish_initial

    def racing(lock_path: Path, data: bytes) -> bool:
        lock_path.write_bytes(record(fields(pid=777)))
        return real_publish(lock_path, data)

    monkeypatch.setattr(locking, "_publish_initial", racing)
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert lock.previous_holder is not None and lock.previous_holder.pid == 777
    monkeypatch.undo()
    assert sorted(p.name for p in project.parent.iterdir()) == ["proyecto.aqda.lock"]  # own temporary removed


# --- ownership


def test_release_from_another_thread_is_refused(project: Path) -> None:
    lock = acquire_project_lock(project, retry_seconds=0)
    errors: list[BaseException] = []

    def other() -> None:
        try:
            lock.release()
        except InternalError as exc:
            errors.append(exc)

    thread = threading.Thread(target=other)
    thread.start()
    thread.join(timeout=REPLY_TIMEOUT)
    assert len(errors) == 1 and isinstance(errors[0], InternalError)
    assert errors[0].code is ErrorCode.WRONG_THREAD
    assert lock.held
    lock.release()


def test_lock_cannot_be_constructed_directly(project: Path) -> None:
    with pytest.raises(InternalError):
        ProjectLock(
            0, FileIdentity(0, 0), project, project, LockMetadata(1, 1, 0, THIS_HOST, "0", "x"), None, _key=None
        )


def test_record_round_trip_and_size() -> None:
    metadata = LockMetadata(1, 4321, 99, THIS_HOST, "0.0.0", "2026-11-04T09:15:00.250Z")
    data = metadata.encode()
    assert len(data) == RECORD_SIZE and LockMetadata.decode(data) == metadata
    assert host_id_for("Equipo-1") == host_id_for("EQUIPO-1") != host_id_for("EQUIPO-2")


# --- Step 4.1b: second application instances (cooperative child processes) ----------------------------------------


def _new_project(path: Path) -> Path:
    """A closed schema-v1 project; its lock is released again."""
    author = Author(AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e"), "Investigadora")
    stamp = Timestamp("2026-11-04T09:15:00.250Z")
    info = ProjectInfo(
        ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), "Proyecto", "", stamp, author.id, stamp, author.id
    )
    with acquire_project_lock(path, retry_seconds=0) as lock:
        create_project(path, info, author, lock=lock).close()
    return path


def test_second_instance_is_project_locked_not_recovery_required(project: Path, spawn: Callable[..., Child]) -> None:
    _new_project(project)
    first = spawn(project)
    assert first.ask("OPEN") == "OPENED"
    assert first.ask("BEGIN_WRITE") == "WRITING journal=1"  # the first instance has its rollback journal open
    assert companion_path(project, "-journal").exists()
    err = refused(lambda: acquire_project_lock(project, retry_seconds=0.2), ErrorCode.PROJECT_LOCKED, "other_process")
    assert err.detail["holder_pid"] == first.pid
    second = spawn(project)
    assert second.ask("OPEN") == "REFUSED PROJECT_LOCKED other_process"  # never RECOVERY_REQUIRED
    assert first.ask("END_WRITE") == "COMMITTED"
    assert not companion_path(project, "-journal").exists()
    assert first.ask("CLOSE") == "CLOSED" and first.ask("RELEASE") == "RELEASED"
    assert second.ask("OPEN") == "OPENED"
    assert second.ask("CLOSE") == "CLOSED"
    for child in (first, second):
        assert child.ask("EXIT") == "EXITING" and child.finish() == 0


def test_second_instance_cannot_create_the_same_project(project: Path, spawn: Callable[..., Child]) -> None:
    first = spawn(project)
    assert first.ask("ACQUIRE") == f"ACQUIRED {first.pid}"  # the first instance is about to create it
    refused(lambda: _new_project(project), ErrorCode.PROJECT_LOCKED, "other_process")
    assert not project.exists()
    assert first.ask("RELEASE") == "RELEASED"
    _new_project(project)
    assert project.exists()
    assert first.finish() == 0


def test_second_instance_cannot_migrate_an_open_project(project: Path, spawn: Callable[..., Child]) -> None:
    _new_project(project)
    first = spawn(project)
    assert first.ask("OPEN") == "OPENED"
    before = project.read_bytes()
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED, "other_process")
    assert project.read_bytes() == before  # without the lock there is no way to call migrate_project
    assert first.ask("CLOSE") == "CLOSED" and first.ask("RELEASE") == "RELEASED"
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert migrate_project(project, lock=lock) == MigrationResult(V_BASE, V_BASE, ())
    assert first.finish() == 0


def test_child_cannot_open_while_this_process_holds_the_project(project: Path, spawn: Callable[..., Child]) -> None:
    _new_project(project)
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        child = spawn(project)
        assert child.ask("OPEN") == "REFUSED PROJECT_LOCKED other_process"
        store.close()
    assert child.ask("OPEN") == "OPENED"
    assert child.ask("CLOSE") == "CLOSED"
    assert child.finish() == 0
