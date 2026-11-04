"""Cooperative child process for the project-lock tests (Stage 4, Steps 4.1a and 4.1b). Not a test module.

Run as ``python -I lock_child.py <project path> <retry seconds>``. It prints ``READY <pid>``, then answers one
stdin line at a time:

- ``ACQUIRE`` or ``GO``: one acquisition attempt -> ``ACQUIRED <pid>`` or ``REFUSED <code> <reason>``;
- ``OPEN``: acquire the lock (if not held) and open the project -> ``OPENED`` or ``REFUSED <code> <reason>``;
- ``BEGIN_WRITE``: start a write transaction on the open project and change a row, leaving SQLite's rollback journal
  in place -> ``WRITING journal=<0|1>``;
- ``END_WRITE``: commit that transaction -> ``COMMITTED``;
- ``CLOSE``: close the project store, if open -> ``CLOSED``;
- ``RELEASE``: release a held lock -> ``RELEASED``;
- ``EXIT``: ends the process normally **without** releasing (the operating system releases the lock when the
  process's handles close) -> ``EXITING``.

End of stdin also ends the process normally. The parent never kills or terminates this process, and there is no
watchdog: its only blocking point is reading stdin.
"""

import os
import sys
from contextlib import AbstractContextManager
from pathlib import Path

from aspicioqda.domain.errors import AppError
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.header import companion_path
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.transaction import WriteTransaction


def refusal(exc: AppError) -> str:
    return f"REFUSED {exc.code.value} {exc.detail.get('reason', '-')}"


def main() -> int:
    project = Path(sys.argv[1])
    retry_seconds = float(sys.argv[2])
    lock: ProjectLock | None = None
    store: ProjectStore | None = None
    writing: AbstractContextManager[WriteTransaction] | None = None
    print(f"READY {os.getpid()}", flush=True)
    for line in sys.stdin:
        command = line.strip()
        try:
            if command in {"ACQUIRE", "GO"}:
                lock = acquire_project_lock(project, retry_seconds=retry_seconds)
                print(f"ACQUIRED {os.getpid()}", flush=True)
            elif command == "OPEN":
                if lock is None:
                    lock = acquire_project_lock(project, retry_seconds=retry_seconds)
                store = open_project(project, lock=lock)
                print("OPENED", flush=True)
            elif command == "BEGIN_WRITE" and store is not None:
                writing = store.transaction()
                tx = writing.__enter__()
                tx.execute("UPDATE project_info SET description = description || ?", ("x",))
                journal = int(companion_path(project, "-journal").exists())
                print(f"WRITING journal={journal}", flush=True)
            elif command == "END_WRITE" and writing is not None:
                writing.__exit__(None, None, None)
                writing = None
                print("COMMITTED", flush=True)
            elif command == "CLOSE":
                if store is not None:
                    store.close()
                    store = None
                print("CLOSED", flush=True)
            elif command == "RELEASE":
                if lock is not None:
                    lock.release()
                    lock = None
                print("RELEASED", flush=True)
            elif command == "EXIT":
                print("EXITING", flush=True)
                return 0
            else:
                print("UNKNOWN", flush=True)
        except AppError as exc:
            print(refusal(exc), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
