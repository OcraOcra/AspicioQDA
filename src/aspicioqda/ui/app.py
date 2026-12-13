"""Application entry point for the Qt user interface (Stage 5.3)."""

from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from aspicioqda.ui.layout_utils import fit_window_to_screen
from aspicioqda.ui.main_window import MainWindow

PREFERRED_WINDOW_SIZE: Final = QSize(1200, 750)


def main(argv: list[str]) -> int:
    """Start the GUI. The window's close event shuts the session worker down before the event loop ends."""
    app = QApplication.instance()
    if app is None:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication(argv)
    window = MainWindow()
    fit_window_to_screen(window, PREFERRED_WINDOW_SIZE)
    window.show()
    return app.exec()
