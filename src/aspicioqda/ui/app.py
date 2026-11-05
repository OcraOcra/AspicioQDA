"""Application entry point for the Qt user interface (Stage 5.3)."""

from PySide6.QtWidgets import QApplication

from aspicioqda.ui.main_window import MainWindow


def main(argv: list[str]) -> int:
    """Start the GUI. The window's close event shuts the session worker down before the event loop ends."""
    app = QApplication.instance() or QApplication(argv)
    window = MainWindow()
    window.resize(1200, 750)
    window.show()
    return app.exec()
