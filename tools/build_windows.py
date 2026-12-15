"""Build and audit the Windows 0.1.0 onedir release bundle (Stage A14.2).

Runs PyInstaller in isolated ``.venv-build``, bundles required LGPL/GPL/PSF/Apache/Public-Domain legal notices,
enforces the explicit Qt allowlist and exclusion rules (zero ``Project.xsd``, zero Qt network/TLS/GPL-only DLLs,
zero dev/test tools), emits a per-file ``dist-inventory.json`` failing on any unknown file, packages a
deterministic ``dist/AspicioQDA-0.1.0-win64.zip``, and writes ``dist/AspicioQDA-0.1.0-win64.sha256``.

Pure ASCII source; zero system temp files; zero network modules.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

REPO: Final = Path(__file__).resolve().parents[1]
DEFAULT_BUILD_PYTHON: Final = REPO / ".venv-build" / "Scripts" / "python.exe"
PACKAGING_DIR: Final = REPO / "packaging"
SPEC_PATH: Final = PACKAGING_DIR / "aspicioqda.spec"
ALLOWLIST_PATH: Final = PACKAGING_DIR / "qt_allowlist.json"
LICENSES_SRC_DIR: Final = PACKAGING_DIR / "LICENSES"
REPLACING_QT_SRC: Final = PACKAGING_DIR / "REPLACING_QT.md"
BUILD_WORK_DIR: Final = REPO / "build" / "pyinstaller"
DIST_DIR: Final = REPO / "dist"
BUNDLE_DIR: Final = DIST_DIR / "AspicioQDA"

APP_VERSION: Final = "0.1.0"
ZIP_PATH: Final = DIST_DIR / f"AspicioQDA-{APP_VERSION}-win64.zip"
SHA256_PATH: Final = DIST_DIR / f"AspicioQDA-{APP_VERSION}-win64.sha256"
INVENTORY_PATH: Final = DIST_DIR / "dist-inventory.json"
FIXED_ZIP_TIME: Final = (2026, 12, 14, 0, 0, 0)

REQUIRED_LICENSE_FILES: Final = (
    "GPL-3.0-or-later.txt",
    "LGPL-3.0-only.txt",
    "PSF-2.0.txt",
    "REGEX-Apache-2.0-CNRI.txt",
    "SQLITE-Public-Domain.txt",
    "QT6-THIRD-PARTY-COMPONENTS.txt",
)

REQUIRED_BUNDLE_FILES: Final = (
    "AspicioQDA.exe",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "REPLACING_QT.md",
    "_internal/PySide6/Qt6Core.dll",
    "_internal/PySide6/Qt6Gui.dll",
    "_internal/PySide6/Qt6Widgets.dll",
    "_internal/PySide6/pyside6.abi3.dll",
    "_internal/PySide6/QtCore.pyd",
    "_internal/PySide6/QtGui.pyd",
    "_internal/PySide6/QtWidgets.pyd",
    "_internal/PySide6/plugins/platforms/qwindows.dll",
    "_internal/PySide6/plugins/styles/qmodernwindowsstyle.dll",
    "_internal/shiboken6/shiboken6.abi3.dll",
    "_internal/shiboken6/Shiboken.pyd",
    "_internal/sqlite3.dll",
    "_internal/_sqlite3.pyd",
)

CPYTHON_STDLIB_PYDS: Final = frozenset(
    {
        "_asyncio.pyd",
        "_bz2.pyd",
        "_ctypes.pyd",
        "_decimal.pyd",
        "_hashlib.pyd",
        "_lzma.pyd",
        "_multiprocessing.pyd",
        "_overlapped.pyd",
        "_queue.pyd",
        "_ssl.pyd",
        "_socket.pyd",
        "_uuid.pyd",
        "_wmi.pyd",
        "_zoneinfo.pyd",
        "_zstd.pyd",
        "pyexpat.pyd",
        "select.pyd",
        "unicodedata.pyd",
        "winsound.pyd",
    }
)


@dataclass(frozen=True, slots=True)
class InventoryEntry:
    path: str
    size: int
    sha256: str
    origin: str
    version: str
    spdx_license: str

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "size": self.size,
            "sha256": self.sha256,
            "origin": self.origin,
            "version": self.version,
            "spdx_license": self.spdx_license,
        }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _pe_subsystem(exe_path: Path) -> int:
    """Return the PE OptionalHeader Subsystem value using pure stdlib parsing."""
    data = exe_path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError(f"{exe_path} is not a valid MZ executable")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_offset : pe_offset + 4] != b"PE\x00\x00":
        raise ValueError(f"{exe_path} is missing PE signature")
    opt_offset = pe_offset + 24
    magic = struct.unpack_from("<H", data, opt_offset)[0]
    if magic not in (0x10B, 0x20B):
        raise ValueError(f"{exe_path} has unexpected PE optional header magic {magic:#x}")
    return int(struct.unpack_from("<H", data, opt_offset + 68)[0])


def _load_allowlist() -> tuple[dict[str, dict[str, str]], frozenset[str], tuple[str, ...]]:
    raw = json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))
    allowed_qt: dict[str, dict[str, str]] = {}
    for item in raw["allowed_files"]:
        rel = str(item["path"]).replace("\\", "/")
        allowed_qt[rel] = {k: str(v) for k, v in item.items()}
    allowed_msvc = frozenset(str(name).lower() for name in raw["allowed_msvc_runtime_dlls"])
    forbidden = tuple(str(pattern).lower() for pattern in raw["forbidden_patterns"])
    return allowed_qt, allowed_msvc, forbidden


def _classify_bundle_file(
    rel_posix: str,
    allowed_qt: dict[str, dict[str, str]],
    allowed_msvc: frozenset[str],
) -> tuple[str, str, str]:
    """Return ``(origin, version, spdx_license)`` for ``rel_posix``, or ``('unknown', '', '')``."""
    lower = rel_posix.lower()
    name_lower = Path(rel_posix).name.lower()

    direct_top = {
        "AspicioQDA.exe": ("AspicioQDA", APP_VERSION, "GPL-3.0-or-later"),
        "LICENSE": ("AspicioQDA", APP_VERSION, "GPL-3.0-or-later"),
        "THIRD_PARTY_NOTICES.md": ("AspicioQDA", APP_VERSION, "GPL-3.0-or-later"),
        "REPLACING_QT.md": ("AspicioQDA", APP_VERSION, "GPL-3.0-or-later"),
        "LICENSES/GPL-3.0-or-later.txt": ("FSF / AspicioQDA", "3.0", "GPL-3.0-or-later"),
        "LICENSES/LGPL-3.0-only.txt": ("FSF / Qt / PySide6", "3.0", "LGPL-3.0-only"),
        "LICENSES/PSF-2.0.txt": ("Python Software Foundation", "3.15.2", "PSF-2.0"),
        "LICENSES/REGEX-Apache-2.0-CNRI.txt": ("regex", "2026.9.29", "Apache-2.0 AND CNRI-Python"),
        "LICENSES/SQLITE-Public-Domain.txt": ("SQLite", "3.53.4", "LicenseRef-Public-Domain"),
        "LICENSES/QT6-THIRD-PARTY-COMPONENTS.txt": ("Qt Project / PySide6", "6.12.0", "LGPL-3.0-only"),
    }
    if rel_posix in direct_top:
        return direct_top[rel_posix]

    if not rel_posix.startswith("_internal/"):
        return ("unknown", "", "")
    inner = rel_posix.removeprefix("_internal/")

    if inner.startswith(("PySide6/", "shiboken6/")):
        if inner in allowed_qt:
            meta = allowed_qt[inner]
            return (f"PySide6-Essentials / {meta['module']}", meta["version"], meta["spdx_license"])
        if name_lower in allowed_msvc:
            return ("Microsoft Visual C++ Redistributable", "14.x", "LicenseRef-Microsoft-MSVC-Runtime")
        return ("unknown", "", "")

    if inner.startswith("regex/") and name_lower.endswith((".pyd", ".py")):
        return ("regex", "2026.9.29", "Apache-2.0 AND CNRI-Python")

    if inner in ("sqlite3.dll", "_sqlite3.pyd"):
        return ("SQLite (via PSF CPython 3.15.2)", "3.53.4", "LicenseRef-Public-Domain")

    if inner in ("base_library.zip", "python315.dll", "python3.dll"):
        return ("CPython runtime & stdlib", "3.15.2", "PSF-2.0")

    if "/" not in inner and name_lower in CPYTHON_STDLIB_PYDS:
        if name_lower == "_zstd.pyd":
            return ("CPython stdlib Zstandard extension", "3.15.2", "PSF-2.0 AND BSD-3-Clause")
        return ("CPython stdlib extension", "3.15.2", "PSF-2.0")

    if "/" not in inner and name_lower.startswith("libffi") and name_lower.endswith(".dll"):
        return ("libffi (via PSF CPython 3.15.2)", "3.15.2", "MIT")

    if "/" not in inner and name_lower.startswith(("libcrypto", "libssl")) and name_lower.endswith(".dll"):
        return ("OpenSSL (via PSF CPython 3.15.2)", "3.15.2", "Apache-2.0")

    if "/" not in inner and (
        name_lower in allowed_msvc or name_lower == "ucrtbase.dll" or name_lower.startswith("api-ms-win-")
    ):
        return ("Microsoft Visual C++ / Windows UCRT", "14.x", "LicenseRef-Microsoft-Windows-Runtime")

    if "/" not in inner and name_lower.startswith("lib") and name_lower.endswith(".dll"):
        return ("CPython bundled support DLL", "3.15.2", "PSF-2.0")

    if lower.startswith("_internal/aspicioqda/"):
        return ("AspicioQDA", APP_VERSION, "GPL-3.0-or-later")

    return ("unknown", "", "")


def _copy_notices() -> None:
    shutil.copy2(REPO / "LICENSE", BUNDLE_DIR / "LICENSE")
    shutil.copy2(REPO / "THIRD_PARTY_NOTICES.md", BUNDLE_DIR / "THIRD_PARTY_NOTICES.md")
    shutil.copy2(REPLACING_QT_SRC, BUNDLE_DIR / "REPLACING_QT.md")
    licenses_dest = BUNDLE_DIR / "LICENSES"
    licenses_dest.mkdir(parents=True, exist_ok=True)
    for filename in REQUIRED_LICENSE_FILES:
        src = LICENSES_SRC_DIR / filename
        if not src.is_file():
            raise FileNotFoundError(f"missing required license notice file: {src}")
        shutil.copy2(src, licenses_dest / filename)


def _audit_and_inventory(pyinstaller_version: str) -> list[InventoryEntry]:
    if not BUNDLE_DIR.is_dir():
        raise FileNotFoundError(f"bundle directory not found: {BUNDLE_DIR}")

    for req in REQUIRED_BUNDLE_FILES:
        target = BUNDLE_DIR / req
        if not target.is_file():
            raise RuntimeError(f"missing required bundle file: {req}")
    for lic in REQUIRED_LICENSE_FILES:
        target = BUNDLE_DIR / "LICENSES" / lic
        if not target.is_file():
            raise RuntimeError(f"missing required LICENSES file: {lic}")

    regex_pyds = list((BUNDLE_DIR / "_internal" / "regex").glob("*.pyd"))
    if not regex_pyds:
        raise RuntimeError("missing compiled regex .pyd binary in _internal/regex/")

    subsystem = _pe_subsystem(BUNDLE_DIR / "AspicioQDA.exe")
    if subsystem != 2:
        raise RuntimeError(f"AspicioQDA.exe PE subsystem must be 2 (Windows GUI), found {subsystem}")

    allowed_qt, allowed_msvc, forbidden_patterns = _load_allowlist()
    entries: list[InventoryEntry] = []
    problems: list[str] = []

    files = sorted(
        (p for p in BUNDLE_DIR.rglob("*") if p.is_file()), key=lambda p: p.relative_to(BUNDLE_DIR).as_posix()
    )
    for file_path in files:
        rel = file_path.relative_to(BUNDLE_DIR).as_posix()
        rel_lower = rel.lower()
        for pattern in forbidden_patterns:
            if pattern in rel_lower:
                problems.append(f"forbidden pattern {pattern!r} matched {rel}")
        origin, version, spdx = _classify_bundle_file(rel, allowed_qt, allowed_msvc)
        if origin == "unknown":
            problems.append(f"unclassified file outside allowlist/inventory: {rel}")
        entries.append(
            InventoryEntry(
                path=rel,
                size=file_path.stat().st_size,
                sha256=_sha256_file(file_path),
                origin=origin,
                version=version,
                spdx_license=spdx,
            )
        )

    if problems:
        raise RuntimeError("bundle audit failed:\n" + "\n".join(f" - {p}" for p in problems))

    inventory_doc = {
        "schema_version": "1.0",
        "product": "AspicioQDA",
        "version": APP_VERSION,
        "platform": "win64",
        "packaging_mode": "onedir",
        "pyinstaller_version": pyinstaller_version,
        "allowlist_version": "0.1.0-1",
        "pe_subsystem": subsystem,
        "file_count": len(entries),
        "total_bytes": sum(e.size for e in entries),
        "files": [e.to_dict() for e in entries],
    }
    INVENTORY_PATH.write_text(json.dumps(inventory_doc, indent=2) + "\n", encoding="utf-8")
    return entries


def _write_deterministic_zip() -> str:
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    files = sorted(
        (p for p in BUNDLE_DIR.rglob("*") if p.is_file()), key=lambda p: p.relative_to(BUNDLE_DIR).as_posix()
    )
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in files:
            arcname = f"AspicioQDA/{file_path.relative_to(BUNDLE_DIR).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, file_path.read_bytes())
    return _sha256_file(ZIP_PATH)


def _write_sha256_manifest(entries: list[InventoryEntry], zip_sha256: str) -> None:
    lines = [
        f"{zip_sha256}  {ZIP_PATH.name}",
        f"{_sha256_file(INVENTORY_PATH)}  {INVENTORY_PATH.name}",
    ]
    for entry in entries:
        lines.append(f"{entry.sha256}  AspicioQDA/{entry.path}")
    SHA256_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _clean_previous() -> None:
    for path in (BUILD_WORK_DIR, BUNDLE_DIR):
        if path.exists():
            shutil.rmtree(path)
    for file_path in (ZIP_PATH, SHA256_PATH, INVENTORY_PATH):
        if file_path.exists():
            file_path.unlink()


def _detect_pyinstaller_version(build_python: Path) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    done = subprocess.run(
        [str(build_python), "-I", "-m", "PyInstaller", "--version"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _run_pyinstaller(build_python: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_WORK_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(build_python),
            "-I",
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(DIST_DIR),
            "--workpath",
            str(BUILD_WORK_DIR),
            str(SPEC_PATH),
        ],
        cwd=REPO,
        env=env,
        check=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and audit AspicioQDA Windows 0.1.0 onedir release.")
    parser.add_argument("--python", type=Path, default=DEFAULT_BUILD_PYTHON, help="Path to isolated build Python.")
    parser.add_argument("--skip-build", action="store_true", help="Skip PyInstaller build and audit dist/AspicioQDA.")
    args = parser.parse_args(argv)

    build_python = args.python.resolve()
    if not build_python.is_file():
        print(f"build python not found: {build_python}", file=sys.stderr)
        return 2

    pyinstaller_version = _detect_pyinstaller_version(build_python)
    if not args.skip_build:
        _clean_previous()
        _run_pyinstaller(build_python)
        _copy_notices()

    entries = _audit_and_inventory(pyinstaller_version)
    zip_sha256 = _write_deterministic_zip()
    _write_sha256_manifest(entries, zip_sha256)

    total_mb = sum(e.size for e in entries) / (1024 * 1024)
    print(f"PyInstaller: {pyinstaller_version}")
    print(f"Bundle files: {len(entries)} ({total_mb:.2f} MiB)")
    print(f"Inventory: {INVENTORY_PATH}")
    print(f"Archive: {ZIP_PATH} ({ZIP_PATH.stat().st_size} bytes)")
    print(f"ZIP SHA-256: {zip_sha256}")
    print(f"Manifest: {SHA256_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
