"""The quality gate runs in the repository's own Python 3.15 venv, in isolated mode, against src/.

Python 3.15: ADR-001 runtime amendment (Stage 4.3e).
"""

import sys
from pathlib import Path

import aspicioqda

REPO = Path(__file__).resolve().parents[2]


def test_python_is_3_15() -> None:
    assert sys.version_info[:2] == (3, 15)


def test_interpreter_is_the_repository_venv() -> None:
    assert Path(sys.prefix).resolve() == (REPO / ".venv").resolve()


def test_isolated_mode() -> None:
    assert sys.flags.isolated == 1, "run the suite through tools/check.py (python -I)"


def test_package_is_loaded_from_src() -> None:
    assert Path(aspicioqda.__file__).resolve().is_relative_to((REPO / "src" / "aspicioqda").resolve())
