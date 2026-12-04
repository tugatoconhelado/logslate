"""Example embedding ``LogViewerWidget`` inside a PySide6 ``QMainWindow`` dock."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from logslate import LogColors, LogViewerConfig, LogViewerWidget, QtLogHandler


class WorkbenchWindow(QMainWindow):
    """Minimal host window demonstrating embedded ``LogViewerWidget`` usage."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("LogSlate — Embedded Dock Example")
        self.resize(1100, 750)

        self._logger = logging.getLogger("workbench.app")
        self._logger.setLevel(logging.DEBUG)

        # 1. Embed LogViewerWidget in a bottom QDockWidget
        self.log_viewer = LogViewerWidget(
            config=LogViewerConfig.embedded(
                max_entries=25_000,
                colors=LogColors(error="#dc2626"),
            )
        )
        dock = QDockWidget("Application Logs", self)
        dock.setWidget(self.log_viewer)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)

        # 2. Bridge Python's standard logging into the widget
        self._qt_handler = QtLogHandler(self.log_viewer.log_received)
        self._logger.addHandler(self._qt_handler)

        # 3. Simple central controls to emit logs and insert markers
        central = QWidget(self)
        layout = QVBoxLayout(central)

        info_btn = QPushButton("Emit INFO Log", central)
        info_btn.clicked.connect(
            lambda: self._logger.info("Background calculation completed in 42ms.")
        )
        layout.addWidget(info_btn)

        err_btn = QPushButton("Emit ERROR Log", central)
        err_btn.clicked.connect(
            lambda: self._logger.error("Failed to connect to database replica.")
        )
        layout.addWidget(err_btn)

        marker_btn = QPushButton("Insert Session Marker", central)
        marker_btn.clicked.connect(
            lambda: self.log_viewer.add_marker("Checkpoint Reached")
        )
        layout.addWidget(marker_btn)

        self.setCentralWidget(central)
        self._logger.info("Workbench initialized.")

    def closeEvent(self, event: QCloseEvent) -> None:
        """Detach the logging handler and shut down the viewer cleanly."""
        self._logger.removeHandler(self._qt_handler)
        self.log_viewer.shutdown()
        super().closeEvent(event)


def main() -> int:
    """Run the embedded dock example application."""
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    window = WorkbenchWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
