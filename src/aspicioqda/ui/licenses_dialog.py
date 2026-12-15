"""Modal read-only About / Third-Party Licenses dialog (Stage A14.2).

Follows ``RefiExportReportDialog`` and ``A9.3c.3.2`` / ``A13`` UI contracts:
- Pure ASCII source (``\\uXXXX`` escapes for Spanish accents and typographic punctuation).
- Imports strictly ``PySide6.{QtCore,QtGui,QtWidgets}`` (zero network, zero Qt test/network modules).
- Zero ``setStyleSheet()``, zero ``tr()``, zero hardcoded colors (Windows High Contrast safe).
- Reads bundled ``LICENSE``, ``THIRD_PARTY_NOTICES.md``, and ``REPLACING_QT.md`` directly from the frozen
  ``onedir`` installation directory or source repository, with built-in fallback text (zero system temp files,
  zero network I/O).
"""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from typing import Final

from PySide6.QtCore import QSize, Qt, qVersion
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.ui import accessibility, messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen

APP_NAME: Final = "AspicioQDA"
APP_VERSION: Final = "0.1.0"
APP_LICENSE: Final = "GPL-3.0-or-later"
APP_COPYRIGHT: Final = "Copyright (C) 2026 Marco Javier Artavia Pacheco"
APP_REPOSITORY: Final = "https://github.com/OcraOcra/AspicioQDA"

PYSIDE6_VERSION: Final = "6.12.0"
SHIBOKEN6_VERSION: Final = "6.12.0"
REGEX_VERSION: Final = "2026.9.29"
PYTHON_VALIDATED_VERSION: Final = "3.15.2"
SQLITE_VALIDATED_VERSION: Final = "3.53.4"

QT_SOURCE_GIT_URL: Final = "https://code.qt.io/cgit/pyside/pyside-setup.git/"
QT_SOURCE_RELEASE_URL: Final = "https://download.qt.io/official_releases/qt/6.12/6.12.0/"

_FALLBACK_LICENSE: Final = (
    "AspicioQDA -- Independent, local-first desktop application for qualitative data analysis\n"
    "SPDX-License-Identifier: GPL-3.0-or-later\n"
    "Copyright (C) 2026 Marco Javier Artavia Pacheco\n\n"
    "This program is free software: you can redistribute it and/or modify it under the terms of the GNU General "
    "Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) "
    "any later version.\n\n"
    "THERE IS NO WARRANTY FOR THE PROGRAM, TO THE EXTENT PERMITTED BY APPLICABLE LAW (GPL-3.0 sections 15 and 16).\n"
    "See https://www.gnu.org/licenses/gpl-3.0.html and the LICENSE file shipped alongside the application."
)

_FALLBACK_NOTICES: Final = (
    "AspicioQDA 0.1.0 (GPL-3.0-or-later)\n"
    "Copyright (C) 2026 Marco Javier Artavia Pacheco\n"
    "Repository: https://github.com/OcraOcra/AspicioQDA\n\n"
    "Runtime components:\n"
    "- PySide6-Essentials==6.12.0 & shiboken6==6.12.0 (Qt 6.12.0): LGPL-3.0-only "
    "(upstream LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only; used under LGPL-3.0-only; network/TLS and GPL-only "
    "Qt modules excluded)\n"
    "- regex==2026.9.29: Apache-2.0 AND CNRI-Python\n"
    "- CPython 3.15.2: PSF-2.0\n"
    "- SQLite 3.53.4: Public Domain\n"
    "- REFI-QDA 1.0 (Project.xsd): Rotterdam Exchange Format Initiative (test-only; not bundled at runtime)\n"
    "- Rust crates: N/A (none present in runtime)\n\n"
    "See THIRD_PARTY_NOTICES.md and the LICENSES/ directory shipped with this installation."
)

_FALLBACK_REPLACING_QT: Final = (
    "LGPL-3.0 Shared Library Replacement (Windows x64 onedir)\n\n"
    "Expected ABI: Windows 64-bit (AMD64), CPython 3.15.2 (MSC v.1951, cp310-abi3), "
    "Qt 6.12.0, PySide6-Essentials 6.12.0, shiboken6 6.12.0.\n\n"
    "1. Close AspicioQDA completely.\n"
    "2. Back up <install-dir>\\_internal\\PySide6\\ and <install-dir>\\_internal\\shiboken6\\.\n"
    "3. Replace the unmodified LGPL-3.0 Qt6/PySide6/shiboken6 DLL/PYD files preserving directory structure.\n"
    "4. Launch AspicioQDA.exe and verify normal startup and document rendering.\n\n"
    "Corresponding upstream source:\n"
    f"- {QT_SOURCE_GIT_URL}\n"
    f"- {QT_SOURCE_RELEASE_URL}\n"
)


