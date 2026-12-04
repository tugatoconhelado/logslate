"""Example routing Loguru messages (including a custom level) into LogSlate."""

from __future__ import annotations

import sys

from loguru import logger
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from logslate import LogColors, LogViewerConfig, LogViewerWidget, QtLoguruSink


def main() -> int:
    """Launch a standalone ``LogViewerWidget`` wired to ``QtLoguruSink``."""
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")

    viewer = LogViewerWidget(
        config=LogViewerConfig(colors=LogColors(extra={"AUDIT": "#7c3aed"})),
    )
    viewer.setWindowTitle("LogSlate — Loguru Example")
    viewer.resize(1100, 700)

    # Register a custom Loguru level and connect QtLoguruSink
    try:
        logger.level("AUDIT", no=22)
    except ValueError:
        pass
    sink_id = logger.add(QtLoguruSink(viewer.log_received), level="TRACE")
    app.aboutToQuit.connect(lambda: logger.remove(sink_id))

    viewer.show()

    # Emit a few sample Loguru messages once the event loop starts
    def _emit_samples() -> None:
        logger.debug("Loading configuration from disk...")
        logger.info("Service started on port 8080.")
        logger.log("AUDIT", "Operator opened audit panel.")
        logger.warning("Cache hit ratio dropped below 80%.")
        logger.error("Upstream request timed out after 5000ms.")

    QTimer.singleShot(100, _emit_samples)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
