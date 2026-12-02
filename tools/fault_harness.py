"""Stage 4.4a crash-fault harness: bounded process-termination tests on disposable synthetic projects (Windows).

**Never part of the ordinary quality gate.** It runs only when invoked explicitly:

    .venv\\Scripts\\python.exe -I tools\\fault_harness.py run --scratch-parent <folder> --destructive [--repetitions N]
        [--summary <file.json>] [--keep]

Without ``--destructive`` (or with ``plan``) it lists the scenarios and starts nothing.

**Safeguards.**

- *Runtime.* Isolated mode, the repository's ``.venv``, Python 3.15 and a validated SQLite recovery runtime
  (``connection.recovery_runtime_validated``) are required.
- *Scratch.* ``--scratch-parent`` must be an existing, absolute, local folder outside the repository: no reparse point
  or alias anywhere in its path (its resolved path is the path itself), a supported location (``storage.location``), and
  at least 2 GiB free. The harness creates a uniquely named run folder in it exclusively, with an ownership marker
  holding a random token. Every file the harness writes is inside that run folder; it deletes only inside it, only
  after re-checking the run folder's identity and token, and never follows or removes a reparse point (it leaves
  everything and reports instead).
- *Processes.* Each worker (``tools/fault_worker.py``) is created **suspended**, assigned to a Windows job object that
  this harness created for it (kill-on-close, at most 4 processes, 768 MiB per process, 1.5 GiB per job), and only
  then resumed. So the venv launcher and the interpreter it starts are both inside the job before either runs. The
  worker's self-reported pid is accepted only if that process is in the job. Termination is ``TerminateJobObject`` on
  that job, which can only reach processes it contains; nothing is ever killed by name or by an untrusted pid. After
  termination the worker's handle must be signalled with the harness's exit code, the launcher must have exited and
  the job must report no active process. Closing the job kills anything left (kill-on-close).
- *Limits.* At most 5 repetitions per scenario, 60 s per worker, 20 min per run, 512 MiB of scratch data at any
  time; each repetition's folder is removed after classification (unless ``--keep``).

**What it shows.** Process termination at deterministic checkpoints (the worker pauses there and is terminated while
paused). It demonstrates crash consistency of the production code paths under process death only: **not** power loss,
hardware or file-system faults, antivirus or sync interference, nor termination at arbitrary instants between
checkpoints (for example inside SQLite's own COMMIT).

**Evidence.** A content-free summary (scenario, runtime identity, checkpoint, termination method, journal and marker
state, expected and observed result, integrity outcome, whether recovery authorization was needed, status). No
research content, project names, paths or project bytes.
"""

import argparse
import contextlib
import ctypes
import hashlib
import importlib.util
import json
import os
import queue
import random
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Final

REPO: Final = Path(__file__).resolve().parents[1]
WORKER: Final = REPO / "tools" / "fault_worker.py"
RUN_MARKER: Final = ".aspicioqda-fault-run"
MIN_FREE_BYTES: Final = 2 * 1024**3
MAX_SCRATCH_BYTES: Final = 512 * 1024**2
MAX_REPETITIONS: Final = 5
WORKER_TIMEOUT_S: Final = 60.0
RUN_TIMEOUT_S: Final = 45 * 60.0
#: At most this many runs of one scenario in a plan, and terminations in one invocation.
MAX_PLAN_RUNS: Final = 30
MAX_TERMINATIONS: Final = 200
#: Seeded delay range (ms) after the worker resumes into COMMIT, per transaction size. Calibrated without kills
#: (Stage 4.4b): COMMIT took about 4 ms (small) and 15-30 ms (large) on the validation machine.
COMMIT_DELAY_MAX_MS: Final = {"small": 8.0, "large": 35.0}
KILL_CODE: Final = 0xC0DE
PROCESS_MEMORY_LIMIT: Final = 768 * 1024**2
JOB_MEMORY_LIMIT: Final = 1536 * 1024**2
ACTIVE_PROCESS_LIMIT: Final = 4
#: Verified job terminations in this process (for the summary).
TERMINATIONS: Final = [0]
#: Peak job memory (bytes) over all verified terminations in this process.
PEAK_JOB_MEMORY: Final = [0]
#: The campaign's base seed (set by ``run``); each run derives its own seed from it.
BASE_SEED: Final = [0]


class HarnessError(Exception):
    """A safeguard refused to continue (content-free message)."""


# --- Windows job objects ---------------------------------------------------------------------------------------


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in ("r", "w", "o", "rb", "wb", "ob")]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _ThreadEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ThreadID", wintypes.DWORD),
        ("th32OwnerProcessID", wintypes.DWORD),
        ("tpBasePri", wintypes.LONG),
        ("tpDeltaPri", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
    ]


_JOB_KILL_ON_CLOSE: Final = 0x2000
_JOB_ACTIVE_PROCESS: Final = 0x0008
_JOB_PROCESS_MEMORY: Final = 0x0100
_JOB_JOB_MEMORY: Final = 0x0200
_JOB_DIE_ON_UNHANDLED_EXCEPTION: Final = 0x0400
_EXTENDED_LIMIT_INFORMATION: Final = 9
_BASIC_ACCOUNTING_INFORMATION: Final = 1
_CREATE_SUSPENDED: Final = 0x0000_0004
_CREATE_NO_WINDOW: Final = 0x0800_0000
_PROCESS_QUERY_LIMITED: Final = 0x1000
_SYNCHRONIZE: Final = 0x0010_0000
_THREAD_SUSPEND_RESUME: Final = 0x0002
_TH32CS_SNAPTHREAD: Final = 0x0000_0004
_WAIT_OBJECT_0: Final = 0
_INVALID_HANDLE: Final = wintypes.HANDLE(-1).value


def _kernel32() -> Any:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    k.QueryInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    )
    k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    k.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    k.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.OpenProcess.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    k.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.Thread32First.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ThreadEntry))
    k.Thread32Next.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ThreadEntry))
    k.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.OpenThread.restype = wintypes.HANDLE
    k.ResumeThread.argtypes = (wintypes.HANDLE,)
    k.ResumeThread.restype = wintypes.DWORD
    return k


