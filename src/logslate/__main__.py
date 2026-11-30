"""
__main__.py - Entry point for executing the logslate package as a standalone application.

Usage:
    python -m logslate
"""

from __future__ import annotations


def run_app():
    """
    Run the standalone Log Viewer application.
    """
    import sys

    from PySide6.QtWidgets import QApplication

    from .widget import LogViewerWidget
    from .worker import _LogSimulationWorker

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    viewer = LogViewerWidget()
    viewer.resize(1200, 800)
    worker = _LogSimulationWorker()
    worker.log_signal.connect(viewer.handle_log)
    worker.start_simulation()
    viewer.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run_app()
