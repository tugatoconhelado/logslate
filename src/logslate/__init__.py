"""Production-ready, highly modular log viewer/navigator PySide6 component."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from .exporter import LogExporter
from .handler import QtLogHandler, QtLoguruSink
from .model import (
    LogColors,
    LogEntry,
    LogFilterModel,
    LogMetricsModel,
    LogSeverity,
    LogTableModel,
)
from .reader import LogFileReaderThread, LogParser
from .widget import LogViewerWidget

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