def notice_search_roots() -> tuple[Path, ...]:
    """Candidate directories holding bundled legal notices in frozen ``onedir`` or source-checkout mode."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent)
        meipass = getattr(sys, "_MEIPASS", None)
        if isinstance(meipass, str) and meipass:
            candidates.append(Path(meipass))
    parents = Path(__file__).resolve().parents
    if len(parents) > 3:
        repo_root = parents[3]
        candidates.append(repo_root)
        candidates.append(repo_root / "packaging")

    seen: set[Path] = set()
    ordered: list[Path] = []
    for root in candidates:
        resolved = root.resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return tuple(ordered)


def locate_notice_file(filename: str) -> Path | None:
    """Return the first existing notice file matching ``filename``, or ``None`` if absent."""
    for root in notice_search_roots():
        candidate = root / filename
        if candidate.is_file():
            return candidate
    return None


def load_notice_text(filename: str, fallback: str) -> str:
    """Read UTF-8 legal text from ``filename`` when present, falling back cleanly if missing or unreadable."""
    path = locate_notice_file(filename)
    if path is None:
        return fallback
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return fallback
    return text if text.strip() else fallback


_LOGO_SVG_NAME: Final = "logo.svg"
_LOGO_ICO_NAMES: Final = ("aspicioqda.ico", "logo.ico")


def _logo_asset_dirs() -> tuple[Path, ...]:
    """Candidate asset directories in frozen ``onedir`` mode or a source checkout."""
    directories: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        directories.append(exe_dir / "_internal" / "aspicioqda" / "ui" / "assets")
        directories.append(exe_dir / "aspicioqda" / "ui" / "assets")
        meipass = getattr(sys, "_MEIPASS", None)
        if isinstance(meipass, str) and meipass:
            directories.append(Path(meipass) / "aspicioqda" / "ui" / "assets")
    else:
        directories.append(Path(__file__).resolve().parent / "assets")

    seen: set[Path] = set()
    ordered: list[Path] = []
    for directory in directories:
        resolved = directory.resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return tuple(ordered)


def _logo_candidates(filename: str) -> tuple[Path, ...]:
    seen: set[Path] = set()
    ordered: list[Path] = []
    for directory in _logo_asset_dirs():
        candidate = (directory / filename).resolve()
        if candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return tuple(ordered)


def logo_search_candidates() -> tuple[Path, ...]:
    """Candidate locations of the SVG application logo in frozen ``onedir`` and source-checkout modes."""
    return _logo_candidates(_LOGO_SVG_NAME)


def logo_icon_candidates() -> tuple[Path, ...]:
    """Candidate locations of the raster ICO fallback logo for frozen bundles without an SVG plugin."""
    candidates: list[Path] = []
    for name in _LOGO_ICO_NAMES:
        candidates.extend(_logo_candidates(name))
    return tuple(candidates)


def locate_logo_file() -> Path | None:
    """Return the first existing ``logo.svg`` asset, or ``None`` if absent."""
    for candidate in logo_search_candidates():
        if candidate.is_file():
            return candidate
    return None


def locate_logo_icon_file() -> Path | None:
    """Return the first existing bundled ``.ico`` logo fallback, or ``None`` if absent."""
    for candidate in logo_icon_candidates():
        if candidate.is_file():
            return candidate
    return None


def load_logo_icon() -> QIcon:
    """Load the SVG logo via ``QIcon``, falling back to the bundled ICO when SVG rendering is unavailable."""
    svg_path = locate_logo_file()
    if svg_path is not None:
        svg_icon = QIcon(str(svg_path))
        if not svg_icon.isNull():
            return svg_icon
    ico_path = locate_logo_icon_file()
    if ico_path is not None:
        ico_icon = QIcon(str(ico_path))
        if not ico_icon.isNull():
            return ico_icon
    return QIcon()


def build_summary_text() -> str:
    """Build the Spanish-first summary of AspicioQDA metadata, LGPL rights, and runtime components."""
    qt_runtime = qVersion()
    py_runtime = sys.version.split()[0]
    lines = [
        f"{APP_NAME} {APP_VERSION} (nombre provisional)",
        f"Licencia del programa: {APP_LICENSE} (GNU General Public License v3.0 o posterior)",
        APP_COPYRIGHT,
        f"Repositorio oficial: {APP_REPOSITORY}",
        "",
        "Independencia y garant\u00eda:",
        (
            "- Proyecto independiente de software libre para an\u00e1lisis cualitativo local "
            "(sin afiliaci\u00f3n institucional ni respaldo de terceros)."
        ),
        (
            "- Se distribuye SIN GARANT\u00cdA ALGUNA, en la medida permitida por la ley aplicable "
            "(GPL-3.0 secciones 15 y 16)."
        ),
        (
            "- Los destinatarios pueden ejecutar, estudiar, modificar y redistribuir el programa bajo "
            "GPL-3.0-or-later; el texto completo figura en \u00abLicencia (GPL-3.0)\u00bb y en LICENSE."
        ),
        "- En cumplimiento de LGPL-3.0, no se impone ninguna restricci\u00f3n adicional sobre el derecho de modificar",
        "  las bibliotecas Qt / PySide6 / shiboken6 enlazadas din\u00e1micamente ni de depurar dichas modificaciones.",
        "",
        "Componentes en tiempo de ejecuci\u00f3n y terceros:",
        (
            f"- PySide6-Essentials=={PYSIDE6_VERSION} (Qt {PYSIDE6_VERSION}; activo en ejecuci\u00f3n: Qt {qt_runtime})"
            " \u2014 Licencia: LGPL-3.0-only (metadatos upstream: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only; "
            "uso exclusivo bajo LGPL-3.0-only; solo QtCore, QtGui y QtWidgets; m\u00f3dulos Qt de red/TLS y "
            "m\u00f3dulos exclusivamente GPL excluidos)."
        ),
        (
            f"- shiboken6=={SHIBOKEN6_VERSION} \u2014 Licencia: LGPL-3.0-only "
            "(metadatos upstream: LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only; tiempo de ejecuci\u00f3n Python/C++)."
        ),
        (
            f"- regex=={REGEX_VERSION} \u2014 Licencia: Apache-2.0 AND CNRI-Python "
            "(segmentaci\u00f3n de grafemas Unicode UAX #29)."
        ),
        (
            f"- Python {PYTHON_VALIDATED_VERSION} (activo en ejecuci\u00f3n: {py_runtime}) "
            "\u2014 Licencia: PSF-2.0 (CPython y biblioteca est\u00e1ndar)."
        ),
        (
            f"- SQLite {SQLITE_VALIDATED_VERSION} \u2014 Licencia: Public Domain "
            "(motor embebido en cada archivo .aspicio)."
        ),
        (
            "- REFI-QDA 1.0 (Project.xsd, urn:QDA-XML:project:1.0) \u2014 Atribuci\u00f3n a Rotterdam Exchange Format "
            "Initiative; uso exclusivamente en pruebas automatizadas de validaci\u00f3n XSD (no incluido ni cargado "
            "en tiempo de ejecuci\u00f3n)."
        ),
        "- Crates de Rust: N/A (no presentes en el programa ni en las dependencias de ejecuci\u00f3n).",
        "",
        "C\u00f3digo fuente correspondiente e instrucciones de reemplazo (LGPL-3.0):",
        f"- C\u00f3digo fuente de AspicioQDA ({APP_VERSION}): {APP_REPOSITORY}",
        f"- C\u00f3digo fuente upstream de PySide6/shiboken6 ({PYSIDE6_VERSION}): {QT_SOURCE_GIT_URL}",
        f"- C\u00f3digo fuente upstream de Qt ({PYSIDE6_VERSION}): {QT_SOURCE_RELEASE_URL}",
        "- Carpeta de licencias y avisos en la instalaci\u00f3n: LICENSES\\, LICENSE y THIRD_PARTY_NOTICES.md.",
        "- Instrucciones paso a paso para reemplazar las DLL de Qt/PySide6: REPLACING_QT.md "
        "(pesta\u00f1a \u00abReemplazar Qt (LGPL-3.0)\u00bb).",
    ]
    return "\n".join(lines)


class LicensesDialog(QDialog):
    """Accessible modal dialog presenting AspicioQDA license, third-party notices, and Qt replacement guide."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("licensesDialog")
        self.setWindowTitle(messages.LICENSES_DIALOG_TITLE)
        self.setAccessibleName(messages.LICENSES_DIALOG_TITLE)
        self.setModal(True)
        self.dismissed = False

        self.logo_label = QLabel()
        self.logo_label.setObjectName("licensesLogo")
        self.logo_label.setAccessibleName(APP_NAME)
        self.logo_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        logo_icon = load_logo_icon()
        if logo_icon.isNull():
            self.logo_label.setVisible(False)
        else:
            self.logo_label.setPixmap(logo_icon.pixmap(QSize(56, 56)))

        self.header_label = QLabel(messages.LICENSES_HEADER)
        self.header_label.setObjectName("licensesHeaderLabel")
        self.header_label.setAccessibleName(messages.LICENSES_HEADER_ACCESSIBLE)
        self.header_label.setWordWrap(True)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("licensesTabs")
        self.tabs.setAccessibleName(messages.LICENSES_TABS_ACCESSIBLE)
        self.tabs.setTabsClosable(False)
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tab_bar = self.tabs.tabBar()
        tab_bar.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        for btn_name, accessible in (
            ("ScrollLeftButton", messages.TAB_SCROLL_LEFT_ACCESSIBLE),
            ("ScrollRightButton", messages.TAB_SCROLL_RIGHT_ACCESSIBLE),
        ):
            scroll_btn = tab_bar.findChild(QToolButton, btn_name)
            if scroll_btn is not None:
                scroll_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                scroll_btn.setAccessibleName(accessible)
                scroll_btn.setToolTip(accessible)

        self.summary_view = self._add_text_tab(
            messages.LICENSES_TAB_SUMMARY,
            messages.LICENSES_SUMMARY_LABEL,
            build_summary_text(),
            "licensesSummaryText",
        )
        self.license_view = self._add_text_tab(
            messages.LICENSES_TAB_LICENSE,
            messages.LICENSES_LICENSE_LABEL,
            load_notice_text("LICENSE", _FALLBACK_LICENSE),
            "licensesGplText",
        )
        self.notices_view = self._add_text_tab(
            messages.LICENSES_TAB_NOTICES,
            messages.LICENSES_NOTICES_LABEL,
            load_notice_text("THIRD_PARTY_NOTICES.md", _FALLBACK_NOTICES),
            "licensesNoticesText",
        )
        self.replacing_qt_view = self._add_text_tab(
            messages.LICENSES_TAB_REPLACING_QT,
            messages.LICENSES_REPLACING_QT_LABEL,
            load_notice_text("REPLACING_QT.md", _FALLBACK_REPLACING_QT),
            "licensesReplacingQtText",
        )

        self.close_button = QPushButton(messages.LICENSES_CLOSE)
        self.close_button.setObjectName("licensesCloseButton")
        self.close_button.setAccessibleName(messages.LICENSES_CLOSE)
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.reject)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.close_button)

        header_row = QHBoxLayout()
        header_row.addWidget(self.logo_label, 0, Qt.AlignmentFlag.AlignTop)
        header_row.addWidget(self.header_label, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(header_row)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(button_row)

        self.setTabOrder(tab_bar, self.summary_view)
        self.setTabOrder(self.summary_view, self.license_view)
        self.setTabOrder(self.license_view, self.notices_view)
        self.setTabOrder(self.notices_view, self.replacing_qt_view)
        self.setTabOrder(self.replacing_qt_view, self.close_button)

        fit_dialog_to_screen(self, QSize(680, 480), minimum=QSize(380, 240))
        self.summary_view.setFocus()

    def _add_text_tab(self, tab_title: str, label_text: str, body_text: str, editor_name: str) -> QPlainTextEdit:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        label = QLabel(label_text)
        label.setWordWrap(True)
        editor = QPlainTextEdit(body_text)
        editor.setObjectName(editor_name)
        editor.setReadOnly(True)
        editor.setTabChangesFocus(True)
        editor.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        accessibility.wire_label_buddy(label, editor, label_text.rstrip(":").strip())
        page_layout.addWidget(label)
        page_layout.addWidget(editor, 1)
        self.tabs.addTab(page, tab_title)
        return editor

    def dismiss(self) -> None:
        """Close the dialog cleanly when the main window closes."""
        self.dismissed = True
        with contextlib.suppress(RuntimeError):
            if self.isVisible():
                self.reject()
