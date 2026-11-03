"""The M1 quality gate. Run from anywhere with the repository's own interpreter:

    .venv\\Scripts\\python.exe -I tools\\check.py

Standard library only. Refuses to run outside the repository's Python 3.14 venv or without isolated mode,
then runs, in order: a source scan for forbidden calls, ruff format --check, ruff check, mypy (strict),
import-linter and pytest. Exit status 0 only if every step passes.
"""

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"

# Patterns that must never appear in production code (DATA_MODEL/ADR-004 transactions, PRIVACY_SECURITY P1/P4).
FORBIDDEN_IN_SRC = {
    r"\.commit\(": "use storage transactions (explicit COMMIT), never Connection.commit()",
    r"\.rollback\(": "use storage transactions (explicit ROLLBACK), never Connection.rollback()",
    r"executescript\(": "executescript bypasses the transaction policy",
    r"\btempfile\b": "no system temp files (PRIVACY_SECURITY P4)",
    r"QtNetwork": "QtNetwork is excluded (ADR-001 Qt module policy)",
}

_IMPORT_LINTER = (
    "import sys; from importlinter.cli import lint_imports; "
    "sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))"
)


def _environment_problems() -> list[str]:
    problems = []
    if sys.version_info[:2] != (3, 14):
        problems.append(f"Python 3.14 required, running {sys.version.split()[0]}")
    if Path(sys.prefix).resolve() != (REPO / ".venv").resolve():
        problems.append(f"run with the repository venv ({REPO / '.venv'}), not {sys.prefix}")
    if not sys.flags.isolated:
        problems.append("run in isolated mode: python -I tools/check.py")
    return problems


def _scan_sources() -> list[str]:
    hits = []
    for path in sorted(SRC.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for pattern, reason in FORBIDDEN_IN_SRC.items():
                if re.search(pattern, line):
                    hits.append(f"{path.relative_to(REPO)}:{number}: {reason}")
    return hits


def main() -> int:
    problems = _environment_problems()
    if problems:
        print("\n".join(f"check: {p}" for p in problems), file=sys.stderr)
        return 2

    py = [sys.executable, "-I"]
    steps: list[tuple[str, list[str]]] = [
        ("ruff format", [*py, "-m", "ruff", "format", "--check", "."]),
        ("ruff check", [*py, "-m", "ruff", "check", "."]),
        ("mypy", [*py, "-m", "mypy", "--config-file", "pyproject.toml"]),
        ("import-linter", [*py, "-c", _IMPORT_LINTER, "pyproject.toml"]),
        ("pytest", [*py, "-m", "pytest"]),
    ]

    results: list[tuple[str, bool]] = []
    hits = _scan_sources()
    print("== source scan")
    print("\n".join(hits) if hits else "no forbidden patterns")
    results.append(("source scan", not hits))
    for name, command in steps:
        print(f"== {name}", flush=True)
        results.append((name, subprocess.run(command, cwd=REPO, check=False).returncode == 0))

    print("== summary")
    for name, ok in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(ok for _, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main())
