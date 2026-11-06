"""The M1 quality gate. Run from anywhere with the repository's own interpreter:

    .venv\\Scripts\\python.exe -I tools\\check.py

Standard library only. Refuses to run outside the repository's Python 3.15 venv or without isolated mode,
then runs, in order: a source scan for forbidden calls, the research-baseline manifest check, ruff format --check,
ruff check, mypy (strict), import-linter, pytest and the explicit large-project pytest group (marker ``large``).
Exit status 0 only if every step passes.
"""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
BASELINE = REPO / "docs" / "research-baseline"
GRAPHEMES_MODULE = SRC / "aspicioqda" / "text" / "graphemes.py"

# Patterns that must never appear in production code (DATA_MODEL/ADR-004 transactions, PRIVACY_SECURITY P1/P4).
FORBIDDEN_IN_SRC = {
    r"\.commit\(": "use storage transactions (explicit COMMIT), never Connection.commit()",
    r"\.rollback\(": "use storage transactions (explicit ROLLBACK), never Connection.rollback()",
    r"executescript\(": "executescript bypasses the transaction policy",
    r"\btempfile\b": "no system temp files (PRIVACY_SECURITY P4)",
    r"QtNetwork": "QtNetwork is excluded (ADR-001 Qt module policy)",
    r"load_extension": "SQLite extension loading is never enabled (untrusted project files)",
    r"writable_schema": "the SQLite schema is never written directly",
    r"\bwith\s+[\w.]*conn\w*\s*:": "a connection's context manager does not control transactions in autocommit mode",
}
# Only the storage connection module may open SQLite connections (single writer, connection policy).
SQLITE_CONNECT = re.compile(r"\bsqlite3\s*\.\s*connect\s*\(")
SQLITE_CONNECT_ALLOWED = SRC / "aspicioqda" / "storage" / "connection.py"
# Migration authorization stays private (Step 3.6): only storage/migrations.py may use the backup-evidence issuer and
# the internal migration entry points. Step 4.2b: evidence is issued here, for backups that storage/backup.py
# has published; the backup module itself never issues evidence.
MIGRATION_INTERNALS = re.compile(
    r"\b(_issue_verified_backup|_EVIDENCE_KEY|_ISSUED|_CONSUMED|_verify_evidence|_migrate|_migrate_with_evidence"
    r"|_open_for_migration|_take_pre_migration_backup)\b"
)
MIGRATION_INTERNALS_ALLOWED = frozenset({SRC / "aspicioqda" / "storage" / "migrations.py"})
# Online-backup helpers (Step 4.2a) open private connections without a project lock: only storage/backup.py uses them.
BACKUP_INTERNALS = re.compile(r"\b(create_backup_target|run_online_backup|open_backup_for_verification)\b")
BACKUP_INTERNALS_ALLOWED = frozenset(
    {SRC / "aspicioqda" / "storage" / "connection.py", SRC / "aspicioqda" / "storage" / "backup.py"}
)
# Step 4.2b: the internal publication that migration evidence binds to is used by the backup and migration modules only.
PUBLISH_INTERNAL = re.compile(r"\b_publish_backup\b")
PUBLISH_INTERNAL_ALLOWED = frozenset(
    {SRC / "aspicioqda" / "storage" / "backup.py", SRC / "aspicioqda" / "storage" / "migrations.py"}
)

# Stage 4.3: the hot-journal probe and the recovery rollback connection are used by storage/recovery.py only.
RECOVERY_INTERNALS = re.compile(r"\b(probe_hot_journal|run_recovery_rollback|open_pending_for_verification)\b")
RECOVERY_INTERNALS_ALLOWED = frozenset(
    {SRC / "aspicioqda" / "storage" / "connection.py", SRC / "aspicioqda" / "storage" / "recovery.py"}
)
# Stage 4.3b: only the recovery procedure publishes or removes a recovery-pending marker (ADR-004 *Removal*).
MARKER_INTERNALS = re.compile(r"\b(publish_marker|remove_marker)\b")
MARKER_INTERNALS_ALLOWED = frozenset(
    {SRC / "aspicioqda" / "storage" / "recovery_marker.py", SRC / "aspicioqda" / "storage" / "recovery.py"}
)

# Stage 4.4a-R2: only the inert-journal resolution may open a journal for relocation or move it.
RELOCATION_INTERNALS = re.compile(r"\b(open_for_relocation|rename_open_file_no_replace)\b")
RELOCATION_INTERNALS_ALLOWED = frozenset(
    {SRC / "aspicioqda" / "storage" / "fsops.py", SRC / "aspicioqda" / "storage" / "recovery.py"}
)

# Stage 5.3: Qt modules in use (ADR-001 module policy; LGPL_COMPLIANCE_CHECKLIST allowlist). The application may
# import only QtCore, QtGui and QtWidgets; tests may also use QtTest. Any other PySide6 module is refused.
QT_IMPORT = re.compile(
    r"^\s*(?:from\s+PySide6(?:\.(?P<sub>\w+))?\s+import\s+(?P<names>.+)|import\s+PySide6(?:\.(?P<mod>\w+))?)"
)
QT_ALLOWED_SRC = frozenset({"QtCore", "QtGui", "QtWidgets"})
QT_ALLOWED_TESTS = QT_ALLOWED_SRC | {"QtTest"}


def qt_modules(line: str) -> set[str] | None:
    """The PySide6 modules a line imports (``None`` if it imports none; ``{""}`` for bare ``PySide6``)."""
    match = QT_IMPORT.match(line)
    if match is None:
        return None
    if match.group("mod") is not None or (match.group("sub") is None and match.group("names") is None):
        return {match.group("mod") or ""}
    if match.group("sub") is not None:
        return {match.group("sub")}
    names = match.group("names").strip("() ").split(",")
    return {name.strip().split(" ")[0] for name in names if name.strip()}


