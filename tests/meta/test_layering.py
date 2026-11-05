"""The import-linter contracts must actually catch violations, not just pass on an empty package.

A probe package whose imports break a layer contract, a Qt-free contract, a no-network contract and the public
storage-API contract is linted with its own configuration; those contracts must be reported broken, and an indirect
use of a private storage module through the public one must be kept.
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
        "Probe app uses only the public storage API",
        "Probe app never uses storage file-system internals",  # mirrors the Stage 5.1 fsops/marker/location contract
        # Direct imports stay forbidden under the direct-only (allow_indirect_imports) sqlite3 and regex contracts:
        "Probe UI importing sqlite3 directly",
        "Probe UI importing regex directly",
        # ...and the permitted indirect paths really exist (a strict contract sees them):
        "Probe app reaching sqlite3 through storage breaks a strict contract",
        "Probe app reaching regex through text breaks a strict contract",
    ):
        assert f"{contract} BROKEN" in output, output
    # The designed paths app -> storage -> sqlite3 and app -> text -> regex are permitted (Stage 5.1 decision).
    assert "Probe app may reach sqlite3 through storage KEPT" in output, output
    assert "Probe app may reach regex through text KEPT" in output, output
    # A public storage module may use the private ones; only direct imports from app or UI are violations.
    assert "Probe UI may use storage internals indirectly KEPT" in output, output
