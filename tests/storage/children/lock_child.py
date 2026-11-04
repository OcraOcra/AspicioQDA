"""Cooperative child process for the project-lock tests (Stage 4, Step 4.1a). Not a test module.

Run as ``python -I lock_child.py <project path> <retry seconds>``. It prints ``READY <pid>``, then answers one
stdin line at a time:

- ``ACQUIRE`` or ``GO``: one acquisition attempt -> ``ACQUIRED <pid>`` or ``REFUSED <code> <reason>``;
- ``RELEASE``: releases a held lock -> ``RELEASED``;
- ``EXIT``: ends the process normally **without** releasing (the operating system releases the lock when the
  process's handles close) -> ``EXITING``.

End of stdin also ends the process normally. The parent never kills or terminates this process, and there is no
watchdog: its only blocking point is reading stdin.
"""

import os
import sys
from pathlib import Path

from aspicioqda.domain.errors import StorageError
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock


def main() -> int:
    project = Path(sys.argv[1])
    retry_seconds = float(sys.argv[2])
    lock: ProjectLock | None = None
    print(f"READY {os.getpid()}", flush=True)
    for line in sys.stdin:
        command = line.strip()
        if command in {"ACQUIRE", "GO"}:
            try:
                lock = acquire_project_lock(project, retry_seconds=retry_seconds)
            except StorageError as exc:
                print(f"REFUSED {exc.code.value} {exc.detail.get('reason', '-')}", flush=True)
            else:
                print(f"ACQUIRED {os.getpid()}", flush=True)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
