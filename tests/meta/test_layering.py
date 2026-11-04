"""The import-linter contracts must actually catch violations, not just pass on an empty package.

A probe package whose imports break a layer contract, a Qt-free contract and a no-network contract is linted
with its own configuration; every probe contract must be reported broken.
"""

import subprocess
import sys
from pathlib import Path

PROBE = Path(__file__).resolve().parent / "probe"

# import-linter has no ``python -m`` entry point; call its documented CLI function so isolated mode is kept.
# lint_imports() adds the current directory to sys.path, which makes the probe package importable.
_RUNNER = (
    "import sys; from importlinter.cli import lint_imports; "
    "sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))"
)


def test_probe_contracts_are_all_reported_broken() -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-c", _RUNNER, str(PROBE / "probe_contracts.ini")],
        cwd=PROBE,
        capture_output=True,
        text=True,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    for contract in (
        "Probe layers",
        "Probe domain is Qt-free",
        "Probe sqlite3 is storage-only",
        "Probe has no network modules",
    ):
        assert f"{contract} BROKEN" in output, output
