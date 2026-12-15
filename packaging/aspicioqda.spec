# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir specification for AspicioQDA 0.1.0 on Windows x64 (Stage A14.2)."""

from __future__ import annotations

import json
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent

ALLOWLIST_DATA = json.loads((SPEC_DIR / "qt_allowlist.json").read_text(encoding="utf-8"))
ALLOWED_QT_PATHS = frozenset(entry["path"].replace("\\", "/") for entry in ALLOWLIST_DATA["allowed_files"])
ALLOWED_MSVC_DLLS = frozenset(name.lower() for name in ALLOWLIST_DATA["allowed_msvc_runtime_dlls"])
FORBIDDEN_LOWER = tuple(pattern.lower() for pattern in ALLOWLIST_DATA["forbidden_patterns"])

EXCLUDES = [
    # Unused / forbidden Qt modules (ADR-001 & LGPL_COMPLIANCE_CHECKLIST.md)
    "PySide6.QtNetwork",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickTest",
    "PySide6.QtSql",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtDBus",
    "PySide6.QtXml",
    "PySide6.QtConcurrent",
    "PySide6.QtHelp",
    "PySide6.QtDesigner",
    "PySide6.QtTest",
    "PySide6.QtUiTools",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtLabsStyleKit",
    "PySide6.QtStateMachine",
    "PySide6.QtQmlFeatures",
    # Dev, test, and unused stdlib GUI modules
    "pytest",
    "mypy",
    "ruff",
    "importlinter",
    "hypothesis",
    "setuptools",
    "pkg_resources",
    "pip",
    "wheel",
    "tests",
    "tkinter",
    "_tkinter",
]


def _keep_toc_entry(dest_name: str) -> bool:
    norm = dest_name.replace("\\", "/").lstrip("./")
    lower = norm.lower()
    if any(pattern in lower for pattern in FORBIDDEN_LOWER):
        return False
    if lower.startswith(("pyside6/", "shiboken6/")):
        filename = Path(norm).name.lower()
        return norm in ALLOWED_QT_PATHS or filename in ALLOWED_MSVC_DLLS
    return True


a = Analysis(
    [str(SPEC_DIR / "entry_windows.py")],
    pathex=[str(REPO_ROOT / "src")],
    binaries=[],
    datas=[
        (
            str(REPO_ROOT / "src" / "aspicioqda" / "ui" / "assets" / "logo.svg"),
            "aspicioqda/ui/assets",
        ),
        (
            str(REPO_ROOT / "packaging" / "aspicioqda.ico"),
            "aspicioqda/ui/assets",
        ),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

# Enforce strict allowlist and exclusion filtering on collected binaries and data files.
a.binaries = [entry for entry in a.binaries if _keep_toc_entry(entry[0])]
a.datas = [entry for entry in a.datas if _keep_toc_entry(entry[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AspicioQDA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(REPO_ROOT / "packaging/aspicioqda.ico"),
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=str(SPEC_DIR / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AspicioQDA",
)
