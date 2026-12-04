"""Production-ready, highly modular log viewer/navigator PySide6 component."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from .exporter import LogExporter
from .handler import QtLogHandler, QtLoguruSink
from .models import LogFilterModel, LogMetricsModel, LogTableModel
from .parser import LogParser
from .reader import LogFileReaderThread
from .theme import ColorInput, ColorResolver, ColorValue, LogColors
from .types import LogEntry, LogInput, LogSeverity, LoguruMessage
from .ui import LogViewerConfig, LogViewerWidget

try:
    __version__ = version("logslate")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0+unknown"

__all__ = [
    "ColorInput",
    "ColorResolver",
    "ColorValue",
    "LogColors",
    "LogEntry",
    "LogExporter",
    "LogFileReaderThread",
    "LogFilterModel",
    "LogInput",
    "LogMetricsModel",
    "LogParser",
    "LogSeverity",
    "LogTableModel",
    "LogViewerConfig",
    "LogViewerWidget",
    "LoguruMessage",
    "QtLogHandler",
    "QtLoguruSink",
    "__version__",
]
