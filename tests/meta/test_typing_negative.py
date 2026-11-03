"""The type checker must reject mixing offset kinds (ADR-001: distinct offset types enforced in CI)."""

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NEGATIVE = REPO / "tests" / "typing_negative" / "mixed_offsets.py"
_MARKER = re.compile(r"#\s*expect-error:\s*([a-z-]+)")
_MYPY_ERROR = re.compile(r"^(?P<path>.+?):(?P<line>\d+): error: .*\[(?P<code>[a-z-]+)\]$")


def _expected() -> set[tuple[int, str]]:
    lines = NEGATIVE.read_text(encoding="utf-8").splitlines()
    return {(n, m.group(1)) for n, text in enumerate(lines, start=1) if (m := _MARKER.search(text))}


def test_mypy_reports_exactly_the_marked_errors() -> None:
    expected = _expected()
    assert expected, "the negative file must contain expectations"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "mypy",
            "--config-file",
            str(REPO / "pyproject.toml"),
            "--no-error-summary",
            "--cache-dir",
            "nul" if sys.platform == "win32" else "/dev/null",
            str(NEGATIVE),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    reported = {
        (int(m.group("line")), m.group("code"))
        for line in result.stdout.splitlines()
        if (m := _MYPY_ERROR.match(line.strip()))
    }
    assert result.returncode == 1, result.stdout + result.stderr
    assert reported == expected, result.stdout
