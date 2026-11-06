"""Shared fixtures for the Stage 6a large-document tests. Synthetic data only, under pytest's temporary folders.

``tools/large_corpus.py`` and ``tools/large_project.py`` are loaded by path (they are not part of the package), once
per session, under their plain module names so that both see the same ``large_corpus`` module.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def load_tool(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve their annotations through the module registry
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def lc() -> ModuleType:
    """The corpus generator module (pinned values are verified when a corpus is first requested)."""
    return load_tool("large_corpus")


@pytest.fixture(scope="session")
def lp(lc: ModuleType) -> ModuleType:
    """The large-project builder module."""
    return load_tool("large_project")


@pytest.fixture(scope="session")
def large_project(lp: ModuleType, tmp_path_factory: pytest.TempPathFactory) -> Any:
    """The closed large project, built once per session through the application layer (about a minute).

    Tests never open this file directly: they copy it first (``project_copy``), because opening writes a protective
    backup and the UI tests change the project.
    """
    folder = tmp_path_factory.mktemp("large_project")
    return lp.build_large_project(folder / "grande.aspicio", folder / "fuentes")


@pytest.fixture
def project_copy(lp: ModuleType, large_project: Any, tmp_path: Path) -> Path:
    """A private copy of the closed large project (copying a closed project is supported, DATA_MODEL §5)."""
    copied: Path = lp.copy_closed_project(large_project.path, tmp_path / "copia")
    return copied