class Job:
    """A job object owned by the harness. ``terminate`` works only after ``authorize_termination``."""

    def __init__(self) -> None:
        self._k = _kernel32()
        handle = self._k.CreateJobObjectW(None, None)
        if not handle:
            raise HarnessError("job_create_failed")
        self.handle: int = handle
        self._may_terminate = False
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = (
            _JOB_KILL_ON_CLOSE | _JOB_ACTIVE_PROCESS | _JOB_PROCESS_MEMORY | _JOB_JOB_MEMORY
            | _JOB_DIE_ON_UNHANDLED_EXCEPTION
        )  # fmt: skip
        limits.BasicLimitInformation.ActiveProcessLimit = ACTIVE_PROCESS_LIMIT
        limits.ProcessMemoryLimit = PROCESS_MEMORY_LIMIT
        limits.JobMemoryLimit = JOB_MEMORY_LIMIT
        if not self._k.SetInformationJobObject(
            self.handle, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise HarnessError("job_limits_failed")

    def assign(self, process_handle: int) -> None:
        if not self._k.AssignProcessToJobObject(self.handle, process_handle):
            raise HarnessError("job_assign_failed")

    def contains(self, process_handle: int) -> bool:
        inside = wintypes.BOOL(False)
        return bool(self._k.IsProcessInJob(process_handle, self.handle, ctypes.byref(inside))) and bool(inside.value)

    def active_processes(self) -> int:
        info = _Accounting()
        if not self._k.QueryInformationJobObject(
            self.handle, _BASIC_ACCOUNTING_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            raise HarnessError("job_query_failed")
        return int(info.ActiveProcesses)

    def peak_memory(self) -> int:
        info = _ExtendedLimits()
        if not self._k.QueryInformationJobObject(
            self.handle, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None
        ):
            return -1
        return int(info.PeakJobMemoryUsed)

    def authorize_termination(self) -> None:
        self._may_terminate = True

    def terminate(self) -> None:
        if not self._may_terminate:
            raise HarnessError("termination_not_authorized")
        if not self._k.TerminateJobObject(self.handle, KILL_CODE):
            raise HarnessError("job_terminate_failed")

    def close(self) -> None:
        if self.handle:
            self._k.CloseHandle(self.handle)  # kill-on-close: nothing the job held survives this
            self.handle = 0


def _resume_main_thread(k: Any, pid: int) -> None:
    """Resume the single thread of a process created suspended (documented Toolhelp32 + ResumeThread)."""
    snapshot = k.CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
    if snapshot in (None, _INVALID_HANDLE):
        raise HarnessError("thread_snapshot_failed")
    resumed = 0
    try:
        entry = _ThreadEntry()
        entry.dwSize = ctypes.sizeof(entry)
        more = k.Thread32First(snapshot, ctypes.byref(entry))
        while more:
            if entry.th32OwnerProcessID == pid:
                thread = k.OpenThread(_THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                if thread:
                    try:
                        if k.ResumeThread(thread) != 0xFFFF_FFFF:
                            resumed += 1
                    finally:
                        k.CloseHandle(thread)
            more = k.Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        k.CloseHandle(snapshot)
    if resumed != 1:
        raise HarnessError("resume_failed")


# --- scratch folders -------------------------------------------------------------------------------------------


def _storage() -> ModuleType:
    from aspicioqda.storage import location

    return location


def validate_scratch_parent(raw: str) -> Path:
    """Refuse anything that cannot be shown to be a disposable, local, unaliased folder outside the repository."""
    path = Path(raw)
    if not path.is_absolute():
        raise HarnessError("scratch_not_absolute")
    try:
        info = os.lstat(path)
        real = Path(os.path.realpath(path, strict=True))
    except OSError:
        raise HarnessError("scratch_missing") from None
    location = _storage()
    from aspicioqda.storage.fsops import is_reparse_point

    if is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise HarnessError("scratch_not_a_plain_folder")
    if not location.same_project_path(real, path):
        raise HarnessError("scratch_alias")  # a junction, symbolic link or 8.3 name somewhere in the path
    repo = Path(os.path.realpath(REPO))
    if real == repo or repo in real.parents or real in repo.parents:
        raise HarnessError("scratch_overlaps_repository")
    try:
        location.validate_local_path(path)
        location.require_supported_location(path)
    except Exception:
        raise HarnessError("scratch_unsupported_location") from None
    if shutil.disk_usage(path).free < MIN_FREE_BYTES:
        raise HarnessError("scratch_insufficient_space")
    return path


@dataclass
class ScratchRun:
    """A run folder this harness created exclusively, identified by its file identity and marker token."""

    root: Path
    token: str
    identity: tuple[int, int]
    peak_bytes: int = 0

    @classmethod
    def create(cls, parent: Path) -> ScratchRun:
        stamp = time.strftime("%Y%m%dT%H%M%S")
        root = parent / f"aspicioqda-faults-{stamp}-{uuid.uuid4().hex[:8]}"
        os.mkdir(root)  # exclusive: fails if anything exists there
        info = os.lstat(root)
        token = uuid.uuid4().hex
        fd = os.open(root / RUN_MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.write(fd, json.dumps({"kind": "aspicioqda-fault-run", "token": token}).encode("ascii"))
        finally:
            os.close(fd)
        return cls(root, token, (info.st_dev, info.st_ino))

    def verify_owned(self) -> None:
        try:
            info = os.lstat(self.root)
            marker = json.loads((self.root / RUN_MARKER).read_text(encoding="ascii"))
        except OSError, ValueError:
            raise HarnessError("run_not_owned") from None
        from aspicioqda.storage.fsops import is_reparse_point

        if is_reparse_point(info) or (info.st_dev, info.st_ino) != self.identity or marker.get("token") != self.token:
            raise HarnessError("run_not_owned")

    def new_dir(self, name: str) -> Path:
        self.verify_owned()
        path = self.root / f"{name}-{uuid.uuid4().hex[:8]}"
        os.mkdir(path)
        return path

    def total_bytes(self) -> int:
        total = 0
        for dirpath, _dirs, files in os.walk(self.root, followlinks=False):
            for name in files:
                with contextlib.suppress(OSError):
                    total += os.lstat(os.path.join(dirpath, name)).st_size
        self.peak_bytes = max(self.peak_bytes, total)
        return total

    def remove(self, path: Path) -> bool:
        """Delete ``path`` (inside this run) bottom-up; never follows or removes a reparse point. True if removed."""
        self.verify_owned()
        real_root = os.path.realpath(self.root)
        if os.path.commonpath([real_root, os.path.realpath(path)]) != real_root:
            raise HarnessError("remove_outside_run")
        from aspicioqda.storage.fsops import is_reparse_point

        entries: list[tuple[Path, bool]] = []
        for dirpath, dirs, files in os.walk(path, topdown=True, followlinks=False):
            for name in list(dirs) + files:
                full = Path(dirpath) / name
                info = os.lstat(full)
                if is_reparse_point(info):
                    return False  # leave everything; reported by the caller
                entries.append((full, stat.S_ISDIR(info.st_mode)))
        for full, is_dir in sorted(entries, key=lambda e: len(e[0].parts), reverse=True):
            if is_dir:
                os.rmdir(full)
            else:
                os.chmod(full, stat.S_IWRITE | stat.S_IREAD)
                os.remove(full)
        os.rmdir(path)
        return True


# --- workers ---------------------------------------------------------------------------------------------------


class Worker:
    """One worker process tree inside its own job. See the module docstring for the ownership rules."""

    def __init__(self, scenario: str, project: Path, variant: str, stderr_path: Path) -> None:
        self.job = Job()
        self._k = _kernel32()
        self._stderr = open(stderr_path, "wb")  # noqa: SIM115 - closed in close()
        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(WORKER), scenario, str(project), variant],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr,
            creationflags=_CREATE_SUSPENDED | _CREATE_NO_WINDOW,
            text=True,
            encoding="utf-8",
        )
        self.worker_handle: int = 0
        self.pid = 0
        try:
            self.job.assign(int(self.proc._handle))  # type: ignore[attr-defined]  # before it runs any code
            _resume_main_thread(self._k, self.proc.pid)
            self._lines: queue.Queue[str | None] = queue.Queue()
            threading.Thread(target=self._read, daemon=True).start()
            ready = self.expect("READY ")
            pid = int(ready.split()[1])
            handle = self._k.OpenProcess(_PROCESS_QUERY_LIMITED | _SYNCHRONIZE, False, pid)
            if not handle:
                raise HarnessError("worker_handle_failed")
            self.worker_handle = handle
            if not self.job.contains(handle):
                raise HarnessError("worker_not_in_job")  # never trust a pid that is not ours
            self.pid = pid
        except BaseException:
            self.close()
            raise

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._lines.put(line.rstrip("\n"))
        self._lines.put(None)

    def send(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def expect(self, prefix: str, timeout: float = WORKER_TIMEOUT_S) -> str:
        deadline = time.monotonic() + timeout
        while True:
            try:
                line = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise HarnessError("worker_timeout") from None
            if line is None:
                raise HarnessError("worker_ended")
            if line.startswith(prefix):
                return line
            if line.startswith("DONE ") and not prefix.startswith("DONE"):
                raise HarnessError(f"worker_finished_early:{line[5:]}")

    def remaining_lines(self, timeout: float = 5.0) -> list[str]:
        """Everything the worker printed that was not consumed yet, up to the end of its output."""
        lines: list[str] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if line is None:
                break
            lines.append(line)
        return lines

    def terminate_and_verify(self) -> dict[str, Any]:
        """Terminate this worker's job and prove that every process of it is gone."""
        self.job.authorize_termination()
        self.job.terminate()
        signalled = self._k.WaitForSingleObject(self.worker_handle, 10_000) == _WAIT_OBJECT_0
        code = wintypes.DWORD(0)
        self._k.GetExitCodeProcess(self.worker_handle, ctypes.byref(code))
        try:
            self.proc.wait(timeout=10)
            launcher_exited = True
        except subprocess.TimeoutExpired:
            launcher_exited = False
        deadline = time.monotonic() + 10
        while self.job.active_processes() and time.monotonic() < deadline:
            time.sleep(0.05)
        survivors = self.job.active_processes()
        if not (signalled and code.value == KILL_CODE and launcher_exited and survivors == 0):
            raise HarnessError("termination_not_verified")
        TERMINATIONS[0] += 1
        PEAK_JOB_MEMORY[0] = max(PEAK_JOB_MEMORY[0], self.job.peak_memory())
        return {
            "method": "TerminateJobObject",
            "exit_code": hex(code.value),
            "launcher_distinct": self.proc.pid != self.pid,
            "surviving_processes": survivors,
            "peak_job_memory_mib": round(self.job.peak_memory() / 1024**2, 1),
        }

    def finish_normally(self) -> str:
        done = self.expect("DONE ")
        self.proc.wait(timeout=WORKER_TIMEOUT_S)
        deadline = time.monotonic() + 10
        while self.job.active_processes() and time.monotonic() < deadline:
            time.sleep(0.05)
        if self.job.active_processes():
            raise HarnessError("worker_left_processes")
        return done[5:]

    def close(self) -> None:
        with contextlib.suppress(Exception):
            if self.proc.stdin:
                self.proc.stdin.close()
        self.job.close()  # kill-on-close: no process of this job survives
        if self.worker_handle:
            self._k.CloseHandle(self.worker_handle)
            self.worker_handle = 0
        with contextlib.suppress(Exception):
            self.proc.wait(timeout=10)
        self._stderr.close()


# --- synthetic projects and observations -----------------------------------------------------------------------


def _worker_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aspicioqda_fault_worker", WORKER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_project(path: Path, *, version: int | None = None) -> dict[str, Any]:
    """A synthetic project with one document and one quotation; returns content-free facts for later comparison.

    ``version=1`` builds a genuine schema-v1 project with the production creation code, naming version 1 for the
    duration of this call only (restored on every exit), for the production migration scenarios."""
    from aspicioqda.storage import schema

    previous = schema.CURRENT_SCHEMA_VERSION
    if version is not None:
        vars(schema)["CURRENT_SCHEMA_VERSION"] = version
    try:
        return _make_project(path)
    finally:
        vars(schema)["CURRENT_SCHEMA_VERSION"] = previous


def _make_project(path: Path) -> dict[str, Any]:
    from aspicioqda.domain.ids import DocumentId, ProjectId, QuotationId, RevisionId, new_id
    from aspicioqda.domain.offsets import CodePoint, CpRange
    from aspicioqda.domain.records import Author, Document, ProjectInfo, Quotation, SourceRevision
    from aspicioqda.storage import repo
    from aspicioqda.storage.locking import acquire_project_lock
    from aspicioqda.storage.project_file import create_project
    from aspicioqda.text.canonical import canonicalize
    from aspicioqda.text.limits import TextLimits

    worker = _worker_module()
    author, created = worker.AUTHOR, worker.CREATED
    raw = "Texto sint\u00e9tico de prueba: caf\u00e9, e\u0301, \U0001f6b2.\nSegunda l\u00ednea.\n".encode()
    canonical = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
    doc = Document(DocumentId(new_id()), "Documento sint\u00e9tico", "", created, author, created, author)
    rev = SourceRevision(
        RevisionId(new_id()), doc.id, 1, raw, _sha(raw), "sintetico.txt", "txt", None, "utf-8",
        canonical.had_bom, canonical.eol_style, canonical.text, _sha(canonical.text.encode()), canonical.cp_length,
        canonical.nfc_stable, created,
    )  # fmt: skip
    quote = Quotation(
        QuotationId(new_id()), doc.id, CpRange(rev.id, rev.text_sha256, CodePoint(6), CodePoint(16)),
        canonical.text[6:16], "", created, author, created, author,
    )  # fmt: skip
    info = ProjectInfo(ProjectId(new_id()), "Proyecto sint\u00e9tico", "", created, author, created, author)
    with acquire_project_lock(path, retry_seconds=0) as lock:
        store = create_project(path, info, Author(author, "Autora sint\u00e9tica"), lock=lock)
        with store.transaction() as tx:
            repo.insert_document(tx, doc, rev)
            repo.insert_quotation(tx, quote)
        store.close()
    return content(path)


def _sha(data: bytes) -> str:
    from aspicioqda.domain.digests import sha256_bytes

    return sha256_bytes(data)


def content(path: Path, max_user_version: int | None = None) -> dict[str, Any]:
    """Counts and anchors read through the repository (opened with the full checks of the normal opening).

    ``max_user_version`` defaults to the current schema version (the version of every project ``make_project``
    builds)."""
    from aspicioqda.storage import repo, schema
    from aspicioqda.storage.connection import open_existing
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(path, retry_seconds=0) as lock:
        cap = schema.CURRENT_SCHEMA_VERSION if max_user_version is None else max_user_version
        store = open_existing(path, lock=lock, max_user_version=cap)
        try:
            with store.read() as read:
                docs = repo.list_documents(read)
                quotes = [
                    (q.anchor.revision_id, int(q.anchor.start), int(q.anchor.end), q.anchor.text_sha256)
                    for d in docs
                    for q in repo.list_quotations(read, d.id)
                ]
                authors = read.query("SELECT count(*) FROM author")[0][0]
                description = read.query("SELECT description FROM project_info")[0][0]
        finally:
            store.close()
    return {"authors": authors, "quotations": quotes, "description_changed": description != ""}


def files(path: Path) -> dict[str, Any]:
    from aspicioqda.storage.header import companion_path
    from aspicioqda.storage.recovery_marker import is_preservation_name

    recovery_folder = companion_path(path, ".recovery")
    preservations = (
        sorted(p for p in recovery_folder.iterdir() if p.is_dir() and is_preservation_name(p.name)) if
        recovery_folder.is_dir() else []
    )  # fmt: skip
    return {
        "project": path.exists(),
        "journal": companion_path(path, "-journal").exists(),
        "marker": companion_path(path, ".recovery-pending").exists(),
        "preservations": len(preservations),
        "set_aside_journals": len(list(recovery_folder.glob("set-aside-*/journal.inert")))
        if recovery_folder.is_dir()
        else 0,
        "preservations_complete": all(
            sorted(f.name for f in p.iterdir()) == ["database.bin", "journal.bin", "manifest.json"]
            for p in preservations
        ),
        "creating_temporaries": len(list(path.parent.glob(f"{path.name}.creating-*"))),
    }


def _journal_digest(path: Path) -> str | None:
    from aspicioqda.storage.header import companion_path

    journal = companion_path(path, "-journal")
    return _sha(journal.read_bytes()) if journal.exists() else None


def lock_is_refused(path: Path) -> bool:
    """While the worker lives, another session must be refused (a crash test must not bypass locking)."""
    from aspicioqda.domain.errors import AppError
    from aspicioqda.storage.locking import acquire_project_lock

    try:
        with acquire_project_lock(path, retry_seconds=0):
            return False
    except AppError as exc:
        return exc.code.value == "PROJECT_LOCKED"


def lock_taken_over(path: Path, worker_pid: int) -> bool:
    """After the worker's death its lock is stale: a new session acquires it and names the dead holder."""
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(path, retry_seconds=0) as lock:
        holder = lock.previous_holder
        return holder is not None and holder.pid == worker_pid


def try_open(path: Path) -> tuple[str, str]:
    """``("opened", integrity)`` or ``(code, reason)``: the normal public opening, never recovery."""
    from aspicioqda.domain.errors import AppError
    from aspicioqda.storage.integrity import check_full
    from aspicioqda.storage.locking import acquire_project_lock
    from aspicioqda.storage.project_file import open_project

    with acquire_project_lock(path, retry_seconds=0) as lock:
        try:
            store = open_project(path, lock=lock)
        except AppError as exc:
            return exc.code.value, str(exc.detail.get("reason", "-"))
        try:
            report = check_full(store)
        finally:
            store.close()
    sound = report.complete and report.is_sound and not report.violations
    return "opened", "full_check_sound" if sound else "full_check_findings"


def authorized_recovery(path: Path, registry: Any = None) -> dict[str, Any]:
    """The existing explicit recovery path with controlled internal authorization (synthetic fixtures only)."""
    from aspicioqda.storage import recovery
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(path, retry_seconds=0) as lock:
        inspection = recovery.inspect_journal(path, lock=lock)
        if inspection.state is not recovery.JournalState.HOT:
            return {"inspection": inspection.state.value, "reason": inspection.reason}
        authorization = recovery.approve_recovery(inspection, lock=lock)
        kwargs = {} if registry is None else {"registry": registry}
        outcome = recovery.recover_project(path, lock=lock, authorization=authorization, **kwargs)
    return {
        "inspection": "hot",
        "outcome": outcome.status.value,
        "reason": outcome.reason,
        "marker": outcome.marker,
        "committed_version": outcome.committed_version,
        "migration_required": outcome.migration_required,
    }


def authorized_inert_resolution(path: Path, registry: Any = None) -> dict[str, Any]:
    """The explicit inert-journal resolution with controlled internal authorization (synthetic fixtures only)."""
    from aspicioqda.storage import recovery
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(path, retry_seconds=0) as lock:
        inspection = recovery.inspect_journal(path, lock=lock)
        if inspection.state is not recovery.JournalState.INERT_JOURNAL:
            return {"inspection": inspection.state.value, "reason": inspection.reason}
        authorization = recovery.approve_inert_resolution(inspection, lock=lock)
        kwargs = {} if registry is None else {"registry": registry}
        outcome = recovery.resolve_inert_journal(path, lock=lock, authorization=authorization, **kwargs)
    return {
        "inspection": "inert",
        "outcome": outcome.status.value,
        "reason": outcome.reason,
        "marker": outcome.marker,
        "journal_set_aside": outcome.journal_set_aside,
        "committed_version": outcome.committed_version,
    }


def set_aside_digest(path: Path) -> str | None:
    from aspicioqda.storage.header import companion_path

    found = sorted(companion_path(path, ".recovery").glob("set-aside-*/journal.inert"))
    return _sha(found[0].read_bytes()) if len(found) == 1 else None


def pending_finalization(path: Path) -> dict[str, Any]:
    from aspicioqda.domain.errors import AppError
    from aspicioqda.storage import recovery
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(path, retry_seconds=0) as lock:
        try:
            verification = recovery.verify_pending_recovery(path, lock=lock)
        except AppError as exc:
            return {"verification": "refused", "reason": exc.detail.get("reason")}
        if verification.status is not recovery.PendingStatus.VERIFIED:
            return {"verification": verification.status.value, "reason": verification.reason}
        authorization = recovery.approve_finalization(verification, lock=lock)
        recovery.finalize_recovery(path, lock=lock, authorization=authorization)
    return {
        "verification": "verified",
        "finalized": True,
        "provenance": verification.provenance,
        "marker_kind": verification.marker_kind,
    }


def backups(path: Path) -> dict[str, Any]:
    from aspicioqda.storage.backup import inspect_backups
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(path, retry_seconds=0) as lock:
        inventory = inspect_backups(path, lock=lock, verify_digests=True)
    return {
        "statuses": sorted(b.status for b in inventory.backups),
        "purposes": sorted(b.record.purpose.value for b in inventory.backups if b.record is not None),
        "incomplete_bytes": inventory.temporary_bytes > 0,
        "invalid_manifests": inventory.invalid_manifests,
    }


def published_backup_digests(path: Path) -> list[str]:
    from aspicioqda.storage.backup import backup_folder_for, is_backup_file_name

    folder = backup_folder_for(path)
    if not folder.is_dir():
        return []
    return sorted(_sha(p.read_bytes()) for p in folder.iterdir() if is_backup_file_name(p.name))


def schema_state(path: Path, version: int) -> dict[str, Any]:
    """Header version and exact schema of a synthetic migrated project (test registry), opened safely."""
    from aspicioqda.storage import schema
    from aspicioqda.storage.connection import open_existing
    from aspicioqda.storage.header import read_header
    from aspicioqda.storage.locking import acquire_project_lock

    chain = _worker_module().TEST_CHAIN
    header_version = read_header(path).user_version
    with acquire_project_lock(path, retry_seconds=0) as lock:
        store = open_existing(path, lock=lock, max_user_version=chain.latest)
        try:
            with store.read() as read:
                missing, unexpected, changed = schema.compare_schema(read, chain.expected_schema(version))
                integrity = read.query("SELECT * FROM pragma_integrity_check") == [("ok",)]
        finally:
            store.close()
    return {
        "header_version": header_version,
        "schema_exact": not (missing or unexpected or changed),
        "integrity": integrity,
    }


# --- scenarios -------------------------------------------------------------------------------------------------


@dataclass
class Result:
    scenario: str
    repetition: int
    checkpoint: str
    expected: str
    observed: dict[str, Any] = field(default_factory=dict)
    termination: dict[str, Any] = field(default_factory=dict)
    recovery_authorization: str = "not_needed"
    status: str = "inconclusive"
    failures: list[str] = field(default_factory=list)
    seed: int | None = None
    #: directly_openable | recoverable_through_authorized_procedure | blocked_pending_deferred_restart |
    #: damaged_or_uncertified | refused_unsupported_synthetic_version | refused_read_only |
    #: never_published_target_free | migration_required_unchanged
    availability: str = "unclassified"

    def check(self, condition: bool, label: str) -> None:
        if not condition:
            self.failures.append(label)


def _kill_at(
    run: ScratchRun, scenario: str, project: Path, variant: str, checkpoint: str
) -> tuple[Worker, dict[str, Any]]:
    worker = Worker(scenario, project, variant, project.parent / f"worker-{uuid.uuid4().hex[:6]}.err")
    try:
        worker.send("GO")
        worker.expect(f"AT {checkpoint}")
        pre: dict[str, Any] = {"lock_refused_while_alive": lock_is_refused(project)}
        try:
            pre["journal_before_kill"] = _journal_digest(project)
        except PermissionError:  # held by the worker for relocation: it shares only reading, not delete access
            pre["journal_before_kill"] = "held_by_worker"
        pre["database_before_kill"] = _sha(project.read_bytes()) if project.exists() else None
        pre["backups_before_kill"] = published_backup_digests(project) if project.exists() else []
        termination = worker.terminate_and_verify()
    finally:
        worker.close()
    return worker, {"pre": pre, "termination": termination}


def scenario_create(run: ScratchRun, rep: int, variant: str) -> Result:
    result = Result(
        f"create_{variant}", rep, variant, "never_published" if variant == "before_publish" else "published"
    )
    folder = run.new_dir("create")
    target = folder / "proyecto.aspicio"
    worker, killed = _kill_at(run, "create", target, variant, variant)
    result.termination = killed["termination"]
    result.check(killed["pre"]["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(target, worker.pid), "stale_lock_not_taken_over")
    state = files(target)
    result.observed["files"] = state
    if variant == "before_publish":
        result.check(not state["project"], "target_published")
        result.check(state["creating_temporaries"] == 1, "temporary_not_left_as_designed")
        make_project(target)  # the target is still free: a new creation succeeds
        result.observed["recreated"] = try_open(target)
        result.check(result.observed["recreated"] == ("opened", "full_check_sound"), "recreate_failed")
    else:
        result.check(state["project"] and not state["journal"], "not_published_cleanly")
        result.observed["open"] = try_open(target)
        result.check(result.observed["open"] == ("opened", "full_check_sound"), "published_project_unsound")
    return result


INERT_FINDING: Final = "inert_journal_blocks_project"


def inert_journal_checks(result: Result, project: Path, pre: dict[str, Any]) -> None:
    """A killed writer whose journal header was never synced: SQLite reports the journal not hot. Before any
    resolution: nothing reached the project file, the journal is kept, the normal opening refuses (Stage 4.4a finding;
    resolved since Stage 4.4a-R2 only by the explicitly authorized inert-journal resolution, checked afterwards)."""
    from aspicioqda.storage import recovery
    from aspicioqda.storage.locking import acquire_project_lock

    with acquire_project_lock(project, retry_seconds=0) as lock:
        inspection = recovery.inspect_journal(project, lock=lock)
    result.observed["inspection"] = (inspection.state.value, inspection.reason)
    result.check(inspection.state is recovery.JournalState.INERT_JOURNAL, "journal_not_inert")
    result.check(_sha(project.read_bytes()) == pre["database_before_kill"], "project_file_changed_by_kill")
    result.check(_journal_digest(project) == pre["journal_before_kill"], "journal_changed")
    result.observed["open_again"] = try_open(project)
    result.check(result.observed["open_again"] == ("RECOVERY_REQUIRED", "rollback_journal_present"), "not_refused")
    result.check(files(project)["preservations"] == 0 and not files(project)["marker"], "unexpected_recovery_files")
    result.recovery_authorization = "required"
    result.observed["finding"] = INERT_FINDING


def inert_resolution_checks(
    result: Result, project: Path, pre: dict[str, Any], registry: Any = None, version: int | None = None
) -> None:
    """The explicit inert-journal resolution (controlled internal authorization) and everything after it."""
    resolved = authorized_inert_resolution(project, registry)
    result.observed["resolution"] = resolved
    result.check(
        resolved.get("outcome") == "inert_journal_set_aside" and resolved.get("marker") == "removed",
        "inert_resolution_failed",
    )
    from aspicioqda.storage import schema

    expected_version = schema.CURRENT_SCHEMA_VERSION if version is None else version  # default: the project's own
    result.check(resolved.get("committed_version") == expected_version, "wrong_committed_version")
    state = files(project)
    result.observed["files_after_resolution"] = state
    result.check(not state["journal"] and not state["marker"], "journal_or_marker_left")
    result.check(state["preservations"] == 1 and state["preservations_complete"], "preservation_missing")
    result.check(state["set_aside_journals"] == 1, "journal_not_set_aside")
    result.check(_sha(project.read_bytes()) == pre["database_before_kill"], "project_file_changed")
    result.check(set_aside_digest(project) == pre["journal_before_kill"], "set_aside_journal_changed")


def scenario_write(run: ScratchRun, rep: int, variant: str) -> Result:
    committed = variant == "after_commit"
    checkpoint = "after_commit" if committed else "before_commit"
    expected = {
        "after_commit": "committed",
        "before_commit": "blocked_inert_journal_adr004_r2",
        "spilled_before_commit": "rolled_back_after_recovery",
    }
    result = Result(f"write_{variant}", rep, checkpoint, expected[variant])
    project = run.new_dir("write") / "proyecto.aspicio"
    before = make_project(project)
    worker, killed = _kill_at(run, "write", project, variant, checkpoint)
    result.termination = killed["termination"]
    pre = killed["pre"]
    result.check(pre["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    state = files(project)
    result.observed["journal_at_checkpoint"] = pre["journal_before_kill"] is not None
    result.observed["files_after_kill"] = state
    result.observed["journal_unchanged_by_kill"] = _journal_digest(project) == pre["journal_before_kill"]
    result.check(result.observed["journal_unchanged_by_kill"], "journal_changed_by_kill")
    opened = try_open(project)
    result.observed["open_after_kill"] = opened
    if committed:
        result.check(not state["journal"], "journal_left_after_commit")
        result.check(opened == ("opened", "full_check_sound"), "committed_project_unsound")
        after = content(project)
        result.check(after["authors"] == before["authors"] + 3 and after["description_changed"], "commit_lost")
        result.check(after["quotations"] == before["quotations"], "quotation_changed")
        return result
    result.check(state["journal"], "no_journal_after_killed_writer")
    result.check(opened == ("RECOVERY_REQUIRED", "rollback_journal_present"), "normal_open_not_refused")
    if variant == "before_commit":  # a small transaction: no page spilled, journal header never synced
        result.expected = "inert_journal_set_aside_after_authorized_resolution"
        inert_journal_checks(result, project, pre)
        inert_resolution_checks(result, project, pre)
        result.observed["open_after_resolution"] = try_open(project)
        result.check(result.observed["open_after_resolution"] == ("opened", "full_check_sound"), "resolved_unsound")
        after = content(project)
        result.check(after["authors"] == before["authors"] and not after["description_changed"], "partial_tx_visible")
        result.check(after["quotations"] == before["quotations"], "quotation_changed")
        return result
    result.recovery_authorization = "required"
    recovered = authorized_recovery(project)
    result.observed["recovery"] = recovered
    result.check(recovered.get("outcome") == "recovered" and recovered.get("marker") == "removed", "recovery_failed")
    final = files(project)
    result.observed["files_after_recovery"] = final
    result.check(final["preservations"] == 1 and final["preservations_complete"], "preservation_missing")
    result.observed["open_after_recovery"] = try_open(project)
    result.check(result.observed["open_after_recovery"] == ("opened", "full_check_sound"), "recovered_unsound")
    after = content(project)
    result.check(after["authors"] == before["authors"] and not after["description_changed"], "partial_tx_visible")
    result.check(after["quotations"] == before["quotations"], "quotation_changed")
    return result


def scenario_backup(run: ScratchRun, rep: int, variant: str) -> Result:
    expected = {"before_publish": "incomplete_reported", "before_manifest": "unrecorded", "after_manifest": "recorded"}
    result = Result(f"backup_{variant}", rep, variant, expected[variant])
    project = run.new_dir("backup") / "proyecto.aspicio"
    before = make_project(project)
    worker, killed = _kill_at(run, "backup", project, variant, variant)
    result.termination = killed["termination"]
    result.check(killed["pre"]["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    inventory = backups(project)
    result.observed["backups"] = inventory
    result.observed["open"] = try_open(project)
    result.check(result.observed["open"] == ("opened", "full_check_sound"), "project_affected")
    result.check(content(project) == before, "project_content_changed")
    digests_now = published_backup_digests(project)
    result.check(digests_now == killed["pre"]["backups_before_kill"], "published_backup_changed")
    if variant == "before_publish":
        result.check(inventory["statuses"] == [] and inventory["incomplete_bytes"], "partial_not_reported")
    elif variant == "before_manifest":
        result.check(inventory["statuses"] == ["unrecorded"], "unrecorded_backup_not_reported")
    else:
        result.check(inventory["statuses"] == ["recorded"] and inventory["purposes"] == ["manual"], "not_recorded")
    return result


def scenario_migrate(run: ScratchRun, rep: int, variant: str) -> Result:
    chain = _worker_module()  # the synthetic chain: its versions are relative to production's newest version
    first = chain.FAULT_VERSION_A  # the version step one reaches (2 while production has no migration)
    checkpoint = "between_steps" if variant == "between_steps" else "step_two_before_commit"
    expected = (
        f"committed_version_{first}"
        if variant == "between_steps"
        else f"version_{first}_kept_set_aside_after_resolution"
    )
    result = Result(f"migrate_{variant}", rep, checkpoint, expected)
    project = run.new_dir("migrate") / "proyecto.aspicio"
    before = make_project(project)
    worker, killed = _kill_at(run, "migrate", project, variant, checkpoint)
    result.termination = killed["termination"]
    result.check(killed["pre"]["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    state = files(project)
    result.observed["files_after_kill"] = state
    opened = try_open(project)
    result.observed["open_after_kill"] = opened
    if variant == "between_steps":
        result.check(not state["journal"], "journal_after_committed_step")
        result.check(opened == ("FUTURE_SCHEMA_VERSION", "-"), "normal_open_not_refused")
    else:
        from aspicioqda.storage.header import read_header

        result.check(state["journal"], "no_journal_in_interrupted_step")
        result.check(opened == ("RECOVERY_REQUIRED", "rollback_journal_present"), "normal_open_not_refused")
        inert_journal_checks(result, project, killed["pre"])
        # Step 1 committed and stays: the header (no page of step 2 reached the file) says the first version.
        result.observed["header_version"] = read_header(project).user_version
        result.check(result.observed["header_version"] == first, "step_one_not_kept")
        inert_resolution_checks(result, project, killed["pre"], chain.TEST_CHAIN, version=first)
        result.observed["open_after_resolution"] = try_open(project)
        result.check(result.observed["open_after_resolution"] == ("FUTURE_SCHEMA_VERSION", "-"), "implicit_migration")
    schema_now = schema_state(project, first)
    result.observed["schema"] = schema_now
    result.check(
        schema_now == {"header_version": first, "schema_exact": True, "integrity": True}, f"not_at_version_{first}"
    )
    result.check(
        content(project, max_user_version=chain.FAULT_VERSION_B)["quotations"] == before["quotations"],
        "quotation_changed",
    )
    inventory = backups(project)
    result.observed["backups"] = inventory
    result.check(inventory["statuses"] == ["recorded"] and inventory["purposes"] == ["migration"], "backup_missing")
    return result


# --- the production migration (1 -> 2 -> 3 / 2 -> 3) -------------------------------------------------------------

_V1_STATE: Final = {
    "header_version": 1,
    "schema_v1_exact": True,
    "schema_v2_exact": False,
    "schema_v3_exact": False,
    "v2_tables": 0,
    "v3_tables": 0,
    "integrity": True,
}
_V2_STATE: Final = {
    "header_version": 2,
    "schema_v1_exact": False,
    "schema_v2_exact": True,
    "schema_v3_exact": False,
    "v2_tables": 4,
    "v3_tables": 0,
    "integrity": True,
}
_V3_STATE: Final = {
    "header_version": 3,
    "schema_v1_exact": False,
    "schema_v2_exact": False,
    "schema_v3_exact": True,
    "v2_tables": 4,
    "v3_tables": 2,
    "integrity": True,
}


def migration_state(path: Path) -> dict[str, Any]:
    """The committed schema state of a project without a journal, read safely: header version, whether the schema is
    exactly v1, v2 or v3, how many of the v2 and v3 tables exist, and ``integrity_check``."""
    from aspicioqda.storage import schema
    from aspicioqda.storage.connection import open_existing
    from aspicioqda.storage.header import read_header
    from aspicioqda.storage.locking import acquire_project_lock

    header_version = read_header(path).user_version
    v2_names = ("document_group", "document_group_member", "attribute", "document_attribute_value")
    v3_names = ("memo", "memo_link")
    with acquire_project_lock(path, retry_seconds=0) as lock:
        store = open_existing(path, lock=lock, max_user_version=schema.CURRENT_SCHEMA_VERSION)
        try:
            with store.read() as read:
                v1 = schema.compare_schema(read, schema.expected_schema(1))
                v2 = schema.compare_schema(read, schema.expected_schema(2))
                v3 = schema.compare_schema(read, schema.expected_schema(3))
                v2_present = read.query(
                    "SELECT count(*) FROM sqlite_schema WHERE type = 'table' AND name IN (?, ?, ?, ?)", v2_names
                )[0][0]
                v3_present = read.query(
                    "SELECT count(*) FROM sqlite_schema WHERE type = 'table' AND name IN (?, ?)", v3_names
                )[0][0]
                ok = read.query("SELECT * FROM pragma_integrity_check") == [("ok",)]
        finally:
            store.close()
    return {
        "header_version": header_version,
        "schema_v1_exact": not any(v1),
        "schema_v2_exact": not any(v2),
        "schema_v3_exact": not any(v3),
        "v2_tables": v2_present,
        "v3_tables": v3_present,
        "integrity": ok,
    }


def rerun_migration(path: Path) -> dict[str, Any]:
    """Run the production migration again on the project (storage level, own lock); content-free result."""
    from aspicioqda.storage.locking import acquire_project_lock
    from aspicioqda.storage.migrations import migrate_project

    with acquire_project_lock(path, retry_seconds=0) as lock:
        done = migrate_project(path, lock=lock)
    return {"from": done.from_version, "to": done.to_version, "steps": len(done.steps)}


PROD_EXPECTED: Final = {
    "before_commit": "v1_unchanged_recoverable_then_migrates",
    "after_commit": "v3_committed_opens_no_replay",
    "after_migration": "v3_committed_opens_no_replay",
    "failed_step": "refused_rolled_back_v1_unchanged",
    "backup_failed": "refused_v1_unchanged",
    "invalid_source": "refused_v1_unchanged",
    "uncertain_commit": "reported_uncertain_actually_v3",
}


def scenario_migrate_production(run: ScratchRun, rep: int, variant: str) -> Result:
    import sqlite3

    killed = variant in {"before_commit", "after_commit", "after_migration"}
    result = Result(f"migrate_production_{variant}", rep, variant if killed else "none", PROD_EXPECTED[variant])
    project = run.new_dir("migprod") / "proyecto.aspicio"
    before = make_project(project, version=1)
    if variant == "invalid_source":
        conn = sqlite3.connect(project, autocommit=True)
        try:
            conn.execute("UPDATE source_revision SET original_sha256 = ?", ("0" * 64,))
        finally:
            conn.close()
    if variant == "backup_failed":
        (project.parent / f"{project.name}.backups").write_bytes(b"not a folder")
    source_digest = _sha(project.read_bytes())
    pre: dict[str, Any] = {}
    if killed:
        worker, killed_at = _kill_at(run, "migrate_production", project, variant, variant)
        result.termination = killed_at["termination"]
        pre = killed_at["pre"]
        result.check(pre["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
        result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    else:
        worker = Worker("migrate_production", project, variant, project.parent / "worker.err")
        try:
            worker.send("GO")
            outcome = worker.finish_normally()
            result.termination = {"method": "normal_exit"}
        finally:
            worker.close()
        result.observed["worker_outcome"] = outcome
    state = files(project)
    result.observed["files_after"] = state
    result.observed["open_after_kill"] = result.observed["open"] = opened = try_open(project)
    if variant == "before_commit":
        # Not every interruption before COMMIT leaves a hot journal: record what is there and decide from it.
        result.observed["journal_present"] = state["journal"]
        if state["journal"]:
            result.check(opened == ("RECOVERY_REQUIRED", "rollback_journal_present"), "normal_open_not_refused")
            inert_journal_checks(result, project, pre)
            inert_resolution_checks(result, project, pre, None, version=1)
            result.observed["open_after_resolution"] = try_open(project)
            result.check(result.observed["open_after_resolution"] == ("MIGRATION_REQUIRED", "-"), "implicit_migration")
        else:
            result.check(opened == ("MIGRATION_REQUIRED", "-"), "normal_open_not_refused")
    if variant in {"failed_step", "backup_failed", "invalid_source"}:
        result.check(not state["journal"] and not state["marker"], "journal_or_marker_left")
        result.check(opened == ("MIGRATION_REQUIRED", "-"), "open_not_migration_required")
    if variant in {"before_commit", "failed_step", "backup_failed", "invalid_source"}:
        result.observed["state"] = now = migration_state(project)
        result.check(now == _V1_STATE, "not_the_v1_project")  # no partially committed v2/v3 table, ever
        if variant != "before_commit":  # no process was killed: the file is exactly the source, byte for byte
            result.check(_sha(project.read_bytes()) == source_digest, "project_file_changed")
        result.check(content(project, max_user_version=1)["quotations"] == before["quotations"], "quotation_changed")
    if variant == "failed_step":
        result.check(result.observed["worker_outcome"] == "migration_failed:IO_FAILURE", "failure_not_reported")
    if variant == "backup_failed":
        result.check(result.observed["worker_outcome"].startswith("migration_failed:"), "failure_not_reported")
    if variant == "invalid_source":
        result.check(
            result.observed["worker_outcome"] == "migration_failed:MIGRATION_PRECONDITION_FAILED",
            "failure_not_reported",
        )
    if variant in {"failed_step", "invalid_source", "before_commit"}:
        inventory = backups(project)  # the mandatory backup is taken first and kept, even when the migration is not
        result.observed["backups"] = inventory
        result.check(inventory["statuses"] == ["recorded"] and inventory["purposes"] == ["migration"], "backup_missing")
    if variant == "before_commit":
        again = rerun_migration(project)  # the interrupted migration can simply be run again
        result.observed["rerun"] = again
        result.check(again == {"from": 1, "to": 3, "steps": 2}, "rerun_failed")
        result.check(migration_state(project) == _V3_STATE, "rerun_not_v3")
        result.check(content(project, max_user_version=3)["quotations"] == before["quotations"], "quotation_changed")
    if variant in {"after_commit", "after_migration", "uncertain_commit"}:
        result.check(not state["journal"] and not state["marker"], "journal_or_marker_after_commit")
        result.check(opened == ("opened", "full_check_sound"), "committed_project_not_openable")
        result.observed["state"] = now = migration_state(project)
        result.check(now == _V3_STATE, "not_the_v3_project")
        result.check(content(project, max_user_version=3)["quotations"] == before["quotations"], "quotation_changed")
        inventory = backups(project)
        result.observed["backups"] = inventory
        result.check(inventory["statuses"] == ["recorded"] and inventory["purposes"] == ["migration"], "backup_missing")
        digest = _sha(project.read_bytes())
        again = rerun_migration(project)  # nothing replays the migration: it is a no-op now
        result.observed["rerun"] = again
        result.check(again == {"from": 3, "to": 3, "steps": 0}, "migration_replayed")
        result.check(_sha(project.read_bytes()) == digest and backups(project) == inventory, "no_op_changed_files")
        if variant == "uncertain_commit":
            result.check(
                result.observed["worker_outcome"] == "migration_uncertain:COMMIT_OUTCOME_UNKNOWN",
                "uncertain_not_reported",
            )
    return result


def scenario_recover(run: ScratchRun, rep: int, variant: str) -> Result:
    expected = {
        "after_preservation": "journal_kept_recoverable_again",
        "after_marker": "blocked_restart_deferred",
        "after_rollback": "blocked_until_verified_finalization",
        "before_finalize": "blocked_until_verified_finalization",
    }
    result = Result(f"recover_{variant}", rep, variant, expected[variant])
    project = run.new_dir("recover") / "proyecto.aspicio"
    before = make_project(project)
    # A real killed writer first: its hot journal is the recovery fixture.
    writer, first = _kill_at(run, "write", project, "spilled_before_commit", "before_commit")
    result.termination = {"writer": first["termination"]}
    result.check(lock_taken_over(project, writer.pid), "stale_lock_not_taken_over")
    worker, killed = _kill_at(run, "recover", project, variant, variant)
    result.termination["recovery"] = killed["termination"]
    result.recovery_authorization = "required"
    result.check(killed["pre"]["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    state = files(project)
    result.observed["files_after_kill"] = state
    result.check(state["preservations"] == 1 and state["preservations_complete"], "preservation_not_kept")
    opened = try_open(project)
    result.observed["open_after_kill"] = opened
    if variant == "after_preservation":
        result.check(state["journal"] and not state["marker"], "unexpected_files")
        result.check(_journal_digest(project) == first["pre"]["journal_before_kill"], "journal_changed")
        result.check(opened == ("RECOVERY_REQUIRED", "rollback_journal_present"), "normal_open_not_refused")
        recovered = authorized_recovery(project)
        result.observed["recovery"] = recovered
        result.check(recovered.get("outcome") == "recovered", "fresh_recovery_failed")
        result.check(files(project)["preservations"] == 2, "earlier_preservation_lost")
    elif variant == "after_marker":
        result.check(state["journal"] and state["marker"], "unexpected_files")
        result.check(opened == ("RECOVERY_REQUIRED", "recovery_pending"), "marker_not_blocking")
        result.observed["verification"] = pending_finalization(project)
        result.check(
            result.observed["verification"] == {"verification": "refused", "reason": "journal_present"}, "unblocked"
        )
        result.observed["open_again"] = try_open(project)
        result.check(result.observed["open_again"] == ("RECOVERY_REQUIRED", "recovery_pending"), "marker_not_blocking")
        result.check(files(project)["marker"] and files(project)["journal"], "state_changed")
        return result
    else:
        result.check(not state["journal"] and state["marker"], "unexpected_files")
        result.check(opened == ("RECOVERY_REQUIRED", "recovery_pending"), "marker_not_blocking")
        finalized = pending_finalization(project)
        result.observed["finalization"] = finalized
        result.check(finalized.get("finalized") is True, "verified_finalization_failed")
        result.check(files(project)["preservations"] == 1, "preservation_lost")
    result.observed["open_final"] = try_open(project)
    result.check(result.observed["open_final"] == ("opened", "full_check_sound"), "final_open_failed")
    after = content(project)
    result.check(after["authors"] == before["authors"] and not after["description_changed"], "partial_tx_visible")
    result.check(after["quotations"] == before["quotations"], "quotation_changed")
    return result


def scenario_resolve(run: ScratchRun, rep: int, variant: str) -> Result:
    expected = {
        "after_preservation": "journal_in_place_resolvable_again",
        "after_marker": "blocked_journal_in_place_restart_deferred",
        "after_move": "blocked_until_verified_finalization",
        "before_finalize": "blocked_until_verified_finalization",
    }
    result = Result(f"resolve_{variant}", rep, variant, expected[variant])
    project = run.new_dir("resolve") / "proyecto.aspicio"
    before = make_project(project)
    # A real killed small writer first: its inert journal is the fixture.
    writer, first = _kill_at(run, "write", project, "before_commit", "before_commit")
    result.termination = {"writer": first["termination"]}
    result.check(lock_taken_over(project, writer.pid), "stale_lock_not_taken_over")
    worker, killed = _kill_at(run, "resolve", project, variant, variant)
    result.termination["resolution"] = killed["termination"]
    result.recovery_authorization = "required"
    result.check(killed["pre"]["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    state = files(project)
    result.observed["files_after_kill"] = state
    result.check(state["preservations"] == 1 and state["preservations_complete"], "preservation_not_kept")
    result.check(_sha(project.read_bytes()) == first["pre"]["database_before_kill"], "project_file_changed")
    opened = try_open(project)
    result.observed["open_after_kill"] = opened
    if variant in {"after_preservation", "after_marker"}:
        result.check(state["journal"] and state["set_aside_journals"] == 0, "journal_moved_too_early")
        result.check(_journal_digest(project) == first["pre"]["journal_before_kill"], "journal_changed")
    if variant == "after_preservation":
        result.check(not state["marker"], "unexpected_marker")
        result.check(opened == ("RECOVERY_REQUIRED", "rollback_journal_present"), "normal_open_not_refused")
        resolved = authorized_inert_resolution(project)  # a fresh, separately authorized resolution
        result.observed["resolution"] = resolved
        result.check(resolved.get("outcome") == "inert_journal_set_aside", "fresh_resolution_failed")
        result.check(files(project)["preservations"] == 2, "earlier_preservation_lost")
    elif variant == "after_marker":
        result.check(state["marker"], "marker_missing")
        result.check(opened == ("RECOVERY_REQUIRED", "recovery_pending"), "marker_not_blocking")
        result.observed["verification"] = pending_finalization(project)
        result.check(
            result.observed["verification"] == {"verification": "refused", "reason": "journal_present"}, "unblocked"
        )
        result.check(try_open(project) == ("RECOVERY_REQUIRED", "recovery_pending"), "marker_not_blocking")
        return result
    else:
        result.check(not state["journal"] and state["marker"] and state["set_aside_journals"] == 1, "unexpected_files")
        result.check(set_aside_digest(project) == first["pre"]["journal_before_kill"], "set_aside_journal_changed")
        result.check(opened == ("RECOVERY_REQUIRED", "recovery_pending"), "marker_not_blocking")
        finalized = pending_finalization(project)
        result.observed["finalization"] = finalized
        result.check(
            finalized.get("finalized") is True and finalized.get("marker_kind") == "inert_resolution_pending",
            "verified_finalization_failed",
        )
    result.observed["open_final"] = try_open(project)
    result.check(result.observed["open_final"] == ("opened", "full_check_sound"), "final_open_failed")
    after = content(project)
    result.check(after["authors"] == before["authors"] and not after["description_changed"], "partial_tx_visible")
    result.check(after["quotations"] == before["quotations"], "quotation_changed")
    return result


def run_seed(name: str, rep: int) -> int:
    """A reproducible per-run seed from the campaign's base seed, the scenario and the repetition."""
    digest = hashlib.sha256(f"{BASE_SEED[0]}:{name}:{rep}".encode("ascii")).digest()
    return int.from_bytes(digest[:4], "big")


def tx_state(path: Path, txid: str, rows: int) -> str:
    """``old`` (none of the transaction), ``new`` (all of it) or ``mixed`` (never acceptable)."""
    from aspicioqda.storage import schema
    from aspicioqda.storage.connection import open_existing
    from aspicioqda.storage.locking import acquire_project_lock

    prefix = f"tx {txid} "
    with acquire_project_lock(path, retry_seconds=0) as lock:
        store = open_existing(path, lock=lock, max_user_version=schema.CURRENT_SCHEMA_VERSION)
        try:
            with store.read() as read:
                count = read.query(
                    "SELECT count(*) FROM author WHERE substr(display_name, 1, ?) = ?", (len(prefix), prefix)
                )[0][0]
                description = read.query("SELECT description FROM project_info")[0][0]
        finally:
            store.close()
    if count == 0 and description != f"tx {txid}":
        return "old"
    if count == rows and description == f"tx {txid}":
        return "new"
    return "mixed"


def scenario_commit_window(run: ScratchRun, rep: int, variant: str) -> Result:
    """Kill requested during COMMIT, at a seeded delay after the worker resumed from its pause right before COMMIT.

    What happened is classified from the files, not assumed from the delay: no journal -> the commit point (journal
    deletion) was passed; journal plus changed project file or journal since the pause -> interrupted inside COMMIT
    (confirmed); journal with both unchanged -> killed before COMMIT changed any file (not confirmed inside).
    """
    name = f"commit_window_{variant}"
    seed = run_seed(name, rep)
    delay_ms = round(random.Random(seed).uniform(0.0, COMMIT_DELAY_MAX_MS[variant]), 3)
    result = Result(name, rep, "commit_requested", "all_or_nothing", seed=seed)
    project = run.new_dir("commit") / "proyecto.aspicio"
    before = make_project(project)
    worker = Worker("commit_window", project, variant, project.parent / "worker.err")
    try:
        worker.send("GO")
        _tx, txid, rows_text = worker.expect("TX ").split()
        rows = int(rows_text)
        worker.expect("AT before_commit")
        result.check(lock_is_refused(project), "lock_not_held_by_worker")
        database_at_pause = _sha(project.read_bytes())
        journal_at_pause = _journal_digest(project)
        worker.send("CONTINUE")
        time.sleep(delay_ms / 1000)
        result.termination = worker.terminate_and_verify()
        returned_lines = [line for line in worker.remaining_lines() if line.startswith("COMMIT_RETURNED")]
        returned = bool(returned_lines)
    finally:
        worker.close()
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    journal = _journal_digest(project)
    database_changed = _sha(project.read_bytes()) != database_at_pause
    if journal is None:
        window = "commit_point_passed"
    elif database_changed or journal != journal_at_pause:
        window = "interrupted_inside_commit_confirmed"
    else:
        window = "killed_before_commit_changed_a_file"
    result.observed["commit"] = {
        "delay_ms": delay_ms,
        "rows": rows,
        "commit_returned_before_kill": returned,
        "commit_ms": float(returned_lines[0].split()[1]) if returned_lines else None,
        "window": window,
        "journal_at_pause": journal_at_pause is not None,
    }
    expected = "new" if journal is None else "old"
    result.expected = f"all_or_nothing:{expected}"
    opened = try_open(project)
    result.observed["open_after_kill"] = opened
    if journal is None:
        result.check(opened == ("opened", "full_check_sound"), "committed_project_unsound")
    else:
        result.check(opened == ("RECOVERY_REQUIRED", "rollback_journal_present"), "normal_open_not_refused")
        result.recovery_authorization = "required"
        from aspicioqda.storage import recovery
        from aspicioqda.storage.locking import acquire_project_lock

        with acquire_project_lock(project, retry_seconds=0) as lock:
            state = recovery.inspect_journal(project, lock=lock).state
        result.observed["inspection"] = state.value
        if state is recovery.JournalState.HOT:
            result.observed["recovery"] = authorized_recovery(project)
            result.check(result.observed["recovery"].get("outcome") == "recovered", "recovery_failed")
        elif state is recovery.JournalState.INERT_JOURNAL:
            result.observed["resolution"] = authorized_inert_resolution(project)
            result.check(result.observed["resolution"].get("outcome") == "inert_journal_set_aside", "resolution_failed")
        else:
            result.failures.append(f"unexpected_journal_state:{state.value}")
            return result
        result.observed["open_final"] = try_open(project)
        result.check(result.observed["open_final"] == ("opened", "full_check_sound"), "final_open_failed")
    observed = tx_state(project, txid, rows)
    result.observed["transaction"] = observed
    result.check(observed != "mixed", "partial_transaction_visible")
    result.check(observed == expected, f"expected_{expected}_observed_{observed}")
    result.check(content(project)["quotations"] == before["quotations"], "quotation_changed")
    return result


def scenario_lock_only(run: ScratchRun, rep: int, variant: str) -> Result:
    """A session holding only the project lock is killed: the lock must be refused while it lives, then taken over."""
    result = Result("lock_held_only", rep, "lock_held", "stale_lock_taken_over")
    project = run.new_dir("lock") / "proyecto.aspicio"
    before = make_project(project)
    worker, killed = _kill_at(run, "lock_only", project, "-", "lock_held")
    result.termination = killed["termination"]
    result.check(killed["pre"]["lock_refused_while_alive"] is True, "lock_not_held_by_worker")
    result.check(lock_taken_over(project, worker.pid), "stale_lock_not_taken_over")
    result.observed["open"] = try_open(project)
    result.check(result.observed["open"] == ("opened", "full_check_sound"), "project_affected")
    result.check(content(project) == before, "project_content_changed")
    return result


def scenario_disk_full(run: ScratchRun, rep: int, variant: str) -> Result:
    result = Result("disk_full_in_transaction", rep, "none", "refused_and_rolled_back")
    project = run.new_dir("diskfull") / "proyecto.aspicio"
    before = make_project(project)
    worker = Worker("disk_full", project, "-", project.parent / "worker.err")
    try:
        worker.send("GO")
        outcome = worker.finish_normally()
        result.termination = {"method": "normal_exit"}
    finally:
        worker.close()
    result.observed["worker_outcome"] = outcome
    result.check(outcome == "DISK_FULL", "disk_full_not_reported")
    result.observed["files"] = files(project)
    result.check(not result.observed["files"]["journal"], "journal_left")
    result.observed["open"] = try_open(project)
    result.check(result.observed["open"] == ("opened", "full_check_sound"), "project_affected")
    result.check(content(project) == before, "partial_tx_visible")
    return result


def scenario_read_only(run: ScratchRun, rep: int, variant: str) -> Result:
    result = Result("read_only_project_file", rep, "none", "refused_unchanged")
    project = run.new_dir("readonly") / "proyecto.aspicio"
    make_project(project)
    digest = _sha(project.read_bytes())
    os.chmod(project, stat.S_IREAD)
    try:
        result.observed["open"] = try_open(project)
    finally:
        os.chmod(project, stat.S_IREAD | stat.S_IWRITE)
    result.termination = {"method": "none"}
    result.check(result.observed["open"][0] == "READ_ONLY", "read_only_not_refused")
    result.check(_sha(project.read_bytes()) == digest, "file_changed")
    return result


SCENARIOS: Final[dict[str, tuple[Callable[[ScratchRun, int, str], Result], str, bool]]] = {
    # name: (function, variant, terminates a worker)
    "create_before_publish": (scenario_create, "before_publish", True),
    "create_after_publish": (scenario_create, "after_publish", True),
    "write_before_commit": (scenario_write, "before_commit", True),
    "write_spilled_before_commit": (scenario_write, "spilled_before_commit", True),
    "write_after_commit": (scenario_write, "after_commit", True),
    "backup_before_publish": (scenario_backup, "before_publish", True),
    "backup_before_manifest": (scenario_backup, "before_manifest", True),
    "backup_after_manifest": (scenario_backup, "after_manifest", True),
    "migrate_between_steps": (scenario_migrate, "between_steps", True),
    "migrate_step_two_before_commit": (scenario_migrate, "step_two_before_commit", True),
    "migrate_production_before_commit": (scenario_migrate_production, "before_commit", True),
    "migrate_production_after_commit": (scenario_migrate_production, "after_commit", True),
    "migrate_production_after_migration": (scenario_migrate_production, "after_migration", True),
    "migrate_production_failed_step": (scenario_migrate_production, "failed_step", False),
    "migrate_production_backup_failed": (scenario_migrate_production, "backup_failed", False),
    "migrate_production_invalid_source": (scenario_migrate_production, "invalid_source", False),
    "migrate_production_uncertain_commit": (scenario_migrate_production, "uncertain_commit", False),
    "recover_after_preservation": (scenario_recover, "after_preservation", True),
    "recover_after_marker": (scenario_recover, "after_marker", True),
    "recover_after_rollback": (scenario_recover, "after_rollback", True),
    "recover_before_finalize": (scenario_recover, "before_finalize", True),
    "resolve_after_preservation": (scenario_resolve, "after_preservation", True),
    "resolve_after_marker": (scenario_resolve, "after_marker", True),
    "resolve_after_move": (scenario_resolve, "after_move", True),
    "resolve_before_finalize": (scenario_resolve, "before_finalize", True),
    "commit_window_large": (scenario_commit_window, "large", True),
    "commit_window_small": (scenario_commit_window, "small", True),
    "lock_held_only": (scenario_lock_only, "-", True),
    "disk_full_in_transaction": (scenario_disk_full, "-", False),
    "read_only_project_file": (scenario_read_only, "-", False),
}


def kills_per_run(name: str) -> int:
    """Verified job terminations one run of ``name`` performs (recovery and resolution kill a writer first)."""
    if not SCENARIOS[name][2]:
        return 0
    return 2 if name.startswith(("recover_", "resolve_")) else 1


#: Named plans: runs per scenario, in priority order (a capped campaign drops the end of the list first).
PLANS: Final[dict[str, dict[str, int]]] = {
    "pilot": {name: 1 for name in SCENARIOS},
    "campaign": {
        "commit_window_large": 21,
        "commit_window_small": 16,
        "write_before_commit": 10,
        "write_spilled_before_commit": 10,
        "write_after_commit": 8,
        "create_before_publish": 6,
        "create_after_publish": 6,
        "backup_before_publish": 5,
        "backup_before_manifest": 5,
        "backup_after_manifest": 5,
        # The synthetic two-step chain is now backed by the real 1 -> 2 migration below (the 200-termination budget is
        # shared): 4 + 4 + 3 runs instead of 6 + 6.
        "migrate_between_steps": 4,
        "migrate_step_two_before_commit": 4,
        "migrate_production_before_commit": 1,
        "migrate_production_after_commit": 1,
        "migrate_production_after_migration": 1,
        "migrate_production_failed_step": 2,
        "migrate_production_backup_failed": 2,
        "migrate_production_invalid_source": 2,
        "migrate_production_uncertain_commit": 2,
        "recover_after_preservation": 4,
        "recover_after_marker": 4,
        "recover_after_rollback": 4,
        "recover_before_finalize": 4,
        "resolve_after_preservation": 3,
        "resolve_after_marker": 3,
        "resolve_after_move": 3,
        "resolve_before_finalize": 3,
        "lock_held_only": 6,
        "disk_full_in_transaction": 3,
        "read_only_project_file": 3,
    },
}


def plan_terminations(plan: dict[str, int]) -> int:
    return sum(kills_per_run(name) * runs for name, runs in plan.items())


def classify_availability(result: Result) -> str:
    """Availability after the termination, kept apart from integrity: a safe refusal is not a successful recovery."""
    o = result.observed
    if not o:
        return "unclassified_no_observation"
    if result.scenario == "create_before_publish":
        return "never_published_target_free"
    first = o.get("open_after_kill") or o.get("open")
    if first is not None and next(iter(first)) == "MIGRATION_REQUIRED":
        return "migration_required_unchanged"  # a v1 project, untouched: the explicit migration is available
    if first is not None and tuple(first) == ("opened", "full_check_sound"):
        return "directly_openable"
    if first is not None and next(iter(first)) == "READ_ONLY":
        return "refused_read_only"
    recovered = (
        o.get("recovery", {}).get("outcome") == "recovered"
        or o.get("resolution", {}).get("outcome") == "inert_journal_set_aside"
        or o.get("finalization", {}).get("finalized") is True
    )
    final = o.get("open_final") or o.get("open_after_resolution") or o.get("open_after_recovery")
    if first is not None and next(iter(first)) == "FUTURE_SCHEMA_VERSION":
        return "refused_unsupported_synthetic_version"
    if recovered and final is not None and next(iter(final)) in {"FUTURE_SCHEMA_VERSION", "MIGRATION_REQUIRED"}:
        return "recoverable_through_authorized_procedure"
    if recovered and final is not None and tuple(final) == ("opened", "full_check_sound"):
        return "recoverable_through_authorized_procedure"
    if result.scenario.endswith("_after_marker"):
        return "blocked_pending_deferred_restart"
    return "damaged_or_uncertified"


def antivirus_status() -> dict[str, Any]:
    """Read-only query of Microsoft Defender's status (nothing is changed). ``unknown`` when it cannot be read."""
    command = (
        "Get-MpComputerStatus | Select-Object AMServiceEnabled,AntivirusEnabled,RealTimeProtectionEnabled,"
        "AMRunningMode | ConvertTo-Json -Compress"
    )
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        data = json.loads(completed.stdout) if completed.returncode == 0 and completed.stdout.strip() else None
    except OSError, ValueError, subprocess.TimeoutExpired:
        data = None
    if not isinstance(data, dict):
        return {"real_time_protection": "unknown", "source": "Get-MpComputerStatus"}
    active = data.get("RealTimeProtectionEnabled") is True and data.get("AntivirusEnabled") is True
    return {
        "real_time_protection": "confirmed_active" if active else "inactive_or_passive",
        "antivirus_enabled": data.get("AntivirusEnabled"),
        "real_time_protection_enabled": data.get("RealTimeProtectionEnabled"),
        "am_service_enabled": data.get("AMServiceEnabled"),
        "running_mode": data.get("AMRunningMode"),
        "source": "Get-MpComputerStatus (read only; third-party products not detected)",
    }


# --- entry point -----------------------------------------------------------------------------------------------


def runtime_identity() -> dict[str, Any]:
    from aspicioqda.storage import connection

    runtime = connection.loaded_sqlite_runtime()
    return {
        "python": sys.version.split()[0],
        "sqlite_version": runtime.version,
        "sqlite_source_id": runtime.source_id,
        "compile_options_sha256": runtime.compile_options_sha256,
        "recovery_runtime_validated": connection.recovery_runtime_validated(),
    }


def require_runtime() -> dict[str, Any]:
    if sys.platform != "win32":
        raise HarnessError("windows_only")
    if not sys.flags.isolated:
        raise HarnessError("not_isolated")
    if Path(sys.prefix).resolve() != (REPO / ".venv").resolve():
        raise HarnessError("not_the_repository_venv")
    if sys.version_info[:2] != (3, 15):
        raise HarnessError("not_python_3_15")
    identity = runtime_identity()
    if not identity["recovery_runtime_validated"]:
        raise HarnessError("sqlite_runtime_unvalidated")
    return identity


def run(
    parent: Path, plan: dict[str, int], keep: bool, *, seed: int = 0, max_terminations: int = MAX_TERMINATIONS
) -> dict[str, Any]:
    identity = require_runtime()
    if not 1 <= max_terminations <= MAX_TERMINATIONS or any(not 1 <= n <= MAX_PLAN_RUNS for n in plan.values()):
        raise HarnessError("plan_out_of_bounds")
    BASE_SEED[0] = seed
    antivirus = antivirus_status()
    scratch = ScratchRun.create(parent)
    started = time.monotonic()
    results: list[Result] = []
    left_behind = 0
    skipped: dict[str, int] = {}
    stop = ""
    for name, runs in plan.items():
        function, variant, _kills = SCENARIOS[name]
        for rep in range(1, runs + 1):
            if time.monotonic() - started > RUN_TIMEOUT_S:
                stop = "run_time_limit"
            elif TERMINATIONS[0] + kills_per_run(name) > max_terminations:
                stop = "termination_cap"
            if stop:
                skipped[name] = skipped.get(name, 0) + runs - rep + 1
                break
            before = set(scratch.root.iterdir())
            try:
                result = function(scratch, rep, variant)
                result.status = "pass" if not result.failures else "fail"
            except HarnessError as exc:
                result = Result(name, rep, variant, "-", status="inconclusive", failures=[str(exc)])
            except Exception as exc:
                code = getattr(getattr(exc, "code", None), "value", "")
                reason = getattr(exc, "detail", {}).get("reason", "") if hasattr(exc, "detail") else ""
                label = f"exception:{type(exc).__name__}:{code}:{reason}"  # codes only: content-free
                result = Result(name, rep, variant, "-", status="fail", failures=[label])
            result.scenario = name
            if result.seed is None:
                result.seed = run_seed(name, rep)
            result.availability = classify_availability(result)
            if scratch.total_bytes() > MAX_SCRATCH_BYTES:
                stop = "scratch_size_limit"
            if not keep:
                for created in set(scratch.root.iterdir()) - before:
                    left_behind += 0 if scratch.remove(created) else 1
            results.append(result)
            print(f"{result.status:12} {name} #{rep} {','.join(result.failures)}", flush=True)
            if stop:
                break
        if stop and stop != "termination_cap":
            break
    if not keep and not left_behind:
        scratch.verify_owned()
        os.remove(scratch.root / RUN_MARKER)
        os.rmdir(scratch.root)
    statuses = ("pass", "fail", "inconclusive")
    counts = {st: sum(1 for r in results if r.status == st) for st in statuses}
    per_scenario = {
        name: {st: sum(1 for r in results if r.scenario == name and r.status == st) for st in statuses}
        for name in dict.fromkeys(r.scenario for r in results)
    }
    availability: dict[str, int] = {}
    for r in results:
        availability[r.availability] = availability.get(r.availability, 0) + 1
    windows: dict[str, int] = {}
    for r in results:
        if "commit" in r.observed:
            key = r.observed["commit"]["window"]
            windows[key] = windows.get(key, 0) + 1
    environment = sorted(
        {f for r in results for f in r.failures if "PermissionError" in f or "OSError" in f or "sharing" in f}
    )
    return {
        "harness": "Stage 4.4b",
        "runtime": identity,
        "antivirus": antivirus,
        "seed": seed,
        "plan": plan,
        "limits": {
            "max_terminations": max_terminations,
            "run_timeout_s": RUN_TIMEOUT_S,
            "worker_timeout_s": WORKER_TIMEOUT_S,
            "process_memory_mib": PROCESS_MEMORY_LIMIT // 1024**2,
            "job_memory_mib": JOB_MEMORY_LIMIT // 1024**2,
            "active_processes": ACTIVE_PROCESS_LIMIT,
            "scratch_mib": MAX_SCRATCH_BYTES // 1024**2,
            "commit_delay_max_ms": COMMIT_DELAY_MAX_MS,
        },
        "resources": {
            "elapsed_s": round(time.monotonic() - started, 1),
            "peak_scratch_mib": round(scratch.peak_bytes / 1024**2, 1),
            "peak_job_memory_mib": round(PEAK_JOB_MEMORY[0] / 1024**2, 1),
            "terminated_workers": TERMINATIONS[0],
            "left_behind_folders": left_behind,
        },
        "stopped": stop or None,
        "skipped_runs": skipped,
        "counts": counts,
        "per_scenario": per_scenario,
        "availability": availability,
        "commit_window": windows,
        "environment_errors": environment,
        "findings": {
            INERT_FINDING: {
                "occurrences": sum(1 for r in results if r.observed.get("finding") == INERT_FINDING),
                "resolved_by_authorized_resolution": sum(
                    1
                    for r in results
                    if r.observed.get("finding") == INERT_FINDING
                    and r.observed.get("resolution", {}).get("outcome") == "inert_journal_set_aside"
                ),
                "summary": (
                    "A writer killed before COMMIT whose journal header was never synced (no page spilled: every small"
                    " command) leaves a journal SQLite reports not hot. The normal opening still refuses it; since"
                    " Stage 4.4a-R2 the explicitly authorized inert-journal resolution sets it aside after"
                    " preservation and full verification (ADR-004 inert-journal amendment)."
                ),
            },
            "deferred_restart": {
                "occurrences": availability.get("blocked_pending_deferred_restart", 0),
                "summary": (
                    "A hot recovery or inert resolution interrupted after its marker was published while the journal is"
                    " still in place stays safely blocked: no restart procedure exists yet (deferred, ADR-004)."
                ),
            },
        },
        "scope": (
            "Process termination of harness-owned workers on local NTFS, synthetic projects: deterministic checkpoints,"
            " plus seeded delays into COMMIT whose effect is classified from the files. Not evidence about power loss,"
            " hardware or file-system faults, or sync interference; antivirus as recorded above."
        ),
        "results": [asdict(r) for r in results],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 4.4 crash-fault harness (explicit invocation only).")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("plan", help="list the scenarios; starts nothing")
    go = sub.add_parser("run", help="run the bounded fault scenarios")
    go.add_argument("--scratch-parent", required=True)
    go.add_argument("--destructive", action="store_true", help="required: allows terminating the harness's own workers")
    go.add_argument("--repetitions", type=int, default=3)
    go.add_argument("--plan", choices=sorted(PLANS), help="a named plan instead of --repetitions/--scenario")
    go.add_argument("--seed", type=int, default=0)
    go.add_argument("--max-terminations", type=int, default=MAX_TERMINATIONS)
    go.add_argument("--scenario", action="append", choices=sorted(SCENARIOS))
    go.add_argument("--summary")
    go.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)
    if args.command != "run":
        for name in SCENARIOS:
            print(f"{name}  terminations per run: {kills_per_run(name)}")
        for plan_name, plan in PLANS.items():
            print(f"plan {plan_name}: {sum(plan.values())} runs, {plan_terminations(plan)} terminations")
        return 0
    if not args.destructive:
        print("refused: --destructive is required to terminate worker processes", file=sys.stderr)
        return 2
    if not 1 <= args.repetitions <= MAX_REPETITIONS:
        print(f"refused: --repetitions must be between 1 and {MAX_REPETITIONS}", file=sys.stderr)
        return 2
    try:
        parent = validate_scratch_parent(args.scratch_parent)
        if args.plan:
            plan = dict(PLANS[args.plan])
        else:
            plan = {name: args.repetitions for name in (args.scenario or list(SCENARIOS))}
        summary = run(parent, plan, args.keep, seed=args.seed, max_terminations=args.max_terminations)
    except HarnessError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(summary, indent=1, sort_keys=True, default=str)
    if args.summary:
        Path(args.summary).write_text(text + "\n", encoding="utf-8")
    print(json.dumps(summary["counts"]), json.dumps(summary["resources"]))
    return 0 if summary["counts"]["fail"] == 0 and summary["counts"]["inconclusive"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
