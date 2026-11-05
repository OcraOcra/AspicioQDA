"""Fixtures for the Stage 5.1 application-service tests. Synthetic projects and texts only, under pytest's tmp_path."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Final

import pytest

from aspicioqda.app.session import ProjectSession, SessionOpened

SECRET_PROJECT: Final = "Entrevistas confidenciales Participante 7"
SECRET_AUTHOR: Final = "Investigadora Secreta Rojas"


@pytest.fixture
def project_path(tmp_path: Path) -> Path:
    folder = tmp_path / "proyectos"
    folder.mkdir()
    return folder / "estudio.aspicio"


@pytest.fixture
def session(project_path: Path) -> Iterator[ProjectSession]:
    result = ProjectSession.create(project_path, project_name=SECRET_PROJECT, author_name=SECRET_AUTHOR)
    assert isinstance(result, SessionOpened), result
    yield result.session
    result.session.close()


@pytest.fixture
def write_source(tmp_path: Path) -> Callable[[str, bytes], Path]:
    folder = tmp_path / "fuentes"
    folder.mkdir()

    def write(name: str, data: bytes) -> Path:
        path = folder / name
        path.write_bytes(data)
        return path

    return write
