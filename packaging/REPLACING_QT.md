# Replacing Qt / PySide6 / shiboken6 Libraries in AspicioQDA (LGPL-3.0)

AspicioQDA (`0.1.0`, `GPL-3.0-or-later`) uses `PySide6-Essentials` and `shiboken6` under the **GNU Lesser General Public License version 3 (`LGPL-3.0-only`)** and ships them exclusively as separate, unmodified dynamically linked libraries in PyInstaller **`onedir`** layout so users can inspect and replace them at any time.

AspicioQDA imposes **no extra restrictions** on your LGPL-3.0 rights and performs **no executable integrity check or signature block** that prevents launching with user-modified or user-rebuilt compatible Qt, PySide6, or shiboken6 binaries.

---

## 1. Expected Binary Interface (ABI) & Library Locations

- **Operating System / Architecture:** Windows 64-bit (`x86_64` / `AMD64`)
- **Python ABI:** CPython `3.15.2` (MSC v.1951, `cp310-abi3`)
- **Pinned Versions:**
  - `Qt`: `6.12.0`
  - `PySide6-Essentials`: `6.12.0`
  - `shiboken6`: `6.12.0`
- **Allowlisted Shared Library & Plugin Paths (`<install-dir>` = folder containing `AspicioQDA.exe`):**
  - `<install-dir>\_internal\PySide6\Qt6Core.dll`
  - `<install-dir>\_internal\PySide6\Qt6Gui.dll`
  - `<install-dir>\_internal\PySide6\Qt6Widgets.dll`
  - `<install-dir>\_internal\PySide6\pyside6.abi3.dll`
  - `<install-dir>\_internal\PySide6\QtCore.pyd`
  - `<install-dir>\_internal\PySide6\QtGui.pyd`
  - `<install-dir>\_internal\PySide6\QtWidgets.pyd`
  - `<install-dir>\_internal\PySide6\plugins\platforms\qwindows.dll`
  - `<install-dir>\_internal\PySide6\plugins\styles\qmodernwindowsstyle.dll`
  - `<install-dir>\_internal\PySide6\plugins\imageformats\qico.dll`, `qgif.dll`, `qjpeg.dll`
  - `<install-dir>\_internal\shiboken6\shiboken6.abi3.dll`
  - `<install-dir>\_internal\shiboken6\Shiboken.pyd`

---

## 2. How to Replace Qt / PySide6 / shiboken6 Libraries

1. **Close AspicioQDA completely** so Windows does not hold open file locks on `.dll` or `.pyd` files.
2. **Back up the original directories** outside the installation folder:
   - `<install-dir>\_internal\PySide6\`
   - `<install-dir>\_internal\shiboken6\`
3. **Obtain or build compatible unmodified binaries** from the exact upstream source (`Qt 6.12.0`, `PySide6 6.12.0`, `shiboken6 6.12.0`) for Windows x64 (`MSC v.1951` / `cp310-abi3`), or extract the matching binaries from an official compatible `PySide6-Essentials==6.12.0` / `shiboken6==6.12.0` wheel or compatible Qt 6.12.x build.
4. **Copy the replacement files** into `<install-dir>\_internal\PySide6\` and `<install-dir>\_internal\shiboken6\`, preserving the exact directory layout and filenames (for example `Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`, `plugins\platforms\qwindows.dll`).
5. **Launch `AspicioQDA.exe`** directly from `<install-dir>`:
   - Confirm the main window opens without console windows or missing-DLL errors.
   - Open **`Archivo -> Acerca de -> Licencias…`** and confirm the active Qt version reported in the summary tab matches your library.
   - Open a synthetic `.aspicio` project and verify document display and exports operate normally.

---

## 3. Corresponding Source Availability

Exact upstream source archives for `Qt 6.12.0`, `PySide6-Essentials 6.12.0`, and `shiboken6 6.12.0`:
- PySide6 / shiboken6 source repository: <https://code.qt.io/cgit/pyside/pyside-setup.git/>
- Qt `6.12.0` official source release directory: <https://download.qt.io/official_releases/qt/6.12/6.12.0/>

See `LICENSE`, `THIRD_PARTY_NOTICES.md`, and `LICENSES\` in `<install-dir>` for full license texts and notices.

---

## 4. Upgrade Behavior Policy

Future AspicioQDA releases are distributed as separate versioned folders/archives (`AspicioQDA-<version>-win64.zip`). Unpacking a new release into its own folder leaves any user-modified libraries in an earlier folder untouched. Before overwriting an existing folder in place, back up any custom Qt/PySide6/shiboken6 replacements so an upgrade does not silently replace them.