_IMPORT_LINTER = (
    "import sys; from importlinter.cli import lint_imports; "
    "sys.exit(lint_imports(config_filename=sys.argv[1], no_cache=True, no_logo=True))"
)


def _environment_problems() -> list[str]:
    problems = []
    if sys.version_info[:2] != (3, 15):  # ADR-001 runtime amendment (Stage 4.3e)
        problems.append(f"Python 3.15 required, running {sys.version.split()[0]}")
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
    # The grapheme segmenter is encapsulated in one module (ADR-001, Stage 2B).
    for path in sorted(SRC.rglob("*.py")):
        if path == GRAPHEMES_MODULE:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.match(r"\s*(import\s+regex\b|from\s+regex\b)", line):
                hits.append(f"{path.relative_to(REPO)}:{number}: only text/graphemes.py may import regex")
    for path in sorted(SRC.rglob("*.py")):
        if path == SQLITE_CONNECT_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if SQLITE_CONNECT.search(line):
                hits.append(
                    f"{path.relative_to(REPO)}:{number}: only storage/connection.py may open SQLite connections"
                )
    for path in sorted(SRC.rglob("*.py")):
        if path in MIGRATION_INTERNALS_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if MIGRATION_INTERNALS.search(line):
                hits.append(
                    f"{path.relative_to(REPO)}:{number}: migration authorization stays in storage/migrations.py"
                )
    for path in sorted(SRC.rglob("*.py")):
        if path in BACKUP_INTERNALS_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if BACKUP_INTERNALS.search(line):
                hits.append(f"{path.relative_to(REPO)}:{number}: online-backup helpers stay in storage/backup.py")
    for path in sorted(SRC.rglob("*.py")):
        if path in PUBLISH_INTERNAL_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if PUBLISH_INTERNAL.search(line):
                hits.append(f"{path.relative_to(REPO)}:{number}: backup publication stays in backup and migrations")
    for path in sorted(SRC.rglob("*.py")):
        if path in RECOVERY_INTERNALS_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if RECOVERY_INTERNALS.search(line):
                hits.append(f"{path.relative_to(REPO)}:{number}: recovery connections stay in storage/recovery.py")
    for path in sorted(SRC.rglob("*.py")):
        if path in MARKER_INTERNALS_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if MARKER_INTERNALS.search(line):
                hits.append(f"{path.relative_to(REPO)}:{number}: recovery markers change in storage/recovery.py only")
    for path in sorted(SRC.rglob("*.py")):
        if path in RELOCATION_INTERNALS_ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if RELOCATION_INTERNALS.search(line):
                hits.append(f"{path.relative_to(REPO)}:{number}: journals are moved only by storage/recovery.py")
    for root, allowed in ((SRC, QT_ALLOWED_SRC), (REPO / "tests", QT_ALLOWED_TESTS)):
        for path in sorted(root.rglob("*.py")):
            if "probe" in path.parts or "typing_negative" in path.parts:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                modules = qt_modules(line)
                if modules is not None and not modules <= allowed:
                    hits.append(f"{path.relative_to(REPO)}:{number}: Qt module outside the allowed set")
    # Invisible or look-alike characters (BOM, ZWJ, line separators, combining marks) must be written as escapes in
    # Python source so reviewers can see them. The section sign used in document references is the only exception.
    for path in sorted(p for d in ("src", "tests", "tools") for p in (REPO / d).rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
            for char in sorted({c for c in line if ord(c) > 0x7E and c != "§"}):
                hits.append(f"{path.relative_to(REPO)}:{number}: literal U+{ord(char):04X}; write it as an escape")
    return hits


def _baseline_problems() -> list[str]:
    """Every file under docs/research-baseline is listed in its MANIFEST.sha256 with the right hash, and vice versa."""
    manifest = BASELINE / "MANIFEST.sha256"
    if not manifest.is_file():
        return [f"missing {manifest.relative_to(REPO)}"]
    listed: dict[str, str] = {}
    problems = []
    for number, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), start=1):
        digest, _, name = line.partition("  ")
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or not name or name in listed:
            problems.append(f"MANIFEST.sha256:{number}: malformed or duplicate entry")
            continue
        listed[name] = digest
    present = {p.relative_to(BASELINE).as_posix() for p in BASELINE.rglob("*") if p.is_file()} - {"MANIFEST.sha256"}
    problems += [f"not in manifest: {name}" for name in sorted(present - listed.keys())]
    problems += [f"listed but missing: {name}" for name in sorted(listed.keys() - present)]
    for name in sorted(present & listed.keys()):
        if hashlib.sha256((BASELINE / name).read_bytes()).hexdigest() != listed[name]:
            problems.append(f"hash mismatch: {name}")
    return problems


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
        ("pytest", [*py, "-m", "pytest", "-m", "not large"]),
        # Stage 6a: the large-project group builds a ~1.9 M code point project (about a minute); it is its own step.
        ("pytest large", [*py, "-m", "pytest", "-m", "large"]),
    ]

    results: list[tuple[str, bool]] = []
    hits = _scan_sources()
    print("== source scan")
    print("\n".join(hits) if hits else "no forbidden patterns")
    results.append(("source scan", not hits))
    baseline = _baseline_problems()
    print("== research baseline")
    print("\n".join(baseline) if baseline else "manifest complete; every hash matches")
    results.append(("research baseline", not baseline))
    for name, command in steps:
        print(f"== {name}", flush=True)
        results.append((name, subprocess.run(command, cwd=REPO, check=False).returncode == 0))

    print("== summary")
    for name, ok in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(ok for _, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main())
