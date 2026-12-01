"""Production-ready, highly modular log viewer/navigator PySide6 component."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from .exporter import LogExporter
from .handler import QtLogHandler, QtLoguruSink
from .models import LogFilterModel, LogMetricsModel, LogTableModel
from .reader import LogFileReaderThread, LogParser
from .theme import LogColors
from .types import LogEntry, LogSeverity
from .ui import LogViewerWidget

try:
    __version__ = version("logslate")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0+unknown"

__all__ = [
    "LogColors",
    "LogEntry",
    "LogExporter",
    "LogFileReaderThread",
    "LogFilterModel",
    "LogMetricsModel",
    "LogParser",
    "LogSeverity",
    "LogTableModel",
    "LogViewerWidget",
    "QtLogHandler",
    "QtLoguruSink",
    "__version__",
]
