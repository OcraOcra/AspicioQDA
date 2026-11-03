"""Dependency and typing policy: no blanket suppression of missing type information; stubs stay development-only."""

import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _requirement_names(path: Path) -> set[str]:
    return {
        line.split("==")[0].strip().lower() for line in path.read_text(encoding="utf-8").splitlines() if "==" in line
    }


def test_no_ignore_missing_imports_anywhere() -> None:
    assert "ignore_missing_imports" not in (REPO / "pyproject.toml").read_text(encoding="utf-8")


def test_runtime_dependencies_match_runtime_requirements() -> None:
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["dependencies"] == ["regex==2026.9.29"]
    assert _requirement_names(REPO / "requirements" / "runtime.txt") == {"regex"}


def test_type_stubs_are_development_only() -> None:
    assert "types-regex" in _requirement_names(REPO / "requirements" / "dev.txt")
    assert not any(name.startswith("types-") for name in _requirement_names(REPO / "requirements" / "runtime.txt"))
