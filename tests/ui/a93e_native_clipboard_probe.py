"""Stage A9.3e: native Windows clipboard probe (NOT a pytest module; synthetic text only; no project, no storage).

It REPLACES whatever is on the Windows clipboard, so it refuses to run unless ``ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1`` is
set by a person who accepts that. Run it with the repository's interpreter from the repository root:

    set ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1
    .venv\\Scripts\\python.exe -B tests\\ui\\a93e_native_clipboard_probe.py run [trials]

Modes (each trial is its own process, so exit statuses are real):

* ``write <case>``: a native ``QT_QPA_PLATFORM=windows`` process fills a ``ContextPreview`` (or the dialog's reader)
  with a synthetic text, selects everything, copies with the widget's own ``copy()`` and exits normally.
* ``inspect``: a *separate* process reads the real clipboard with the Win32 API: the ``CF_UNICODETEXT``
  code points (after the writer has exited, so persistence after exit is what is measured) and the registered
  format names. It prints code points and SHA-256 only for the synthetic text, never anything else.
* ``run [trials]``: for every case and surface, ``trials`` times: write, check the writer's exit status, inspect,
  compare. ``CF_UNICODETEXT`` is expected to equal the source with each LF replaced by CRLF (the platform's text
  line-ending convention; reversible by replacing CRLF with LF because the synthetic sources contain no CR).
  Prints one JSON line per trial and a summary; exit status 0 only if every trial passed.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

NBSP, LS, PS = "\xa0", "\u2028", "\u2029"
ASTRAL = "\U0001f600"
ZWJ_FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
CASES = {
    "nbsp": f"a{NBSP}b{NBSP}{NBSP}c",
    "separators": f"uno{LS}dos{PS}tres",
    "lf": "one\ntwo\n\nthree",
    "astral-zwj": f"x{ASTRAL}y{ZWJ_FAMILY}z",
    "nfd": "cafe\u0301 caf\xe9",
    "everything": f"{NBSP}{LS}{PS}\n{ASTRAL}{ZWJ_FAMILY}cafe\u0301\t  end",
}
CF_UNICODETEXT = 13
GUARD = "ASPICIOQDA_A93E_NATIVE_CLIPBOARD"
HERE = Path(__file__).resolve()
REPO = HERE.parents[2]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-16-le", "surrogatepass")).hexdigest()


def write(case: str, surface: str) -> int:
    os.environ["QT_QPA_PLATFORM"] = "windows"
    sys.path.insert(0, str(REPO / "src"))
    sys.path.insert(0, str(REPO))
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QApplication
    from tests.ui.test_ui_a93c2a_context_preview import make_context

    from aspicioqda.ui.context_dialog import ContextDialog
    from aspicioqda.ui.context_preview import ContextPreview

    app = QApplication([])
    assert app.platformName() == "windows", app.platformName()
    source = CASES[case]
    context = make_context("", source, "")
    if surface == "dialog":
        dialog = ContextDialog(None, context, "Doc", can_navigate=False)
        body = dialog.reader.body
    else:
        preview = ContextPreview()
        preview.show_context(context, "Doc", can_navigate=False)
        body = preview.body
    cursor = QTextCursor(body.document())
    cursor.select(QTextCursor.SelectionType.Document)
    body.setTextCursor(cursor)
    body.copy()
    app.processEvents()
    print(json.dumps({"copy_refusal": body.copy_refusal}))
    return 0


def inspect_clipboard() -> dict[str, object]:
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        return {"error": "OpenClipboard failed"}
    try:
        names: list[str] = []
        fmt = 0
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            buffer = ctypes.create_unicode_buffer(128)
            names.append(buffer.value if user32.GetClipboardFormatNameW(fmt, buffer, 128) else f"CF_{fmt}")
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        text = None
        if handle:
            pointer = kernel32.GlobalLock(handle)
            try:
                text = ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        return {"formats": names, "text": text}
    finally:
        user32.CloseClipboard()


def run(trials: int) -> int:
    if os.environ.get(GUARD) != "1":
        print(f"refused: this replaces the Windows clipboard; set {GUARD}=1 to accept", file=sys.stderr)
        return 2
    python = sys.executable
    failures = 0
    for surface in ("overview", "dialog"):
        for case, source in CASES.items():
            for trial in range(trials):
                written = subprocess.run(
                    [python, "-B", str(HERE), "write", case, surface], capture_output=True, text=True, timeout=60
                )
                observed = inspect_clipboard()  # this process never created the data: the writer has exited
                text = observed.get("text")
                formats = [str(name) for name in observed.get("formats") or []]  # type: ignore[attr-defined]
                expected = source.replace("\n", "\r\n")
                ok = (
                    written.returncode == 0
                    and not written.stderr.strip()
                    and isinstance(text, str)
                    and text == expected
                    and text.replace("\r\n", "\n") == source
                    and any("HTML" in name for name in formats)
                )
                failures += not ok
                print(
                    json.dumps(
                        {
                            "surface": surface,
                            "case": case,
                            "trial": trial,
                            "writer_exit": written.returncode,
                            "writer_stderr_empty": not written.stderr.strip(),
                            # code points only for the synthetic text; anything else by length and hash
                            "cf_unicodetext_codepoints": [hex(ord(c)) for c in text]
                            if ok and isinstance(text, str)
                            else None,
                            "cf_unicodetext_length": len(text) if isinstance(text, str) else None,
                            "cf_unicodetext_sha256": sha(text) if isinstance(text, str) else None,
                            "expected_sha256_crlf": sha(expected),
                            "source_sha256": sha(source),
                            "formats": observed.get("formats"),
                            "ok": ok,
                        }
                    )
                )
    print(json.dumps({"summary": {"trials_per_case": trials, "failures": failures}}))
    return 1 if failures else 0


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command == "write":
        raise SystemExit(write(sys.argv[2], sys.argv[3]))
    if command == "inspect":
        seen = inspect_clipboard()
        shown = seen.get("text")
        seen["text"] = (
            None if shown is None else {"length": len(str(shown)), "sha256": sha(str(shown))}
        )  # never the content
        print(json.dumps(seen, ensure_ascii=True))
        raise SystemExit(0)
    raise SystemExit(run(int(sys.argv[2]) if len(sys.argv) > 2 else 1))
